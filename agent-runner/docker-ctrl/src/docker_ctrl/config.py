from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class RunnerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="RUNNER_",
        env_file=".env",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 9001

    container_image: str = "bigdft-platform-user:0.1"
    container_memory: str = "2g"
    container_cpus: float = 2.0

    data_dir: Path = Path("/srv/bigdft/data")
    workspace_root: Path = Path("/srv/bigdft/workspace")
    provenance_root: Path = Path("/srv/bigdft/provenance")

    ssh_keys_root: Path = Path("/srv/bigdft/ssh-keys")
    anthropic_api_key: str = ""


def get_runner_settings() -> RunnerSettings:
    return RunnerSettings()
