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

from methods.model import ID, USES, VERSION, DerivedSlot, Method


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
