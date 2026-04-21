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
        pty_ws_url=f"{settings.gateway_node_public_ws}/pty/{data['session_id']}",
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
