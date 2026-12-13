"""Execution targets: where a user's calculations run.

A target is a HAPS (ebservice + ebuffer) and the account that submits to it.
The user declares targets and picks the default one; agents read them and
never write them — the rule `machines.yaml` already followed, carried over
(documentation/design/execution-on-haps.md §4). There is deliberately no tool
that changes a target or the default: a control an agent can overrule is
decoration.

The declaration lives in `<execution_root>/<user>/targets.json`. The API key
does not: it is a secret, kept by `stores.secrets` (mode 0600, never served
back), and read only when a backend is built.
"""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from execution_kit import Target
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings
from platform_backend.stores import local_keys, secrets

#: Where a target's API key is kept in the secrets store.
SECRET_TOOL_PREFIX = "execution."
SECRET_ENV = "HAPS_API_KEY"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


class TargetDeclaration(BaseModel):
    """What a user declares about a target — everything but the key."""

    model_config = ConfigDict(extra="forbid")

    name: str
    ebservice_url: str
    ebuffer_url: str
    #: Only applications this publisher (an email) published. Empty: anyone's.
    publisher: str = ""
    #: The suffix that selects a runtime: `<mime_type>-<instance>`.
    instance: str = ""
    insecure_skip_tls_verify: bool = False
    #: Reserved per output buffer; a server may cap a buffer below this.
    output_reserve_mb: int = Field(default=1024, ge=1)
    buffer_lifespan_s: int = Field(default=3600, ge=60)
    #: An account that logs in with a password rather than an API key — the
    #: development stack, and servers that authenticate by account. The
    #: password is then what the key store holds: a secret like a key.
    username: str = ""


class TargetsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default: str | None = None
    targets: list[TargetDeclaration] = Field(default_factory=list)

    def get(self, name: str) -> TargetDeclaration | None:
        return next((t for t in self.targets if t.name == name), None)


def _path(settings: Settings, user_id: str) -> Path:
    return settings.execution_root / user_id / "targets.json"


def load(settings: Settings, user_id: str) -> TargetsFile:
    path = _path(settings, user_id)
    if not path.is_file():
        return TargetsFile()
    return TargetsFile.model_validate_json(path.read_text(encoding="utf-8"))


def save(settings: Settings, user_id: str, data: TargetsFile) -> None:
    path = _path(settings, user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(data.model_dump_json(indent=2))
    os.replace(tmp, path)


def secret_id(name: str) -> str:
    return SECRET_TOOL_PREFIX + name


def credential(settings: Settings, user_id: str, name: str) -> str | None:
    keys = secrets.load_user_api_keys(settings.secrets_root, user_id)
    return (keys.get(secret_id(name)) or {}).get(SECRET_ENV) or None


def target(settings: Settings, user_id: str, name: str | None = None) -> Target | None:
    """The user's target *name* (default: their default), with its credential.

    None when there is no such target, or no credential for it yet: nothing
    can be submitted without one, and saying so is the caller's job.
    """
    data = load(settings, user_id)
    name = name or data.default
    decl = data.get(name) if name else None
    if decl is None:
        return None
    key = credential(settings, user_id, decl.name)
    if key is None:
        return None
    auth = ({"username": decl.username, "password": SecretStr(key)} if decl.username
            else {"api_key": SecretStr(key)})
    return Target(
        name=decl.name, ebservice_url=decl.ebservice_url, ebuffer_url=decl.ebuffer_url,
        publisher=decl.publisher or None, instance=decl.instance,
        insecure_skip_tls_verify=decl.insecure_skip_tls_verify,
        output_reserve_mb=decl.output_reserve_mb, buffer_lifespan_s=decl.buffer_lifespan_s,
        **auth,
    )


# ── routes: the user's control, never an agent's ───────────────────────────

router = APIRouter(prefix="/execution", tags=["execution"])


class KeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str = Field(min_length=1)


class DefaultBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None


def _public(settings: Settings, user_id: str) -> dict:
    data = load(settings, user_id)
    keys = secrets.load_user_api_keys(settings.secrets_root, user_id)
    entry = local_keys.key_entry(settings)
    return {
        "default": data.default,
        # "form": the page takes the key; "local": it shows the command instead.
        "key_entry": entry,
        "targets": [{**t.model_dump(),
                     "has_key": bool((keys.get(secret_id(t.name)) or {}).get(SECRET_ENV)),
                     **({"key_command": local_keys.command(f"haps:{t.name}")}
                        if entry["mode"] == "local" else {})}
                    for t in data.targets],
    }


@router.get("/targets")
def list_targets(user: AuthenticatedUser = Depends(require_user),
                 settings: Settings = Depends(get_settings)) -> dict:
    return _public(settings, user.user_id)


@router.put("/targets/{name}")
def put_target(name: str, body: TargetDeclaration,
               user: AuthenticatedUser = Depends(require_user),
               settings: Settings = Depends(get_settings)) -> dict:
    if not NAME_RE.match(name) or body.name != name:
        raise HTTPException(400, f"a target name is {NAME_RE.pattern} and matches the URL")
    for url in (body.ebservice_url, body.ebuffer_url):
        if not url.startswith(("https://", "http://")):
            raise HTTPException(400, f"{url!r} is not an http(s) URL")
    data = load(settings, user.user_id)
    data.targets = [t for t in data.targets if t.name != name] + [body]
    if data.default is None:
        data.default = name               # the first target is the obvious default
    save(settings, user.user_id, data)
    return _public(settings, user.user_id)


@router.delete("/targets/{name}")
def delete_target(name: str, user: AuthenticatedUser = Depends(require_user),
                  settings: Settings = Depends(get_settings)) -> dict:
    data = load(settings, user.user_id)
    if data.get(name) is None:
        raise HTTPException(404, f"no target {name!r}")
    data.targets = [t for t in data.targets if t.name != name]
    if data.default == name:
        data.default = None
    save(settings, user.user_id, data)
    secrets.delete_user_api_key(settings.secrets_root, user.user_id, secret_id(name), SECRET_ENV)
    return _public(settings, user.user_id)


@router.put("/targets/{name}/key", dependencies=[Depends(local_keys.refuse_typed_keys)])
def put_key(name: str, body: KeyBody, user: AuthenticatedUser = Depends(require_user),
            settings: Settings = Depends(get_settings)) -> dict:
    if load(settings, user.user_id).get(name) is None:
        raise HTTPException(404, f"no target {name!r}")
    secrets.save_user_api_key(settings.secrets_root, user.user_id, secret_id(name),
                              SECRET_ENV, body.api_key)
    return _public(settings, user.user_id)


@router.put("/default")
def put_default(body: DefaultBody, user: AuthenticatedUser = Depends(require_user),
                settings: Settings = Depends(get_settings)) -> dict:
    data = load(settings, user.user_id)
    if body.name is not None and data.get(body.name) is None:
        raise HTTPException(404, f"no target {body.name!r}")
    data.default = body.name
    save(settings, user.user_id, data)
    return _public(settings, user.user_id)
