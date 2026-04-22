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

    provenance_root: Path = Path("./provenance_store")
    server_config_path: Path = Path("./server_config.yaml")


def get_settings() -> Settings:
    return Settings()
