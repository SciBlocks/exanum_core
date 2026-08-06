import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from platform_backend.config import get_settings
from platform_backend.llm import get_chat_client
from platform_backend.main import create_app
from platform_backend.server_config import load_server_config


class _FakeCompletions:
    def __init__(self, chunks=("Bonjour", ", ", "monde !")):
        self._chunks = chunks

    async def create(self, model, messages, stream=False, **kwargs):
        if not stream:
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=f"[fake] vu {len(messages)} msg pour {model}"
                        )
                    )
                ],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
            )

        chunks = self._chunks

        async def _iter():
            for c in chunks:
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(
                            delta=SimpleNamespace(content=c),
                            index=0,
                            finish_reason=None,
                        )
                    ]
                )
            yield SimpleNamespace(
                choices=[],
                usage=SimpleNamespace(prompt_tokens=10, completion_tokens=3),
            )

        return _iter()


def _fake_client():
    return SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))


@pytest.fixture(autouse=True)
def _env(tmp_path: Path, monkeypatch):
    cfg_path = tmp_path / "server_config.yaml"
    cfg_path.write_text(
        yaml.safe_dump(
            {
                "slapsci_server": {
                    "base_url": "http://unused-in-tests",
                    "api_key": "unused",
                    "model": "anthropic/claude-test",
                },
                "chat": {
                    "system_prompt": "test system prompt",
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
    yield


def _client() -> TestClient:
    app = create_app()
    app.dependency_overrides[get_chat_client] = _fake_client
    return TestClient(app)


def test_dev_token_roundtrip() -> None:
    client = _client()
    token = client.get("/auth/dev-token").json()["token"]
    me = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    body = me.json()
    assert body["user_id"] == "devuser"
    assert "numerician" in body["roles"]


def test_me_requires_token() -> None:
    client = _client()
    assert client.get("/me").status_code == 401


def test_chat_non_streaming_writes_provenance(tmp_path) -> None:
    client = _client()
    token = client.get("/auth/dev-token").json()["token"]
    resp = client.post(
        "/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "bonjour"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "[fake]" in body["reply"]
    assert body["session_id"].startswith("sess-devuser")

    provenance_root = Path(str(tmp_path / "provenance"))
    yamls = list((provenance_root / "devuser").glob("*.yaml"))
    assert len(yamls) == 1


def test_chat_streaming_yields_chunks_and_writes_provenance(tmp_path, monkeypatch) -> None:
    """The HTTP contract: auth, event-stream headers, SSE shape, provenance.

    The agent is scripted (see tests/_fake_agent.py). This test is about the
    route, not the model — the loop it used to exercise now lives in
    agent-slapsci, and mocking the OpenAI client here would intercept nothing.
    """
    from platform_backend import agent_session

    from . import _fake_agent as fake

    async def _fake_controller(key, generated):
        return fake.FakeController(fake.scripted_tool_turn(), session_id=key)

    monkeypatch.setattr(agent_session, "controller_for", _fake_controller)

    client = _client()
    token = client.get("/auth/dev-token").json()["token"]

    events: list[dict] = []
    with client.stream(
        "POST",
        "/chat/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "salut"},
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        for line in resp.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[len("data: ") :]))

    kinds = [e["type"] for e in events]
    assert kinds[0] == "meta"
    assert kinds[-1] == "done"
    # Native agent-slapsci names: the browser runs the same renderer as the
    # desktop GUI, which switches on these.
    said = [e["text"] for e in events if e["type"] == "assistant_text"]
    assert "".join(said) == "Trouvé 2 structures."

    yamls = list(Path(str(tmp_path / "provenance" / "devuser")).glob("*.yaml"))
    assert len(yamls) == 1
