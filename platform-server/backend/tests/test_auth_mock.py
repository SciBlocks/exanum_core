import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from platform_backend.core.config import get_settings
from platform_backend.core.llm import get_chat_client
from platform_backend.main import create_app
from platform_backend.core.server_config import load_server_config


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
    monkeypatch.setenv("PLATFORM_OBJECT_ROOT", str(tmp_path / "objects"))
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
    """The route writes a record, and the record's hashes lead back to bytes.

    Through the real endpoint, not a helper: the store is only useful if the
    path that writes provenance in production is the path that fills it.
    """
    from provenance import ObjectStore, load_yaml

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

    record = load_yaml(yamls[0])
    store = ObjectStore(tmp_path / "objects" / "devuser")
    call = record.llm_calls[0]
    assert store.get_text(call.prompt_hash) == "bonjour"
    assert store.get_text(call.response_hash) == body["reply"]
    assert store.verify_all() == [] and len(store) == 2


def test_chat_streaming_yields_chunks_and_writes_provenance(tmp_path, monkeypatch) -> None:
    """The HTTP contract: auth, event-stream headers, SSE shape, provenance.

    The agent is scripted (see tests/_fake_agent.py). This test is about the
    route, not the model — the loop it used to exercise now lives in
    agent-slapsci, and mocking the OpenAI client here would intercept nothing.
    """
    from platform_backend.conversation import agent_session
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

    # End to end: the counts the provider attached to its LLM_END steps came
    # through agent-slapsci's USAGE events and landed on disk. They used to stop
    # at the provider — `from_step` dropped LLM_END whole — and every streamed
    # record was written with no tokens at all.
    record = yaml.safe_load(yamls[0].read_text())
    billed = [(c["input_tokens"], c["output_tokens"]) for c in record["llm_calls"]]
    assert billed == [(1200, 40), (1400, 60)]

    # A tool call's arguments and answer are kept, not merely named. Without the
    # bytes, `arguments_hash` says a tool was called with something and a replay
    # has nothing to call it with.
    from provenance import ObjectStore

    store = ObjectStore(tmp_path / "objects" / "devuser")
    call = record["tool_calls"][0]
    assert json.loads(store.get_text(call["arguments_hash"])) == {
        "formula": "BaTiO3",
        "limit": 2,
    }
    assert store.get_text(call["result_hash"]) == '{"hits": ["fake-0"]}'
    assert store.verify_all() == []


# ---------------------------------------------------------------------------
# Stop
# ---------------------------------------------------------------------------


def test_stop_interrupts_the_turn_on_the_server(monkeypatch) -> None:
    """The button must reach the controller, not just drop the SSE reader.

    A client that only aborts its fetch leaves the turn running: it is a task on
    the controller, not on the request, and it would go on paying for tokens
    with nobody watching.
    """
    from platform_backend.conversation import agent_session
    cancelled: list[bool] = []

    class _Controller:
        async def cancel(self) -> bool:
            cancelled.append(True)
            return True

    monkeypatch.setattr(agent_session, "existing", lambda key: _Controller())

    client = _client()
    token = client.get("/auth/dev-token").json()["token"]
    resp = client.post(
        "/chat/cancel",
        headers={"Authorization": f"Bearer {token}"},
        json={"session_id": "sess-devuser-0001"},
    )

    assert resp.status_code == 200, resp.text
    assert resp.json()["ok"] is True
    assert cancelled == [True]


def test_stopping_a_session_that_is_gone_is_not_an_error(monkeypatch) -> None:
    """The button is drawn from the client's own idea of busy; a turn that ended
    between the click and the request is a race, not a failure."""
    from platform_backend.conversation import agent_session
    monkeypatch.setattr(agent_session, "existing", lambda key: None)

    client = _client()
    token = client.get("/auth/dev-token").json()["token"]
    resp = client.post(
        "/chat/cancel",
        headers={"Authorization": f"Bearer {token}"},
        json={},
    )

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "reason": "no such session"}


def test_stop_requires_a_token() -> None:
    client = _client()
    assert client.post("/chat/cancel", json={}).status_code == 401


# ---------------------------------------------------------------------------
# What provenance records about tokens
# ---------------------------------------------------------------------------


def test_provenance_records_one_llm_call_per_round_trip(tmp_path) -> None:
    """The granularity a cost or an energy figure needs: each entry keeps the
    model that produced it, so nothing has to be re-attributed afterwards."""
    from provenance import ObjectStore

    from platform_backend.conversation.chat import _llm_calls

    cfg = load_server_config()
    calls = _llm_calls(
        cfg=cfg,
        store=ObjectStore(tmp_path / "objects"),
        user_message="lance le calcul",
        assistant_reply="fait",
        usage=[
            {"model": "anthropic/claude-sonnet-4-6", "provider": "slapsci-server",
             "input_tokens": 1200, "output_tokens": 40},
            {"model": "mistral/ministral-8b", "provider": "cea",
             "input_tokens": 300, "output_tokens": 10},
        ],
    )

    assert [c.model for c in calls] == [
        "anthropic/claude-sonnet-4-6",
        "mistral/ministral-8b",
    ]
    assert [c.input_tokens for c in calls] == [1200, 300]
    # Every call descends from the same question; only the last produced the
    # answer.
    assert len({c.prompt_hash for c in calls}) == 1
    assert calls[0].response_hash is None
    assert calls[-1].response_hash is not None


def test_provenance_falls_back_to_one_untokened_call(tmp_path) -> None:
    """A provider reporting no usage must leave the counts empty rather than
    claim zero — the record is read as a measurement."""
    from provenance import ObjectStore

    from platform_backend.conversation.chat import _llm_calls

    calls = _llm_calls(
        cfg=load_server_config(),
        store=ObjectStore(tmp_path / "objects"),
        user_message="salut",
        assistant_reply="bonjour",
        usage=[],
    )

    assert len(calls) == 1
    assert calls[0].input_tokens is None and calls[0].output_tokens is None


def test_provenance_hashes_resolve_in_the_object_store(tmp_path) -> None:
    """The point of the store: a hash in a record leads back to the bytes.

    Before it, `prompt_hash` recorded that a question existed and not what it
    was. This is the assertion that says the record can be read back.
    """
    from provenance import ObjectStore

    from platform_backend.conversation.chat import _llm_calls

    store = ObjectStore(tmp_path / "objects")
    calls = _llm_calls(
        cfg=load_server_config(),
        store=store,
        user_message="énergie d'atomisation de H2",
        assistant_reply="4.52 eV",
        usage=[],
    )

    assert store.get_text(calls[0].prompt_hash) == "énergie d'atomisation de H2"
    assert store.get_text(calls[0].response_hash) == "4.52 eV"
    assert store.verify_all() == [] and len(store) == 2
