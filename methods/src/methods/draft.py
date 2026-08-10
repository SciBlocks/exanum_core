"""The draft an agent answers with, and how it becomes a method.

The schema is **not defined here**. It lives in `draft_schema.yaml` and is read
into pydantic models by `schema_from_yaml` — one description, as data. Writing
it as Python classes would be a second definition of a format `model.py` already
owns, and it would drift the first time a slot gained a field.

What lives here is the **conversion**, which is logic and not a schema: the
transfer shape is flat and list-based because that is what a provider can be
held to, and the domain model is a discriminated union because that is what
makes a `derived` slot without a rule impossible. Meeting the two is a
translation, and it is the only place that knows both.

What the transfer schema cannot forbid, the conversion reports. A
`witness_value` on a `given` slot is dropped **loudly**: a draft that quietly
lost a field is a draft that says something nobody wrote.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from methods.model import (
    Checks,
    DerivedSlot,
    FixedSlot,
    GivenSlot,
    Method,
    Reference,
    Run,
    Step,
)
from methods.schema_from_yaml import load_models_from_yaml_file

SCHEMA_PATH = Path(__file__).with_name("draft_schema.yaml")

#: A slot name, and the same grammar `instantiate._PLACEHOLDER` substitutes on.
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: Built once, from the YAML. `MethodDraft` is what a provider is held to;
#: `json_schema()` below is what reaches an agent's `output_schema:`.
MODELS = load_models_from_yaml_file(str(SCHEMA_PATH))
MethodDraft = MODELS["MethodDraft"]


def json_schema() -> dict:
    """The draft's JSON Schema, for an agent's `output_schema:`.

    agent-slapsci rebuilds a model from this (`schema_to_pydantic`), so the shape
    makes a round trip: YAML → pydantic → JSON Schema → pydantic → provider. It
    survives because that converter keeps nesting; while it flattened, the
    provider was handed the word "object" and the model invented the rest.
    """
    return MethodDraft.model_json_schema()


#: Which fields belong to which kind. The transfer shape carries all of them
#: side by side — a flat object is what a provider can honour — so this is where
#: "a given slot has no owner" stops being a comment and starts being enforced.
_ALLOWED = {
    "given": {"type", "note", "reference_value"},
    "derived": {"owner", "rule", "witness_value", "witness_for"},
    "fixed": {"value", "why"},
}
_KIND_FIELDS = set().union(*_ALLOWED.values())


def to_method(
    draft: Any, *, owner: str = "", steps: list[Step] | None = None
) -> tuple[Method, list[str]]:
    """The strict model, and everything the conversion had to change.

    `owner` and `steps` come from the CALLER, because they are facts and not
    judgements. The owner is whoever is publishing — a model asked for it wrote
    `simpson_integration_via_remote_execution`, a name with no namespace at all,
    and inventing one would have signed for somebody. The steps are the commands
    the session submitted, taken from the platform's own record: asked for them,
    a model answered `hpc_submit(command=…)` with a `{job_handle}` placeholder
    naming no slot — a transcription of how an agent drives a run, in the field
    that says what the run does. What the model chooses is *which* runs the
    method is made of; what they were is not its to remember.
    """
    notes: list[str] = []
    inputs: dict[str, Any] = {}
    #: The reference case's values, collected off the `given` slots and stated
    #: under `reference:` — never on the slots themselves, where a value would
    #: read as a default nobody agreed to.
    reference_given: dict[str, Any] = {}

    for slot in draft.inputs:
        kind = slot.kind
        misplaced = sorted(
            field
            for field in _KIND_FIELDS - _ALLOWED[kind]
            if getattr(slot, field, None)
        )
        if misplaced:
            notes.append(
                f"{slot.name}: dropped {', '.join(misplaced)} — a `{kind}` slot has "
                f"no such field. If this value is decided by a pack each time, the "
                f"slot is `derived`, not `{kind}`."
            )

        if kind == "given":
            inputs[slot.name] = GivenSlot(
                type=slot.type or None, note=slot.note or None
            )
            if getattr(slot, "reference_value", None):
                reference_given[slot.name] = slot.reference_value
        elif kind == "derived":
            witness = None
            if slot.witness_value:
                witness = {"value": slot.witness_value}
                if slot.witness_for:
                    witness["for"] = slot.witness_for
            inputs[slot.name] = DerivedSlot(
                owner=slot.owner or "", rule=slot.rule or "", witness=witness
            )
        elif slot.value is None:
            # `fixed` with nothing frozen. Kept as `given`, loudly: refusing the
            # whole draft over one slot loses the other twenty, and writing the
            # slot as it came makes a file that cannot be read back.
            notes.append(
                f"{slot.name}: `fixed` with no value, kept as `given` — a frozen "
                f"slot with nothing frozen is a name. If it IS frozen, give the "
                f"value; if a pack decides it each time, it is `derived`."
            )
            inputs[slot.name] = GivenSlot(note=slot.why or None)
        else:
            inputs[slot.name] = FixedSlot(value=slot.value, why=slot.why or None)

    slug = str(draft.name).strip().strip("/").lower()
    if "/" in slug:
        # It was told not to, and the half it invents is the one that matters.
        owner_written, _, slug = slug.partition("/")
        notes.append(
            f"name: dropped the namespace {owner_written!r} — the owner is who "
            f"publishes, and the platform writes it. Kept {slug!r}."
        )

    method = Method(
        id=f"{owner or 'unknown'}/{slug}",
        version=draft.version,
        title=draft.title,
        requires=list(draft.requires or []),
        inputs=inputs,
        checks=Checks(
            pre=list(draft.checks_pre or []),
            gate=list(draft.checks_gate or []),
            post=list(draft.checks_post or []),
        ),
        reference=Reference(
            case=draft.reference_case or "unstated", given=reference_given
        ),
        run=Run(steps=list(steps or [])),
    )

    body = "\n## Steps\n\n" + ((draft.what_was_done or "").strip() or "…") + "\n"
    failed = (draft.what_did_not_work or "").strip()
    if failed:
        body += "\n## What did not work\n\n" + failed + "\n"
    method.body = body
    return method, notes


def placeholder(slot: str) -> str:
    """`{name}` from whatever the model answered.

    It writes the bare name about as often as the braced one — measured:
    `slot: "integrand_expression"`, which replaced `math.exp(-x * x)` with the
    WORD `integrand_expression` in a Python file. Nothing after that could tell
    the difference between a templated file and a frozen one: the staged file
    had no placeholders at all, so `render` substituted nothing and the method
    would have computed from the literal text. Only `covers` caught it, one
    screen later, with a message about literal parts.

    A name that is not a bare identifier is refused rather than braced: `{a.b}`
    and `{0}` are not slots, and a placeholder nothing can fill is the failure
    this normalisation exists to prevent.
    """
    name = str(slot).strip().strip("{}").strip()
    if not _IDENTIFIER.match(name):
        raise ValueError(
            f"{slot!r} does not name a slot. A substitution replaces a literal "
            f"with one slot, written `{{name}}` — nothing else can be filled."
        )
    return "{" + name + "}"


def substitutions_by_file(draft: Any) -> dict[str, dict[str, str]]:
    """`{file: {literal: slot}}` — the shape the file stager wants.

    A list of triples in the schema and a nested mapping here, because a
    free-key map of free-key maps is what no structured schema expresses and
    what every stager wants. The slot is normalised on the way through: see
    `placeholder`.
    """
    grouped: dict[str, dict[str, str]] = {}
    for entry in draft.substitutions or []:
        grouped.setdefault(entry.file, {})[entry.literal] = placeholder(entry.slot)
    return grouped
