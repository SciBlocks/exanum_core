from __future__ import annotations

import uvicorn
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel

from docker_ctrl.config import RunnerSettings, get_runner_settings
from docker_ctrl.sessions import SessionManager


class CreateSessionRequest(BaseModel):
    user_id: str


class SessionResponse(BaseModel):
    user_id: str
    session_id: str
    container_name: str
    status: str


def create_app() -> FastAPI:
    app = FastAPI(title="bigdft agent-runner / docker-ctrl", version="0.1.0")

    def _manager(settings: RunnerSettings = Depends(get_runner_settings)) -> SessionManager:
        return SessionManager(settings)

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.post("/sessions", response_model=SessionResponse)
    async def create_session(
        req: CreateSessionRequest,
        manager: SessionManager = Depends(_manager),
    ) -> SessionResponse:
        try:
            handle = manager.create(req.user_id)
        except Exception as exc:
            raise HTTPException(500, str(exc)) from exc
        return SessionResponse(**handle.__dict__)

    @app.delete("/sessions/{session_id}")
    async def delete_session(
        session_id: str,
        user_id: str,
        manager: SessionManager = Depends(_manager),
    ) -> dict:
        manager.stop(user_id, session_id)
        return {"status": "stopped"}

    return app


app = create_app()


def cli() -> None:
    settings = get_runner_settings()
    uvicorn.run(
        "docker_ctrl.main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
    )


if __name__ == "__main__":
    cli()
