"""The acceptance: a capsule replayed where nothing of its author remains.

The test that carries the whole file is `test_the_authors_home_hides_a_missing
_input`. It builds a capsule that works perfectly on the machine that made it
and is broken everywhere else, shows that the author's environment says nothing
is wrong, and shows the clean replay finding it. Every other test here is
scaffolding around that one.
"""

import os
import subprocess
from pathlib import Path

import pytest

from provenance.capsule import ContainerRef, build_capsule
from provenance.replay import clean_environment, main, replay

RUNDIR = "/remote/scratch/.hpc_runs/run-1"


def _script(body: str) -> str:
    return f"#!/bin/bash\ncd {RUNDIR} || exit 1\n{body}\n"


@pytest.fixture()
def deck(tmp_path) -> Path:
    path = tmp_path / "pw.in"
    path.write_text("&control\n  calculation = 'scf'\n/\n")
    return path


def _capsule(tmp_path, script, inputs=(), results=(), name="capsules"):
    return build_capsule(
        tmp_path / name,
        job_script=script,
        rundir=RUNDIR,
        inputs=inputs,
        results=results,
        container=None,
    )


# ---------------------------------------------------------------------------
# The one that matters
# ---------------------------------------------------------------------------


def test_the_authors_home_hides_a_missing_input(tmp_path) -> None:
    """A capsule that runs for its author and for nobody else.

    This is the pseudopotential, exactly: apptainer auto-mounts the host's
    `$HOME`, the QE image ships no `.UPF`, and a capsule holding only a digest
    is not replayable and does not say so. Here the job reads from `$HOME`, the
    capsule never carries the file, and the author's machine reports success.
    """
    author_home = tmp_path / "author_home"
    (author_home / "pseudo").mkdir(parents=True)
    (author_home / "pseudo" / "H.UPF").write_text("<UPF>the real thing</UPF>")

    expected = tmp_path / "stdout.log"
    expected.write_text("<UPF>the real thing</UPF>")

    capsule = _capsule(
        tmp_path,
        _script('cat "$HOME/pseudo/H.UPF" > stdout.log'),
        results=[expected],
    )

    # On the machine that made it: the inherited environment, the author's HOME.
    author_work = tmp_path / "author_work"
    on_the_authors_machine = subprocess.run(
        ["sh", str(capsule / "replay" / "run.sh"), str(author_work)],
        env={**os.environ, "HOME": str(author_home)},
        capture_output=True,
        text=True,
    )
    assert on_the_authors_machine.returncode == 0
    assert (author_work / "stdout.log").read_text() == "<UPF>the real thing</UPF>"

    # Anywhere else, and this is the whole point of the exercise.
    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.returncode != 0
    assert outcome.reproduced is False

    # `differ` and not `missing`, which is the sharper version of the danger:
    # the redirection creates stdout.log before `cat` fails, so the replay does
    # not come back empty-handed — it comes back with an empty file where an
    # energy should be. A check that only looked at whether an output appeared
    # would have called this a success.
    assert [c.status for c in outcome.comparisons] == ["differ"]
    assert (outcome.work / "stdout.log").read_text() == ""


def test_carrying_the_file_makes_it_replay_anywhere(tmp_path) -> None:
    """The same capsule, given the input it depends on."""
    upf = tmp_path / "H.UPF"
    upf.write_text("<UPF>the real thing</UPF>")
    expected = tmp_path / "stdout.log"
    expected.write_text("<UPF>the real thing</UPF>")

    capsule = _capsule(
        tmp_path,
        _script("cat H.UPF > stdout.log"),
        inputs=[upf],
        results=[expected],
    )

    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.returncode == 0, outcome.stderr
    assert outcome.reproduced is True


# ---------------------------------------------------------------------------
# What isolation actually removes
# ---------------------------------------------------------------------------


def test_the_environment_is_rebuilt_not_inherited(tmp_path, monkeypatch) -> None:
    """An allowlist: what leaks is by definition what nobody thought of."""
    monkeypatch.setenv("PSEUDO_DIR", "/home/author/pseudo")
    monkeypatch.setenv("HPC_REMOTE_HOME", "/home/author/.config")

    expected = tmp_path / "stdout.log"
    expected.write_text("\n")
    capsule = _capsule(
        tmp_path,
        _script('echo "${PSEUDO_DIR:-}" > stdout.log'),
        results=[expected],
    )

    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.returncode == 0, outcome.stderr
    assert (outcome.work / "stdout.log").read_text() == "\n"
    assert outcome.reproduced is True


def test_home_is_empty(tmp_path) -> None:
    expected = tmp_path / "stdout.log"
    expected.write_text("0\n")
    capsule = _capsule(
        tmp_path,
        _script('ls -A "$HOME" | wc -l > stdout.log'),
        results=[expected],
    )

    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.returncode == 0, outcome.stderr
    assert (outcome.work / "stdout.log").read_text().strip() == "0"


def test_clean_environment_keeps_only_what_a_fresh_shell_has(tmp_path) -> None:
    env = clean_environment(tmp_path / "home", tmp_path / "tmp")

    assert set(env) == {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL"}
    assert env["HOME"] == str(tmp_path / "home")


def test_the_capsule_is_staged_away_from_its_own_tree(tmp_path) -> None:
    """A relative path must not be able to walk back into the author's tree."""
    (tmp_path / "capsules" / "neighbour.txt").parent.mkdir(parents=True, exist_ok=True)
    expected = tmp_path / "stdout.log"
    expected.write_text("absent\n")

    capsule = _capsule(
        tmp_path,
        _script('test -e ../../neighbour.txt && echo present > stdout.log '
                '|| echo absent > stdout.log'),
        results=[expected],
    )
    (capsule.parent / "neighbour.txt").write_text("the author's tree")

    outcome = replay(capsule, tmp_path / "clean")
    assert (outcome.work / "stdout.log").read_text().strip() == "absent"


# ---------------------------------------------------------------------------
# Reading the answer honestly
# ---------------------------------------------------------------------------


def test_volatile_results_are_named_not_counted_as_failures(tmp_path) -> None:
    """A pid differs on every run of anything. Calling that a regression is how
    a check stops being read."""
    pid = tmp_path / "pid"
    pid.write_text("12345\n")
    expected = tmp_path / "stdout.log"
    expected.write_text("ok\n")

    capsule = _capsule(
        tmp_path,
        _script("echo ok > stdout.log\necho $$ > pid"),
        results=[expected, pid],
    )

    outcome = replay(capsule, tmp_path / "clean")
    statuses = {c.path.split("/")[-1]: c.status for c in outcome.comparisons}
    assert statuses["pid"] == "volatile"
    assert statuses["stdout.log"] == "match"
    assert outcome.reproduced is True


def test_a_different_output_is_reported_as_such(tmp_path) -> None:
    expected = tmp_path / "stdout.log"
    expected.write_text("what we recorded\n")

    capsule = _capsule(
        tmp_path, _script("echo something else > stdout.log"), results=[expected]
    )

    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.returncode == 0
    assert [c.status for c in outcome.comparisons] == ["differ"]
    assert outcome.reproduced is False


def test_reproduced_is_false_when_nothing_was_compared(tmp_path) -> None:
    """The `dead_letters = 0` rule: a check that inspected nothing must not
    report what a passing check reports."""
    capsule = _capsule(tmp_path, _script("true"), results=[])

    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.returncode == 0
    assert outcome.comparisons == []
    assert outcome.reproduced is False


def test_a_tampered_capsule_is_reported_as_corrupt_not_as_a_bad_run(
    tmp_path, deck
) -> None:
    expected = tmp_path / "stdout.log"
    expected.write_text("ok\n")
    capsule = _capsule(
        tmp_path, _script("echo ok > stdout.log"), inputs=[deck], results=[expected]
    )
    (capsule / "replay" / "inputs" / "pw.in").write_text("edited afterwards")

    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.integrity and "pw.in" in outcome.integrity[0]
    assert outcome.reproduced is False


def test_a_capsule_with_no_run_script_is_skipped_with_a_reason(tmp_path) -> None:
    capsule = build_capsule(
        tmp_path / "capsules",
        job_script="#!/bin/bash\ntrue\n",
        rundir=None,
        container=ContainerRef(image="qe:8.6"),
    )

    outcome = replay(capsule, tmp_path / "clean")
    assert outcome.skipped and "no replay/run.sh" in outcome.skipped
    assert outcome.reproduced is False
    assert "SKIPPED" in outcome.report()


def test_the_cli_exit_code_follows_reproduction(tmp_path, capsys) -> None:
    expected = tmp_path / "stdout.log"
    expected.write_text("ok\n")
    good = _capsule(tmp_path, _script("echo ok > stdout.log"), results=[expected])
    bad = _capsule(
        tmp_path, _script("echo drifted > stdout.log"), results=[expected], name="b"
    )

    assert main([str(good), "--into", str(tmp_path / "c1")]) == 0
    assert "REPRODUCED" in capsys.readouterr().out

    assert main([str(bad), "--into", str(tmp_path / "c2")]) == 1
    assert "NOT REPRODUCED" in capsys.readouterr().out
