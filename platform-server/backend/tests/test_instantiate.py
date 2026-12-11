"""Running a method for a new case, through the routes.

Two things are under test. That a method with no `derived` slot runs with **no
model anywhere** — that is the deterministic path, and it is what makes a run
citable without an LLM in it. And that a method with one refuses to run until
somebody has decided, rather than carrying a witness forward: the value the
originating run used followed *its* case, and reusing it for another produces a
number rather than an error.
"""

from __future__ import annotations

import os

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from platform_backend.execution import runs
from platform_backend.core.llm import get_chat_client
from platform_backend.main import create_app

from .test_auth_mock import _env, _fake_client  # noqa: F401  — tmp roots

DETERMINISTIC = """---
id: devuser/line-count
version: 1.0.0
title: Count the lines of a file
requires: [remote_execution]
inputs:
  text:
    kind: given
    type: string
  interpreter:
    kind: fixed
    value: /bin/sh
    why: every image this runs on has one
checks:
  post: [the count is positive]
reference:
  case: three lines
run:
  files:
    data.txt: __DATA__
    count.sh: __COUNT__
  steps:
    - name: count
      command: "{interpreter} count.sh"
      outputs: [result.txt]
---

## Steps

1. Count.
"""

WITH_DERIVED = DETERMINISTIC.replace(
    """  interpreter:
    kind: fixed
    value: /bin/sh
    why: every image this runs on has one""",
    """  interpreter:
    kind: derived
    owner: remote_execution
    rule: the image may not expose a shell at the usual path; ask for the real one
    witness: {value: /bin/sh, for: the alpine image}""",
).replace("id: devuser/line-count", "id: devuser/line-count-derived")


#: The run files live beside the method, and the front matter carries their
#: digests — never their content: fifty lines of script inside a front matter
#: would cost the format the one property it is built on.
DATA = "{text}"
COUNT = "wc -l < data.txt > result.txt\n"


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _publish(library: Path, name: str, source: str) -> None:
    body = source.replace("__DATA__", _digest(DATA)).replace("__COUNT__", _digest(COUNT))
    (library / f"{name}.md").write_text(body)
    beside = library / name
    beside.mkdir(exist_ok=True)
    (beside / "data.txt").write_text(DATA)
    (beside / "count.sh").write_text(COUNT)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HPC_REMOTE_HOME", str(tmp_path / "hpc_home"))
    monkeypatch.setenv("PLATFORM_METHODS_ROOT", str(tmp_path / "library"))
    monkeypatch.setenv("PLATFORM_WORKSPACE_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("PLATFORM_CAPSULE_ROOT", str(tmp_path / "capsules"))
    monkeypatch.setenv("PLATFORM_OBJECT_ROOT", str(tmp_path / "objects"))
    monkeypatch.setenv(
        "PLATFORM_PACKS_ROOT", os.environ["PLATFORM_PACKS_ROOT"]
    )
    library = tmp_path / "library"
    library.mkdir(parents=True, exist_ok=True)
    _publish(library, "devuser__line-count-1.0.0", DETERMINISTIC)
    _publish(library, "devuser__line-count-derived-1.0.0", WITH_DERIVED)

    app = create_app()
    app.dependency_overrides[get_chat_client] = _fake_client
    return TestClient(app)


@pytest.fixture()
def auth(client):
    return {"Authorization": f"Bearer {client.get('/auth/dev-token').json()['token']}"}


@pytest.fixture()
def machine(tmp_path, monkeypatch):
    hpc = runs.hpc_remote_module()
    assert hpc is not None
    monkeypatch.chdir(tmp_path)
    remote = tmp_path / "remote"
    remote.mkdir(exist_ok=True)
    assert not hpc.hpc_add_machine(
        "local", host="localhost", workdir=str(remote)
    ).startswith("ERROR")
    return hpc


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------


def test_a_deterministic_method_plans_settled(client, auth) -> None:
    """Nothing to re-decide, so nothing to ask: this runs with no model."""
    body = client.post(
        "/methods/devuser/line-count/plan",
        headers=auth,
        json={"given": {"text": "a\nb\nc"}},
    ).json()

    assert body["deterministic"] is True
    assert body["unsettled"] == [] and body["needs_a_pack"] == []
    assert body["slots"]["interpreter"]["how"] == "carried"
    assert body["slots"]["text"]["how"] == "typed"
    assert [s["command"] for s in body["rendered"]["steps"]] == ["/bin/sh count.sh"]
    assert body["rendered"]["files"]["data.txt"] == "a\nb\nc"


def test_a_derived_slot_holds_the_plan_open(client, auth) -> None:
    """And says who has to decide it, with the rule and the witness shown —
    beside the field, never in it."""
    body = client.post(
        "/methods/devuser/line-count-derived/plan",
        headers=auth,
        json={"given": {"text": "a\nb"}},
    ).json()

    assert body["deterministic"] is False
    assert body["needs_a_pack"] == ["interpreter"]
    assert body["rendered"] is None
    slot = body["slots"]["interpreter"]
    assert slot["witness"]["value"] == "/bin/sh"
    assert "ask for the real one" in slot["rule"]


def test_a_decision_settles_it_and_is_attributed(client, auth) -> None:
    body = client.post(
        "/methods/devuser/line-count-derived/plan",
        headers=auth,
        json={
            "given": {"text": "a"},
            "decided": {"interpreter": ["/usr/bin/bash", "the image ships bash only"]},
        },
    ).json()

    assert body["unsettled"] == []
    assert body["slots"]["interpreter"]["how"] == "pack:remote_execution"
    assert body["slots"]["interpreter"]["because"] == "the image ships bash only"
    assert [s["command"] for s in body["rendered"]["steps"]] == ["/usr/bin/bash count.sh"]


def test_the_reference_case_is_offered_and_makes_the_witness_valid(
    client, auth, tmp_path
) -> None:
    """What the establishing run was given travels, and it is what witnesses
    are compared against.

    Without it every witness is stale by construction — which was the state of
    every method the capitalisation gesture produced, since a run done by hand
    in a conversation leaves no instantiation record to compare with.
    """
    _publish(
        tmp_path / "library",
        "devuser__referenced-1.0.0",
        WITH_DERIVED.replace(
            "id: devuser/line-count-derived", "id: devuser/referenced"
        ).replace("  case: three lines", "  case: three lines\n  given: {text: alpha}"),
    )

    same = client.post(
        "/methods/devuser/referenced/plan",
        headers=auth,
        json={"given": {"text": "alpha"}},
    ).json()

    assert same["reference_given"] == {"text": "alpha"}
    assert same["slots"]["text"]["reference"] == "alpha"
    assert same["moved"] == []
    # The reference case, re-run: the witness holds and no pack is needed.
    assert same["unsettled"] == []
    assert same["slots"]["interpreter"]["how"] == "witness"
    assert same["slots"]["interpreter"]["value"] == "/bin/sh"

    moved = client.post(
        "/methods/devuser/referenced/plan",
        headers=auth,
        json={"given": {"text": "beta"}},
    ).json()

    # Another case: the witness is dropped and the slot needs a decision. That
    # is the physics, not a policy.
    assert moved["moved"] == ["text"]
    assert moved["needs_a_pack"] == ["interpreter"]
    assert moved["slots"]["text"]["reference"] == "alpha"


def test_the_capsule_outranks_the_methods_own_record(
    client, auth, machine, tmp_path
) -> None:
    """A measurement beats a model's reading of a transcript.

    `reference.given` is what the distiller understood the run to have been
    given; the capsule's `extra.instantiation` is what the platform actually
    resolved and submitted. When both are there, the second is the one that
    happened.
    """
    submitted = client.post(
        "/methods/devuser/line-count/instantiate",
        headers=auth,
        json={"given": {"text": "measured"}, "machine": "local", "name": "ref"},
    ).json()
    assert not machine.hpc_wait(submitted["handle"], timeout=30).startswith("ERROR")
    frozen = client.post(
        "/capsules", headers=auth, json={"handle": submitted["handle"]}
    ).json()

    _publish(
        tmp_path / "library",
        "devuser__two-sources-1.0.0",
        DETERMINISTIC.replace(
            "id: devuser/line-count", "id: devuser/two-sources"
        ).replace(
            "  case: three lines",
            f"  case: three lines\n"
            f"  capsule: {frozen['capsule_id']}\n"
            f"  given: {{text: what-the-model-read}}",
        ),
    )

    body = client.post("/methods/devuser/two-sources/plan", headers=auth, json={}).json()

    assert body["reference_given"] == {"text": "measured"}


def test_an_unknown_method_is_a_404(client, auth) -> None:
    assert (
        client.post("/methods/devuser/nothing/plan", headers=auth, json={}).status_code
        == 404
    )


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def test_a_deterministic_method_runs_with_no_model(client, auth, machine, tmp_path) -> None:
    """Submitted, executed, and the result is what the method promised.

    No agent, no delegation, no prompt anywhere in this path — the values came
    from the person and from the file.
    """
    body = client.post(
        "/methods/devuser/line-count/instantiate",
        headers=auth,
        json={"given": {"text": "a\nb\nc\nd"}, "machine": "local", "name": "det"},
    ).json()

    handle = body["handle"]
    assert handle
    assert body["how"] == {"text": "typed", "interpreter": "carried"}
    assert not machine.hpc_wait(handle, timeout=30).startswith("ERROR")

    frozen = client.post("/capsules", headers=auth, json={"handle": handle}).json()
    capsule = client.get(f"/capsules/{frozen['capsule_id']}", headers=auth).json()

    # The result the method said it would produce.
    results = {Path(e["path"]).name for e in capsule["results"]}
    assert "result.txt" in results
    # And the capsule says how each value was decided — a truth run.
    record = capsule["extra"]["instantiation"]
    assert record["deterministic"] is True
    assert record["how"]["interpreter"] == "carried"


def test_an_open_slot_refuses_to_run(client, auth, machine) -> None:
    """Rather than carrying a witness forward. The value the originating run
    used followed its own case."""
    resp = client.post(
        "/methods/devuser/line-count-derived/instantiate",
        headers=auth,
        json={"given": {"text": "a"}, "machine": "local"},
    )

    assert resp.status_code == 400
    assert resp.json()["detail"]["needs_a_pack"] == ["interpreter"]


def test_a_pack_decision_is_recorded_as_such(client, auth, machine) -> None:
    """Not a truth run: a model was in the loop, and the capsule says so."""
    body = client.post(
        "/methods/devuser/line-count-derived/instantiate",
        headers=auth,
        json={
            "given": {"text": "a\nb"},
            "decided": {"interpreter": ["/bin/sh", "the image is alpine"]},
            "machine": "local",
            "name": "assisted",
        },
    ).json()

    assert body["how"]["interpreter"] == "pack:remote_execution"
    assert not machine.hpc_wait(body["handle"], timeout=30).startswith("ERROR")

    frozen = client.post("/capsules", headers=auth, json={"handle": body["handle"]}).json()
    capsule = client.get(f"/capsules/{frozen['capsule_id']}", headers=auth).json()
    assert capsule["extra"]["instantiation"]["deterministic"] is False


def test_steps_in_different_containers_are_refused_rather_than_half_run(
    client, auth, machine, tmp_path
) -> None:
    """Chaining across containers means waiting for one job and submitting the
    next elsewhere. That is orchestration, it belongs in a background task, and
    a request that tried it would hold a worker for the length of a calculation.
    Submitting only the first step and calling it done would be worse.
    """
    library = tmp_path / "library"
    _publish(
        library,
        "devuser__two-images-1.0.0",
        DETERMINISTIC.replace("id: devuser/line-count", "id: devuser/two-images").replace(
            """    - name: count
      command: "{interpreter} count.sh"
      outputs: [result.txt]""",
            """    - name: count
      container: alpine@sha256:aaa
      command: "{interpreter} count.sh"
      outputs: [result.txt]
    - name: plot
      container: paraview@sha256:bbb
      command: "pvpython plot.py"
      outputs: [figure.png]""",
        ),
    )

    resp = client.post(
        "/methods/devuser/two-images/instantiate",
        headers=auth,
        json={"given": {"text": "a"}, "machine": "local"},
    )

    assert resp.status_code == 501
    assert "not orchestrated yet" in resp.json()["detail"]
    assert "Nothing was submitted" in resp.json()["detail"]


def test_a_method_without_a_run_block_is_refused(client, auth, tmp_path) -> None:
    """It is documentation, and saying so beats failing obscurely."""
    library = tmp_path / "library"
    _publish(
        library,
        "devuser__prose-1.0.0",
        DETERMINISTIC.replace("id: devuser/line-count", "id: devuser/prose").replace(
            "run:", "extra:\n  disabled:"
        ),
    )

    resp = client.post(
        "/methods/devuser/prose/instantiate", headers=auth, json={"given": {"text": "a"}}
    )
    assert resp.status_code == 400
    assert "documentation" in resp.json()["detail"]


def test_a_rendered_filename_cannot_choose_where_it_writes(
    client, auth, machine, tmp_path
) -> None:
    """A file name in a `run:` block is content once a slot expands into it."""
    library = tmp_path / "library"
    _publish(
        library,
        "devuser__escape-1.0.0",
        DETERMINISTIC.replace("id: devuser/line-count", "id: devuser/escape").replace(
            "    data.txt: __DATA__", '    "../../escaped.txt": __DATA__'
        ),
    )
    # The template lives under the name the front matter gives it.
    (library / "devuser__escape-1.0.0" / "escaped.txt").write_text(DATA)

    body = client.post(
        "/methods/devuser/escape/instantiate",
        headers=auth,
        json={"given": {"text": "x"}, "machine": "local"},
    ).json()

    staged = Path(body["staged"])
    assert (staged / "escaped.txt").is_file()
    assert not (staged.parent.parent / "escaped.txt").exists()
