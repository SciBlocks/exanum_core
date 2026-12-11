"""Freezing a run this platform executed into a capsule.

The format is tested in `provenance/tests/test_capsule.py`. What is tested here
is the assembly: the registry says what ran and where, the pack says what
executed it, and the fetched run directory is split into what went in and what
came out. Plus the one thing the capsule must never do — look complete.
"""

from __future__ import annotations

import os

from pathlib import Path

import pytest

from provenance import ObjectStore, ProvenanceRecord
from provenance.capsule import load_manifest

from platform_backend.capitalisation import capsules

from platform_backend.execution import runs
from .test_auth_mock import _env  # noqa: F401  — tmp roots, see test_runs_provenance


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    monkeypatch.setenv("HPC_REMOTE_HOME", str(tmp_path / "hpc_remote_home"))
    return tmp_path


def _submit_job(handle: str = "qe-1", **over) -> dict:
    hpc = runs.hpc_remote_module()
    jobs = hpc._load_jobs()
    entry = {
        "machine": "pack-quantum_espresso",
        "rundir": "/workspace/alice/.hpc_runs/" + handle,
        "command": "pw.x -in pw.in",
        "script": (
            "#!/bin/bash\n"
            f"cd /workspace/alice/.hpc_runs/{handle} || exit 1\n"
            "(\npw.x -in pw.in\n) > stdout.log 2> stderr.log\n"
        ),
        "label": "pw.x",
        "uploads": ["pw.in"],
        "scheduler": "slurm",
        "batch": True,
        "jobid": "8412901",
        "submitted": "2026-08-08T12:00:00+00:00",
        "submit_output": "Submitted batch job 8412901",
    }
    entry.update(over)
    jobs[handle] = entry
    hpc._save_jobs(jobs)
    return entry


@pytest.fixture()
def fetched(tmp_path) -> Path:
    """A run directory as hpc_fetch brings one back: inputs and outputs mixed."""
    directory = tmp_path / "fetched"
    directory.mkdir()
    (directory / "pw.in").write_text(
        "&control\n/\nATOMIC_SPECIES\n H 1.008 H.pbe-rrkjus_psl.1.0.0.UPF\n"
    )
    (directory / "stdout.log").write_text("!    total energy = -15.83 Ry\n")
    (directory / "stderr.log").write_text("")
    (directory / "exit_code").write_text("0\n")
    (directory / "job.sh").write_text("#!/bin/bash\n")
    return directory


def test_an_unknown_handle_freezes_nothing(registry, tmp_path) -> None:
    store = ObjectStore(tmp_path / "objects")
    assert (
        capsules.build_from_job(
            "never-submitted", root=tmp_path / "caps", user_id="alice", store=store
        )
        is None
    )


def test_the_run_directory_is_split_into_inputs_and_results(
    registry, tmp_path, fetched
) -> None:
    """What the wrapper writes is a result. Copying stdout.log into inputs/
    would let a replay start from its own answer."""
    _submit_job()
    store = ObjectStore(tmp_path / "objects")

    capsule = capsules.build_from_job(
        "qe-1",
        root=tmp_path / "caps",
        user_id="alice",
        store=store,
        fetched=fetched,
    )
    man = load_manifest(capsule)

    assert [e.path for e in man.inputs] == ["replay/inputs/pw.in"]
    assert sorted(Path(e.path).name for e in man.results) == [
        "exit_code",
        "job.sh",
        "stderr.log",
        "stdout.log",
    ]


def test_the_record_the_registry_and_the_capsule_agree(
    registry, tmp_path, fetched
) -> None:
    _submit_job()
    store = ObjectStore(tmp_path / "objects")
    record = ProvenanceRecord(user_id="alice", intent="atomisation energy of H2")

    capsule = capsules.build_from_job(
        "qe-1",
        root=tmp_path / "caps",
        user_id="alice",
        store=store,
        fetched=fetched,
        record=record,
    )
    man = load_manifest(capsule)

    assert man.run_id == record.run_id
    assert man.intent == "atomisation energy of H2"
    assert man.machine == "pack-quantum_espresso"
    assert man.scheduler == "slurm"
    assert man.job_id == "8412901"
    assert capsule.parent.name == "alice"


def test_the_jobscript_lands_in_the_capsule_and_in_the_store(
    registry, tmp_path, fetched
) -> None:
    """Two copies with two jobs: the capsule is what a reader opens, the store
    is what the provenance record's `script_hash` resolves through."""
    entry = _submit_job()
    store = ObjectStore(tmp_path / "objects")

    capsule = capsules.build_from_job(
        "qe-1", root=tmp_path / "caps", user_id="alice", store=store, fetched=fetched
    )
    man = load_manifest(capsule)

    assert (capsule / "replay" / "job.sh").read_text() == entry["script"]
    assert store.get_text(man.script_hash) == entry["script"]


def test_the_missing_pseudopotential_surfaces_without_domain_knowledge(
    registry, tmp_path, fetched
) -> None:
    """Nothing here has been taught what a pseudopotential is.

    The deck names a `.UPF` the capsule does not hold, so the capsule says so
    and refuses to call itself replayable. That is the measured fact of §7 —
    the image ships none, they come from the host's `$HOME` — caught by a
    generic check rather than by a rule about QE.
    """
    _submit_job()
    store = ObjectStore(tmp_path / "objects")

    capsule = capsules.build_from_job(
        "qe-1", root=tmp_path / "caps", user_id="alice", store=store, fetched=fetched
    )
    man = load_manifest(capsule)

    assert any("UPF" in ref for ref in man.external_references)
    assert man.replayable is False


def test_declaring_the_pseudopotential_resolves_it(
    registry, tmp_path, fetched
) -> None:
    """Declared, never inferred: the caller says which files the run also read."""
    _submit_job()
    store = ObjectStore(tmp_path / "objects")
    upf = tmp_path / "H.pbe-rrkjus_psl.1.0.0.UPF"
    upf.write_text("<UPF>fake</UPF>")

    capsule = capsules.build_from_job(
        "qe-1",
        root=tmp_path / "caps",
        user_id="alice",
        store=store,
        fetched=fetched,
        extra_inputs=[upf],
    )
    man = load_manifest(capsule)

    assert not any("UPF" in ref for ref in man.external_references)
    assert "replay/inputs/H.pbe-rrkjus_psl.1.0.0.UPF" in [e.path for e in man.inputs]


def test_a_rewritten_jobscript_is_reported_not_reconciled(
    registry, tmp_path, fetched
) -> None:
    """Two copies arrive: what we submitted, and what was on the machine.

    If they disagree, something rewrote the script between submission and
    execution — the single most important thing a capsule could tell a reader.
    Stated, never silently resolved in favour of either one.
    """
    _submit_job()
    (fetched / "job.sh").write_text("#!/bin/bash\n# not what we sent\n")
    store = ObjectStore(tmp_path / "objects")

    capsule = capsules.build_from_job(
        "qe-1", root=tmp_path / "caps", user_id="alice", store=store, fetched=fetched
    )
    man = load_manifest(capsule)

    assert any("differs from the one recorded at submission" in n for n in man.notes)
    # Both are kept, each where it belongs.
    assert (capsule / "replay" / "job.sh").read_text() != (
        capsule / "results" / "job.sh"
    ).read_text()


def test_matching_jobscripts_raise_no_note(registry, tmp_path, fetched) -> None:
    entry = _submit_job()
    (fetched / "job.sh").write_text(entry["script"])
    store = ObjectStore(tmp_path / "objects")

    capsule = capsules.build_from_job(
        "qe-1", root=tmp_path / "caps", user_id="alice", store=store, fetched=fetched
    )
    man = load_manifest(capsule)

    assert not any("differs" in n for n in man.notes)


def test_a_container_is_read_from_the_pack_that_owns_it() -> None:
    """The image is declared once, in the pack's `container:` block (§3).

    Asserted rather than skipped when absent: QE declaring its container is the
    invariant, and a skip here would turn its disappearance into a green run.
    """
    ref = capsules.container_for_machine("pack-quantum_espresso", os.environ["PLATFORM_PACKS_ROOT"])

    assert ref is not None
    assert ref.runtime == "apptainer"
    assert "quantum-espresso" in ref.image
    # The measured sum of the .sif, prefixed the way every other digest in this
    # codebase is — a tag is mutable, the file is not.
    assert ref.digest is not None and ref.digest.startswith("sha256:")
    # An `oras://` reference is its own archive address; nothing else is.
    assert ref.archive == ref.image


def test_an_unknown_machine_yields_no_container(tmp_path) -> None:
    """None rather than an invented image: an HPC centre is not a pack."""
    assert capsules.container_for_machine("jean-zay-cpu", os.environ["PLATFORM_PACKS_ROOT"]) is None


# ---------------------------------------------------------------------------
# The acceptance, on a job this platform actually ran
# ---------------------------------------------------------------------------


def test_a_real_run_freezes_and_replays_on_a_clean_machine(
    registry, tmp_path, monkeypatch
) -> None:
    """Submit, fetch, freeze, replay where nothing of the author remains.

    Everything above builds capsules from fixtures. This one goes through
    `hpc_submit` and `hpc_fetch` against a localhost machine, so the jobscript
    is the one hpc_remote assembled and the run directory is the one it
    retrieved — and then the capsule is replayed with an empty `$HOME` and a
    rebuilt environment, which is the only place the interesting failures live.
    """
    from provenance.replay import replay

    hpc = runs.hpc_remote_module()
    monkeypatch.chdir(tmp_path)  # hpc_fetch writes inside the working directory
    remote = tmp_path / "remote"
    remote.mkdir()
    assert not hpc.hpc_add_machine(
        "local", host="localhost", workdir=str(remote)
    ).startswith("ERROR")

    deck = tmp_path / "pw.in"
    deck.write_text("&control\n  calculation = 'scf'\n/\n")

    out = hpc.hpc_submit(
        "wc -l < pw.in > energy.out", machine="local", name="acc", upload=[str(deck)]
    )
    assert not out.startswith("ERROR"), out
    handle = next(
        line.split(":", 1)[1].strip() for line in out.splitlines() if "handle" in line
    )
    assert not hpc.hpc_wait(handle, timeout=30).startswith("ERROR")

    fetched = tmp_path / "fetched"
    res = hpc.hpc_fetch(handle, local_dir="fetched")
    assert not res.startswith("ERROR"), res

    store = ObjectStore(tmp_path / "objects")
    capsule = capsules.build_from_job(
        handle,
        root=tmp_path / "caps",
        user_id="alice",
        store=store,
        fetched=fetched,
    )

    # energy.out was produced by the run and never staged into it, so it is a
    # RESULT. That is the split doing its job on a real run: `uploads` says what
    # the job was given, and nothing else has to know which files a code invents.
    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.integrity == []
    assert outcome.returncode == 0, outcome.stderr
    assert (outcome.work / "energy.out").read_text().strip() == "3"

    # And the comparison is real: energy.out is a RESULT, so the replay had to
    # regenerate it rather than find it copied in from inputs/.
    produced = {Path(c.path).name: c.status for c in outcome.comparisons}
    assert produced["energy.out"] == "match"
    assert outcome.reproduced is True
