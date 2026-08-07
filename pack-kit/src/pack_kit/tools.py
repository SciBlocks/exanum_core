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
import re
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

#: Packs this user has switched off, comma-separated. Injected per session by the
#: host, which is the only layer that knows who is asking.
#:
#: A pack is installed for the deployment but ruled out for a conversation: the
#: point is to keep a specialist's vocabulary out of the way when it is not
#: wanted — an infrastructure pack answering about queues while the user is
#: writing an input file is noise, and worse, it is authoritative-sounding noise.
_DISABLED_ENV = "PACK_KIT_DISABLED_PACKS"


def _disabled() -> set[str]:
    raw = os.environ.get(_DISABLED_ENV, "")
    return {name.strip() for name in raw.split(",") if name.strip()}


#: Whether this session may make a pack appear on disk. Decided by the host,
#: which is the only layer that knows who is asking and what deployment this is
#: — the same rule the `+` button obeys. Absent means no: a tool that writes
#: into a shared packs directory should not default to allowed because an
#: environment variable was forgotten.
_MAY_BUILD_ENV = "PACK_KIT_MAY_BUILD_PACKS"


def _may_build() -> bool:
    return os.environ.get(_MAY_BUILD_ENV, "").strip().lower() in ("1", "true", "yes")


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

    # Switched-off packs are omitted rather than listed as unavailable: a name in
    # the list is an invitation, and a model told "this exists but you may not"
    # spends a turn asking for it. use_pack refuses them anyway — the filter here
    # is courtesy, the refusal there is the rule.
    off = _disabled()
    installed = [pack for pack in installed if pack.name not in off]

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

    # Checked on the RESOLVED pack, not on the name asked for: aliases exist, and
    # a pack switched off under its own name would otherwise come back under
    # "qe". Refused here and not merely hidden from list_packs, because a model
    # that remembers a pack from earlier in the conversation would attach it.
    if pack.name in _disabled():
        return json.dumps(
            {
                "status": "disabled",
                "pack": pack.name,
                "message": (
                    f"'{pack.name}' is installed but switched off for this user. "
                    f"Answer without it, and say it is switched off if it is what "
                    f"the question needed — the user can turn it back on under "
                    f"Tools."
                ),
            },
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


def list_known_containers(pack: str) -> str:
    """List the container images a catalogue pack knows how to obtain.

    Read straight from that pack's graph, so every reference is the one its
    documentation publishes, character for character. Prefer this over asking
    the pack's expert for a URL: an answer that came through a model is a
    paraphrase, and a paraphrased registry reference does not resolve.

    Args:
        pack: Which pack's memory to read, e.g. "diamond_catalog".
    """
    from . import known_containers as reader

    try:
        found = reader.known_containers(pack)
    except Exception as e:  # soft error: the conversation can continue without it
        return json.dumps({"error": f"could not read '{pack}': {e}"}, ensure_ascii=False)

    installed: dict[str, str] = {}
    for candidate in registry.list_installed():
        block = candidate.container or {}
        declared = str(block.get("registry", "") or "")
        if declared:
            installed[reader.image_key(declared)] = candidate.name

    return json.dumps(
        {
            "pack": pack,
            "count": len(found),
            "containers": [
                {
                    "image": item.image,
                    "name": item.slug,
                    "label": item.label,
                    "installed_as": installed.get(reader.image_key(item.image)),
                }
                for item in found
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


def add_pack_for_container(image: str, name: str = "", label: str = "") -> str:
    """Create a pack that runs a container image, so it can be used from here.

    Use it when the user wants to work with a code this assistant has no pack
    for, and `list_known_containers` says where its image lives. What is created
    is machinery around the image — the container, a generic agent, and an empty
    memory. It can run the code; it does not yet know how to use it, and saying
    so is part of reporting the result.

    The image is NOT downloaded here. Its digest is measured on bytes that have
    been received, and the pack records it the first time the container is
    actually launched.

    Args:
        image: Image reference, verbatim from list_known_containers.
        name: Pack name to create. Defaults to the image's own name, folded to
            lowercase with underscores.
        label: Human name of the code, e.g. "LAMMPS".
    """
    from . import known_containers as reader
    from . import scaffold

    if not _may_build():
        return json.dumps(
            {
                "status": "not_allowed",
                "message": (
                    "this deployment does not let a conversation write packs. Ask "
                    "whoever maintains it, or use the Packs page."
                ),
            },
            ensure_ascii=False,
        )

    reference = (image or "").strip()
    if not reference:
        return json.dumps({"status": "error", "message": "no image given"}, ensure_ascii=False)

    slug = (name or "").strip() or _slug_from_image(reference)
    if not scaffold.SLUG_RE.match(slug):
        return json.dumps(
            {
                "status": "error",
                "message": (
                    f"'{slug}' cannot name a pack: lowercase letters, digits and "
                    f"underscores, starting with a letter. Pass `name` explicitly."
                ),
            },
            ensure_ascii=False,
        )

    wanted = reader.image_key(reference)
    for existing in registry.list_installed():
        declared = str((existing.container or {}).get("registry", "") or "")
        if declared and reader.image_key(declared) == wanted:
            return json.dumps(
                {
                    "status": "already_wrapped",
                    "pack": existing.name,
                    "message": f"'{existing.name}' already wraps this image; use it.",
                },
                ensure_ascii=False,
            )

    display = (label or "").strip() or slug
    key = reader.image_key(reference)
    tag = reference[len(key) + 1:] if len(reference) > len(key) else "latest"

    try:
        pack_dir = scaffold.create_pack(
            scaffold.PackSpec(
                slug=slug,
                display_name=display,
                description=(
                    f"Runs {display} through its container. Call it for anything that "
                    f"has to execute {display}. This pack has no memory yet: it knows "
                    f"how to run the code, not how to use it."
                ),
                container=scaffold.Container(registry=key, tag=tag or "latest"),
            )
        )
    except (scaffold.PackExists, scaffold.InvalidPackName, scaffold.TemplateMissing) as e:
        return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    return json.dumps(
        {
            "status": "created",
            "pack": slug,
            "path": str(pack_dir),
            "image": reference,
            "next": (
                f"Connect it with use_pack('{slug}'). Its container is pulled when it "
                f"is first launched, and its digest recorded then. Its memory is empty: "
                f"it can run {display}, it cannot yet advise on it."
            ),
        },
        ensure_ascii=False,
        indent=2,
    )


def _slug_from_image(image: str) -> str:
    from . import known_containers as reader

    last = reader.image_key(image).rstrip("/").rsplit("/", 1)[-1]
    for suffix in (".sif", ".simg", ".img"):
        if last.endswith(suffix):
            last = last[: -len(suffix)]
    return re.sub(r"[^a-z0-9]+", "_", last.lower()).strip("_")
