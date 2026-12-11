from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from platform_backend.core.config import get_settings


class SlapsciServerConfig(BaseModel):
    base_url: str
    api_key: str
    model: str


class ChatConfig(BaseModel):
    # The head agent's prompt is system_packs/conversation/prompts/head.md. This field
    # only reaches the minimal fallback agent (no conversation pack installed) and
    # the legacy POST /chat route; empty by default, so nothing is sent unless set.
    system_prompt: str = ""
    max_history_messages: int = 20


class ServerConfig(BaseModel):
    slapsci_server: SlapsciServerConfig
    chat: ChatConfig


@lru_cache
def load_server_config() -> ServerConfig:
    path: Path = get_settings().server_config_path
    if not path.is_absolute():
        path = Path.cwd() / path
    if not path.exists():
        raise FileNotFoundError(
            f"server config not found at {path}. "
            f"Copy server_config.example.yaml to {path.name} and edit it."
        )
    return ServerConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
