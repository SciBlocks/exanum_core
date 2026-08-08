"""A capsule holds what it claims, and says what it cannot prove.

The tests that matter here are the ones about honesty. A capsule that quietly
omits an input is the exact failure this object exists to prevent: it runs for
its author, runs for the colleague with the same `$HOME`, and returns something
else for the referee.
"""

import subprocess
from pathlib import Path

import pytest
import yaml

from provenance import digest_bytes
from provenance.capsule import (
    ContainerRef,
    build_capsule,
    external_references,
    load_manifest,
    verify_capsule,
)

JOB_SCRIPT = """#!/bin/bash
#SBATCH --time=01:00:00
cd /remote/scratch/.hpc_runs/qe-1 || exit 1
echo $$ > pid
(
pw.x -in pw.in
) > stdout.log 2> stderr.log
echo $? > exit_code
"""

PW_IN = """&control
    calculation = 'scf'
    pseudo_dir = './'
/
ATOMIC_SPECIES
 H  1.008  H.pbe-rrkjus_psl.1.0.0.UPF
"""


@pytest.fixture()
def run(tmp_path) -> Path:
    """A run directory as hpc_fetch brings one back."""
    work = tmp_path / "fetched"
    work.mkdir()
    (work / "pw.in").write_text(PW_IN)
    (work / "stdout.log").write_text("!    total energy = -15.83 Ry\n")
    (work / "exit_code").write_text("0\n")
    return work


QE = ContainerRef(
    image="oras://registry.test/qe:8.6",
    digest="sha256:" + "ab" * 32,
    runtime="apptainer",
    archive="oras://registry.test/qe:8.6",
    code_version="7.2",
)


def test_the_layout_is_written(tmp_path, run) -> None:
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/scratch/.hpc_runs/qe-1",
        inputs=[run / "pw.in"],
        results=[run / "stdout.log", run / "exit_code"],
        container=QE,
    )

    assert (capsule / "manifest.yaml").is_file()
    assert (capsule / "CITATION.cff").is_file()
    assert (capsule / "replay" / "job.sh").is_file()
    assert (capsule / "replay" / "run.sh").is_file()
    assert (capsule / "replay" / "container.txt").is_file()
    assert (capsule / "replay" / "inputs" / "pw.in").is_file()
    assert (capsule / "results" / "stdout.log").is_file()


def test_the_original_jobscript_is_kept_verbatim(tmp_path, run) -> None:
    """It is evidence. run.sh is the reconstruction; the two must not be one."""
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/scratch/.hpc_runs/qe-1",
        inputs=[run / "pw.in"],
        container=QE,
    )

    assert (capsule / "replay" / "job.sh").read_text() == JOB_SCRIPT
    man = load_manifest(capsule)
    assert man.script_hash == digest_bytes(JOB_SCRIPT.encode())


def test_the_missing_pseudopotential_is_reported(tmp_path, run) -> None:
    """The whole reason this check exists.

    The QE image ships no pseudopotentials; the .UPF comes from the host's
    `$HOME`. A capsule given only pw.in holds a deck that names a file it does
    not carry, and must say so rather than look finished.
    """
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/scratch/.hpc_runs/qe-1",
        inputs=[run / "pw.in"],
        container=QE,
    )
    man = load_manifest(capsule)

    assert any("H.pbe-rrkjus_psl.1.0.0.UPF" in ref for ref in man.external_references)
    assert man.replayable is False


def test_supplying_the_pseudopotential_resolves_it(tmp_path, run) -> None:
    upf = tmp_path / "H.pbe-rrkjus_psl.1.0.0.UPF"
    upf.write_text("<UPF version='2.0.1'>fake</UPF>")

    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/scratch/.hpc_runs/qe-1",
        inputs=[run / "pw.in", upf],
        container=QE,
    )
    man = load_manifest(capsule)

    assert not any("UPF" in ref for ref in man.external_references)
    # pw.x remains: it is an external dependency, satisfied by the container.
    # Reporting it is the intended behaviour, not a false positive.
    assert any("pw.x" in ref for ref in man.external_references)
    assert man.replayable is False


def test_replayable_is_a_conclusion_not_a_claim(tmp_path, run) -> None:
    """Everything resolved, everything recorded — only then does it flip."""
    upf = tmp_path / "H.pbe-rrkjus_psl.1.0.0.UPF"
    upf.write_text("fake")
    script = "#!/bin/bash\ncd /remote/run || exit 1\ncat pw.in > stdout.log\n"

    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=script,
        rundir="/remote/run",
        inputs=[run / "pw.in", upf],
        container=QE,
    )
    man = load_manifest(capsule)

    assert man.external_references == []
    assert man.replayable is True


def test_a_capsule_without_a_container_says_so(tmp_path, run) -> None:
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/run",
        inputs=[run / "pw.in"],
        container=None,
    )
    man = load_manifest(capsule)

    assert not (capsule / "replay" / "container.txt").exists()
    assert any("nothing states what executed" in n for n in man.notes)
    assert man.replayable is False


def test_a_capsule_without_a_rundir_has_no_run_script(tmp_path, run) -> None:
    """Rather than a run.sh that cannot rewrite the path it has to rewrite."""
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir=None,
        inputs=[run / "pw.in"],
        container=QE,
    )
    man = load_manifest(capsule)

    assert not (capsule / "replay" / "run.sh").exists()
    assert any("replay cannot be scripted" in n for n in man.notes)
    assert man.replayable is False


def test_container_txt_admits_an_unknown_archive(tmp_path, run) -> None:
    """A digest proves the bytes were those; it does not promise you can get them."""
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/run",
        inputs=[run / "pw.in"],
        container=ContainerRef(image="qe:local", digest=None, runtime="docker"),
    )

    text = (capsule / "replay" / "container.txt").read_text()
    assert "UNKNOWN" in text


def test_verify_catches_a_tampered_input(tmp_path, run) -> None:
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/run",
        inputs=[run / "pw.in"],
        container=QE,
    )
    assert verify_capsule(capsule) == []

    (capsule / "replay" / "inputs" / "pw.in").write_text("something else")
    problems = verify_capsule(capsule)
    assert len(problems) == 1 and "pw.in" in problems[0]


def test_verify_catches_a_removed_file(tmp_path, run) -> None:
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/run",
        inputs=[run / "pw.in"],
        container=QE,
    )
    (capsule / "replay" / "inputs" / "pw.in").unlink()

    assert verify_capsule(capsule) == ["replay/inputs/pw.in: missing"]


def test_citation_is_valid_yaml_and_names_the_run(tmp_path, run) -> None:
    from provenance.capsule import CapsuleManifest

    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=JOB_SCRIPT,
        rundir="/remote/run",
        inputs=[run / "pw.in"],
        container=QE,
        manifest=CapsuleManifest(
            capsule_id="ignored",
            run_id="4b0c2e9a",
            intent="atomisation energy of H2",
        ),
    )

    cff = yaml.safe_load((capsule / "CITATION.cff").read_text())
    assert cff["cff-version"] == "1.2.0"
    assert cff["title"] == "atomisation energy of H2"
    assert any(i["value"] == "4b0c2e9a" for i in cff["identifiers"])


def test_reaching_through_home_is_flagged_at_build_time(tmp_path, run) -> None:
    """The exact mechanism of the pseudopotential trap, caught before a replay.

    Apptainer auto-mounts `$HOME`. A script reading through it works on the
    machine that wrote it and nowhere else — and carrying the file into the
    capsule does not fix it, since `run.sh` rewrites the run directory and not
    `$HOME`. Better found here than by whoever tries to reproduce the result.
    """
    script = '#!/bin/bash\ncd /remote/run || exit 1\ncat "$HOME/pseudo/H.UPF" > out\n'
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=script,
        rundir="/remote/run",
        inputs=[run / "pw.in"],
        container=QE,
    )
    man = load_manifest(capsule)

    assert any("author's home directory" in n for n in man.notes)
    assert man.replayable is False


def test_a_number_is_not_a_filename(tmp_path) -> None:
    """`H 1.008 H.pbe-….UPF` must not report the atomic mass as missing.

    Measured: without requiring the extension to start with a letter, a QE deck
    reports `1.008`, and every version number in every input joins it. A list
    that cries wolf is read once and then ignored.
    """
    refs = external_references([("pw.in", PW_IN)], present=["pw.in"])

    assert not any(r.startswith("1.008") for r in refs)
    assert any("UPF" in r for r in refs)


def test_external_references_ignores_what_the_run_produced(tmp_path) -> None:
    """stdout.log is the wrapper's own bookkeeping, not a missing input."""
    refs = external_references([("job.sh", JOB_SCRIPT)], present=["pw.in"])

    assert not any("stdout.log" in r for r in refs)
    assert not any("exit_code" in r for r in refs)
    assert any("pw.x" in r for r in refs)


def test_run_sh_actually_replays_without_a_container(tmp_path, run) -> None:
    """The generated script has to work, not merely exist.

    No container here on purpose: what is under test is the rebuild — copy the
    inputs, rewrite the one absolute path, execute — which is the part that is
    generated rather than recorded.
    """
    script = (
        "#!/bin/bash\n"
        "cd /remote/scratch/.hpc_runs/qe-1 || exit 1\n"
        "wc -l < pw.in > stdout.log\n"
    )
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script=script,
        rundir="/remote/scratch/.hpc_runs/qe-1",
        inputs=[run / "pw.in"],
        container=None,
    )

    work = tmp_path / "replayed"
    done = subprocess.run(
        ["sh", str(capsule / "replay" / "run.sh"), str(work)],
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr

    # It ran the original script against the capsule's own input, in a
    # directory that never existed when the job was submitted.
    assert (work / "stdout.log").read_text().strip() == str(
        len(PW_IN.splitlines())
    )
