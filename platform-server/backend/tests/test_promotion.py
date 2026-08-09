"""Promoting a run into a method: the draft, the review, the write.

The tests that carry this file are the refusals. A draft is written by an agent
distilling its own trace, and an agent will promote an accident into a
prescription with enthusiasm — so what the library accepts is the whole guard.
Warnings must pass (a draft has no capsule and no validator yet, by definition)
and errors must not (a `derived` slot naming a pack that will not be attached is
a number nobody will re-decide).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from methods.model import load, parse

from platform_backend import promotion
from platform_backend.llm import get_chat_client
from platform_backend.main import create_app

from .test_auth_mock import _env, _fake_client  # noqa: F401  — tmp roots

DRAFT = """---
id: yopla/converged-total-energy-qe
version: 1.0.0
title: Converged total energy with Quantum ESPRESSO
requires: [quantum_espresso]
inputs:
  system:
    kind: given
    type: structure
  ecutwfc:
    kind: derived
    owner: quantum_espresso
    rule: 8-12x the cutoff the pseudopotential suggests
    witness: {value: 60, unit: Ry, for: hydrogen}
checks:
  post: [the total energy is negative]
reference:
  case: H2
validated_by: null
validated_on: null
---

## Steps

1. Write the deck.

## What did not work

- A cutoff of 30 Ry left the energy drifting by 5 meV.
"""


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PLATFORM_METHODS_ROOT", str(tmp_path / "library"))
    monkeypatch.setenv("PLATFORM_WORKSPACE_ROOT", str(tmp_path / "workspace"))
    app = create_app()
    app.dependency_overrides[get_chat_client] = _fake_client
    return TestClient(app)


@pytest.fixture()
def auth(client):
    return {"Authorization": f"Bearer {client.get('/auth/dev-token').json()['token']}"}


def _write_draft(tmp_path: Path, content: str = DRAFT) -> Path:
    workspace = tmp_path / "workspace" / "devuser"
    workspace.mkdir(parents=True, exist_ok=True)
    path = workspace / promotion.DRAFT_NAME
    path.write_text(content)
    return path


# ---------------------------------------------------------------------------
# The gesture
# ---------------------------------------------------------------------------


def test_the_prompt_is_served_not_written_in_the_frontend(client) -> None:
    """It will be corrected as we learn what a good draft looks like, and a
    prompt living in TSX is a prompt nobody versions."""
    body = client.get("/methods/promotion/prompt").json()

    assert body["draft_name"] == promotion.DRAFT_NAME
    # The three instructions the draft's quality actually depends on.
    assert "given" in body["prompt"] and "derived" in body["prompt"]
    assert "accident" in body["prompt"]
    # And it asks for the typed tool rather than for a hand-written file: the
    # schema belongs in a signature, not in something a model reproduces.
    assert "propose_method" in body["prompt"]


def test_the_session_is_rebuilt_from_provenance_not_from_the_conversation(
    client, auth, tmp_path
) -> None:
    """What the object store was for.

    The distiller reads the session reconstructed from records and bytes, so the
    live conversation is never handed to it — which is what used to pollute the
    context with machinery and re-send it on every later turn.
    """
    from provenance import ObjectStore

    client.post(
        "/chat", headers=auth, json={"message": "calcule l'intégrale de Simpson"}
    )

    digest = promotion.session_digest(
        tmp_path / "provenance",
        tmp_path / "objects",
        "devuser",
        "sess-devuser-0001",
    )

    assert "calcule l'intégrale de Simpson" in digest
    assert "**Assistant:**" in digest
    # And it resolves through the store rather than re-reading the YAML's hashes.
    assert len(ObjectStore(tmp_path / "objects" / "devuser")) >= 2


def test_the_library_root_follows_the_packs_root(tmp_path, monkeypatch) -> None:
    """One library, not two — and by construction rather than by convention.

    Measured, and it split the system in half: the backend runs from
    `platform-server/backend`, so a cwd-relative default published into a
    directory there while every agent read `<repo>/method_library` through
    `METHODS_ROOT: "{here}/../../method_library"`. The review screen showed a
    method `find_method` could not see. `<packs_root>/../method_library` is
    literally the packs' own expression.
    """
    from platform_backend.config import Settings

    monkeypatch.delenv("PLATFORM_METHODS_ROOT", raising=False)
    settings = Settings(packs_root=tmp_path / "somewhere" / "packs")

    assert settings.methods_root == tmp_path / "somewhere" / "method_library"

    # And an explicit value still wins, for a deployment that puts it elsewhere.
    monkeypatch.setenv("PLATFORM_METHODS_ROOT", str(tmp_path / "elsewhere"))
    assert Settings(packs_root=tmp_path / "packs").methods_root == tmp_path / "elsewhere"


def test_a_session_with_nothing_recorded_says_so(tmp_path) -> None:
    """Rather than an empty string a distiller would read as an empty session."""
    digest = promotion.session_digest(
        tmp_path / "nowhere", tmp_path / "objects", "devuser", "sess-1"
    )
    assert "nothing to distil" in digest


def test_only_the_staged_files_reach_the_distiller(tmp_path) -> None:
    """A workspace is a desk, not a run.

    Listing it shipped two empty notebooks and an unrelated fractal script into
    the distiller's context and left it to work out which files the calculation
    had used. What the run was GIVEN is what `hpc_submit` staged, and only the
    tool that staged it knows.
    """
    (tmp_path / "params.txt").write_text("0.0 3.0 64\n")
    (tmp_path / "integrate.py").write_text("print(1)\n")
    (tmp_path / "Untitled.ipynb").write_text('{"cells": []}\n')
    (tmp_path / "fractal.py").write_text("import numpy\n")

    shown = promotion.run_inputs(
        tmp_path,
        ["params.txt", str(tmp_path / "integrate.py"), "params.txt"],
    )

    assert "params.txt" in shown and "integrate.py" in shown
    assert "Untitled.ipynb" not in shown and "fractal.py" not in shown
    # Named twice — staged by two runs of the session — and shown once.
    assert shown.count("### params.txt") == 1


def test_a_run_that_staged_nothing_offers_nothing(tmp_path) -> None:
    """Rather than falling back to the workspace: a list to guess from is worse
    than no list, because a guess reaches the method as a run file."""
    (tmp_path / "fractal.py").write_text("import numpy\n")

    assert promotion.run_inputs(tmp_path, []) == ""


def test_a_staged_path_outside_the_workspace_is_not_read(tmp_path) -> None:
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("nope\n")
    workspace = tmp_path / "ws"
    workspace.mkdir()

    assert promotion.run_inputs(workspace, ["../secret.txt"]) == ""


def test_no_draft_yet_is_a_state_not_an_error(client, auth) -> None:
    """The client polls this while the agent is still writing."""
    body = client.get("/methods/promotion/draft", headers=auth).json()

    assert body["found"] is False


def test_the_draft_comes_back_reviewed(client, auth, tmp_path) -> None:
    _write_draft(tmp_path)

    body = client.get("/methods/promotion/draft", headers=auth).json()

    assert body["found"] is True
    assert body["content"] == DRAFT
    assert body["qualified"] == "yopla/converged-total-energy-qe@1.0.0"
    assert body["slots"]["ecutwfc"]["kind"] == "derived"
    # A draft has no capsule and no validator. Warnings, not errors.
    levels = {p["level"] for p in body["problems"]}
    assert levels == {"warning"}


def test_a_malformed_draft_is_shown_rather_than_500(client, auth, tmp_path) -> None:
    """The screen exists to show what is wrong; a 500 leaves nothing to correct."""
    _write_draft(tmp_path, "# just some notes\n")

    body = client.get("/methods/promotion/draft", headers=auth).json()

    assert body["found"] is True
    assert body["parsed"] is False
    assert "front matter" in body["reason"]


# ---------------------------------------------------------------------------
# What the library accepts
# ---------------------------------------------------------------------------


def test_a_draft_with_warnings_is_promoted(client, auth, tmp_path) -> None:
    """A draft is unvalidated and capsule-less by definition. Failing on that
    would make the gesture impossible to complete."""
    resp = client.post(
        "/methods/promotion/promote", headers=auth, json={"content": DRAFT}
    )

    assert resp.status_code == 200, resp.text
    written = Path(resp.json()["path"])
    assert written.name == "yopla__converged-total-energy-qe-1.0.0.md"
    assert written.is_file()


def test_the_validator_is_stamped_from_the_session_not_the_draft(
    client, auth, tmp_path
) -> None:
    """A draft that named its own validator would be signing for somebody."""
    forged = DRAFT.replace("validated_by: null", "validated_by: someone-else")
    resp = client.post(
        "/methods/promotion/promote", headers=auth, json={"content": forged}
    )
    assert resp.status_code == 200, resp.text

    promoted = load(Path(resp.json()["path"]))
    assert promoted.validated_by == "devuser"
    assert promoted.validated_on is not None


def test_a_draft_with_errors_is_refused_with_its_reasons(client, auth) -> None:
    """A derived slot naming a pack that will not be attached is a number
    nobody will re-decide, and it must not reach the library."""
    broken = DRAFT.replace("requires: [quantum_espresso]", "requires: []")

    resp = client.post(
        "/methods/promotion/promote", headers=auth, json={"content": broken}
    )

    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert any(p["where"] == "inputs.ecutwfc" for p in detail["problems"])


def test_a_method_naming_a_pack_nobody_has_is_refused(client, auth) -> None:
    """Saying so now is cheaper than finding out three steps into a run."""
    unknown = DRAFT.replace("quantum_espresso", "vasp")

    resp = client.post(
        "/methods/promotion/promote", headers=auth, json={"content": unknown}
    )

    assert resp.status_code == 400
    assert "not installed" in resp.json()["detail"]["message"]


def test_a_version_is_never_replaced_silently(client, auth) -> None:
    """A method that changed under a version somebody cited is the failure
    versions exist to prevent."""
    assert client.post(
        "/methods/promotion/promote", headers=auth, json={"content": DRAFT}
    ).status_code == 200

    again = client.post(
        "/methods/promotion/promote", headers=auth, json={"content": DRAFT}
    )
    assert again.status_code == 400
    assert "already exists" in again.json()["detail"]["message"]

    forced = client.post(
        "/methods/promotion/promote",
        headers=auth,
        json={"content": DRAFT, "overwrite": True},
    )
    assert forced.status_code == 200


def test_the_body_survives_promotion(client, auth) -> None:
    """The prose is what a person corrected. Reflowing it is how a format stops
    being edited."""
    resp = client.post(
        "/methods/promotion/promote", headers=auth, json={"content": DRAFT}
    )

    promoted = load(Path(resp.json()["path"]))
    assert promoted.body == parse(DRAFT).body
    assert "5 meV" in promoted.body


# ---------------------------------------------------------------------------
# Reading the library
# ---------------------------------------------------------------------------


def test_an_existing_method_is_surfaced_before_a_blank_file(
    client, auth, tmp_path
) -> None:
    """The review screen must show what already covers the ground. The most
    frequent correct outcome of "save this method" is not creating one."""
    client.post("/methods/promotion/promote", headers=auth, json={"content": DRAFT})
    _write_draft(tmp_path, DRAFT.replace("version: 1.0.0", "version: 1.1.0"))

    body = client.get("/methods/promotion/draft", headers=auth).json()

    assert body["already_exists"] is True
    assert body["existing_versions"] == ["1.0.0"]
    assert body["neighbours"] and body["neighbours"][0]["qualified"].startswith(
        "yopla/converged-total-energy-qe"
    )


def test_the_library_lists_and_filters(client, auth) -> None:
    client.post("/methods/promotion/promote", headers=auth, json={"content": DRAFT})

    everything = client.get("/methods").json()
    assert [m["qualified"] for m in everything["methods"]] == [
        "yopla/converged-total-energy-qe@1.0.0"
    ]
    assert everything["methods"][0]["slots"]["ecutwfc"] == "derived"

    assert client.get("/methods", params={"q": "abinit"}).json()["methods"] == []
    assert client.get("/methods", params={"q": "energy"}).json()["methods"]


def test_reading_one_returns_the_file_verbatim(client, auth) -> None:
    client.post("/methods/promotion/promote", headers=auth, json={"content": DRAFT})

    body = client.get("/methods/yopla/converged-total-energy-qe").json()
    assert body["qualified"] == "yopla/converged-total-energy-qe@1.0.0"
    assert "5 meV" in body["content"]


def test_reading_an_unknown_method_is_a_404_not_a_path(client) -> None:
    """The id is resolved through the library and never joined to a path."""
    assert client.get("/methods/yopla/nothing-here").status_code == 404
    assert client.get("/methods/../../etc/passwd").status_code in (404, 400)
