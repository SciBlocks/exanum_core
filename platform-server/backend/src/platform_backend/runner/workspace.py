from __future__ import annotations

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings

router = APIRouter(prefix="/sessions", tags=["workspace"])


@router.get("/{session_id}/workspace/tree")
async def workspace_tree(
    session_id: str,
    path: str = "",
    depth: int | None = None,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    params: dict[str, str | int] = {"user_id": user.user_id, "path": path}
    if depth is not None:
        params["depth"] = depth
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.get(
            f"{settings.agent_runner_url}/sessions/{session_id}/workspace/tree",
            params=params,
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        return r.json()


@router.get("/{session_id}/workspace/file")
async def workspace_file(
    session_id: str,
    path: str = Query(..., min_length=1),
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(
            f"{settings.agent_runner_url}/sessions/{session_id}/workspace/file",
            params={"user_id": user.user_id, "path": path},
        )
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        headers = {
            "X-File-Size": r.headers.get("x-file-size", ""),
            "X-File-Truncated": r.headers.get("x-file-truncated", "0"),
        }
        return Response(
            content=r.content,
            media_type=r.headers.get("content-type", "application/octet-stream"),
            headers=headers,
        )


sidecars_router = APIRouter(prefix="/sidecars", tags=["sidecars"])


@sidecars_router.get("/catalog")
async def sidecar_catalog(
    _: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> list[dict]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        r = await client.get(f"{settings.agent_runner_url}/sidecars/catalog")
        if r.status_code >= 400:
            raise HTTPException(r.status_code, r.text)
        return r.json()
