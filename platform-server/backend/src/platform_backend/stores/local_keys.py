"""Keys set on the user's machine, never typed into the web interface.

documentation/design/thin-server.md §7: behind the relay, everything a browser
sends goes through the server, which can read what it relays. That is a stated
trust for questions and files, and not for credentials — the one thing the thin
server design moves off the server. So a daemon refuses a key that arrives over
HTTP, and the key is set where the daemon runs:

    exanum-daemon key set haps:<target>           a target's API key or password
    exanum-daemon key set tool:<tool_id>:<ENV>    an API key of a catalogue tool

Same store, same format as the web forms wrote (`stores.secrets`): what changes
is who may write it. The web interface still shows `key set` / `no key`.

This module owns that grammar; the daemon's CLI calls it rather than knowing the
store's layout, and the routes use it to name the command a user should type.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, HTTPException, status

from platform_backend.core.config import Settings, get_settings
from platform_backend.stores import secrets

COMMAND = "exanum-daemon key set"


@dataclass(frozen=True)
class KeySlot:
    """One place a key goes: its spelling on the command line, and in the store."""

    spec: str
    tool_id: str
    env: str
    #: The execution target it belongs to, for `haps:` keys.
    target: str | None = None


def parse(spec: str) -> KeySlot:
    """`haps:<target>` or `tool:<tool_id>:<ENV>` → where it is stored."""
    from platform_backend.execution import targets

    kind, _, rest = spec.partition(":")
    if kind == "haps" and rest:
        if not targets.NAME_RE.match(rest):
            raise ValueError(f"{rest!r} is not a target name")
        return KeySlot(spec, targets.secret_id(rest), targets.SECRET_ENV, target=rest)
    if kind == "tool":
        tool_id, _, env = rest.rpartition(":")
        if tool_id and env:
            return KeySlot(spec, tool_id, env)
    raise ValueError(f"{spec!r}: expected haps:<target> or tool:<tool_id>:<ENV_NAME>")


def command(spec: str) -> str:
    return f"{COMMAND} {spec}"


def set_locally(settings: Settings) -> bool:
    """True where keys must not come over HTTP: in a daemon, behind the relay."""
    return settings.role == "daemon"


def key_entry(settings: Settings) -> dict:
    """What a page needs to know to offer a key field, or the command instead."""
    if set_locally(settings):
        return {"mode": "local", "command": COMMAND}
    return {"mode": "form"}


def refuse_typed_keys(settings: Settings = Depends(get_settings)) -> None:
    """A route dependency: in a daemon, a key sent over HTTP is refused.

    The refusal does not depend on what the page shows: a key field an older
    page still offers, or a `curl`, would otherwise carry the key through the
    server — and a rule that only hides a field is decoration.
    """
    if set_locally(settings):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "keys are not sent through the server: set it on the machine running "
            f"your daemon, with `{COMMAND} <haps:TARGET | tool:TOOL_ID:ENV>`",
        )


def set_key(settings: Settings, owner: str, spec: str, value: str) -> list[str]:
    """Store *value* for *spec*; returns warnings (an undeclared target)."""
    from platform_backend.execution import targets

    slot = parse(spec)
    if not value:
        raise ValueError("empty key")
    warnings = []
    if slot.target and targets.load(settings, owner).get(slot.target) is None:
        warnings.append(f"no target {slot.target!r} is declared yet: the key is kept, "
                        "and used once the Execution page declares it")
    secrets.save_user_api_key(settings.secrets_root, owner, slot.tool_id, slot.env, value)
    return warnings


def unset_key(settings: Settings, owner: str, spec: str) -> None:
    slot = parse(spec)
    secrets.delete_user_api_key(settings.secrets_root, owner, slot.tool_id, slot.env)


def list_keys(settings: Settings, owner: str) -> list[tuple[str, bool]]:
    """Every declared target, set or not, then every tool key that is set."""
    from platform_backend.execution import targets

    stored = secrets.load_user_api_keys(settings.secrets_root, owner)
    rows = [(f"haps:{t.name}", bool((stored.get(targets.secret_id(t.name)) or {})
                                     .get(targets.SECRET_ENV)))
            for t in targets.load(settings, owner).targets]
    for tool_id, envs in sorted(stored.items()):
        if tool_id.startswith(targets.SECRET_TOOL_PREFIX):
            continue
        rows += [(f"tool:{tool_id}:{env}", bool(v)) for env, v in sorted(envs.items())]
    return rows
