"""Turning a method into one run, and refusing to do it wrongly.

The test that carries this file is `test_a_witness_is_dropped_once_a_given_moves`.
Pre-filling a `derived` slot with the value the originating run used is the
convenient thing and it is exactly the mistake the kind exists to prevent: a
cutoff that followed hydrogen's pseudopotential is wrong for nitrogen, and it
produces a number rather than an error.
"""

import pytest

from methods.instantiate import (
    CARRIED,
    TYPED,
    WITNESS,
    Unrendered,
    render,
    resolve,
)
from methods.model import parse

SIMPSON = """---
id: devuser/simpson
version: 1.0.0
title: Composite Simpson integral
requires: [remote_execution]
inputs:
  bounds:
    kind: given
    type: string
  machine:
    kind: given
    type: string
  n_intervals:
    kind: fixed
    value: 128
    why: Simpson error bound solved for 1e-6, rounded up to an even number
  interpreter:
    kind: derived
    owner: remote_execution
    rule: the container may not expose python3 in PATH; ask for the real path
    witness: {value: /usr/bin/python3, for: the python:3.11 container}
checks:
  post: [the value is positive]
reference:
  case: exp(-x^2) on [0,3]
run:
  files:
    params.txt: sha256:f6fe5e9bc4bdf7b330d2d36ef092643b8d02f3149c09b36e8ae15d6a28d45218
    integrate.py: sha256:f52e514ee13ebc29bcd34c8503416e98c288560f772323b7e54cee4f6ef90bd4
  steps:
    - name: integrate
      command: "{interpreter} integrate.py"
      outputs: [result.txt]
---

## Steps

1. Write the deck.
"""

REFERENCE_GIVEN = {"bounds": "0.0 3.0", "machine": "pack-python"}


#: The run files live BESIDE the method, so a test needs a directory for them.
PARAMS = '{bounds} {n_intervals}'
SCRIPT = 'a, b, n = open("params.txt").read().split()\nprint(a, b, n)\n'


@pytest.fixture()
def files_dir(tmp_path):
    beside = tmp_path / "devuser__simpson-1.0.0"
    beside.mkdir()
    (beside / "params.txt").write_text(PARAMS)
    (beside / "integrate.py").write_text(SCRIPT)
    return beside


def method():
    return parse(SIMPSON)


# ---------------------------------------------------------------------------
# The rule that matters
# ---------------------------------------------------------------------------


def test_the_same_case_carries_its_witnesses_and_needs_no_pack() -> None:
    """Re-running the reference case is the replay-shaped instantiation.

    The givens have not moved, so the value the originating run used is still
    the right one — and nothing has to be asked of anybody.
    """
    r = resolve(method(), REFERENCE_GIVEN, reference_given=REFERENCE_GIVEN)

    assert r.moved == []
    assert r.unsettled == []
    assert r.needs_a_pack == []
    assert r.slots["interpreter"].how == WITNESS
    assert r.slots["n_intervals"].how == CARRIED
    assert r.slots["bounds"].how == TYPED


def test_a_witness_is_dropped_once_a_given_moves() -> None:
    """Change the machine and the interpreter path is no longer valid.

    This is the whole point of the `derived` kind. Carrying the witness forward
    would give `exit 127` at best, and at worst a plausible wrong number from
    some other interpreter that happens to sit at that path.
    """
    r = resolve(
        method(),
        {**REFERENCE_GIVEN, "machine": "jean-zay-cpu"},
        reference_given=REFERENCE_GIVEN,
    )

    assert r.moved == ["machine"]
    assert r.needs_a_pack == ["interpreter"]
    assert r.slots["interpreter"].settled is False
    # The fixed slot is unaffected: it is frozen, not witnessed.
    assert r.slots["n_intervals"].how == CARRIED


def test_an_unknown_reference_is_treated_as_moved() -> None:
    """A witness offered against a reference nobody checked is a number with a
    story attached."""
    r = resolve(method(), REFERENCE_GIVEN)

    assert r.needs_a_pack == ["interpreter"]


def test_a_person_may_decide_a_derived_slot_and_it_says_so() -> None:
    """The deterministic mode: every value comes from a human or from the file,
    so no model is in the loop and the run is a truth run.

    Recorded as `typed`, never as the pack's answer — attributing it to the pack
    would be the flattering lie, and the one that matters: nobody could later
    tell which values a specialist actually decided.
    """
    r = resolve(
        method(),
        {**REFERENCE_GIVEN, "machine": "jean-zay-cpu", "interpreter": "/usr/bin/python3"},
        reference_given=REFERENCE_GIVEN,
    )

    assert r.unsettled == []
    assert r.slots["interpreter"].how == TYPED
    assert not any(h.startswith("pack:") for h in r.provenance().values())


def test_a_pack_decision_settles_the_slot_and_says_why() -> None:
    r = resolve(
        method(),
        {**REFERENCE_GIVEN, "machine": "jean-zay-cpu"},
        reference_given=REFERENCE_GIVEN,
        decided={"interpreter": ("/opt/python/bin/python3", "module python/3.11 provides it")},
    )

    entry = r.slots["interpreter"]
    assert entry.settled and entry.value == "/opt/python/bin/python3"
    assert entry.how == "pack:remote_execution"
    assert "module python" in entry.because
    assert r.unsettled == []


def test_provenance_says_how_each_value_was_decided() -> None:
    """A run whose derived values came from a model is not the same evidence as
    one where a person typed them, and nothing else would distinguish them."""
    r = resolve(method(), REFERENCE_GIVEN, reference_given=REFERENCE_GIVEN)

    assert r.provenance() == {
        "bounds": TYPED,
        "machine": TYPED,
        "n_intervals": CARRIED,
        "interpreter": WITNESS,
    }


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def test_rendering_substitutes_slots_into_files_and_command(files_dir) -> None:
    r = resolve(method(), REFERENCE_GIVEN, reference_given=REFERENCE_GIVEN)
    out = render(method(), r.values, files_dir)

    assert out["files"]["params.txt"] == "0.0 3.0 128"
    # A file with no placeholder renders to itself — one mechanism, two kinds.
    assert [x["command"] for x in out["steps"]] == ["/usr/bin/python3 integrate.py"]
    assert out["outputs"] == ["result.txt"]
    assert out["files"]["integrate.py"] == SCRIPT


def test_an_unresolved_slot_refuses_to_render(files_dir) -> None:
    """Rather than sending `{interpreter}` to a machine.

    It would fail far from here, and a FILE carrying a placeholder would not
    fail at all — it would compute a number from the literal text.
    """
    r = resolve(
        method(),
        {**REFERENCE_GIVEN, "machine": "elsewhere"},
        reference_given=REFERENCE_GIVEN,
    )

    with pytest.raises(Unrendered, match="interpreter"):
        render(method(), r.values, files_dir)


def test_a_method_without_a_run_block_says_what_it_is() -> None:
    """Documentation, and it should say so rather than fail obscurely."""
    doc = parse(SIMPSON.replace("run:", "extra:\n  run_disabled:"))

    assert doc.executable is False
    with pytest.raises(Unrendered, match="documentation"):
        render(doc, {}, None)


def test_a_drifted_run_file_is_caught_rather_than_run(files_dir) -> None:
    """A method whose script was edited since it was validated is not the
    method that was validated, and the difference would surface as a wrong
    number rather than as an error."""
    (files_dir / "integrate.py").write_text(SCRIPT + "print('and something else')\n")
    r = resolve(method(), REFERENCE_GIVEN, reference_given=REFERENCE_GIVEN)

    with pytest.raises(Unrendered, match="drifted"):
        render(method(), r.values, files_dir)


def test_steps_run_in_order_and_may_name_their_own_container(files_dir) -> None:
    """A method usually has several executions. A single command was the wrong
    shape: an atomisation energy is a total energy run three times, and a
    calculation followed by a rendering is two images."""
    two = parse(
        SIMPSON.replace(
            """  steps:
    - name: integrate
      command: "{interpreter} integrate.py"
      outputs: [result.txt]""",
            """  steps:
    - name: integrate
      command: "{interpreter} integrate.py"
      outputs: [result.txt]
    - name: plot
      container: paraview@sha256:abc
      command: "pvpython plot.py"
      outputs: [figure.png]""",
        )
    )
    r = resolve(two, REFERENCE_GIVEN, reference_given=REFERENCE_GIVEN)
    out = render(two, r.values, files_dir)

    assert [x["name"] for x in out["steps"]] == ["integrate", "plot"]
    assert out["steps"][1]["container"] == "paraview@sha256:abc"
    # Every output of every step, in order, deduplicated.
    assert out["outputs"] == ["result.txt", "figure.png"]


def test_a_placeholder_in_any_step_refuses_the_whole_render(files_dir) -> None:
    """Not the first step only: a run half-submitted is worse than one refused,
    because the run directory then holds a result nobody asked for."""
    two = parse(
        SIMPSON.replace(
            '      command: "{interpreter} integrate.py"',
            '      command: "{interpreter} integrate.py"\n    - name: plot\n      command: "plot {nothing_resolves_this}"',
        )
    )
    r = resolve(two, REFERENCE_GIVEN, reference_given=REFERENCE_GIVEN)

    with pytest.raises(Unrendered, match="nothing_resolves_this"):
        render(two, r.values, files_dir)


def test_deterministic_means_no_derived_slot(files_dir) -> None:
    """The no-model path: nothing to re-decide, so nothing to ask."""
    assert method().deterministic is False

    plain = parse(
        SIMPSON.replace(
            """  interpreter:
    kind: derived
    owner: remote_execution
    rule: the container may not expose python3 in PATH; ask for the real path
    witness: {value: /usr/bin/python3, for: the python:3.11 container}""",
            """  interpreter:
    kind: fixed
    value: /usr/bin/python3
    why: the python:3.11 container puts it in PATH""",
        )
    )
    assert plain.deterministic is True

    r = resolve(plain, REFERENCE_GIVEN)
    assert r.unsettled == [] and r.needs_a_pack == []
    assert render(plain, r.values, files_dir)["steps"][0]["command"] == "/usr/bin/python3 integrate.py"


def test_a_files_own_braces_survive_rendering() -> None:
    """A run file has braces of its own, and they are not slots.

    `integrate.py` writes its result with `f"{result:.8f}"`. `vformat` parsed
    every field it found, looked `result` up among the slots, missed, and killed
    the rendering of a method that was perfectly well formed — while the check a
    line above, which uses the `{slot}` grammar, had just reported nothing
    missing. One grammar now, for both halves.
    """
    import hashlib

    from methods.instantiate import render
    from methods.model import Method, Run, Step

    body = 'v = {a}\nwith open("r","w") as f: f.write(f"{result:.8f}")\n'
    digest = "sha256:" + hashlib.sha256(body.encode()).hexdigest()

    method = Method(
        id="devuser/x",
        version="0.1.0",
        run=Run(files={"go.py": digest}, steps=[Step(command="python3 go.py")]),
    )

    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "go.py").write_text(body)
        rendered = render(method, {"a": 3}, tmp)

    assert rendered["files"]["go.py"] == (
        'v = 3\nwith open("r","w") as f: f.write(f"{result:.8f}")\n'
    )


def test_uncovered_names_the_fragment_that_did_not_match() -> None:
    """The reason, not the verdict: it is what tells a person whether the script
    was edited after the run or the templating replaced the wrong thing."""
    from methods.instantiate import uncovered

    assert uncovered("a = {x}\nb = 2\n", "a = 1\nb = 2\n") is None
    assert uncovered("a = {x}\nb = 9\n", "a = 1\nb = 2\n") == "\nb = 9\n"
