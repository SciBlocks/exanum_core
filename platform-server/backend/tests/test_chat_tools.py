"""Tool calls, end to end over HTTP, and the provenance they leave behind.

Rewritten when the tool-call loop moved into agent-slapsci. The file used to be
mostly scaffolding for the old loop — a scripted OpenAI client, a monkey-patched
``build_toolset`` — none of which intercepts anything now.

What is still worth asserting here, and is not covered by
``test_agent_session.py``: that a completed turn writes a provenance record with
one entry per tool call, each hashed. The bridge's own tests use a fake
``on_finished``; this one exercises the real one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from platform_backend.core.config import get_settings
from platform_backend.main import create_app
from platform_backend.core.server_config import load_server_config

from . import _fake_agent as fake


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch):
    cfg_path = tmp_path / "server_config.yaml"
    cfg_path.write_text(
        yaml.safe_dump(
            {
                "slapsci_server": {
                    "base_url": "http://unused",
                    "api_key": "unused",
                    "model": "anthropic/claude-test",
                },
                "chat": {"system_prompt": "test", "max_history_messages": 4},
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PLATFORM_SERVER_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("PLATFORM_PROVENANCE_ROOT", str(tmp_path / "provenance"))
    monkeypatch.setenv("PLATFORM_PREFERENCES_ROOT", str(tmp_path / "prefs"))
    monkeypatch.setenv("PLATFORM_WORKSPACE_ROOT", str(tmp_path / "ws"))
    load_server_config.cache_clear()
    if hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()
    yield


def _client_with(events) -> TestClient:
    """A client whose head agent replays *events* instead of calling a model."""
    from platform_backend.conversation import agent_session
    async def _fake_controller(key, generated):
        return fake.FakeController(events, session_id=key)

    agent_session.controller_for = _fake_controller  # restored by the module reload
    return TestClient(create_app())


def _collect(client: TestClient, message: str = "cherche BaTiO3") -> list[dict]:
    token = client.get("/auth/dev-token").json()["token"]
    events: list[dict] = []
    with client.stream(
        "POST", "/chat/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": message},
    ) as resp:
        assert resp.status_code == 200, resp.read()
        for line in resp.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: "):]))
    return events


def _provenance(tmp_path: Path) -> dict:
    yamls = list((tmp_path / "provenance" / "devuser").glob("*.yaml"))
    assert len(yamls) == 1, f"expected exactly one record, got {len(yamls)}"
    return yaml.safe_load(yamls[0].read_text())


def test_a_tool_call_is_streamed_and_recorded(tmp_path) -> None:
    events = _collect(_client_with(fake.scripted_tool_turn()))
    kinds = [e["type"] for e in events]

    assert kinds[0] == "meta"
    assert kinds[-1] == "done"
    assert "tool_call" in kinds and "tool_result" in kinds

    call = next(e for e in events if e["type"] == "tool_call")["tool_call"]
    assert call["name"] == "fake_search"
    assert call["args"] == {"formula": "BaTiO3", "limit": 2}

    result = next(e for e in events if e["type"] == "tool_result")["tool_result"]
    assert result["ok"] is True
    assert "fake-0" in result["result"]

    record = _provenance(tmp_path)
    assert len(record["tool_calls"]) == 1
    call = record["tool_calls"][0]
    assert call["name"] == "fake_search"
    # Hashes, not contents: a record that quoted arguments would leak whatever
    # was in them, and could not be compared across runs anyway.
    assert call["arguments_hash"].startswith("sha256:")
    assert call["result_hash"].startswith("sha256:")


def test_a_failing_tool_is_recorded_as_a_failure(tmp_path) -> None:
    events = _collect(_client_with([
        fake.tool_call("c1", "boom"),
        fake.tool_result("c1", "boom", "kaboom", ok=False),
        fake.turn_ended("that did not work"),
    ]))

    result = next(e for e in events if e["type"] == "tool_result")["tool_result"]
    assert result["ok"] is False
    assert "kaboom" in result["result"]

    record = _provenance(tmp_path)
    call = record["tool_calls"][0]
    assert call["error"] is not None
    # No result hash for a call that produced no usable result.
    assert call["result_hash"] is None


def test_a_turn_with_no_tool_call_still_records_the_exchange(tmp_path) -> None:
    events = _collect(_client_with([
        fake.text("Bonjour."),
        fake.turn_ended("Bonjour."),
    ]))

    assert [e["type"] for e in events] == [
        "meta", "assistant_text", "turn_ended", "done",
    ]
    record = _provenance(tmp_path)
    assert record["tool_calls"] == []
    assert record["llm_calls"][0]["response_hash"].startswith("sha256:")
