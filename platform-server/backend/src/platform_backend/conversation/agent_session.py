"""The head agent: agent-slapsci's session layer, wired to this platform.

Replaces the hand-rolled tool-call loop that used to live in ``chat.py``. What
that loop did — stream, accumulate tool_calls deltas, execute, feed results back,
cap the iterations — ``agent_slapsci.service`` already does, and it also does
what the loop did not:

* **approvals** — the "generate → review → run" gate of ``UI_evolution.md`` §2,
  which was on the roadmap as new frontend work and is already implemented;
* **delegation** — an agent can hand a task to a specialist pack, which is what
  ``use_pack`` needs to mean anything;
* **cancellation, session replay, choices**.

Two things this costs, stated plainly:

1. **Token-level streaming is gone.** ``ASSISTANT_TEXT`` is published once per
   iteration, not per token, so the client receives prose in blocks. The client
   appends them exactly as before, so nothing breaks — it is less granular.
2. **Per-user tool aliases are gone.** The catalogue could expose one
   ``query_memory`` several times under different names (``query_diamond``,
   ``query_hpc_centers``); an agent-slapsci ``native:`` block cannot. Those
   entries are skipped, and the reason is reported, because packs supersede
   them: a memory reached through ``delegate_to_hpc_infrastructure`` carries its
   own name already.

The SSE wire format is unchanged — ``meta``, ``chunk``, ``tool_call_start``,
``tool_call_end``, ``error``, ``done`` — so the frontend needs no change to keep
working. New event types are additive.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator

import yaml
from agent_slapsci.service import protocol as p
from agent_slapsci.tools import resolve_builtin_names
from agent_slapsci.service.controller import SessionController
from agent_slapsci.service.manager import ControllerManager
from pack_kit.runtime import SessionSettings, pool_context

from platform_backend.core.server_config import ServerConfig
from platform_backend.packs.tools import Catalog, UserSelection
from platform_backend.execution.machines import HPC_RELPATH

_TOOL_RESULT_PREVIEW_CHARS = 500

#: One manager for the process. Controllers are keyed by "<user>:<session>".
_manager = ControllerManager()
_by_key: dict[str, SessionController] = {}
_lock = asyncio.Lock()


def sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# The catalogue, expressed as an agent-slapsci config
# ---------------------------------------------------------------------------


def provider_and_model(cfg: ServerConfig) -> tuple[str, str]:
    """Which provider serves the head agent, and with which model.

    ``model`` is configured as ``provider/model`` — ``anthropic/claude-sonnet-4-6``
    — which is how slapsci-server names them. Read that way, the agent talks to
    the provider **directly**, exactly as every other agent-slapsci config in
    this ecosystem does, and slapsci finds the credentials itself.

    Going through slapsci-server is still possible but is no longer the default:
    its OpenAI-compatible path routes to the Responses API, which rejects the
    ``max_tokens`` slapsci sends, and the turn dies with
    ``AsyncResponses.create() got an unexpected keyword argument 'max_tokens'``.
    A bare model name — no slash — takes that route, for a deployment that wants
    the proxy and has that sorted.
    """
    raw = cfg.slapsci_server.model
    if "/" in raw:
        provider, _, model = raw.partition("/")
        return provider, model
    return "openai", raw


@dataclass
class GeneratedConfig:
    path: Path
    enabled_tools: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    #: What this session's pack tools need — its packs, its workspace — bound
    #: around each turn by `stream_turn`. None for an agent with no pack tools.
    pack_settings: SessionSettings | None = None


#: The head agent is a pack like any other — versioned, editable, validatable.
HEAD_PACK = "conversation"


def _load_head_pack(root: Path | None) -> tuple[dict, Path] | None:
    """The head agent's own config.yaml, if the pack is there.

    Read from the SYSTEM packs root, not through the link mounted in the packs
    root: a directory a user named `conversation` there must not become the head
    agent.
    """
    if root is None:
        return None
    path = Path(root) / HEAD_PACK / "config.yaml"
    if not path.exists():
        return None
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}, path.parent


def build_agent_config(
    catalog: Catalog,
    selections: dict[str, UserSelection],
    cfg: ServerConfig,
    *,
    workdir: Path,
    config_dir: Path,
    packs_root: Path | None = None,
    system_packs_root: Path | None = None,
    disabled_packs: list[str] | None = None,
    may_build_packs: bool = False,
) -> GeneratedConfig:
    """Compose this session's head agent from the pack, the catalogue and the host.

    Three layers, in order of specificity:

    1. ``system_packs/conversation/config.yaml`` — the base. Prompt, model, options,
       tools: a maintainer edits it, ``--validate`` checks it, git tracks it.
       Nothing here is generated from code.
    2. **the catalogue** — the native entries this user ticked. Per-user by
       nature (roles, prefs, API keys), so no static file can carry them.
    3. **the deployment** — the LLM named in ``server_config.yaml``, if any.
       The same rule every pack follows: the host decides which model serves it.

    Without the pack installed, a minimal equivalent is built inline so a
    deployment missing ``packs/`` still starts — degraded, and it says so.
    """
    config_dir.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)

    native: list[dict[str, Any]] = []
    enabled: list[str] = []
    skipped: list[dict[str, str]] = []

    for entry in catalog.entries:
        selection = selections.get(entry.id)
        if selection is None or not selection.enabled:
            continue
        if entry.kind == "apptainer":
            continue  # an execution environment, not a tool the model may call

        # Same rule as build_toolset: an explicit list wins, otherwise each
        # function's own default_enabled decides.
        if selection.enabled_functions is not None:
            wanted = set(selection.enabled_functions)
            functions = [f.name for f in entry.functions if f.name in wanted]
        else:
            functions = [f.name for f in entry.functions if f.default_enabled]
        if not functions or not entry.module:
            continue

        alias = entry.expose_as
        if alias:
            # An alias would need one native entry per name, which the loader
            # has no way to express. Packs replace this: a memory reached as
            # delegate_to_<pack> is already named.
            skipped.append({
                "id": entry.id,
                "reason": (
                    f"exposes '{alias}' as an alias, which a native block cannot "
                    f"express. Reach this memory through a pack instead."
                ),
            })
            continue

        item: dict[str, Any] = {"module": entry.module, "functions": functions}
        if entry.env:
            item["env"] = dict(entry.env)
        native.append(item)
        enabled.extend(functions)

    # ── 1. the base: the head pack ───────────────────────────────────────
    loaded = _load_head_pack(system_packs_root if system_packs_root is not None else packs_root)
    if loaded is not None:
        config, pack_dir = loaded
        config.pop("pack", None)                  # pack-kit metadata, not agent config
        entry = (config.get("pool") or {}).get("entry_agent") or next(
            iter(config.get("agents") or {"head": {}})
        )
        agent_cfg = (config.get("agents") or {}).setdefault(entry, {})
        # {here} is resolved by agent-slapsci against the config's OWN directory,
        # and this one is written elsewhere. Resolve it now, against the pack.
        _resolve_here_in(agent_cfg, pack_dir)
    else:
        skipped.append({
            "id": f"packs/{HEAD_PACK}",
            "reason": (
                "the head-agent pack is not installed, so a minimal agent was "
                "built inline: no prompt, and use_pack unavailable"
            ),
        })
        config = {"agents": {"head": {}}, "pool": {"entry_agent": "head", "max_depth": 3}}
        agent_cfg = config["agents"]["head"]
        if cfg.chat.system_prompt:
            agent_cfg["system_prompt"] = cfg.chat.system_prompt

    tools_cfg = agent_cfg.setdefault("tools", {})
    options = tools_cfg.setdefault("options", {})

    # ── where work runs, READ ONLY ───────────────────────────────────────
    #
    # `hpc_check_machine`, from the remote_execution pack's own module: the
    # target, its working directory, whether it schedules. It starts nothing —
    # submitting stays in that pack, with its `surface: privileged`. Injected by
    # the host rather than named in the head pack, because the pack can no
    # longer reach `../remote_execution` from where it lives, and because it
    # reads machines.yaml, which is the host's to write anyway.
    if loaded is not None and packs_root is not None:
        hpc = (Path(packs_root) / HPC_RELPATH).resolve()
        if hpc.is_file():
            tools_cfg.setdefault("native", []).append(
                {"file": str(hpc), "functions": ["hpc_check_machine"]}
            )

    # `run_applications`: what can run on the user's execution target (HAPS),
    # and whether a runtime serves it — so the head agent knows before it plans,
    # and tells the user when no target or key is set. A read: submitting
    # belongs to the packs, which name execution_kit.tools themselves. The user
    # is read from the agent's bound `_root` by the resolver main.py installs.
    if loaded is not None:
        tools_cfg.setdefault("native", []).append(
            {"module": "execution_kit.tools", "functions": ["run_applications"]}
        )

    # ── 2. the catalogue: this user's own tools, added to the pack's ──────
    #
    # Minus anything whose name a builtin already occupies. The catalogue's
    # `workspace.coding` entry exposes read_file, write_file, search_files…,
    # which are exactly the names agent-slapsci's `files` and `search` groups
    # provide, and a provider refuses the call outright:
    #
    #     400 invalid_request_error: tools: Tool names must be unique.
    #
    # The builtin wins: it is first-party, sandboxed per agent, and passes
    # run_command through the safety checker — while tools_for_agent's
    # coding_tools is documented as superseded by exactly these.
    taken = set(resolve_builtin_names(tools_cfg.get("builtin") or []))
    for item in native:
        kept = [f for f in item["functions"] if f not in taken]
        clashing = [f for f in item["functions"] if f in taken]
        if clashing:
            skipped.append({
                "id": item.get("module", "?"),
                "reason": (
                    f"{', '.join(clashing)} already provided as built-in tools; "
                    f"the built-in version is used"
                ),
            })
            for name in clashing:
                if name in enabled:
                    enabled.remove(name)
        if kept:
            tools_cfg.setdefault("native", []).append({**item, "functions": kept})

    # The head agent's pack tools need per-session paths the pack cannot know.
    # They travel as SessionSettings, bound with the pool around each turn
    # (`stream_turn`) — NOT as an `env:` block: agent-slapsci writes that into
    # os.environ for good, and with two users the last session built decided
    # for both which packs exist and where they write.
    pack_settings: SessionSettings | None = None
    for item in tools_cfg.setdefault("native", []):
        if item.get("module") == "pack_kit.tools":
            if packs_root is not None:
                pack_settings = SessionSettings(
                    packs_root=packs_root,
                    workspace=workdir,
                    # Packs this user switched off under Tools: pack_kit.tools
                    # hides them from list_packs AND refuses them in use_pack,
                    # because hiding alone leaves a model free to attach one.
                    disabled=frozenset(disabled_packs or []),
                    # Same rule as the `+` button, decided by the host: a tool
                    # that writes packs must not be governed from inside the
                    # conversation that calls it.
                    may_build=may_build_packs,
                )
            enabled += [f for f in item.get("functions", []) if f not in enabled]

    # ── 3. the deployment: which LLM, and where the user's files live ─────
    provider, model = provider_and_model(cfg)
    if provider and model:
        agent_cfg["provider"], agent_cfg["model"] = provider, model
        if provider == "openai" and cfg.slapsci_server.base_url:
            # Only when pointed at an OpenAI-compatible endpoint rather than at a
            # provider directly — otherwise slapsci resolves its own credentials.
            agent_cfg["api_url"] = cfg.slapsci_server.base_url
            agent_cfg["api_key"] = cfg.slapsci_server.api_key

    # The user's workspace, not the pack's sandbox: it is the directory the
    # sidecars bind-mount, so what the agent reads is what actually ran.
    options["workdir"] = str(workdir)
    options.setdefault("show_tool_calls", True)
    options.setdefault(
        "max_tool_iterations", int(catalog.options.get("max_tool_iterations", 15))
    )

    path = config_dir / "agent.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return GeneratedConfig(path=path, enabled_tools=enabled, skipped=skipped,
                           pack_settings=pack_settings)


def _resolve_here_in(node: Any, here: Path) -> None:
    """Expand {here} in place, against the pack's own directory."""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str):
                node[key] = value.replace("{here}", str(here))
            else:
                _resolve_here_in(value, here)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            if isinstance(value, str):
                node[i] = value.replace("{here}", str(here))
            else:
                _resolve_here_in(value, here)


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


async def controller_for(key: str, generated: GeneratedConfig) -> SessionController:
    """The controller for this user's session, created once and kept."""
    async with _lock:
        existing = _by_key.get(key)
        if existing is not None:
            return existing
        controller = await _manager.open(
            generated.path,
            session_id=key,
            # Approvals are OFF for now, and that is a decision rather than an
            # oversight. agent-slapsci would publish APPROVAL_REQUESTED and wait
            # for an answer; nothing on this platform sends one yet, so every
            # file write would hang until the request timed out. Turning the gate
            # on is worth doing — it is `UI_evolution.md` §2, the "generate →
            # review → run" pattern — but it must land together with the frontend
            # that answers it, not before.
            confirm=False,
            auto_approve=True,
        )
        _by_key[key] = controller
        return controller


def existing(key: str) -> SessionController | None:
    """The controller for a session already opened, or None.

    Approvals and choices answer a turn that is already running, so they must
    never create a session: a request arriving for one that has gone is a
    request whose `Future` no longer exists, and opening a fresh agent to
    receive it would answer nobody.
    """
    return _by_key.get(key)


async def close_all() -> None:
    _by_key.clear()
    await _manager.close_all()


# ---------------------------------------------------------------------------
# agent-slapsci events -> this platform's SSE
# ---------------------------------------------------------------------------


def _sse(payload: dict[str, Any]) -> bytes:
    data = json.dumps(payload, ensure_ascii=False, default=str)
    return f"data: {data}\n\n".encode("utf-8")


def wire(event: p.Event) -> dict[str, Any]:
    """One event, as the transcript renderer expects it.

    A pass-through, deliberately. There used to be a translation layer here that
    renamed ``assistant_text`` to ``chunk`` and ``tool_call`` to
    ``tool_call_start`` for a bespoke chat component. agent-slapsci's own
    renderer — the one its desktop GUI uses — switches on the **native** names,
    so translating would mean forking a shared asset to un-translate it.

    It also lost things nothing else could recover: ``thinking``,
    ``approval_requested``, ``choice_requested``, and the ``agent`` field that
    lets a delegation render as its own thread instead of interleaved noise.
    """
    return event.model_dump(mode="json", exclude_none=True)


async def stream_turn(
    controller: SessionController,
    message: str,
    *,
    meta: dict[str, Any],
    on_finished,
    pack_settings: SessionSettings | None = None,
) -> AsyncGenerator[bytes, None]:
    """Run one turn and yield it as SSE.

    ``on_finished(reply, tool_calls, usage)`` is called once the turn ends,
    before the ``done`` event, so provenance is written for a turn that actually
    completed. ``usage`` is one entry per model round trip — kept as a list
    rather than summed here because each carries the model that produced it, and
    a turn can involve more than one.
    """
    # `meta` is ours, not agent-slapsci's: the renderer ignores what it does not
    # know, and the client needs to know which model and which tools it got.
    yield _sse({"type": "meta", **meta})

    subscription = controller.subscribe()
    text_parts: list[str] = []
    calls: dict[str, dict[str, Any]] = {}
    usage: list[dict[str, Any]] = []
    finished: list[tuple[str, list[dict], list[dict]]] = []

    # pool_context must be active when send() creates its task: asyncio copies
    # the context at task creation, so the turn keeps the binding even after
    # this block exits. Verified — without it, use_pack cannot find its pool.
    # The session's settings ride along, so this turn's pack tools see this
    # user's packs and workspace whatever another session did meanwhile.
    with pool_context(controller.runner, pack_settings):
        await controller.send(message)

    try:
        async for event in subscription:
            if event.type == p.EventType.TOOL_CALL and event.tool_call:
                calls[event.tool_call.id] = {
                    "name": event.tool_call.name,
                    "args_json": json.dumps(event.tool_call.args, sort_keys=True,
                                            default=str),
                }
            elif event.type == p.EventType.TOOL_RESULT and event.tool_result:
                r = event.tool_result
                record = calls.setdefault(r.call_id, {"name": r.name, "args_json": "{}"})
                record.update({
                    "ok": r.ok,
                    "result": r.result or "",
                    "duration_ms": int(r.duration_ms or 0),
                    "error": r.error,
                })
            elif event.type == p.EventType.ASSISTANT_TEXT and event.text:
                text_parts.append(event.text)
            elif event.type == p.EventType.USAGE and event.usage:
                # One per round trip, delegates included, each with its own
                # model — the granularity an energy or cost figure needs. The
                # session totals ride along on the event for the client's
                # counter; what provenance records is this turn.
                usage.append(event.usage.model_dump(mode="json"))

            yield _sse(wire(event))

            if event.type == p.EventType.TURN_ENDED:
                finished.append((event.text or "".join(text_parts),
                                 list(calls.values()), list(usage)))
                break
    finally:
        subscription.close()

    reply, tool_calls, billed = (
        finished[0] if finished else ("".join(text_parts), [], list(usage))
    )
    run_id = on_finished(reply, tool_calls, billed)
    # Also ours: the renderer closes the turn on `turn_ended`, but the client
    # needs the provenance id to link the exchange to its record.
    yield _sse({"type": "done", "run_id": run_id})
