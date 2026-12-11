"""Freezing a run, and the acceptance made callable.

Until this router existed a capsule was built by calling a function, so nobody
built one — and the promotion gesture had nothing to bind to. These tests go
through `hpc_submit` against a localhost machine, so the run directory is the one
`hpc_fetch` actually retrieved, and then replay the capsule with an empty `$HOME`
through the route.

The assertion that carries the file is the last one: a job reaching into `$HOME`
for a file the capsule never carried replays with **returncode 0** and is caught
only by the per-result comparison.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from platform_backend.capitalisation import capsules

from platform_backend.execution import runs
from platform_backend.core.llm import get_chat_client
from platform_backend.main import create_app

from .test_auth_mock import _env, _fake_client  # noqa: F401  — tmp roots


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("HPC_REMOTE_HOME", str(tmp_path / "hpc_home"))
    monkeypatch.setenv("PLATFORM_CAPSULE_ROOT", str(tmp_path / "capsules"))
    monkeypatch.setenv("PLATFORM_WORKSPACE_ROOT", str(tmp_path / "workspace"))
    monkeypatch.setenv("PLATFORM_OBJECT_ROOT", str(tmp_path / "objects"))
    # Pinned explicitly: `methods_root` now DERIVES from `packs_root`, and this
    # fixture points that at the real repository — so without this the test
    # publishes into the actual library. Deriving one root from another means
    # pinning one no longer isolates the other.
    monkeypatch.setenv("PLATFORM_METHODS_ROOT", str(tmp_path / "library"))
    # Absolute, because `machine` below chdirs and `packs_root` defaults to the
    # relative `./packs`. Same trap as `hpc_remote_module`, met a third time.
    monkeypatch.setenv(
        "PLATFORM_PACKS_ROOT", os.environ["PLATFORM_PACKS_ROOT"]
    )
    app = create_app()
    app.dependency_overrides[get_chat_client] = _fake_client
    return TestClient(app)


@pytest.fixture()
def auth(client):
    return {"Authorization": f"Bearer {client.get('/auth/dev-token').json()['token']}"}


@pytest.fixture()
def machine(tmp_path, monkeypatch):
    """A localhost machine, with a deck to stage in."""
    hpc = runs.hpc_remote_module()
    assert hpc is not None
    monkeypatch.chdir(tmp_path)
    remote = tmp_path / "remote"
    remote.mkdir(exist_ok=True)
    assert not hpc.hpc_add_machine(
        "local", host="localhost", workdir=str(remote)
    ).startswith("ERROR")
    deck = tmp_path / "pw.in"
    deck.write_text("&control\n  calculation = 'scf'\n/\n")
    return hpc, deck


def _run(hpc, deck, command: str, name="probe") -> str:
    out = hpc.hpc_submit(command, machine="local", name=name, upload=[str(deck)])
    assert not out.startswith("ERROR"), out
    handle = next(
        line.split(":", 1)[1].strip() for line in out.splitlines() if "handle" in line
    )
    assert not hpc.hpc_wait(handle, timeout=30).startswith("ERROR")
    return handle


def test_an_unknown_handle_freezes_nothing(client, auth) -> None:
    resp = client.post("/capsules", headers=auth, json={"handle": "never-submitted"})

    assert resp.status_code == 502
    assert "citation of nothing" in resp.json()["detail"]


def test_freezing_a_real_run_produces_a_capsule(client, auth, machine) -> None:
    hpc, deck = machine
    handle = _run(hpc, deck, "wc -l < pw.in > energy.out")

    body = client.post("/capsules", headers=auth, json={"handle": handle}).json()

    assert body["created"] is True
    directory = Path(body["path"])
    assert (directory / "manifest.yaml").is_file()
    assert (directory / "replay" / "job.sh").is_file()
    assert (directory / "replay" / "inputs" / "pw.in").is_file()
    # pw.in was staged in; energy.out came out of the run.
    assert (directory / "results" / "energy.out").is_file()


def test_freezing_twice_returns_the_same_capsule(client, auth, machine) -> None:
    """Two capsules of one run are two citations of one thing, and the day
    somebody compares them the difference will be a timestamp."""
    hpc, deck = machine
    handle = _run(hpc, deck, "true")

    first = client.post("/capsules", headers=auth, json={"handle": handle}).json()
    second = client.post("/capsules", headers=auth, json={"handle": handle}).json()

    assert first["created"] is True
    assert second["created"] is False
    assert second["capsule_id"] == first["capsule_id"]


def test_the_listing_carries_what_a_capsule_admits_to(client, auth, machine) -> None:
    """A list of names alone would let someone pick the capsule that does not
    carry its pseudopotentials without ever seeing that it says so."""
    hpc, deck = machine
    _run(hpc, deck, "true")
    handle = _run(hpc, deck, "true", name="second")
    client.post("/capsules", headers=auth, json={"handle": handle})

    body = client.get("/capsules", headers=auth).json()

    assert len(body["capsules"]) == 1
    entry = body["capsules"][0]
    assert entry["job_handle"] == handle
    assert "replayable" in entry and "external_references" in entry


def test_the_jobs_listing_says_what_is_already_frozen(client, auth, machine) -> None:
    """The review screen offers `Geler` per job, so it must know which ones are
    done — otherwise it invites a click that returns the same capsule."""
    hpc, deck = machine
    frozen = _run(hpc, deck, "true", name="done")
    pending = _run(hpc, deck, "true", name="pending")
    client.post("/capsules", headers=auth, json={"handle": frozen})

    jobs = {j["handle"]: j for j in client.get("/capsules/jobs", headers=auth).json()["jobs"]}

    assert jobs[frozen]["frozen"] is True
    assert jobs[pending]["frozen"] is False
    assert jobs[pending]["machine"] == "local"


def test_a_job_is_marked_as_belonging_to_this_session_or_not(
    client, auth, machine
) -> None:
    """The capsule must be the run that ESTABLISHED the method.

    Freezing one afterwards is not the same thing: it may come from another
    session, after something changed, and the method would point at a run that
    did not produce it. So the review offers this session's runs, and the link
    is drawn from provenance rather than left to whoever is clicking.
    """
    hpc, deck = machine
    handle = _run(hpc, deck, "true", name="elsewhere")

    # No provenance record ties this handle to any session — it was submitted
    # here rather than through a turn — so nothing may claim it.
    jobs = client.get(
        "/capsules/jobs", headers=auth, params={"session_id": "sess-devuser-0001"}
    ).json()["jobs"]

    assert {j["handle"] for j in jobs} == {handle}
    assert jobs[0]["this_session"] is False

    # And with no session named, the question is not asked at all.
    loose = client.get("/capsules/jobs", headers=auth).json()["jobs"]
    assert loose[0]["this_session"] is False


def test_jobs_is_not_read_as_a_capsule_id(client, auth) -> None:
    """FastAPI matches in declaration order, so `/jobs` has to come first."""
    assert client.get("/capsules/jobs", headers=auth).status_code == 200


def test_a_capsule_id_is_named_never_pathed(client, auth) -> None:
    for wanted in ("../../etc", "..", "/etc/passwd"):
        assert client.get(f"/capsules/{wanted}", headers=auth).status_code in (400, 404)


# ---------------------------------------------------------------------------
# The acceptance, through the route
# ---------------------------------------------------------------------------


def test_a_self_contained_run_replays(client, auth, machine) -> None:
    hpc, deck = machine
    handle = _run(hpc, deck, "wc -l < pw.in > energy.out")
    capsule_id = client.post("/capsules", headers=auth, json={"handle": handle}).json()[
        "capsule_id"
    ]

    body = client.post(f"/capsules/{capsule_id}/replay", headers=auth).json()

    assert body["integrity"] == []
    assert body["reproduced"] is True, body["report"]
    statuses = {c["path"].split("/")[-1]: c["status"] for c in body["comparisons"]}
    assert statuses["energy.out"] == "match"


def test_a_run_reaching_into_home_exits_zero_and_is_caught_anyway(
    client, auth, machine, tmp_path, monkeypatch
) -> None:
    """The assertion this whole file exists for.

    The job reads a file from the author's `$HOME` that the capsule never
    carries. The wrapper runs the command in a subshell and records its status
    in `exit_code`, so the replay **succeeds** — returncode 0 — while the
    calculation failed. Only re-hashing the recorded results tells them apart.
    """
    hpc, deck = machine
    author_home = tmp_path / "author_home"
    (author_home / "pseudo").mkdir(parents=True)
    (author_home / "pseudo" / "H.UPF").write_text("<UPF>the real thing</UPF>")
    monkeypatch.setenv("HOME", str(author_home))

    handle = _run(hpc, deck, 'cat "$HOME/pseudo/H.UPF" > energy.out', name="trapped")
    frozen = client.post("/capsules", headers=auth, json={"handle": handle}).json()

    # Caught at build time too: apptainer auto-mounts $HOME, so a script reading
    # through it works on the machine that wrote it and nowhere else.
    assert any("home directory" in note for note in frozen["notes"])
    assert frozen["replayable"] is False

    body = client.post(f"/capsules/{frozen['capsule_id']}/replay", headers=auth).json()

    assert body["returncode"] == 0, "the wrapper succeeds; that is the point"
    assert body["reproduced"] is False
    statuses = {c["path"].split("/")[-1]: c["status"] for c in body["comparisons"]}
    assert statuses["energy.out"] == "differ"


def test_declaring_the_missing_file_makes_the_capsule_complete(
    client, auth, machine, tmp_path
) -> None:
    """Declared, never inferred — and it is the caller who knows."""
    hpc, deck = machine
    upf = tmp_path / "H.UPF"
    upf.write_text("<UPF>fake</UPF>")
    handle = _run(hpc, deck, "cat H.UPF > energy.out", name="declared")

    body = client.post(
        "/capsules",
        headers=auth,
        json={"handle": handle, "extra_inputs": [str(upf)]},
    ).json()

    assert body["external_references"] == []
    capsule = client.get(f"/capsules/{body['capsule_id']}", headers=auth).json()
    assert any(e["path"].endswith("H.UPF") for e in capsule["inputs"])


# ---------------------------------------------------------------------------
# The binding the gesture was missing
# ---------------------------------------------------------------------------


DRAFT = """---
id: yopla/line-count
version: 1.0.0
title: Count the lines of a deck
requires: [quantum_espresso]
inputs:
  system:
    kind: given
    type: structure
checks:
  post: [the count is positive]
run:
  steps:
    - command: "wc -l < pw.in"
      outputs: [energy.out]
reference:
  case: H2
---

## Steps

1. wc -l
"""


def test_the_method_carries_what_actually_ran(client, auth, machine, tmp_path) -> None:
    """The run files come from the CAPSULE, not from the workspace.

    After a freeze, `replay/inputs/` holds the exact bytes that ran. The
    workspace may have moved on — an agent rewriting a script between two
    attempts is the normal case — so taking the selection from the capsule is
    what makes a method carry what produced its reference result.
    """
    from methods.model import load

    hpc, deck = machine
    handle = _run(hpc, deck, "wc -l < pw.in > energy.out", name="carry")
    capsule_id = client.post("/capsules", headers=auth, json={"handle": handle}).json()[
        "capsule_id"
    ]

    offered = client.get(f"/capsules/{capsule_id}/inputs", headers=auth).json()
    assert [i["name"] for i in offered["inputs"]] == ["pw.in"]

    # The workspace copy is edited AFTER the run — the case this defends against.
    deck.write_text("&control\n  calculation = 'nscf'  ! edited afterwards\n/\n")

    workspace = Path(os.environ["PLATFORM_WORKSPACE_ROOT"]) / "devuser"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "method_draft.md").write_text(DRAFT)
    (workspace / "NOTES.md").write_text("# Why 128 intervals\n\nSimpson error bound.\n")

    resp = client.post(
        "/methods/promotion/promote",
        headers=auth,
        json={
            "content": DRAFT,
            "capsule": capsule_id,
            "run_files": ["pw.in"],
            "docs": ["NOTES.md"],
        },
    )
    assert resp.status_code == 200, resp.text

    published = Path(resp.json()["path"])
    beside = published.with_suffix("")
    method = load(published)

    # What ran, not what the workspace holds now.
    assert (beside / "pw.in").read_text() == "&control\n  calculation = 'scf'\n/\n"
    assert "nscf" not in (beside / "pw.in").read_text()
    assert method.run.files["pw.in"].startswith("sha256:")

    # And the note travels for a reader without becoming an input of anything.
    assert (beside / "NOTES.md").is_file()
    assert "NOTES.md" in method.run.docs
    assert "NOTES.md" not in method.run.files


def test_a_file_the_command_names_cannot_be_deselected(
    client, auth, machine, tmp_path
) -> None:
    """Nothing would put it in the run directory, and the method would fail on
    its first instantiation — better said here than there."""
    hpc, deck = machine
    handle = _run(hpc, deck, "wc -l < pw.in > energy.out", name="deselect")
    capsule_id = client.post("/capsules", headers=auth, json={"handle": handle}).json()[
        "capsule_id"
    ]

    resp = client.post(
        "/methods/promotion/promote",
        headers=auth,
        json={
            "content": DRAFT.replace(
                "reference:",
                "run:\n  files:\n    pw.in: sha256:x\n  steps:\n    - command: wc -l < pw.in\nreference:",
            ),
            "capsule": capsule_id,
            "run_files": [],
        },
    )

    assert resp.status_code == 400
    assert "not selected" in resp.json()["detail"]["message"]


def test_a_frozen_run_can_be_attached_to_a_method(
    client, auth, machine, tmp_path
) -> None:
    """A method without a reference capsule is a claim. This is the moment at
    which somebody knows which run the draft was distilled from."""
    from methods.model import load

    hpc, deck = machine
    handle = _run(hpc, deck, "wc -l < pw.in > energy.out", name="forlib")
    capsule_id = client.post("/capsules", headers=auth, json={"handle": handle}).json()[
        "capsule_id"
    ]

    workspace = Path(os.environ["PLATFORM_WORKSPACE_ROOT"]) / "devuser"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "method_draft.md").write_text(DRAFT)

    # The review offers what has been frozen, and chooses nothing.
    review = client.get("/methods/promotion/draft", headers=auth).json()
    assert review["capsule"] is None
    assert [c["capsule_id"] for c in review["available_capsules"]] == [capsule_id]

    resp = client.post(
        "/methods/promotion/promote",
        headers=auth,
        json={"content": DRAFT, "capsule": capsule_id},
    )
    assert resp.status_code == 200, resp.text

    promoted = load(Path(resp.json()["path"]))
    assert promoted.reference is not None
    assert promoted.reference.capsule == capsule_id
    assert promoted.validated_by == "devuser"
