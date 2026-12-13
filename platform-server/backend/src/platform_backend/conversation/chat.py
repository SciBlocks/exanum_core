from __future__ import annotations

import json
import logging
from threading import Lock

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel
from slapsci import ConversationHistory

from platform_backend.conversation import agent_session
from platform_backend.packs import pack_catalog
from platform_backend.packs import pack_install
from platform_backend.stores import prefs as user_prefs
from platform_backend.stores import secrets as user_secrets
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings
from platform_backend.core.llm import get_chat_client
from platform_backend.core.server_config import ServerConfig, load_server_config
from platform_backend.packs.tools import load_catalog
from platform_backend.execution import runs
from platform_backend.execution import jobs as execution_jobs
from provenance import (
    LLMCall,
    ObjectStore,
    ProvenanceRecord,
    RemoteExecution,
    ToolCall,
    digest_text,
    dump_yaml,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

_histories: dict[str, ConversationHistory] = {}
_histories_lock = Lock()



def _object_store(settings: Settings, user_id: str) -> ObjectStore:
    return ObjectStore(settings.object_root / user_id)


def _keep(store: ObjectStore, text: str) -> str:
    """Store the text and return its digest — the digest either way.

    This used to be a bare `sha256`, which recorded that something existed
    without recording what it was. The returned string is byte-for-byte what
    that computed, so records written before the store still index it.

    A store that fails does not fail the turn: the digest is still written, and
    `store.has()` remains the honest answer to whether the bytes were kept. A
    record naming bytes it does not hold is a gap you can find; no record at all
    is one you cannot.
    """
    try:
        return store.put_text(text)
    except OSError as exc:
        log.error("Object store write failed, keeping the digest only: %s", exc)
        return digest_text(text)


def _history_for(key: str, cfg: ServerConfig) -> ConversationHistory:
    with _histories_lock:
        history = _histories.get(key)
        if history is None:
            history = ConversationHistory(max_messages=cfg.chat.max_history_messages)
            if cfg.chat.system_prompt:
                history.add_message("system", cfg.chat.system_prompt)
            _histories[key] = history
        return history


def _llm_calls(
    *,
    cfg: ServerConfig,
    store: ObjectStore,
    user_message: str,
    assistant_reply: str,
    usage: list[dict] | None,
) -> list[LLMCall]:
    """One entry per call actually made to a model, tokens attached.

    A turn that uses tools is several round trips, possibly on several models
    once a delegation is involved, and each is billed and emits on its own. One
    summed entry would make any cost or footprint computed later depend on a
    model attribution that had already been thrown away.

    Both hashes belong to the turn: every call descends from the same question,
    so they share its ``prompt_hash``, and only the last one produced the answer.

    Without usage — a provider that reports none, a turn cut short — this falls
    back to the single entry with no token counts, which is what was written
    before and is honest: nothing was measured.
    """
    prompt_hash = _keep(store, user_message)
    response_hash = _keep(store, assistant_reply)
    if not usage:
        return [
            LLMCall(
                provider="slapsci-server",
                model=cfg.slapsci_server.model,
                prompt_hash=prompt_hash,
                response_hash=response_hash,
            )
        ]
    last = len(usage) - 1
    return [
        LLMCall(
            # What the trace reported, and the deployment's own answer only if
            # it reported nothing: the model that ran is the one that counts.
            provider=str(call.get("provider") or "slapsci-server"),
            model=str(call.get("model") or cfg.slapsci_server.model),
            prompt_hash=prompt_hash,
            response_hash=response_hash if i == last else None,
            input_tokens=call.get("input_tokens"),
            output_tokens=call.get("output_tokens"),
        )
        for i, call in enumerate(usage)
    ]


def _write_provenance(
    *,
    settings: Settings,
    cfg: ServerConfig,
    user_id: str,
    session_id: str,
    user_message: str,
    assistant_reply: str,
    tool_calls: list[ToolCall] | None = None,
    usage: list[dict] | None = None,
    remote_executions: list[RemoteExecution] | None = None,
) -> ProvenanceRecord:
    record = ProvenanceRecord(
        user_id=user_id,
        session_id=session_id,
        intent=user_message,
        llm_calls=_llm_calls(
            cfg=cfg,
            store=_object_store(settings, user_id),
            user_message=user_message,
            assistant_reply=assistant_reply,
            usage=usage,
        ),
        tool_calls=tool_calls or [],
        remote_executions=remote_executions or [],
    )
    dump_yaml(record, settings.provenance_root / user_id / f"{record.run_id}.yaml")
    return record


class ChatRequest(BaseModel):
    session_id: str | None = None
    message: str


class ChatResponse(BaseModel):
    session_id: str
    reply: str


@router.post("", response_model=ChatResponse)
async def send_message(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
    client: AsyncOpenAI = Depends(get_chat_client),
) -> ChatResponse:
    cfg = load_server_config()
    session_id = request.session_id or f"sess-{user.user_id}-0001"
    key = f"{user.user_id}:{session_id}"
    history = _history_for(key, cfg)
    history.add_message("user", request.message)

    resp = await client.chat.completions.create(
        model=cfg.slapsci_server.model,
        messages=history.get_messages_list(),
        stream=False,
    )
    reply = resp.choices[0].message.content or ""
    history.add_message("assistant", reply)

    # One call, no tools: the OpenAI names rather than agent-slapsci's, because
    # this path never goes through a controller.
    reported = getattr(resp, "usage", None)
    _write_provenance(
        settings=settings,
        cfg=cfg,
        user_id=user.user_id,
        session_id=session_id,
        user_message=request.message,
        assistant_reply=reply,
        usage=[
            {
                "model": cfg.slapsci_server.model,
                "input_tokens": getattr(reported, "prompt_tokens", None),
                "output_tokens": getattr(reported, "completion_tokens", None),
            }
        ]
        if reported
        else None,
    )

    return ChatResponse(session_id=session_id, reply=reply)


class ApproveRequest(BaseModel):
    session_id: str | None = None
    request_id: str
    action: str            # "approve" | "approve_all" | "reject" | "modify" | …
    feedback: str = ""


class ChooseRequest(BaseModel):
    session_id: str | None = None
    request_id: str
    values: list[str] = []
    cancelled: bool = False


class CancelRequest(BaseModel):
    session_id: str | None = None


@router.post("/cancel")
async def cancel(
    request: CancelRequest,
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Interrupt the running turn — what the Stop button calls.

    A route rather than "the client just closes the stream": aborting the fetch
    only drops the SSE reader. The turn is an `asyncio.Task` living on the
    controller, not on this request, so it would go on paying for tokens and
    running tools with nobody watching. Which means the client must call this
    *first* and abort afterwards — cancelling ends the stream on its own, by
    publishing TURN_ENDED.

    `cancel()` also releases a pending approval or choice, which is why it is
    still the right call when no turn is running: a menu the agent opened is
    suspended on a future nothing else would ever resolve.
    """
    session_id = request.session_id or f"sess-{user.user_id}-0001"
    controller = agent_session.existing(f"{user.user_id}:{session_id}")
    if controller is None:
        # Not an error the user should see. The Stop button is drawn from the
        # client's own idea of "busy", and a turn that ended between the click
        # and this request is a race, not a failure.
        return {"ok": False, "reason": "no such session"}

    return {"ok": bool(await controller.cancel())}


@router.post("/approve")
async def approve(
    request: ApproveRequest,
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Answer an APPROVAL_REQUESTED the agent published mid-turn.

    The transcript renderer calls this through its host object; the desktop GUI
    calls the same method over QWebChannel. Same contract, different transport.
    """
    from agent_slapsci.service import protocol as p

    session_id = request.session_id or f"sess-{user.user_id}-0001"
    controller = agent_session.existing(f"{user.user_id}:{session_id}")
    if controller is None:
        return {"ok": False, "reason": "no such session"}

    decision = p.ApprovalDecision(
        request_id=request.request_id,
        action=request.action,
        feedback=request.feedback,
    )
    return {"ok": bool(controller.approve(decision))}


@router.post("/choose")
async def choose(
    request: ChooseRequest,
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Answer a CHOICE_REQUESTED — a menu the host or the model asked for."""
    from agent_slapsci.service import protocol as p

    session_id = request.session_id or f"sess-{user.user_id}-0001"
    controller = agent_session.existing(f"{user.user_id}:{session_id}")
    if controller is None:
        return {"ok": False, "reason": "no such session"}

    response = p.ChoiceResponse(
        request_id=request.request_id,
        values=request.values,
        cancelled=request.cancelled,
    )
    return {"ok": bool(controller.choose(response))}











async def build_controller(
    *,
    user: AuthenticatedUser,
    settings: Settings,
    cfg: ServerConfig,
    key: str,
):
    """The head agent, as this user has configured it, under `key`.

    Factored out so the distillation can run on a DIFFERENT key and therefore a
    different history: reading a template and writing a draft are machinery, and
    replaying them into every later turn of the science conversation is how a
    context fills with things nobody asked about.
    """
    catalog = load_catalog().filter_by_roles(user.roles)
    selections = user_prefs.effective_selections_for_user(
        settings.preferences_root, user.user_id, catalog
    )
    api_keys = user_secrets.load_user_api_keys(settings.secrets_root, user.user_id)
    for tool_id, env_map in api_keys.items():
        if tool_id in selections:
            for env_name, value in env_map.items():
                import os as _os
                _os.environ[env_name] = value

    generated = agent_session.build_agent_config(
        catalog, selections, cfg,
        workdir=settings.workspace_root / user.user_id,
        config_dir=settings.preferences_root / user.user_id / "agent",
        packs_root=settings.packs_root,
        system_packs_root=settings.system_packs_root,
        disabled_packs=pack_catalog.disabled_packs(
            user_prefs.load_user_prefs(settings.preferences_root, user.user_id),
            settings.packs_root,
        ),
        may_build_packs=pack_install._may_install(user, settings),
    )
    return await agent_session.controller_for(key, generated), generated


@router.post("/stream")
async def send_message_stream(
    request: ChatRequest,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """One turn of the head agent, streamed.

    The loop that used to live here — accumulate tool_call deltas, execute, feed
    the results back, cap the iterations — is now agent-slapsci's
    ``SessionController``. See ``agent_session`` for what that buys and what it
    costs. The SSE wire format is unchanged.
    """
    cfg = load_server_config()
    session_id = request.session_id or f"sess-{user.user_id}-0001"
    key = f"{user.user_id}:{session_id}"

    # ── The user's catalogue selection, per request ──────────────────────
    # Reloaded because the YAML may have changed; filtered by the user's roles;
    # then rendered as an agent-slapsci config. The catalogue stays the source
    # of truth for what a user may enable — this only translates it.
    catalog = load_catalog().filter_by_roles(user.roles)
    selections = user_prefs.effective_selections_for_user(
        settings.preferences_root, user.user_id, catalog
    )
    # API keys → env vars before the agent is built: a tool module may read them
    # at import, and agent-slapsci imports on construction.
    api_keys = user_secrets.load_user_api_keys(settings.secrets_root, user.user_id)
    for tool_id, env_map in api_keys.items():
        if tool_id in selections:
            for env_name, value in env_map.items():
                import os as _os
                _os.environ[env_name] = value

    user_root = settings.workspace_root / user.user_id
    generated = agent_session.build_agent_config(
        catalog, selections, cfg,
        workdir=user_root,
        config_dir=settings.preferences_root / user.user_id / "agent",
        packs_root=settings.packs_root,
        system_packs_root=settings.system_packs_root,
        disabled_packs=pack_catalog.disabled_packs(
            user_prefs.load_user_prefs(settings.preferences_root, user.user_id),
            settings.packs_root,
        ),
        may_build_packs=pack_install._may_install(user, settings),
    )
    controller = await agent_session.controller_for(key, generated)

    # Before the turn, so that afterwards the difference names exactly the jobs
    # this turn started. A job enters the registry when it is submitted, so the
    # set is the whole correlation — nothing to match on names or timestamps.
    handles_before = runs.known_handles()
    haps_before = execution_jobs.store(settings, user.user_id).handles()

    def _on_finished(reply: str, calls: list[dict], usage: list[dict]) -> str:
        # Arguments and results are kept, not just named: a replay needs what a
        # tool was actually given, and an audit needs what it actually answered.
        store = _object_store(settings, user.user_id)
        record = _write_provenance(
            settings=settings,
            cfg=cfg,
            user_id=user.user_id,
            session_id=session_id,
            user_message=request.message,
            assistant_reply=reply,
            usage=usage,
            tool_calls=[
                ToolCall(
                    name=c.get("name", ""),
                    arguments_hash=_keep(store, c.get("args_json", "{}")),
                    result_hash=(
                        _keep(store, c["result"])
                        if c.get("ok") and "result" in c
                        else None
                    ),
                    duration_ms=c.get("duration_ms"),
                    error=None if c.get("ok", True) else (c.get("result") or c.get("error") or "")[:500],
                )
                for c in calls
            ],
            # What this turn actually put on a machine. Read from hpc_remote's
            # own registry, not from the tools' answers — see runs.py.
            remote_executions=runs.records_for_new_jobs(handles_before, store)
            + runs.haps_records(execution_jobs.store(settings, user.user_id),
                                haps_before, store),
        )
        return record.run_id

    return StreamingResponse(
        agent_session.stream_turn(
            controller,
            request.message,
            pack_settings=generated.pack_settings,
            meta={
                "session_id": session_id,
                "model": cfg.slapsci_server.model,
                "tools_enabled": generated.enabled_tools,
                # Entries the catalogue offered that a native block cannot
                # express. Reported rather than dropped: a tool the user ticked
                # and never got is worse than one that was refused out loud.
                "tools_skipped": generated.skipped,
            },
            on_finished=_on_finished,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
