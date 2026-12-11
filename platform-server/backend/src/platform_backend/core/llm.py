from __future__ import annotations

from functools import lru_cache

from openai import AsyncOpenAI

from platform_backend.core.server_config import load_server_config


@lru_cache
def get_chat_client() -> AsyncOpenAI:
    cfg = load_server_config().slapsci_server
    return AsyncOpenAI(base_url=cfg.base_url, api_key=cfg.api_key)
