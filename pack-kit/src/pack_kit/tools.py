"""Agent-facing tools: what the head agent calls to gain a capability.

Registered through an agent-slapsci ``native:`` block::

    native:
      - module: "pack_kit.tools"
        functions: [list_packs, use_pack]

The host must have wrapped the turn in :func:`pack_kit.runtime.pool_context`,
otherwise ``use_pack`` fails loudly rather than pretending to have worked.
"""

from __future__ import annotations

import json
import os
from typing import Any

from . import llm_policy, registry
from .runtime import NoPoolBound, current_pool

# No path in this module is resolved against the agent's sandbox: packs are
# installed system-wide, not per conversation. Hence no SUPPORTS_EXPLICIT_ROOT.

_USER_LLM_ENV = {
    "provider": "PACK_KIT_USER_PROVIDER",
    "model": "PACK_KIT_USER_MODEL",
    "api_url": "PACK_KIT_USER_API_URL",
    "api_key": "PACK_KIT_USER_API_KEY",
}

#: Where files that must travel between packs are written. On the platform this
#: is the user's /workspace/<user>/, already bind-mounted into every sidecar.
_WORKSPACE_ENV = "PACK_KIT_WORKSPACE"


def _compartment(pack_name: str) -> str | None:
    """The pack's own subdirectory of the shared workspace, created on demand.

    A pack writes into ``<workspace>/<pack>/`` rather than into a private
    sandbox, because what it produces has to be readable by whoever runs it next
    — the remote-execution pack, or the user. Per-pack subdirectory rather than
    the workspace root: a pack should not be able to write over another's output,
    nor over the user's own files.

    Returns None when no workspace is configured, in which case the pack keeps
    the sandbox its config declares and nothing it writes can travel.
    """
    base = os.environ.get(_WORKSPACE_ENV)
    if not base:
        return None
    path = os.path.join(os.path.abspath(base), pack_name)
    os.makedirs(path, exist_ok=True)
    return path


def _user_preference() -> dict[str, Any]:
    """What the user pinned, read from the environment the host set up."""
    return {k: os.environ[v] for k, v in _USER_LLM_ENV.items() if os.environ.get(v)}


def _accept_pack_llm() -> bool:
    return os.environ.get("PACK_KIT_ACCEPT_PACK_LLM", "true").strip().lower() not in (
        "0", "false", "no",
    )


def list_packs() -> str:
    """List the specialist packs available, and which are already connected.

    Call this before use_pack when unsure whether a capability exists, or to
    tell the user what this assistant can be extended with.
    """
    try:
        installed = registry.list_installed()
    except Exception as e:  # soft error: the model can still answer without it
        return json.dumps({"error": f"could not list packs: {e}"}, ensure_ascii=False)

    try:
        connected = set(current_pool().list_agents())
    except NoPoolBound:
        connected = set()

    return json.dumps(
        {
            "packs_root": str(registry.packs_root()),
            "count": len(installed),
            "packs": [
                {**pack.summary(), "connected": pack.name in connected}
                for pack in installed
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


async def use_pack(name: str) -> str:
    """Connect a specialist pack so its expert can be delegated to from now on.

    Use it as soon as the conversation turns to a domain this assistant does not
    cover on its own — a simulation code, a submission backend. After a
    successful call a new `delegate_to_<name>` tool exists, and the pack's expert
    answers through it for the rest of the session. Calling it twice is harmless.

    Args:
        name: Pack to connect, e.g. "quantum_espresso" (aliases like "qe" work
            when the pack declares them). Use list_packs to see what exists.
    """
    try:
        pool = current_pool()
    except NoPoolBound as e:
        return json.dumps({"status": "error", "reason": str(e)}, ensure_ascii=False)

    # Already connected: say so plainly instead of failing on the second call.
    if name in pool.list_agents():
        return json.dumps(
            {
                "status": "already_connected",
                "pack": name,
                "tool": f"delegate_to_{name}",
                "message": f"'{name}' is already connected; delegate to it directly.",
            },
            ensure_ascii=False,
        )

    try:
        pack = registry.resolve(name)
    except registry.PackNotFound as e:
        return json.dumps(
            {"status": "not_found", "pack": name, "message": str(e)},
            ensure_ascii=False,
        )

    # Read from disk on every call, deliberately: `registry.resolve` re-reads the
    # config each time, so a file edited mid-session is judged as it stands now
    # rather than as it stood when the process started. That is the whole value
    # of checking here — the danger is precisely a config that changed.
    refusal = pack.refusal()
    if refusal is not None:
        return json.dumps(
            {
                "status": "refused",
                "pack": pack.name,
                "reason": refusal,
                "message": (
                    "The pack was found but was not connected, and nothing was "
                    "attached. This is a property of the pack's configuration, "
                    "not of the request: retrying will refuse identically. Say "
                    "so plainly and carry on without it."
                ),
            },
            ensure_ascii=False,
        )

    choice = llm_policy.resolve(
        _user_preference(), pack.provides_llm, accept_pack_llm=_accept_pack_llm()
    )

    compartment = _compartment(pack.name)

    try:
        summary = await pool.attach_agent(
            pack.name, pack.config_path, workdir=compartment, **choice.as_kwargs()
        )
    except Exception as e:
        # Soft: the attach guards fired (unknown builtin, missing prompt file…),
        # and the model can report that honestly instead of inventing a success.
        return json.dumps(
            {
                "status": "attach_failed",
                "pack": pack.name,
                "reason": f"{type(e).__name__}: {e}",
                "message": (
                    "The pack was found but could not be connected. Its config or "
                    "one of its tools is broken; nothing was left half-attached."
                ),
            },
            ensure_ascii=False,
        )

    return json.dumps(
        {
            "status": "connected",
            "pack": pack.name,
            "version": pack.version,
            "tool": f"delegate_to_{pack.name}",
            "llm_source": choice.source,
            "llm_note": choice.note,
            "container_digest": pack.container_digest,
            "workspace": compartment,
            "detail": summary,
            "message": (
                f"'{pack.name}' is connected. Delegate to it with "
                f"delegate_to_{pack.name}. Tell the user which LLM serves it."
                + (
                    f" Files it produces land in {compartment}, which the other "
                    f"packs can read — ask it for a PATH, never for the contents."
                    if compartment else
                    " No shared workspace is configured, so anything it writes "
                    "stays in its own sandbox and cannot be handed on."
                )
            ),
        },
        ensure_ascii=False,
        indent=2,
    )
