"""Validate the tool-call loop in /chat/stream with a mocked slapsci client."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient
from slapsci.utils.tool_manager import ToolRegistry, create_tool_from_function

from platform_backend.config import get_settings
from platform_backend.llm import get_chat_client
from platform_backend.main import create_app
from platform_backend.server_config import load_server_config
from platform_backend import tools as tools_module


def _chunk(**delta) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(**delta), index=0, finish_reason=None)],
        usage=None,
    )


def _usage_chunk(pt: int = 7, ct: int = 3) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[],
        usage=SimpleNamespace(prompt_tokens=pt, completion_tokens=ct),
    )


def _tc_delta(index: int, id_: str | None = None, name: str | None = None, args: str | None = None):
    fn = SimpleNamespace(name=name, arguments=args)
    return SimpleNamespace(index=index, id=id_, function=fn)


class _ScriptedCompletions:
    """Each call to `create()` returns the next scripted stream in order."""

    def __init__(self, scripts: list[list[SimpleNamespace]]):
        self._scripts = scripts
        self._call = 0

    async def create(self, model, messages, stream=False, **kwargs):
        assert stream is True, "tool-call loop uses streaming only"
        script = self._scripts[self._call]
        self._call += 1

        async def _iter():
            for frame in script:
                yield frame

        return _iter()


def _fake_client_factory(scripts):
    def _make():
        return SimpleNamespace(chat=SimpleNamespace(completions=_ScriptedCompletions(scripts)))
    return _make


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
                "chat": {
                    "system_prompt": "test",
                    "max_history_messages": 4,
                },
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PLATFORM_SERVER_CONFIG_PATH", str(cfg_path))
    monkeypatch.setenv("PLATFORM_PROVENANCE_ROOT", str(tmp_path / "provenance"))
    load_server_config.cache_clear()
    get_chat_client.cache_clear()
    if hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()

    # Install a toolset with a pure, deterministic fake tool (no HTTP).
    def fake_search(formula: str, limit: int = 5) -> list[dict]:
        """Pretend to search a materials DB for the given formula.

        Args:
            formula: chemical formula, e.g. "BaTiO3"
            limit: max results
        """
        return [{"id": f"fake-{i}", "formula": formula} for i in range(min(limit, 2))]

    registry = ToolRegistry()
    registry.register("fake_search", fake_search)
    schema = tools_module._to_chat_completions_tool(create_tool_from_function(fake_search))
    tools_module._toolset = tools_module.AgenticToolset(
        schemas=[schema],
        registry=registry,
        options={"max_tool_iterations": 5},
    )
    yield
    tools_module._toolset = None


def _client(scripts) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_chat_client] = _fake_client_factory(scripts)
    return TestClient(app)


def _collect_events(client: TestClient, token: str, message: str) -> list[dict]:
    events: list[dict] = []
    with client.stream(
        "POST",
        "/chat/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": message},
    ) as resp:
        assert resp.status_code == 200, resp.read()
        for line in resp.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: "):]))
    return events


def test_tool_loop_invokes_registered_tool_then_completes(tmp_path) -> None:
    # Stream #1: assistant requests a tool call (no text content).
    stream1 = [
        _chunk(tool_calls=[_tc_delta(0, id_="call_1", name="fake_search")]),
        _chunk(tool_calls=[_tc_delta(0, args='{"formula": "Ba')]),
        _chunk(tool_calls=[_tc_delta(0, args='TiO3", "limit": 2}')]),
        _usage_chunk(pt=20, ct=10),
    ]
    # Stream #2 (after tool result): assistant writes the final text.
    stream2 = [
        _chunk(content="Trouvé "),
        _chunk(content="2 structures."),
        _usage_chunk(pt=30, ct=5),
    ]

    client = _client([stream1, stream2])
    token = client.get("/auth/dev-token").json()["token"]
    events = _collect_events(client, token, "Cherche BaTiO3")

    kinds = [e["type"] for e in events]
    assert kinds[0] == "meta"
    assert kinds[-1] == "done"
    assert "tool_call_start" in kinds
    assert "tool_call_end" in kinds

    start = next(e for e in events if e["type"] == "tool_call_start")
    assert start["name"] == "fake_search"
    assert start["args"] == {"formula": "BaTiO3", "limit": 2}

    end = next(e for e in events if e["type"] == "tool_call_end")
    assert end["success"] is True
    assert end["name"] == "fake_search"
    assert "fake-0" in end["result_preview"]

    final_text = "".join(e["text"] for e in events if e["type"] == "chunk")
    assert final_text == "Trouvé 2 structures."

    # Provenance YAML must record the tool call.
    yamls = list(Path(str(tmp_path / "provenance" / "devuser")).glob("*.yaml"))
    assert len(yamls) == 1
    record = yaml.safe_load(yamls[0].read_text())
    assert len(record["tool_calls"]) == 1
    tc = record["tool_calls"][0]
    assert tc["name"] == "fake_search"
    assert tc["arguments_hash"].startswith("sha256:")
    assert tc["result_hash"].startswith("sha256:")


def test_tool_loop_reports_error_when_tool_raises(tmp_path) -> None:
    # Register a tool that raises, to verify error plumbing.
    def broken(x: int) -> int:
        """Broken tool for testing.

        Args:
            x: any int
        """
        raise RuntimeError("kaboom")

    registry = ToolRegistry()
    registry.register("broken", broken)
    schema = tools_module._to_chat_completions_tool(create_tool_from_function(broken))
    tools_module._toolset = tools_module.AgenticToolset(
        schemas=[schema],
        registry=registry,
        options={"max_tool_iterations": 5},
    )

    stream1 = [
        _chunk(tool_calls=[_tc_delta(0, id_="call_2", name="broken", args='{"x": 1}')]),
        _usage_chunk(),
    ]
    stream2 = [
        _chunk(content="Tool failed — giving up."),
        _usage_chunk(),
    ]

    client = _client([stream1, stream2])
    token = client.get("/auth/dev-token").json()["token"]
    events = _collect_events(client, token, "fail please")

    end = next(e for e in events if e["type"] == "tool_call_end")
    assert end["success"] is False
    assert "kaboom" in end["result_preview"]

    yamls = list(Path(str(tmp_path / "provenance" / "devuser")).glob("*.yaml"))
    assert len(yamls) == 1
    record = yaml.safe_load(yamls[0].read_text())
    assert record["tool_calls"][0]["error"] is not None
    assert "kaboom" in record["tool_calls"][0]["error"]
