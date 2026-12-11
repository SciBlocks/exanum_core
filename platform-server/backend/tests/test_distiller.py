"""The distiller: a schema instead of a tool.

The draft used to be written through a typed tool, and "the signature is the
schema" held for scalars and nothing else — `create_tool_from_function` emits
flat types, so a mapping reached the model as `{"type": "object"}` with no inner
shape. Told a field was "an object" it invented, was refused, retried, and
produced a different wrong shape each time.

What is under test is the chain that replaced it: `draft_schema.yaml` becomes a
pydantic model, its JSON Schema is what the agent is held to, and the answer
becomes a method file the platform writes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from methods.model import load

from platform_backend.capitalisation import distiller
from platform_backend.core.server_config import ServerConfig

# Autouse where it is imported: it writes the server config and the roots the
# routes read. Harmless for the unit tests above, required by the route test at
# the bottom of this file.
from .test_auth_mock import _env, _fake_client  # noqa: F401

ANSWER = {
    "name": "simpson",
    "version": "0.1.0",
    "title": "Composite Simpson integral",
    "requires": ["remote_execution"],
    "reference_case": "exp(-x^2) on [0,3]",
    "inputs": [
        {"name": "bounds", "kind": "given", "type": "string"},
        {
            "name": "interpreter",
            "kind": "derived",
            "owner": "remote_execution",
            "rule": "the image may not expose python3 on PATH",
            "witness_value": "/usr/bin/python3",
            "witness_for": "the python:3.11 container",
        },
    ],
    "run_handles": ["python-simpson-20260809-120000"],
    "substitutions": [{"file": "params.txt", "literal": "0.0 3.0", "slot": "{bounds}"}],
    "checks_post": ["the value is positive"],
    "what_was_done": "1. Wrote the deck.\n2. Submitted.",
    "what_did_not_work": "N=200 was a guess from the analytic bound alone.",
}

SCRIPT = 'a, b, n = open("params.txt").read().split()\nprint(a)\n'

#: What the platform read out of `jobs.json` — the command, the files it staged
#: and the image. None of it comes from the model, which is the whole point of
#: the split: it chooses which runs the method is made of, not what they were.
RUNS = {
    "python-simpson-20260809-120000": distiller.SubmittedRun(
        handle="python-simpson-20260809-120000",
        command="python3 integrate.py",
        uploads=["params.txt", "integrate.py"],
        machine="python",
        container="docker://python:3.11",
    )
}


def _write(payload: dict, workspace, runs=None):
    return distiller.write_draft(
        distiller.parse_answer(json.dumps(payload)),
        workspace,
        owner="devuser",
        runs=RUNS if runs is None else runs,
    )


def _cfg(model: str, base_url: str = "http://127.0.0.1:8001/v1") -> ServerConfig:
    """A deployment, named the way `server_config.yaml` names one."""
    return ServerConfig.model_validate(
        {
            "slapsci_server": {
                "base_url": base_url,
                "api_key": "unused",
                "model": model,
            },
            "chat": {"system_prompt": "t", "max_history_messages": 4},
        }
    )


@pytest.fixture()
def workspace(tmp_path):
    (tmp_path / "params.txt").write_text("0.0 3.0 64\n")
    (tmp_path / "integrate.py").write_text(SCRIPT)
    return tmp_path


# ---------------------------------------------------------------------------
# The config the agent gets
# ---------------------------------------------------------------------------


def test_the_agent_is_held_to_the_schema_and_given_no_tools(tmp_path) -> None:
    """The shape IS the contract now, and there is nothing to call.

    Everything the distiller needs is in the message, so a loop that may not
    converge is replaced by one structured answer.
    """
    generated = distiller.build_config(tmp_path, _cfg("anthropic/claude-test"))
    config = yaml.safe_load(generated.path.read_text())

    agent = config["agents"]["distiller"]
    assert agent["tools"] == {}
    schema = agent["output_schema"]
    # The nesting the whole exercise was about: slots are typed objects in a
    # list, and their kind is an enumeration rather than "a string".
    slot = schema["$defs"]["DraftSlot"]
    assert slot["properties"]["kind"]["enum"] == ["given", "derived", "fixed"]
    assert schema["properties"]["inputs"]["items"]["$ref"].endswith("DraftSlot")


def test_the_config_is_not_the_head_agents(tmp_path) -> None:
    """An `output_schema` binds every answer an agent gives, and the head agent
    has a conversation to hold."""
    generated = distiller.build_config(tmp_path, _cfg("anthropic/m"))

    assert generated.path.name == "distiller.yaml"
    assert list(yaml.safe_load(generated.path.read_text())["agents"]) == ["distiller"]


def test_the_distiller_reaches_the_same_provider_as_the_head_agent(tmp_path) -> None:
    """`provider/model` is read the one way it is read anywhere.

    This hardcoded `anthropic` and passed the configured name whole, so the API
    was asked for a model called `anthropic/claude-sonnet-5`. The turn died at
    the provider, the reply came back empty, nothing parsed — and the review
    screen showed no draft and no reason. Which provider serves an agent is a
    deployment question, answered once.
    """
    direct = yaml.safe_load(
        distiller.build_config(tmp_path, _cfg("anthropic/claude-sonnet-5"))
        .path.read_text()
    )["agents"]["distiller"]

    assert (direct["provider"], direct["model"]) == ("anthropic", "claude-sonnet-5")
    # Talking to the provider directly, slapsci resolves its own credentials —
    # our proxy's URL here would send the call somewhere it does not belong.
    assert "api_url" not in direct

    proxied = yaml.safe_load(
        distiller.build_config(tmp_path, _cfg("claude-sonnet-5")).path.read_text()
    )["agents"]["distiller"]

    # A bare name is the proxy route, and then the endpoint and the key are ours.
    assert (proxied["provider"], proxied["model"]) == ("openai", "claude-sonnet-5")
    assert proxied["api_url"] == "http://127.0.0.1:8001/v1"


# ---------------------------------------------------------------------------
# Reading the answer
# ---------------------------------------------------------------------------


def test_a_bare_json_answer_parses() -> None:
    draft = distiller.parse_answer(json.dumps(ANSWER))
    assert draft.name == "simpson"


def test_an_answer_wrapped_in_prose_still_parses() -> None:
    """agent-slapsci returns validated JSON, but a provider may still fence it
    or say a sentence first. Failing on that would be failing on politeness."""
    draft = distiller.parse_answer(
        "Here is the draft:\n```json\n" + json.dumps(ANSWER) + "\n```\nDone."
    )
    assert draft.name == "simpson"


def test_an_answer_with_no_json_says_what_came_back() -> None:
    with pytest.raises(distiller.NotADraft, match="It began"):
        distiller.parse_answer("I could not work out what this session did.")


# ---------------------------------------------------------------------------
# Writing the draft
# ---------------------------------------------------------------------------


def test_the_draft_becomes_a_method_file_with_its_run_files(workspace) -> None:
    outcome = _write(ANSWER, workspace)

    # The owner is the session's, never the model's: asked for one it wrote a
    # name with no namespace at all, and inventing one signs for somebody.
    assert outcome["qualified"] == "devuser/simpson@0.1.0"
    assert outcome["errors"] == []
    method = load(workspace / "method_draft.md")

    # The front matter carries digests; the bytes live beside it.
    assert set(method.run.files) == {"params.txt", "integrate.py"}
    assert all(d.startswith("sha256:") for d in method.run.files.values())
    beside = workspace / "method_draft"
    assert (beside / "integrate.py").read_text() == SCRIPT
    # And the one declared literal became a slot — the only editing allowed.
    assert (beside / "params.txt").read_text() == "{bounds} 64\n"
    assert "N=200 was a guess" in method.body


def test_a_field_on_the_wrong_kind_is_reported_not_swallowed(workspace) -> None:
    """The flat transfer shape cannot forbid it; only the conversion can — and a
    draft that quietly lost a field says something nobody wrote."""
    payload = {**ANSWER, "inputs": [
        {"name": "machine", "kind": "given", "type": "string", "witness_value": "python"}
    ]}

    outcome = _write(payload, workspace)

    assert any("dropped witness_value" in note for note in outcome["adjusted"])
    assert any("is `derived`, not `given`" in note for note in outcome["adjusted"])


def test_a_literal_that_is_not_in_the_file_is_refused(workspace) -> None:
    """A substitution that silently missed leaves this run's own value frozen
    inside a file claiming to be parameterised."""
    payload = {**ANSWER, "substitutions": [
        {"file": "params.txt", "literal": "9.9 9.9", "slot": "{bounds}"}
    ]}

    with pytest.raises(distiller.NotADraft, match="does not occur"):
        _write(payload, workspace)


def test_a_staged_file_that_is_gone_is_refused(workspace) -> None:
    """The registry says what was staged; the workspace may no longer hold it.

    A method that shipped a file nobody can read would carry a digest of
    nothing, so the draft fails here rather than at its first instantiation.
    """
    gone = {
        "python-simpson-20260809-120000": distiller.SubmittedRun(
            handle="python-simpson-20260809-120000",
            command="python3 integrate.py",
            uploads=["invented.py"],
        )
    }

    with pytest.raises(distiller.NotADraft, match="copied, not retyped"):
        _write(ANSWER, workspace, runs=gone)


def test_a_staged_path_outside_the_workspace_is_refused(workspace) -> None:
    outside = {
        "python-simpson-20260809-120000": distiller.SubmittedRun(
            handle="python-simpson-20260809-120000",
            command="python3 integrate.py",
            uploads=["../../etc/passwd"],
        )
    }

    with pytest.raises(distiller.NotADraft, match="outside the workspace"):
        _write(ANSWER, workspace, runs=outside)


def test_a_handle_from_no_run_of_this_session_is_dropped_loudly(workspace) -> None:
    """It chooses among the handles it was shown; one it invented names no
    command, and a step nobody can run is worse than a step that is missing."""
    payload = {**ANSWER, "run_handles": ["python-simpson-20260809-120000", "invented"]}

    outcome = _write(payload, workspace)

    assert any("is not a run of this session" in n for n in outcome["adjusted"])
    method = load(workspace / "method_draft.md")
    assert [s.command for s in method.run.steps] == ["python3 integrate.py"]


def test_the_command_and_the_container_come_from_the_registry(workspace) -> None:
    """Not from the model. Asked for the command it answered
    `hpc_submit(command=…)` with a `{job_handle}` placeholder naming no slot —
    a transcription of how an agent drives a run, in the field that says what
    the run does."""
    _write(ANSWER, workspace)

    method = load(workspace / "method_draft.md")
    assert [s.command for s in method.run.steps] == ["python3 integrate.py"]
    # The image fixes the code version, which is what the results depend on.
    assert method.container == "docker://python:3.11"
    assert set(method.run.files) == {"params.txt", "integrate.py"}


def test_the_warnings_a_draft_always_has_are_reported_not_fatal(workspace) -> None:
    """No capsule and no validator, by definition. Failing on that would make
    the gesture impossible to complete."""
    outcome = _write(ANSWER, workspace)

    assert outcome["errors"] == []
    assert any("reference.capsule" in w for w in outcome["warnings"])
    assert any("validated_by" in w for w in outcome["warnings"])


# ---------------------------------------------------------------------------
# When it produces nothing
# ---------------------------------------------------------------------------


def test_a_failed_distillation_says_so_on_its_own_stream(tmp_path, monkeypatch) -> None:
    """An answer that is not a draft must reach the person, not just a log.

    It used to be caught, logged, and dropped: the screen came back with no
    draft, no reason, and no way to tell "the model answered badly" from "the
    button does nothing". A model returning an incomplete draft is an ordinary
    outcome of this gesture, so the reason travels on the same stream as the
    answer that caused it — under it, where the two can be read together.
    """
    from fastapi.testclient import TestClient

    from platform_backend.conversation import agent_session

    from platform_backend.capitalisation import methods_api
    from platform_backend.core.llm import get_chat_client
    from platform_backend.main import create_app

    from . import _fake_agent as fake

    monkeypatch.setenv("PLATFORM_WORKSPACE_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("PLATFORM_PREFERENCES_ROOT", str(tmp_path / "prefs"))

    async def _controller(key, config):
        controller = fake.FakeController([fake.turn_ended("Voici la méthode !")])
        controller.clear = lambda: None
        return controller

    monkeypatch.setattr(agent_session, "controller_for", _controller)
    monkeypatch.setattr(methods_api.agent_session, "controller_for", _controller)

    app = create_app()
    app.dependency_overrides[get_chat_client] = _fake_client
    client = TestClient(app)
    auth = {"Authorization": f"Bearer {client.get('/auth/dev-token').json()['token']}"}

    body = client.post("/methods/promotion/distil", headers=auth, json={}).text
    frames = [
        json.loads(line[len("data: ") :])
        for line in body.splitlines()
        if line.startswith("data: ")
    ]

    failed = [f for f in frames if f.get("type") == "error"]
    assert len(failed) == 1
    assert "No draft was written" in failed[0]["error"]
    assert "no JSON object in the answer" in failed[0]["error"]
    # And nothing was left behind that a later screen would read as a draft.
    assert not (tmp_path / "workspace" / "devuser" / "method_draft.md").exists()
