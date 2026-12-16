from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from pack_kit import containers, registry, scaffold
from platform_backend.execution import machines
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings

log = logging.getLogger(__name__)

router = APIRouter(prefix="/sessions", tags=["sessions"])


class SessionInfo(BaseModel):
    user_id: str
    session_id: str
    container_name: str
    status: str
    pty_ws_url: str


class SidecarSpec(BaseModel):
    model_config = {"extra": "ignore"}
    name: str
    display_name: str
    image: str
    description: str = ""
    user_mode: str = "host"
    capabilities: list[str] = ["terminal"]


class SidecarInfo(BaseModel):
    user_id: str
    session_id: str
    sidecar_name: str
    container_name: str
    image: str
    status: str
    capabilities: list[str] = ["terminal"]
    pty_ws_url: str | None = None
    web_proxy_url: str | None = None


class StartSidecarBody(BaseModel):
    name: str
    #: Nom du pack dont il faut lancer le conteneur. Quand il est donné, le
    #: backend lit `container:` dans le config.yaml du pack et transporte la
    #: spec au runner ; `name` est alors dérivé du pack et ce qu'on envoie est
    #: le digest mesuré, pas un tag. Absent, on résout dans le catalogue
    #: d'environnements génériques du runner comme avant.
    pack: str | None = None


class RunJobBody(BaseModel):
    name: str
    command: list[str]
    timeout_s: int = 300


class JobResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    image: str


def _pty_url(settings: Settings, session_id: str, sidecar_name: str | None = None) -> str:
    # Behind the thin server the browser cannot reach this machine's gateway:
    # it opens the socket on the page's own origin, under /api like every other
    # call, and the relay carries it here (runner/gateway_proxy.py).
    root = "/api" if settings.role == "daemon" else settings.gateway_node_public_ws
    base = f"{root}/pty/{session_id}"
    return base if sidecar_name is None else f"{base}/{sidecar_name}"


def _web_url(settings: Settings, session_id: str, sidecar_name: str) -> str:
    # Relative path so the iframe resolves against the frontend origin and
    # the gateway's SameSite=Lax cookie is treated as same-site. The frontend
    # (Vite in dev, reverse-proxy in prod) forwards /web/* to the gateway.
    # Trailing slash matters — JupyterLab's base_url is set to this exact path.
    del settings  # kept for signature symmetry with _pty_url
    return f"/web/{session_id}/{sidecar_name}/"


def _pack_container_spec(settings: Settings, pack_name: str) -> dict:
    """La spec du conteneur d'un pack, dans la forme attendue par le runner.

    Traduite ici et pas dans pack-kit : pack-kit rend sa propre structure et
    ignore tout de docker-ctrl, ce qui lui permet de servir un CLI ou un carnet
    aussi bien que cette plateforme. La traduction appartient à celui qui parle
    aux deux.
    """
    pack = registry.find_installed(pack_name, settings.packs_root)
    if pack is None:
        raise HTTPException(404, f"pack inconnu : '{pack_name}'")
    spec = containers.container_for(pack)
    if spec is None:
        raise HTTPException(
            400,
            f"le pack '{pack_name}' n'enveloppe aucun conteneur — il renseigne, "
            f"il n'exécute pas",
        )

    capabilities: dict = {"terminal": {}}
    if spec.web_port:
        capabilities["web"] = {"port": spec.web_port}
    return {
        "name": spec.name,
        "display_name": spec.display_name,
        "image": spec.image,
        "description": spec.description,
        "runtime": spec.runtime,
        # `image` : le .sif embarque son propre utilisateur et ses chemins ; le
        # mode `host` est pour les images génériques où l'on veut l'UID courant.
        "user_mode": "image",
        "command": ["sleep", "infinity"],
        "capabilities": capabilities,
        # Ce qui fait tout l'intérêt d'avoir dédupliqué : le digest mesuré du
        # pack cessait d'être décoratif et devient une vérification du .sif tiré.
        "sif_sha256": spec.sif_sha256,
    }


def _sidecar_info(
    settings: Settings, session_id: str, entry: dict
) -> SidecarInfo:
    name = entry["sidecar_name"]
    capabilities = entry.get("capabilities") or ["terminal"]
    return SidecarInfo(
        user_id=entry["user_id"],
        session_id=entry["session_id"],
        sidecar_name=name,
        container_name=entry["container_name"],
        image=entry["image"],
        status=entry["status"],
        capabilities=capabilities,
        pty_ws_url=(
            _pty_url(settings, session_id, name)
            if "terminal" in capabilities else None
        ),
        web_proxy_url=(
            _web_url(settings, session_id, name)
            if "web" in capabilities else None
        ),
    )


@router.post("", response_model=SessionInfo)
async def create_session(
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> SessionInfo:
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions",
            json={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        data = r.json()

    return SessionInfo(
        user_id=user.user_id,
        session_id=data["session_id"],
        container_name=data["container_name"],
        status=data["status"],
        pty_ws_url=_pty_url(settings, data["session_id"]),
    )


@router.delete("/{session_id}")
async def delete_session(
    session_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as client:
        # Read the sidecars BEFORE tearing the session down: deleting it stops
        # every container at once, and afterwards there is nothing left to say
        # which machines this session had declared. The listing is best-effort —
        # a session that cannot be enumerated must still be deletable.
        names: list[str] = []
        try:
            listing = await client.get(
                f"{settings.agent_runner_url}/sessions/{session_id}/sidecars",
                params={"user_id": user.user_id},
            )
            if listing.status_code < 400:
                names = [e.get("sidecar_name", "") for e in listing.json()]
        except httpx.HTTPError as exc:
            log.warning("could not list sidecars before deleting %s: %s", session_id, exc)

        r = await client.delete(
            f"{settings.agent_runner_url}/sessions/{session_id}",
            params={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)

    for name in names:
        if name:
            machines.unregister(name)
    return {"status": "stopped"}


# ---- sidecars -------------------------------------------------------


@router.get("/{session_id}/sidecars", response_model=list[SidecarInfo])
async def list_sidecars(
    session_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> list[SidecarInfo]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(
            f"{settings.agent_runner_url}/sessions/{session_id}/sidecars",
            params={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        raw = r.json()
    _record_measured_digests(settings, raw)
    return [_sidecar_info(settings, session_id, entry) for entry in raw]


def _record_measured_digests(settings: Settings, entries: list[dict]) -> None:
    """Write into a pack the digest measured when its image was pulled.

    Here rather than at the start call, because a pull is asynchronous: the
    runner answers `pulling` immediately and the bytes — hence the only moment
    they can be hashed — arrive later. This listing is what the frontend polls
    while that happens, so it is where the measurement first becomes available.

    A write in a GET is not something to do lightly. It is idempotent
    (`record_measured_digest` refuses to touch a pack that already states a
    digest), it never overwrites a declaration, and the alternative was to let
    the client post a digest back — trusting the browser with the identity of an
    image, which is exactly what a digest exists to avoid.
    """
    for entry in entries:
        sha256 = entry.get("sif_sha256")
        name = entry.get("sidecar_name") or ""
        if not sha256 or entry.get("status") != "running":
            continue
        # Only a pack's own container: `pack-<name>` is the prefix containers.py
        # gives a spec derived from a pack, and generic environments belong to
        # nobody to write into.
        if not name.startswith("pack-"):
            continue
        pack = registry.find_installed(name[len("pack-"):], settings.packs_root)
        if pack is None:
            continue
        try:
            if scaffold.record_measured_digest(pack.root, sha256, source=entry.get("image", "")):
                log.info("measured digest written into pack '%s': %s", pack.name, sha256)
        except OSError as exc:  # a read-only checkout is not a reason to 500
            log.warning("could not write the digest into pack '%s': %s", pack.name, exc)


@router.post("/{session_id}/sidecars", response_model=SidecarInfo)
async def start_sidecar(
    session_id: str,
    body: StartSidecarBody,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> SidecarInfo:
    payload: dict = {"user_id": user.user_id, "name": body.name}
    if body.pack:
        spec = _pack_container_spec(settings, body.pack)
        payload["name"] = spec["name"]
        payload["spec"] = spec

    # docker-ctrl returns immediately: apptainer .sif pulls happen in a
    # background thread and the handle starts as status="pulling". The
    # frontend polls GET /sidecars to observe the transition to "running".
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions/{session_id}/sidecars",
            json=payload,
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        entry = r.json()

    # Mounting a container is what makes it a place a calculation can run. Done
    # here rather than on the listing poll, because it is the gesture that
    # carries the intent — the user pressed "start" on this pack's page — and
    # because a target that only appears once something happened to poll is a
    # target the next turn may or may not find.
    #
    # An apptainer sidecar is still pulling at this point and has no live
    # instance yet; it is registered all the same. The instance NAME is already
    # fixed, so the declaration is correct, and a command sent too early fails
    # saying the instance is not there — which is the truth, and better than a
    # target that silently does not exist.
    machines.register(entry, settings.workspace_root / user.user_id)
    return _sidecar_info(settings, session_id, entry)


@router.delete("/{session_id}/sidecars/{name}")
async def stop_sidecar(
    session_id: str,
    name: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.delete(
            f"{settings.agent_runner_url}/sessions/{session_id}/sidecars/{name}",
            params={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
    # After the stop succeeded, not before: a machine that outlives its container
    # is the one failure mode worth avoiding here — the agent would submit into
    # nothing and read the silence as a job that produced no output.
    machines.unregister(name)
    return {"status": "stopped"}


@router.post("/{session_id}/detach-terminal")
async def detach_session_terminal(
    session_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions/{session_id}/detach-terminal",
            params={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        return r.json()


@router.post("/{session_id}/sidecars/{name}/detach-terminal")
async def detach_sidecar_terminal(
    session_id: str,
    name: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions/{session_id}/sidecars/{name}/detach-terminal",
            params={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        return r.json()


@router.post("/{session_id}/sidecars/{name}/launch-native")
async def launch_native(
    session_id: str,
    name: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions/{session_id}/sidecars/{name}/launch-native",
            params={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        return r.json()


@router.post("/{session_id}/jobs", response_model=JobResult)
async def run_job(
    session_id: str,
    body: RunJobBody,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> JobResult:
    async with httpx.AsyncClient(timeout=body.timeout_s + 30) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions/{session_id}/jobs",
            json={
                "user_id": user.user_id,
                "name": body.name,
                "command": body.command,
                "timeout_s": body.timeout_s,
            },
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        return JobResult(**r.json())
