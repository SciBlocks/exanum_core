from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from platform_backend.auth import AuthenticatedUser, require_user
from platform_backend.config import Settings, get_settings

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
    base = f"{settings.gateway_node_public_ws}/pty/{session_id}"
    return base if sidecar_name is None else f"{base}/{sidecar_name}"


def _web_url(settings: Settings, session_id: str, sidecar_name: str) -> str:
    # Relative path so the iframe resolves against the frontend origin and
    # the gateway's SameSite=Lax cookie is treated as same-site. The frontend
    # (Vite in dev, reverse-proxy in prod) forwards /web/* to the gateway.
    # Trailing slash matters — JupyterLab's base_url is set to this exact path.
    del settings  # kept for signature symmetry with _pty_url
    return f"/web/{session_id}/{sidecar_name}/"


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
        r = await client.delete(
            f"{settings.agent_runner_url}/sessions/{session_id}",
            params={"user_id": user.user_id},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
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
    return [_sidecar_info(settings, session_id, entry) for entry in raw]


@router.post("/{session_id}/sidecars", response_model=SidecarInfo)
async def start_sidecar(
    session_id: str,
    body: StartSidecarBody,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> SidecarInfo:
    # docker-ctrl returns immediately: apptainer .sif pulls happen in a
    # background thread and the handle starts as status="pulling". The
    # frontend polls GET /sidecars to observe the transition to "running".
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions/{session_id}/sidecars",
            json={"user_id": user.user_id, "name": body.name},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        entry = r.json()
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
