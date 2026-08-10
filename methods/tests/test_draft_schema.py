"""The draft's schema is data, and it survives the trip to a provider.

The chain under test is the one that was broken: `draft_schema.yaml` becomes a
pydantic model, that model's JSON Schema reaches an agent's `output_schema:`,
agent-slapsci rebuilds a model from it, and the answer converts to a strict
`Method`. Every link used to flatten something.
"""

from __future__ import annotations

import pytest
from agent_slapsci.config import schema_to_pydantic

from methods.draft import MethodDraft, json_schema, substitutions_by_file, to_method
from methods.model import DerivedSlot, FixedSlot, GivenSlot
from methods.validate import errors, validate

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
        {"name": "n", "kind": "fixed", "value": "64", "why": "Simpson bound for 1e-6"},
    ],
    "run_handles": ["python-simpson-20260809-120000"],
    "substitutions": [
        {"file": "params.txt", "literal": "0.0 3.0", "slot": "{bounds}"}
    ],
    "checks_post": ["the value is positive"],
    "what_was_done": "1. Wrote the deck.",
}


def test_the_schema_is_read_from_yaml_not_written_in_python() -> None:
    """One description of the draft, as data.

    A Python class would be a second definition of a format `model.py` already
    owns, and it would drift the first time a slot gained a field.
    """
    from methods.draft import SCHEMA_PATH

    assert SCHEMA_PATH.is_file() and SCHEMA_PATH.suffix == ".yaml"
    assert MethodDraft.__name__ == "MethodDraft"


def test_nesting_survives_the_round_trip_to_a_provider() -> None:
    """YAML → pydantic → JSON Schema → pydantic. Every link used to flatten.

    While `schema_to_pydantic` collapsed `object` to a bare `dict` and `array`
    to a bare `list`, the provider was handed the word "object" and the model
    invented the rest.
    """
    rebuilt = schema_to_pydantic("DistillerOutput", json_schema())
    answer = rebuilt.model_validate(ANSWER)

    assert answer.inputs[1].owner == "remote_execution"
    assert answer.run_handles == ["python-simpson-20260809-120000"]
    assert answer.substitutions[0].literal == "0.0 3.0"


def test_the_kinds_reach_the_provider_as_an_enumeration() -> None:
    """Three values, not "a string" — so a fourth kind cannot be invented."""
    slot = json_schema()["$defs"]["DraftSlot"]["properties"]["kind"]

    assert slot["enum"] == ["given", "derived", "fixed"]
    assert "given = the caller supplies it" in slot["description"]


def test_a_draft_becomes_a_strict_method() -> None:
    from methods.model import Run, Step

    draft = MethodDraft.model_validate(ANSWER)
    # The owner and the steps come from the caller: they are facts the platform
    # holds, and a model asked for them answered a name with no namespace and a
    # tool call in the field that says what the run does.
    method, notes = to_method(
        draft,
        owner="devuser",
        steps=[Step(name="integrate", command="{interpreter} integrate.py")],
    )

    assert method.qualified == "devuser/simpson@0.1.0"
    assert notes == []
    assert isinstance(method.inputs["bounds"], GivenSlot)
    assert isinstance(method.inputs["interpreter"], DerivedSlot)
    assert isinstance(method.inputs["n"], FixedSlot)
    assert method.inputs["interpreter"].witness == {
        "value": "/usr/bin/python3",
        "for": "the python:3.11 container",
    }
    assert method.executable and not method.deterministic
    assert errors(validate(method)) == []
    assert "1. Wrote the deck." in method.body


def test_a_field_on_the_wrong_kind_is_dropped_loudly() -> None:
    """The flat transfer shape cannot forbid it — only the conversion can.

    And a draft that quietly lost a field is a draft that says something nobody
    wrote, so it is reported with the correction to make.
    """
    payload = {**ANSWER, "inputs": [
        {"name": "machine", "kind": "given", "type": "string", "witness_value": "python"},
    ]}
    method, notes = to_method(MethodDraft.model_validate(payload), owner="devuser")

    assert len(notes) == 1
    assert "dropped witness_value" in notes[0]
    assert "is `derived`, not `given`" in notes[0]
    assert isinstance(method.inputs["machine"], GivenSlot)


def test_the_reference_case_values_land_under_reference_never_on_the_slot() -> None:
    """A `given` slot may not carry a value; the reference case may.

    The distinction is the whole reason this field exists. On the slot, a number
    reads as a default nobody agreed to — under `reference:`, the same number is
    what one run was given, which is what an instantiation form can offer while
    saying where it comes from.
    """
    payload = {**ANSWER, "inputs": [
        {
            "name": "bounds",
            "kind": "given",
            "type": "string",
            "reference_value": "0.0 3.0",
        },
    ]}
    method, notes = to_method(MethodDraft.model_validate(payload), owner="devuser")

    assert notes == []
    assert method.reference.given == {"bounds": "0.0 3.0"}
    # And nothing landed on the slot itself: `extra="forbid"` would refuse it,
    # so this asserts the conversion never tries.
    assert method.inputs["bounds"].model_dump() == {
        "kind": "given",
        "type": "string",
        "unit": None,
        "note": None,
    }


def test_a_reference_value_on_a_derived_slot_is_dropped_loudly() -> None:
    """`witness` is that slot's record, and it obeys its own staleness rule.

    Letting a `derived` slot contribute to `reference.given` would smuggle the
    originating run's number back in as a given — which is exactly what the kind
    exists to prevent.
    """
    payload = {**ANSWER, "inputs": [
        {
            "name": "interpreter",
            "kind": "derived",
            "owner": "remote_execution",
            "rule": "the image may not expose python3",
            "reference_value": "/usr/bin/python3",
        },
    ]}
    method, notes = to_method(MethodDraft.model_validate(payload), owner="devuser")

    assert len(notes) == 1
    assert "dropped reference_value" in notes[0]
    assert method.reference.given == {}


def test_substitutions_regroup_by_file() -> None:
    """A list of triples in the schema — no structured schema expresses a
    free-key map of free-key maps — and the nested shape every stager wants."""
    draft = MethodDraft.model_validate(ANSWER)

    assert substitutions_by_file(draft) == {"params.txt": {"0.0 3.0": "{bounds}"}}


def test_optional_fields_may_be_omitted() -> None:
    """A model that answers with only what it has must not be refused for it."""
    minimal = {
        "name": "b",
        "version": "0.1.0",
        "title": "t",
        "requires": [],
        "reference_case": "c",
        "inputs": [],
        "run_handles": [],
        "checks_post": [],
        "what_was_done": "",
    }
    method, notes = to_method(MethodDraft.model_validate(minimal), owner="devuser")

    assert notes == []
    assert method.qualified == "devuser/b@0.1.0"


def test_a_missing_required_field_is_refused() -> None:
    """`name` is not something to guess at."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        MethodDraft.model_validate({k: v for k, v in ANSWER.items() if k != "name"})


def test_a_fixed_slot_with_nothing_frozen_becomes_given_loudly() -> None:
    """It used to be written as `kind: fixed` with the value dropped.

    `dumps` writes with `exclude_none`, so a `value: None` vanished from the
    file — and the draft could not be read back at all: "2 validation errors for
    Method", on a file this code had just written, with the missing field
    nowhere in sight, and a person asked to correct it by hand.
    """
    from methods.model import dumps, parse

    payload = {**ANSWER, "inputs": [
        {"name": "integrand_f", "kind": "fixed", "why": "hardcoded in the script"},
    ]}
    method, notes = to_method(MethodDraft.model_validate(payload), owner="devuser")

    assert len(notes) == 1 and "`fixed` with no value" in notes[0]
    assert isinstance(method.inputs["integrand_f"], GivenSlot)
    # And what was written can be read: that is the property that broke.
    assert parse(dumps(method)).inputs["integrand_f"].kind == "given"


def test_a_namespace_in_the_name_is_dropped_for_the_publisher_s() -> None:
    """The owner is who publishes, and the platform writes it.

    Asked for a full id, a model answered `simpson_integration_via_remote_execution`
    — a name with no namespace at all — and inventing one would have signed for
    somebody. So the field is the name alone, and a slash in it is the model
    answering a question it was not asked.
    """
    method, notes = to_method(
        MethodDraft.model_validate({**ANSWER, "name": "someone-else/simpson"}),
        owner="devuser",
    )

    assert method.qualified == "devuser/simpson@0.1.0"
    assert any("dropped the namespace" in note for note in notes)


def test_a_bare_slot_name_is_braced_rather_than_pasted() -> None:
    """Measured: `slot: "integrand_expression"`, which replaced
    `math.exp(-x * x)` with the WORD `integrand_expression` in a Python file.

    The staged file then had no placeholders at all, so it was frozen on its own
    case while claiming to be a template — and only `covers` noticed, one screen
    later, with a message about literal parts.
    """
    draft = MethodDraft.model_validate({**ANSWER, "substitutions": [
        {"file": "integrate.py", "literal": "math.exp(-x * x)", "slot": "f_expression"},
    ]})

    assert substitutions_by_file(draft) == {
        "integrate.py": {"math.exp(-x * x)": "{f_expression}"}
    }


def test_a_substitution_onto_something_that_is_not_a_slot_is_refused() -> None:
    """A placeholder nothing can fill is the failure this normalisation exists
    to prevent."""
    draft = MethodDraft.model_validate({**ANSWER, "substitutions": [
        {"file": "integrate.py", "literal": ":.8f", "slot": "result.precision"},
    ]})

    with pytest.raises(ValueError, match="does not name a slot"):
        substitutions_by_file(draft)
