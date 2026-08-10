"""The format, and what it refuses to call a method.

The tests worth reading are the ones where a file parses, looks reasonable, and
is rejected anyway: a `derived` slot whose owner will not be attached, an
unpinned `uses:`, a required pack given as a path. Each is a way of looking like
a decision while being a number nobody will re-decide — which is the exact
failure the three kinds of slot exist to prevent.
"""

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from methods import (
    DerivedSlot,
    FixedSlot,
    GivenSlot,
    Method,
    dumps,
    errors,
    load,
    parse,
    refusal,
    validate,
)

GOOD = """---
id: yopla/atomisation-energy-qe
version: 1.2.0
title: Atomisation energy of a small molecule
requires: [quantum_espresso, remote_execution]
uses: [yopla/converged-total-energy-qe@1.1.0]
inputs:
  system:
    kind: given
    type: structure
  ecutwfc:
    kind: derived
    owner: quantum_espresso
    rule: 8-12x the cutoff the UPF suggests
    witness: {value: 60, unit: Ry, for: "H, ONCV"}
  pseudo_dir:
    kind: fixed
    value: ./
    why: the capsule carries the UPFs beside the deck
checks:
  post: [the result is positive]
reference:
  case: H2
  capsule: capsule-7f3a11
  given: {system: H2}
validated_by: yopla
validated_on: 2026-08-08
---

## Steps

1. Prepare the deck.
"""


def test_parsing_reads_the_contract_and_the_prose(tmp_path) -> None:
    method = parse(GOOD)

    assert method.id == "yopla/atomisation-energy-qe"
    assert method.owner == "yopla"
    assert method.qualified == "yopla/atomisation-energy-qe@1.2.0"
    assert isinstance(method.inputs["ecutwfc"], DerivedSlot)
    assert isinstance(method.inputs["system"], GivenSlot)
    assert isinstance(method.inputs["pseudo_dir"], FixedSlot)
    assert method.body.startswith("\n## Steps")


def test_the_body_survives_a_round_trip_byte_for_byte() -> None:
    """A format that reflows someone's prose is a format they stop editing."""
    method = parse(GOOD)
    again = parse(dumps(method))

    assert again.body == method.body
    assert again.model_dump(exclude={"body"}) == method.model_dump(exclude={"body"})


def test_a_file_without_front_matter_is_not_a_method() -> None:
    with pytest.raises(ValueError, match="front matter"):
        parse("# Just some notes\n")


def test_a_derived_slot_without_a_rule_will_not_parse() -> None:
    """Structural, not a lint.

    A derived slot recording only a number is a frozen value wearing the word
    "derived", and that is precisely what the format exists to make impossible.
    """
    text = GOOD.replace("    rule: 8-12x the cutoff the UPF suggests\n", "")
    with pytest.raises(ValidationError):
        parse(text)


def test_a_fixed_slot_needs_a_value() -> None:
    text = GOOD.replace("    value: ./\n", "")
    with pytest.raises(ValidationError):
        parse(text)


def test_a_given_slot_cannot_carry_a_value() -> None:
    """It would become a default nobody agreed to, under the word 'given'."""
    text = GOOD.replace(
        "  system:\n    kind: given\n    type: structure\n",
        "  system:\n    kind: given\n    type: structure\n    value: H2\n",
    )
    with pytest.raises(ValidationError):
        parse(text)


# ---------------------------------------------------------------------------
# Errors: it looks like a method and would mislead
# ---------------------------------------------------------------------------


def test_a_good_method_validates_clean() -> None:
    assert validate(parse(GOOD)) == []


def test_an_unnamespaced_id_is_an_error() -> None:
    problems = validate(parse(GOOD.replace("yopla/atomisation", "atomisation")))
    assert [p.where for p in errors(problems)] == ["id"]


def test_a_derived_owner_outside_requires_is_an_error() -> None:
    """The pack that owns the rule will not be attached, so nothing re-decides
    it — the slot is a frozen number with a story attached."""
    problems = validate(
        parse(GOOD.replace("requires: [quantum_espresso, remote_execution]",
                           "requires: [remote_execution]"))
    )
    assert [p.where for p in errors(problems)] == ["inputs.ecutwfc"]


def test_an_unpinned_dependency_is_an_error() -> None:
    problems = validate(
        parse(GOOD.replace("yopla/converged-total-energy-qe@1.1.0",
                           "yopla/converged-total-energy-qe"))
    )
    assert errors(problems) and "unpinned" in errors(problems)[0].message


def test_a_required_pack_given_as_a_path_is_an_error() -> None:
    """A method is content a model reads and acts on.

    Two errors, not one: pathing the requirement also orphans the derived slot
    that named the pack. Both are true and both are reported — the file has to
    be fixed in two places, and pointing at only one of them would send an
    author round twice.
    """
    problems = errors(
        validate(parse(GOOD.replace("[quantum_espresso,", "[../../etc/quantum_espresso,")))
    )
    messages = " ".join(p.message for p in problems)

    assert {p.where for p in problems} == {
        "inputs.ecutwfc",
        "requires[../../etc/quantum_espresso]",
    }
    assert "never pathed" in messages


def test_a_non_semantic_version_is_an_error() -> None:
    problems = validate(parse(GOOD.replace("version: 1.2.0", "version: latest")))
    assert [p.where for p in errors(problems)] == ["version"]


# ---------------------------------------------------------------------------
# Warnings: it is a method, and a weak one
# ---------------------------------------------------------------------------


def test_a_method_without_a_capsule_is_a_claim() -> None:
    problems = validate(parse(GOOD.replace("  capsule: capsule-7f3a11\n", "")))

    assert errors(problems) == []
    assert [p.where for p in problems] == ["reference.capsule"]


def test_an_unvalidated_draft_warns_and_does_not_fail() -> None:
    """The capture gesture writes drafts. A method has to exist before a human
    can correct it."""
    problems = validate(parse(GOOD.replace("validated_by: yopla", "validated_by: null")))

    assert errors(problems) == []
    assert any(p.where == "validated_by" for p in problems)


def test_freezing_the_machine_warns() -> None:
    """A target is not part of a method.

    The same container on another centre is the normal case, not an exception —
    running on Jean Zay instead of a laptop must not require a new method. The
    CONTAINER is the opposite: it fixes the code version, which is what the
    results depend on, so it belongs in the file.
    """
    with_target = GOOD.replace(
        "  pseudo_dir:\n    kind: fixed\n    value: ./",
        "  machine:\n    kind: fixed\n    value: jean-zay-cpu",
    )
    problems = validate(parse(with_target))

    assert errors(problems) == []
    machine = next(p for p in problems if p.where == "inputs.machine")
    assert "execution target" in machine.message and "given" in machine.message


def test_the_same_slot_as_given_does_not_warn() -> None:
    as_given = GOOD.replace(
        "  pseudo_dir:\n    kind: fixed\n    value: ./\n    why: the capsule carries the UPFs beside the deck",
        "  machine:\n    kind: given\n    type: string",
    )
    assert not any(p.where == "inputs.machine" for p in validate(parse(as_given)))


def test_no_post_check_warns() -> None:
    problems = validate(parse(GOOD.replace("  post: [the result is positive]", "  post: []")))
    assert any(p.where == "checks.post" for p in problems)


# ---------------------------------------------------------------------------
# Refusal: stronger than validation, and about what may be attached
# ---------------------------------------------------------------------------


def _pack(root: Path, name: str, block: dict, agents: dict | None = None) -> None:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "config.yaml").write_text(
        yaml.safe_dump({"pack": block, "agents": agents or {}}), encoding="utf-8"
    )


def test_a_method_requiring_a_scraping_pack_is_refused(tmp_path) -> None:
    """The same check `use_pack` performs, for the same reason: a method could
    otherwise widen an agent's reach with nobody deciding anything."""
    _pack(
        tmp_path,
        "scraper",
        {"version": "0.1.0"},
        {"lead": {"tools": {"builtin": ["web", "files"]}}},
    )
    method = Method(id="a/b", version="1.0.0", requires=["scraper"])

    refused = refusal(method, tmp_path)
    assert refused and "web" in refused


def test_a_privileged_pack_declared_in_writing_is_allowed(tmp_path) -> None:
    _pack(
        tmp_path,
        "runner",
        {"version": "0.1.0", "surface": "privileged"},
        {"lead": {"tools": {"builtin": ["shell"]}}},
    )
    method = Method(id="a/b", version="1.0.0", requires=["runner"])

    assert refusal(method, tmp_path) is None


def test_a_missing_pack_is_refused_rather_than_ignored(tmp_path) -> None:
    """Running without it would silently drop whatever that pack decides."""
    method = Method(id="a/b", version="1.0.0", requires=["not_installed"])

    refused = refusal(method, tmp_path)
    assert refused and "not installed" in refused


def test_a_pathed_requirement_is_refused_before_anything_resolves_it(
    tmp_path,
) -> None:
    method = Method(id="a/b", version="1.0.0", requires=["../../packs/scraper"])

    refused = refusal(method, tmp_path)
    assert refused and "path" in refused


# ---------------------------------------------------------------------------
# The template is the reference, so it has to hold
# ---------------------------------------------------------------------------


def test_the_template_parses_and_has_no_errors() -> None:
    template = Path(__file__).resolve().parents[2] / "method_library" / "_template.md"
    method = load(template)
    problems = validate(method)

    assert errors(problems) == []
    # Exactly the state a captured draft is in: well-formed, nobody's yet.
    assert {p.where for p in problems} == {"reference.capsule", "validated_by"}


def test_the_cli_fails_on_errors_and_tolerates_warnings(tmp_path, capsys) -> None:
    """A draft has to exist before a human can correct it, so warnings do not
    fail — but `--strict` is what a shared library would gate on."""
    from methods.__main__ import main

    (tmp_path / "weak.md").write_text(GOOD.replace("validated_by: yopla", "validated_by: null"))
    (tmp_path / "broken.md").write_text(GOOD.replace("version: 1.2.0", "version: latest"))

    assert main([str(tmp_path / "weak.md")]) == 0
    assert main([str(tmp_path / "weak.md"), "--strict"]) == 1
    assert main([str(tmp_path / "broken.md")]) == 1
    assert "version" in capsys.readouterr().out


def test_the_cli_reports_a_malformed_file_rather_than_crashing(
    tmp_path, capsys
) -> None:
    from methods.__main__ import main

    (tmp_path / "notes.md").write_text("# just some notes\n")

    assert main([str(tmp_path)]) == 1
    assert "front matter" in capsys.readouterr().out


def test_the_template_is_generic_and_therefore_refused(tmp_path) -> None:
    """A template names no real pack, and is refused for exactly that reason.

    That is the correct answer, not a defect. A template carrying one code's
    packs and parameters is not a template — it is that code's method with the
    numbers taken out, and copying it for another code leaves its leftovers
    behind. So `--packs-root` fails here until `requires:` is filled in.
    """
    root = Path(__file__).resolve().parents[2]
    method = load(root / "method_library" / "_template.md")

    assert all(name.startswith("<") for name in method.requires)
    refused = refusal(method, root / "packs")
    assert refused and "not installed" in refused


def test_a_placeholder_naming_no_slot_is_an_error() -> None:
    """Nothing else can fill one, so it cannot render — and finding that out at
    instantiation means finding it out in front of somebody computing."""
    from methods.model import Method, Run, Step
    from methods.validate import validate

    method = Method(
        id="devuser/x",
        version="0.1.0",
        run=Run(steps=[Step(command="python3 run.py {job_handle}")]),
    )

    problem = next(p for p in validate(method) if "job_handle" in p.message)
    assert problem.level == "error"
    assert problem.where == "run.steps[0].command"


def test_a_tool_call_in_a_step_is_flagged() -> None:
    """`hpc_submit(...)` is how an agent submits; a step is what runs inside the
    job. A method carrying the submission would submit a submission."""
    from methods.model import Method, Run, Step
    from methods.validate import validate

    method = Method(
        id="devuser/x",
        version="0.1.0",
        run=Run(steps=[Step(command='hpc_submit(command="python3 run.py")')]),
    )

    problem = next(p for p in validate(method) if "tool call" in p.message)
    assert problem.level == "warning"
