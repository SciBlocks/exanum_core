"""A scripted stand-in for agent-slapsci's SessionController.

The chat tests used to mock the OpenAI client, because the backend drove the
tool-call loop itself. It no longer does — the loop is agent-slapsci's — so that
mock intercepts nothing and the tests were left asserting an empty reply.

Mocking one layer lower (the LLM provider) would work but would test slapsci
rather than this platform. What is worth testing here is the bridge: does an
event stream become the right SSE, and does a finished turn write the right
provenance? So the controller is replaced by a scripted one, and no LLM is
involved at all.
"""

from __future__ import annotations

import asyncio
from typing import Iterable

from agent_slapsci.service import protocol as p


class FakeSubscription:
    """Async-iterable over a fixed event list, then stops."""

    def __init__(self, events: Iterable[p.Event]):
        self._events = list(events)
        self.closed = False

    def __aiter__(self):
        return self._iter()

    async def _iter(self):
        for event in self._events:
            await asyncio.sleep(0)      # let the loop breathe, as a real bus does
            yield event

    def close(self) -> None:
        self.closed = True


class FakeController:
    """Enough of SessionController for the bridge: runner, subscribe, send."""

    def __init__(self, events: Iterable[p.Event], session_id: str = "test"):
        self._events = list(events)
        self.id = session_id
        self.sent: list[str] = []
        self.subscription: FakeSubscription | None = None
        # pool_context() binds this; a real one is an Agent or an AgentPool.
        self.runner = object()

    def subscribe(self, **_kwargs) -> FakeSubscription:
        self.subscription = FakeSubscription(self._events)
        return self.subscription

    async def send(self, text: str) -> str:
        self.sent.append(text)
        return "turn-1"


# ---------------------------------------------------------------------------
# Event builders — the shapes the bridge reads
# ---------------------------------------------------------------------------


def text(value: str) -> p.Event:
    return p.Event(type=p.EventType.ASSISTANT_TEXT, text=value)


def tool_call(call_id: str, name: str, **args) -> p.Event:
    return p.Event(
        type=p.EventType.TOOL_CALL,
        tool_call=p.ToolCallInfo(id=call_id, name=name, args=args),
    )


def tool_result(
    call_id: str, name: str, result: str, ok: bool = True, duration_ms: float = 12.0
) -> p.Event:
    return p.Event(
        type=p.EventType.TOOL_RESULT,
        tool_result=p.ToolResultInfo(
            call_id=call_id, name=name, ok=ok, result=result, duration_ms=duration_ms
        ),
    )


def error(message: str) -> p.Event:
    return p.Event(type=p.EventType.ERROR, error=message)


def turn_ended(reply: str = "") -> p.Event:
    return p.Event(type=p.EventType.TURN_ENDED, text=reply)


def scripted_tool_turn() -> list[p.Event]:
    """A turn that calls one tool and then answers — the common case."""
    return [
        p.Event(type=p.EventType.TURN_STARTED),
        tool_call("call-1", "fake_search", formula="BaTiO3", limit=2),
        tool_result("call-1", "fake_search", '{"hits": ["fake-0"]}'),
        text("Trouvé 2 structures."),
        turn_ended("Trouvé 2 structures."),
    ]
