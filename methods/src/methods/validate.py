"""What makes a method usable, and what makes it merely well-formed.

Two levels, and the line between them is deliberate.

An **error** means the file is not a method. It would mislead: a `derived` slot
naming a pack that will not be attached looks like a decision someone will make
and is a number nobody will ever re-decide; an unpinned `uses:` makes the method
mean something different next month with nothing in the file to show for it.

A **warning** means it is a method and a weak one. No reference capsule — then it
is a claim rather than a reproducible claim, and nobody can verify it by running
it. No validator — then nothing has been through §9's one structural human step.
Warnings are not errors because a method has to exist before it can be validated;
the capture gesture writes a draft and the human turns it into something the
warnings stop complaining about.

**Refusal is separate from validation**, and stronger. A method is content a
model reads and acts on: it says "attach these packs, run this command", and it
may arrive from somewhere. `refusal()` answers whether attaching what it asks for
is allowed at all, through the same `Pack.refusal()` that `use_pack` goes
through — §11's reasoning, where the threat is not the user.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import re

from methods.model import ID, USES, VERSION, DerivedSlot, FixedSlot, Method

#: Names that usually mean "where this ran" rather than "how it is done".
#: Heuristic and over-reporting on purpose, like a capsule's external
#: references: it feeds a warning a human reads, not a decision anything takes.
_TARGET_WORDS = re.compile(
    r"machine|cluster|host|centre|center|partition|queue|scheduler|account",
    re.IGNORECASE,
)

#: The same placeholder grammar `instantiate.render` substitutes on. Duplicated
#: rather than imported so `validate` stays readable on its own; if one moves,
#: this one has to move with it.
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")

#: `name(arg=...)` — a Python call, which is how an agent talks to a tool and
#: not how a job runs a code.
_A_CALL = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\(.*\)$", re.DOTALL)


@dataclass(frozen=True)
class Problem:
    level: str  # error | warning
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.level:7} {self.where}: {self.message}"


def validate(method: Method) -> list[Problem]:
    """Every problem, errors first. An empty list means both levels are clean."""
    found: list[Problem] = []

    if not ID.match(method.id):
        found.append(
            Problem(
                "error",
                "id",
                f"{method.id!r} is not 'owner/name' in lowercase. Namespaced from "
                "the first local file: the day methods are shared, the namespace "
                "is what keeps two people's atomisation-energy-qe apart, and "
                "renaming a library later is the expensive part",
            )
        )
    if not VERSION.match(method.version):
        found.append(
            Problem(
                "error", "version", f"{method.version!r} is not a semantic version"
            )
        )

    for name in method.requires:
        if "/" in name or "\\" in name or name.startswith("."):
            found.append(
                Problem(
                    "error",
                    f"requires[{name}]",
                    "a required pack is named, never pathed. A method is content "
                    "a model reads; a path here is a config outside the packs "
                    "root away from being attached",
                )
            )

    for entry in method.uses:
        if not USES.match(entry):
            found.append(
                Problem(
                    "error",
                    f"uses[{entry}]",
                    "must be 'owner/name@x.y.z'. An unpinned dependency makes "
                    "this method mean something different next month, with "
                    "nothing in the file to show for it",
                )
            )

    required = set(method.requires)
    for name, slot in method.inputs.items():
        if not isinstance(slot, DerivedSlot):
            continue
        if slot.owner not in required:
            found.append(
                Problem(
                    "error",
                    f"inputs.{name}",
                    f"decided by {slot.owner!r}, which is not in requires:. The "
                    "pack that owns the rule will not be attached, so the slot "
                    "looks like a decision someone will make and is a number "
                    "nobody will ever re-decide",
                )
            )

    for name, slot in method.inputs.items():
        if isinstance(slot, FixedSlot) and _TARGET_WORDS.search(name):
            found.append(
                Problem(
                    "warning",
                    f"inputs.{name}",
                    "this looks like an execution target, and a target is not "
                    "part of a method. Freezing it makes the method unusable "
                    "anywhere else — the same container on another centre is "
                    "the normal case, not an exception. Make it `given`. The "
                    "CONTAINER does belong to the method: it fixes the code "
                    "version, which is what the results depend on.",
                )
            )

    # Every `{placeholder}` must name a slot. Nothing else can fill one — not
    # the environment, not a path, not a value a tool returned mid-run — so a
    # command holding `{job_handle}` cannot render, and finding that out at
    # instantiation means finding it out in front of somebody trying to compute
    # something. `render()` raises there; this says it here.
    for index, step in enumerate(method.run.steps if method.run else []):
        for name in sorted(set(_PLACEHOLDER.findall(step.command))):
            if name not in method.inputs:
                found.append(
                    Problem(
                        "error",
                        f"run.steps[{index}].command",
                        f"{{{name}}} names no slot, so nothing can fill it. A "
                        f"placeholder is replaced by a slot's resolved value and "
                        f"by nothing else — a handle a tool returned mid-run is "
                        f"not a value this method holds",
                    )
                )
        # A tool call is not a command line. `hpc_submit(...)` is how an AGENT
        # submits; what belongs here is what runs INSIDE the job, and a method
        # carrying the submission would submit a submission.
        if _A_CALL.match(step.command.strip()):
            found.append(
                Problem(
                    "warning",
                    f"run.steps[{index}].command",
                    "this reads as a tool call rather than a command line. The "
                    "steps are what runs inside the job; submitting, polling and "
                    "fetching are how a run is driven, not part of what it does",
                )
            )

    if method.reference is None or not method.reference.capsule:
        found.append(
            Problem(
                "warning",
                "reference.capsule",
                "no capsule: this is a claim rather than a reproducible one. The "
                "capsule is the method's own test, and what lets a reader verify "
                "it by re-running instead of by trusting",
            )
        )
    if not method.validated_by:
        found.append(
            Problem(
                "warning",
                "validated_by",
                "nobody has put their name to this. A draft the capture gesture "
                "wrote is not yet a method a human corrected",
            )
        )
    if not method.checks.post:
        found.append(
            Problem(
                "warning",
                "checks.post",
                "nothing says the result is plausible, so a wrong answer that "
                "does not crash passes unremarked — which is the failure this "
                "whole architecture is about",
            )
        )
    if not method.inputs:
        found.append(
            Problem(
                "warning",
                "inputs",
                "no slots: nothing here can be re-used for another system, which "
                "is what separates a method from a transcript",
            )
        )

    given = method.slots("given")
    if given and method.reference is not None and not method.reference.given:
        missing = ", ".join(sorted(set(given) - set(method.reference.given)))
        found.append(
            Problem(
                "warning",
                "reference.given",
                f"the reference case records no value for {missing}. The "
                f"instantiation form then opens on empty fields, and — worse — "
                f"every `derived` witness is stale by construction, because "
                f"staleness is decided by comparing the givens against the "
                f"reference's and there is nothing to compare with",
            )
        )

    found.sort(key=lambda p: (p.level != "error", p.where))
    return found


def errors(problems: list[Problem]) -> list[Problem]:
    return [p for p in problems if p.level == "error"]


def refusal(method: Method, packs_root: Path | str) -> str | None:
    """Why this method may not be attached to a conversation, or None.

    A string and not a bool: whoever is refused — a model, most often — can only
    report honestly if it is told what was wrong.

    Every required pack goes through `Pack.refusal()`, the same check `use_pack`
    performs and for the same reason: a method is a file living beside a
    workspace an agent can write into, and one that could pull in a pack
    declaring `web` would have widened its own reach with nobody deciding
    anything.

    What this does **not** do is bound a method to the packs a session already
    granted. That is a session-level question and it is owed; here the answer is
    only whether what the method asks for is attachable at all.
    """
    from pack_kit.registry import find_installed

    for name in method.requires:
        if "/" in name or "\\" in name or name.startswith("."):
            return (
                f"method '{method.id}' requires {name!r}, which is a path and not "
                f"a pack name. Refused before anything resolves it."
            )
        pack = find_installed(name, packs_root)
        if pack is None:
            return (
                f"method '{method.id}' requires pack '{name}', which is not "
                f"installed. Nothing here can attach it, and running the method "
                f"without it would silently drop whatever that pack decides."
            )
        refused = pack.refusal()
        if refused:
            return f"method '{method.id}' cannot be attached — {refused}"
    return None
