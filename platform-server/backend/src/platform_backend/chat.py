from __future__ import annotations

import hashlib
import json
from threading import Lock

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel
from slapsci import ConversationHistory

from platform_backend import agent_session
from platform_backend import pack_catalog
from platform_backend import pack_install
from platform_backend import prefs as user_prefs
from platform_backend import secrets as user_secrets
from platform_backend.auth import AuthenticatedUser, require_user
from platform_backend.config import Settings, get_settings
from platform_backend.llm import get_chat_client
from platform_backend.server_config import ServerConfig, load_server_config
from platform_backend.tools import load_catalog
from provenance import LLMCall, ProvenanceRecord, ToolCall, dump_yaml

router = APIRouter(prefix="/chat", tags=["chat"])

_histories: dict[str, ConversationHistory] = {}
_histories_lock = Lock()



def _sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _history_for(key: str, cfg: ServerConfig) -> ConversationHistory:
    with _histories_lock:
        history = _histories.get(key)
        if history is None:
            history = ConversationHistory(max_messages=cfg.chat.max_history_messages)
            history.add_message("system", cfg.chat.system_prompt)
            _histories[key] = history
        return history


def _write_provenance(
    *,
    settings: Settings,
    cfg: ServerConfig,
    user_id: str,
    session_id: str,
    user_message: str,
    assistant_reply: str,
    tool_calls: list[ToolCall] | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
) -> ProvenanceRecord:
    record = ProvenanceRecord(
        user_id=user_id,
        session_id=session_id,
        intent=user_message,
        llm_calls=[
            LLMCall(
                provider="slapsci-server",
                model=cfg.slapsci_server.model,
                prompt_hash=_sha256(user_message),
                response_hash=_sha256(assistant_reply),
                input_tokens=input_tokens,
                output_tokens=output_tokens,
            )
        ],
        tool_calls=tool_calls or [],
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

    usage = getattr(resp, "usage", None)
    _write_provenance(
        settings=settings,
        cfg=cfg,
        user_id=user.user_id,
        session_id=session_id,
        user_message=request.message,
        assistant_reply=reply,
        input_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
        output_tokens=getattr(usage, "completion_tokens", None) if usage else None,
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
        disabled_packs=pack_catalog.disabled_packs(
            user_prefs.load_user_prefs(settings.preferences_root, user.user_id),
            settings.packs_root,
        ),
        may_build_packs=pack_install._may_install(user, settings),
    )
    controller = await agent_session.controller_for(key, generated)

    def _on_finished(reply: str, calls: list[dict]) -> str:
        record = _write_provenance(
            settings=settings,
            cfg=cfg,
            user_id=user.user_id,
            session_id=session_id,
            user_message=request.message,
            assistant_reply=reply,
            tool_calls=[
                ToolCall(
                    name=c.get("name", ""),
                    arguments_hash=_sha256(c.get("args_json", "{}")),
                    result_hash=(
                        _sha256(c["result"]) if c.get("ok") and "result" in c else None
                    ),
                    duration_ms=c.get("duration_ms"),
                    error=None if c.get("ok", True) else (c.get("result") or c.get("error") or "")[:500],
                )
                for c in calls
            ],
        )
        return record.run_id

    return StreamingResponse(
        agent_session.stream_turn(
            controller,
            request.message,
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
