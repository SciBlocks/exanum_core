from __future__ import annotations

import os
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


_PKG_ROOT = Path(__file__).resolve().parent.parent.parent


def _default_uid() -> int:
    try:
        return os.getuid()
    except AttributeError:
        return 1000


def _default_gid() -> int:
    try:
        return os.getgid()
    except AttributeError:
        return 1000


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

    host_uid: int = Field(default_factory=_default_uid)
    host_gid: int = Field(default_factory=_default_gid)
    acl_enabled: bool = True

    sidecars_catalog: Path = _PKG_ROOT / "sidecars.yaml"

    # Root directory for cached Apptainer .sif images. Per-user subdirectories
    # are created lazily at first pull (e.g. <root>/<user_id>/<name>.sif).
    apptainer_images_root: Path = Path("/srv/bigdft/apptainer-images")

    file_read_max_bytes: int = 10 * 1024 * 1024
    tree_max_depth: int = 6
    tree_max_entries: int = 2000


def get_runner_settings() -> RunnerSettings:
    return RunnerSettings()
