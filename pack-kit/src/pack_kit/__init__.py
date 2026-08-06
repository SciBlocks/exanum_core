"""pack-kit — discover, connect and serve agent packs.

A *pack* is a specialist agent shipped as machinery: prompts, tools, skills, an
ontology and a memory. It never ships a model; the host decides which LLM serves
it (:mod:`pack_kit.llm_policy`), user's choice first.

Typical host wiring::

    from agent_slapsci.pool import AgentPool
    from pack_kit.runtime import pool_context

    pool = await AgentPool.from_config("bootstrap/config.yaml")
    with pool_context(pool):
        answer = await pool.run(user_message)   # `use_pack` reaches this pool

This package imports no web framework: the platform server is one consumer, a
CLI or a notebook can be another.
"""

from .llm_policy import LLMChoice
from .registry import Pack, PackNotFound, find_installed, list_installed, resolve
from .runtime import NoPoolBound, current_pool, pool_context

__all__ = [
    "LLMChoice",
    "NoPoolBound",
    "Pack",
    "PackNotFound",
    "current_pool",
    "find_installed",
    "list_installed",
    "pool_context",
    "resolve",
]
