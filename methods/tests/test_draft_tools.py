"""Writing a draft through a signature, and copying what actually ran.

The tests that carry this file are about the `run:` block. A fifty-line script
retyped from a model's memory of a session is a paraphrased script: it will
differ from what ran, and nobody will see where. So the files are named by path
and read from disk, and the only authoring allowed is naming literal occurrences
to replace with a `{slot}`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

from methods.model import load

DRAFT_TOOLS = (
    Path(__file__).resolve().parents[2]
    / "system_packs"
    / "methods"
    / "tools"
    / "draft_tools.py"
)

SCRIPT = """import math

a, b, n = open("params.txt").read().split()
print(math.exp(-float(a)))
"""


@pytest.fixture()
def tools():
    name = "draft_tools_under_test"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, DRAFT_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(name, None)


@pytest.fixture()
def workspace(tmp_path):
    (tmp_path / "params.txt").write_text("0.0 3.0 128\n")
    (tmp_path / "integrate.py").write_text(SCRIPT)
    return tmp_path


def _propose(tools, workspace, **over):
    payload = dict(
        id="devuser/simpson",
        version="0.1.0",
        title="Composite Simpson integral",
        requires=["remote_execution"],
        inputs={"bounds": {"kind": "given", "type": "string"}},
        checks_post=["the value is positive"],
        reference_case="exp(-x^2) on [0,3]",
        steps="1. Write the deck.\n2. Submit.",
        run_steps=[{"name": "integrate", "command": "python3 integrate.py", "outputs": ["result.txt"]}],
        run_files=["params.txt", "integrate.py"],
        _root=str(workspace),
    )
    payload.update(over)
    return tools.propose_method(**payload)


def test_the_run_files_are_copied_byte_for_byte(tools, workspace) -> None:
    """Nothing here retypes a script. The bytes come off disk, and they land
    BESIDE the method rather than inside it — fifty lines of Python in a front
    matter would cost the format the one property it is built on."""
    answer = _propose(tools, workspace)

    assert answer.startswith("Draft written")
    method = load(workspace / "method_draft.md")
    assert method.run is not None
    # The front matter carries a digest, not content.
    assert method.run.files["integrate.py"].startswith("sha256:")
    assert (workspace / "method_draft" / "integrate.py").read_text() == SCRIPT


def test_a_substitution_turns_a_file_into_a_template(tools, workspace) -> None:
    """One mechanism for both kinds: a file with placeholders is rendered at
    instantiation, one without renders to itself."""
    _propose(
        tools,
        workspace,
        run_substitutions={"params.txt": {"0.0 3.0": "{bounds}"}},
    )

    beside = workspace / "method_draft"
    assert (beside / "params.txt").read_text() == "{bounds} 128\n"
    # And only where it was asked for: the script is untouched.
    assert (beside / "integrate.py").read_text() == SCRIPT


def test_the_digest_is_of_what_was_written(tools, workspace) -> None:
    """So a file edited after validation is caught, rather than run."""
    import hashlib

    _propose(
        tools,
        workspace,
        run_substitutions={"params.txt": {"0.0 3.0": "{bounds}"}},
    )
    method = load(workspace / "method_draft.md")
    written = (workspace / "method_draft" / "params.txt").read_bytes()

    assert method.run.files["params.txt"] == (
        "sha256:" + hashlib.sha256(written).hexdigest()
    )


def test_a_literal_that_is_not_there_is_refused(tools, workspace) -> None:
    """A substitution that silently missed leaves this run's own value frozen
    inside a template that claims to be parameterised — a witness used as a
    default, one level deeper."""
    answer = _propose(
        tools,
        workspace,
        run_substitutions={"params.txt": {"0.0 9.9": "{bounds}"}},
    )

    assert answer.startswith("[REFUSED]")
    assert "does not occur" in answer and "{bounds}" in answer
    assert not (workspace / "method_draft.md").exists()


def test_a_file_that_does_not_exist_is_refused(tools, workspace) -> None:
    """The inputs of a run are files that existed during it."""
    answer = _propose(tools, workspace, run_files=["invented.py"])

    assert answer.startswith("[REFUSED]")
    assert "copied, not" in answer
    assert not (workspace / "method_draft.md").exists()


def test_a_path_outside_the_workspace_is_refused(tools, workspace) -> None:
    answer = _propose(tools, workspace, run_files=["../../etc/passwd"])

    assert answer.startswith("[REFUSED]")
    assert "outside your workspace" in answer


def test_a_binary_input_is_sent_to_upload_rather_than_templated(
    tools, workspace
) -> None:
    # A null byte, not merely undecodable: plenty of binary formats decode
    # cleanly for their first bytes and would be written back out as a
    # "template" nobody could read.
    (workspace / "pseudo.upf").write_bytes(b"UPF\x00\x01\x02payload")

    answer = _propose(tools, workspace, run_files=["pseudo.upf"])

    assert answer.startswith("[REFUSED]")
    assert "run_upload" in answer


def test_a_witness_written_as_prose_is_kept_not_refused(tools, workspace) -> None:
    """The schema reaches the model only through a docstring, so it invents.

    Measured: `witness` arrived as a plain string, the draft was refused, the
    model retried and produced a different wrong shape each time — it had never
    been shown one, so refusing again could not teach it. The sentence is what
    the author meant to record, so it is kept under `value`, and the adjustment
    is reported rather than made in silence.
    """
    answer = _propose(
        tools,
        workspace,
        inputs={
            "n": {
                "kind": "derived",
                "owner": "remote_execution",
                "rule": "convergence doubling",
                "witness": "n=64 for exp(-x^2), diff 8.7e-9",
            }
        },
    )

    assert answer.startswith("Draft written")
    assert "witness was a string" in answer
    method = load(workspace / "method_draft.md")
    assert method.inputs["n"].witness == {"value": "n=64 for exp(-x^2), diff 8.7e-9"}


def test_a_witness_on_a_given_slot_is_dropped_loudly(tools, workspace) -> None:
    """Only a `derived` slot has one — that is what the kind means. Elsewhere it
    describes a decision nobody will make, and a silent drop is how a draft comes
    to say something nobody wrote."""
    answer = _propose(
        tools,
        workspace,
        inputs={"machine": {"kind": "given", "type": "string", "witness": "python"}},
    )

    assert answer.startswith("Draft written")
    assert "dropped `witness`" in answer and "is `derived`, not `given`" in answer
    method = load(workspace / "method_draft.md")
    assert method.inputs["machine"].kind == "given"


def test_a_schema_violation_is_handed_back_verbatim(tools, workspace) -> None:
    """The model has to see which field and why, to fix it in one more call."""
    answer = _propose(
        tools,
        workspace,
        inputs={"bounds": {"kind": "derived", "owner": "remote_execution"}},
    )

    assert answer.startswith("[REFUSED]")
    assert "rule" in answer


def test_the_draft_reports_its_own_problems(tools, workspace) -> None:
    """So the person reviewing is not handed one the agent already knew was
    broken."""
    answer = _propose(tools, workspace, requires=[])

    assert "ERRORS" not in answer  # no derived slot here, so nothing blocking
    assert "reference.capsule" in answer and "validated_by" in answer


def test_the_reference_case_values_are_kept_for_given_slots(tools, workspace) -> None:
    """What the run was given, recorded as the reference case.

    Under `reference:` and not on the slot: on the slot a value would read as a
    default nobody agreed to, while here it is one run's values — which is what
    the instantiation form can offer while saying where they come from.
    """
    answer = _propose(tools, workspace, reference_given={"bounds": "0.0 3.0"})

    assert answer.startswith("Draft written")
    method = load(workspace / "method_draft.md")
    assert method.reference.given == {"bounds": "0.0 3.0"}


def test_a_reference_value_for_a_slot_that_is_not_given_is_dropped_loudly(
    tools, workspace
) -> None:
    """A `derived` slot's number is its `witness`, and it obeys the staleness
    rule. Offered as a given it would come back as a default under another
    name."""
    answer = _propose(
        tools,
        workspace,
        inputs={
            "bounds": {"kind": "given", "type": "string"},
            "interpreter": {
                "kind": "derived",
                "owner": "remote_execution",
                "rule": "the image may not expose python3 on PATH",
            },
        },
        reference_given={"interpreter": "/usr/bin/python3", "nothing": "1"},
    )

    assert "dropped from reference_given" in answer
    assert "A derived slot records its `witness` instead." in answer
    assert "there is no slot of that name." in answer
    assert load(workspace / "method_draft.md").reference.given == {}
