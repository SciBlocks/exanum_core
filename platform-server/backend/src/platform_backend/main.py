from __future__ import annotations

from contextlib import asynccontextmanager

import uvicorn
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from platform_backend.core.auth import AuthenticatedUser, get_auth_backend, require_user
from platform_backend.packs.catalog import router as catalog_router
from platform_backend.conversation.chat import router as chat_router
from platform_backend.relay.hub import forward_router, router as relay_router
from platform_backend.core.config import Settings, get_settings
from platform_backend.capitalisation.capsules_api import router as capsules_router
from platform_backend.capitalisation.instantiate_api import router as instantiate_router
from platform_backend.capitalisation.methods_api import router as methods_router
from platform_backend.packs.pack_install import router as pack_install_router
from platform_backend.packs import pack_catalogue
from platform_backend.packs.panels import router as panels_router, shutdown_all as shutdown_panels
from platform_backend.packs.tools import load_toolset
from platform_backend.stores.workspace import router as workspace_router
from platform_backend.packs import system_packs
from platform_backend.execution import jobs as execution_jobs
from platform_backend.execution.targets import router as execution_router
@asynccontextmanager
async def _lifespan(app: FastAPI):
    await load_toolset()
    # Outputs of finished jobs come home on a timer, before their buffers expire.
    execution_jobs.start_collector(get_settings())
    # The packs available to install: read now, in the background, then hourly.
    pack_catalogue.start_refresher(get_settings())
    yield
    pack_catalogue.stop_refresher()
    execution_jobs.stop_collector()
    # Les panneaux sont des sous-processus : sans ça, un rechargement du backend
    # laisse un serveur de mémoire par pack ouvert, sur un port qu'il faudra
    # retrouver à la main.
    await shutdown_panels()


def _common(app: FastAPI, settings: Settings) -> None:
    """What every role answers: CORS, health, identity."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok", "auth_mode": settings.auth_mode, "role": settings.role}

    @app.get("/auth/dev-token")
    async def dev_token(client: str | None = None) -> dict:
        """Mock mode only. `?client=daemon`: a daemon's token, the only kind
        `/daemon/connect` accepts (auth.is_daemon_token)."""
        backend = get_auth_backend()
        token = backend.issue_dev_token(
            settings.keycloak_daemon_client_id if client == "daemon" else None)
        if token is None:
            return {"error": "dev tokens only available in mock mode"}
        return {"token": token}

    @app.get("/auth/config")
    async def auth_config() -> dict:
        """How to sign in here: read by the page, and by `exanum-daemon login`.

        Public on purpose — it is what a client needs before it holds a token.
        """
        if settings.auth_mode == "keycloak":
            return {"mode": "keycloak", "issuer": settings.keycloak_issuer,
                    "client_id": settings.keycloak_client_id,
                    "daemon_client_id": settings.keycloak_daemon_client_id}
        return {"mode": "mock"}

    @app.get("/me")
    async def me(user: AuthenticatedUser = Depends(require_user)) -> AuthenticatedUser:
        return user


def create_server_app(settings: Settings) -> FastAPI:
    """The thin server (thin-server.md §3): identity, the relay — and nothing of
    a user's. No store, no pack, no agent, no collector: every other request is
    carried to the user's daemon by the catch-all, registered LAST so the
    routes above win."""
    app = FastAPI(title="exanum server", version="0.1.0")
    _common(app, settings)
    app.include_router(relay_router)           # /daemon/connect, /daemon/status, /daemon/ping
    app.include_router(forward_router)         # everything else -> the user's daemon
    return app


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.role == "server":
        if settings.auth_mode == "mock" and not settings.allow_mock:
            raise RuntimeError(
                "refusing to start a server in mock auth mode: it gives a valid token to "
                "anybody who asks. Use PLATFORM_AUTH_MODE=keycloak, or set "
                "PLATFORM_ALLOW_MOCK=1 for a development server nobody else can reach.")
        return create_server_app(settings)
    app = FastAPI(title="exanum-platform backend", version="0.1.0", lifespan=_lifespan)

    # The platform's own packs live in system_packs/ and are linked into the
    # packs root, which is what use_pack and the Packs page read. Before any
    # route, so the first request already sees them.
    system_packs.mount(settings)
    # execution-kit's run_* tools serve this platform's users: the agent's
    # working directory names the user, whose target and key are read here.
    execution_jobs.install_resolver()
    system_packs.export_roots(settings)

    _common(app, settings)

    app.include_router(chat_router)
    app.include_router(catalog_router)         # /tools/catalog + /me/tools (cf. catalog.py)
    app.include_router(workspace_router)       # /workspace: the Workspace page's tree and files
    app.include_router(panels_router)          # /packs + les panneaux des kits
    app.include_router(pack_install_router)    # POST /packs/install (cf. pack_install.py)
    app.include_router(pack_catalogue.router)  # /packs/available: what can be downloaded
    app.include_router(methods_router)         # /methods + le geste de promotion
    app.include_router(capsules_router)        # /capsules : geler un run, le rejouer
    app.include_router(instantiate_router)     # /methods/{id}/plan + /instantiate
    app.include_router(execution_router)       # /execution: targets, keys, default
    app.include_router(execution_jobs.router)  # /execution: jobs, applications
    if settings.role == "daemon":
        # Reached only through the relay. The server's /daemon/ping lands here.
        @app.get("/daemon/ping")
        async def daemon_ping(user: AuthenticatedUser = Depends(require_user)) -> dict:
            return {"pong": True, "user": user.user_id, "role": "daemon"}
    else:
        # role=single keeps the relay routes: harmless, and what step 1 tested.
        app.include_router(relay_router)       # /daemon: the relay to each user's daemon
    return app


app = create_app()


def cli() -> None:
    settings = get_settings()
    uvicorn.run(
        "platform_backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
    )


if __name__ == "__main__":
    cli()
