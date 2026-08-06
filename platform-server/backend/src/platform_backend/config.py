from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PLATFORM_",
        env_file=".env",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8000

    auth_mode: Literal["mock", "keycloak"] = "mock"
    mock_user_id: str = "devuser"
    mock_secret: str = "dev-only-do-not-use-in-prod"

    keycloak_issuer: str = "http://localhost:8080/realms/bigdft-platform"
    keycloak_client_id: str = "bigdft-platform-spa"
    keycloak_audience: str = "bigdft-platform-spa"

    agent_runner_url: str = "http://127.0.0.1:9001"
    gateway_node_public_ws: str = "ws://127.0.0.1:9000"
    gateway_node_public_http: str = "http://127.0.0.1:9000"

    # ── Stores per-user (un sous-dossier par user_id sous chacun) ─────────
    provenance_root: Path = Path("./provenance_store")
    # Préférences utilisateur : quels outils sont activés, quelles fonctions, options non-secrètes.
    preferences_root: Path = Path("./preferences_store")
    # Secrets (clés API). Séparé des prefs : mode 0600, jamais re-servi en clair au frontend.
    secrets_root: Path = Path("./secrets_store")
    # Audit append-only des activations/désactivations d'outils (qui a activé quoi quand).
    audit_root: Path = Path("./audit_store")

    server_config_path: Path = Path("./server_config.yaml")

    # The user workspaces, as docker-ctrl sees them (RUNNER_WORKSPACE_ROOT).
    # The head agent and every pack it connects write here, each pack into its
    # own subdirectory: it is the one place readable from the shell container,
    # from every sidecar, and from the packs at once, so it is where a file has
    # to be for one agent to hand it to another.
    workspace_root: Path = Path("./.dev/workspace")

    # Where installed packs are found. A pack is a specialist agent shipped as
    # machinery — see packs/_template/README.md.
    packs_root: Path = Path("./packs")

    # URL de l'agent local (docker-ctrl) : pull/run apptainers, lifecycle sidecars.
    # MVP "tout sur la même machine" → localhost. À remplacer par l'URL du daemon
    # local user en multi-machine (BYOC distribué).
    docker_ctrl_url: str = "http://127.0.0.1:9001"


def get_settings() -> Settings:
    return Settings()
