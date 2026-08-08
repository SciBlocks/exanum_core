from __future__ import annotations

from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from pydantic import BaseModel

from docker_ctrl.config import RunnerSettings, get_runner_settings
from docker_ctrl.sessions import SessionManager
from docker_ctrl.sidecars import (
    SidecarHandle,
    SidecarManager,
    SidecarSpec,
    get_sidecar_manager,
)
from docker_ctrl.workspace import (
    build_tree,
    guess_mime,
    read_file_capped,
    resolve_workspace_path,
)


class CreateSessionRequest(BaseModel):
    user_id: str


class SessionResponse(BaseModel):
    user_id: str
    session_id: str
    container_name: str
    status: str


class StartSidecarRequest(BaseModel):
    user_id: str
    name: str
    #: Spec portée par l'appelant, pour un conteneur qui n'appartient pas au
    #: catalogue de ce runner : celui d'un pack, dont l'identité (image, digest
    #: mesuré, version du code) est déclarée dans le pack lui-même. Absente, le
    #: nom est résolu dans `sidecars.yaml` comme avant.
    spec: SidecarSpec | None = None


class SidecarResponse(BaseModel):
    model_config = {"extra": "ignore"}  # SidecarHandle may carry internal-only fields

    user_id: str
    session_id: str
    sidecar_name: str
    container_name: str
    image: str
    status: str
    capabilities: list[str] = ["terminal"]
    runtime: str = "docker"
    ip_address: str | None = None
    web_port: int | None = None
    # Apptainer-only, and only once the pull has finished: the digest measured
    # on the received bytes. The caller writes it into the pack it builds around
    # this image — a pack whose identity is a mutable tag has no identity.
    sif_sha256: str | None = None
    # Apptainer-only: the running instance. Carried because the caller has to
    # ADDRESS this container — `apptainer exec instance://<this>` — to run
    # anything in it, and the naming rule (sanitised, user id included because
    # the namespace is flat per uid) belongs here, next to the code that starts
    # and stops it. Recomputing it on the far side would be a second copy of a
    # rule that must not drift; it is available from the moment the handle
    # exists, before the pull finishes, so a caller can register the target
    # immediately and let the first command fail honestly if it is not up yet.
    instance: str | None = None


class SidecarCatalogEntry(BaseModel):
    """Flat shape of SidecarSpec for the frontend — capabilities is a list of
    names, not the nested per-capability config (which only matters to the
    runtime when starting the container).
    """
    name: str
    display_name: str
    image: str
    description: str = ""
    runtime: str = "docker"
    user_mode: str = "host"
    capabilities: list[str]


def _spec_to_catalog_entry(spec: SidecarSpec) -> SidecarCatalogEntry:
    return SidecarCatalogEntry(
        name=spec.name,
        display_name=spec.display_name,
        image=spec.image,
        description=spec.description,
        runtime=spec.runtime,
        user_mode=spec.user_mode,
        capabilities=spec.capabilities.as_list(),
    )


class PtySpecResponse(BaseModel):
    runtime: str
    argv: list[str]


class RunJobRequest(BaseModel):
    user_id: str
    name: str
    command: list[str]
    timeout_s: int = 300


class JobResult(BaseModel):
    exit_code: int
    stdout: str
    stderr: str
    image: str


def _to_response(h: SidecarHandle) -> SidecarResponse:
    return SidecarResponse(**h.__dict__)


def create_app() -> FastAPI:
    app = FastAPI(title="exanum agent-runner / docker-ctrl", version="0.2.0")

    def _session_manager(
        settings: RunnerSettings = Depends(get_runner_settings),
    ) -> SessionManager:
        return SessionManager(settings)

    def _sidecar_manager() -> SidecarManager:
        return get_sidecar_manager()

    # ---- health / sessions ------------------------------------------

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok"}

    @app.post("/sessions", response_model=SessionResponse)
    async def create_session(
        req: CreateSessionRequest,
        sessions: SessionManager = Depends(_session_manager),
    ) -> SessionResponse:
        try:
            handle = sessions.create(req.user_id)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(500, str(exc)) from exc
        return SessionResponse(**handle.__dict__)

    @app.delete("/sessions/{session_id}")
    async def delete_session(
        session_id: str,
        user_id: str,
        sessions: SessionManager = Depends(_session_manager),
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> dict:
        sidecars.stop_all(user_id, session_id)
        sessions.stop(user_id, session_id)
        return {"status": "stopped"}

    # ---- sidecars ---------------------------------------------------

    @app.get("/sidecars/catalog", response_model=list[SidecarCatalogEntry])
    async def sidecars_catalog(
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> list[SidecarCatalogEntry]:
        return [_spec_to_catalog_entry(s) for s in sidecars.catalog()]

    @app.get(
        "/sessions/{session_id}/sidecars",
        response_model=list[SidecarResponse],
    )
    async def list_sidecars(
        session_id: str,
        user_id: str,
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> list[SidecarResponse]:
        return [_to_response(h) for h in sidecars.list(user_id, session_id)]

    @app.post(
        "/sessions/{session_id}/sidecars",
        response_model=SidecarResponse,
    )
    async def start_sidecar(
        session_id: str,
        req: StartSidecarRequest,
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> SidecarResponse:
        handle = sidecars.start(req.user_id, session_id, req.name, spec=req.spec)
        return _to_response(handle)

    @app.delete("/sessions/{session_id}/sidecars/{name}")
    async def stop_sidecar(
        session_id: str,
        name: str,
        user_id: str,
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> dict:
        sidecars.stop(user_id, session_id, name)
        return {"status": "stopped"}

    @app.post("/sessions/{session_id}/detach-terminal")
    async def detach_session_terminal(
        session_id: str,
        user_id: str,
        sessions: SessionManager = Depends(_session_manager),
    ) -> dict:
        return sessions.detach_terminal(user_id, session_id)

    @app.post("/sessions/{session_id}/sidecars/{name}/detach-terminal")
    async def detach_sidecar_terminal(
        session_id: str,
        name: str,
        user_id: str,
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> dict:
        return sidecars.detach_terminal(user_id, session_id, name)

    @app.post("/sessions/{session_id}/sidecars/{name}/launch-native")
    async def launch_native(
        session_id: str,
        name: str,
        user_id: str,
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> dict:
        return sidecars.launch_native(user_id, session_id, name)

    @app.get(
        "/sessions/{session_id}/sidecars/{name}/pty-spec",
        response_model=PtySpecResponse,
    )
    async def sidecar_pty_spec(
        session_id: str,
        name: str,
        user_id: str,
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> PtySpecResponse:
        runtime, argv = sidecars.pty_argv(user_id, session_id, name)
        return PtySpecResponse(runtime=runtime, argv=argv)

    @app.post(
        "/sessions/{session_id}/jobs",
        response_model=JobResult,
    )
    async def run_job(
        session_id: str,
        req: RunJobRequest,
        sidecars: SidecarManager = Depends(_sidecar_manager),
    ) -> JobResult:
        result = sidecars.run_job(
            req.user_id, session_id, req.name, req.command, req.timeout_s
        )
        return JobResult(**result)

    # ---- workspace --------------------------------------------------

    @app.get("/sessions/{session_id}/workspace/tree")
    async def workspace_tree(
        session_id: str,
        user_id: str,
        path: str = "",
        depth: int | None = None,
        settings: RunnerSettings = Depends(get_runner_settings),
    ) -> dict:
        user_root = (settings.workspace_root / user_id).resolve()
        user_root.mkdir(parents=True, exist_ok=True)
        # Validate the starting path is inside the user's workspace.
        resolve_workspace_path(settings.workspace_root, user_id, path)
        return build_tree(
            user_root,
            rel_path=path,
            max_depth=depth or settings.tree_max_depth,
            max_entries=settings.tree_max_entries,
        )

    @app.get("/sessions/{session_id}/workspace/file")
    async def workspace_file(
        session_id: str,
        user_id: str,
        path: str = Query(..., min_length=1),
        settings: RunnerSettings = Depends(get_runner_settings),
    ) -> Response:
        resolved: Path = resolve_workspace_path(
            settings.workspace_root, user_id, path
        )
        if not resolved.exists():
            raise HTTPException(404, "file not found")
        if resolved.is_dir():
            raise HTTPException(400, "path is a directory")

        data, truncated = read_file_capped(resolved, settings.file_read_max_bytes)
        mime = guess_mime(resolved)
        headers = {
            "X-File-Size": str(resolved.stat().st_size),
            "X-File-Truncated": "1" if truncated else "0",
        }
        return Response(content=data, media_type=mime, headers=headers)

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
