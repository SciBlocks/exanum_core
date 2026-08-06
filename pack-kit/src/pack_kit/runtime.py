"""Binding between a running AgentPool and the tools that extend it.

``use_pack`` has to reach the pool it belongs to, but agent-slapsci injects only
``_root`` into a tool call — there is no generic hook for handing a tool a host
object. The pool therefore travels in a :class:`~contextvars.ContextVar`, set by
whoever drives the turn.

A ContextVar rather than a module global because a server runs several users at
once: a global would let one user's ``use_pack`` attach a pack to another user's
pool. Each asyncio task gets its own value, and agent-slapsci already uses the
same mechanism for delegation depth.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator

if TYPE_CHECKING:  # pragma: no cover - typing only
    from agent_slapsci.pool import AgentPool

_current_pool: contextvars.ContextVar["AgentPool | None"] = contextvars.ContextVar(
    "pack_kit_current_pool", default=None
)


class NoPoolBound(RuntimeError):
    """Raised when a pack tool runs outside any :func:`pool_context`."""


@contextmanager
def pool_context(pool: "AgentPool") -> Iterator["AgentPool"]:
    """Make *pool* the one that pack tools extend, for the duration of the block.

    The host wraps a turn with it::

        with pool_context(pool):
            answer = await pool.run(user_message)

    Anything the model triggers during that turn — including ``use_pack`` —
    resolves to this pool and no other.
    """
    token = _current_pool.set(pool)
    try:
        yield pool
    finally:
        _current_pool.reset(token)


def current_pool() -> "AgentPool":
    """Return the pool bound to this task, or explain what is missing.

    Raises:
        NoPoolBound: when called outside :func:`pool_context`. Deliberately loud:
            a pack tool that silently did nothing would report success while the
            capability the user asked for never arrived.
    """
    pool = _current_pool.get()
    if pool is None:
        raise NoPoolBound(
            "No AgentPool is bound to this task. The host must wrap the turn in "
            "pack_kit.runtime.pool_context(pool) before the model can attach a pack."
        )
    return pool
