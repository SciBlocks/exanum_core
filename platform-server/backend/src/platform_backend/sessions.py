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
    name: str
    display_name: str
    image: str
    description: str = ""
    user_mode: str = "host"


class SidecarInfo(BaseModel):
    user_id: str
    session_id: str
    sidecar_name: str
    container_name: str
    image: str
    status: str
    pty_ws_url: str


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
    return [
        SidecarInfo(
            **entry,
            pty_ws_url=_pty_url(settings, session_id, entry["sidecar_name"]),
        )
        for entry in raw
    ]


@router.post("/{session_id}/sidecars", response_model=SidecarInfo)
async def start_sidecar(
    session_id: str,
    body: StartSidecarBody,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> SidecarInfo:
    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(
            f"{settings.agent_runner_url}/sessions/{session_id}/sidecars",
            json={"user_id": user.user_id, "name": body.name},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        entry = r.json()
    return SidecarInfo(
        **entry, pty_ws_url=_pty_url(settings, session_id, entry["sidecar_name"])
    )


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
