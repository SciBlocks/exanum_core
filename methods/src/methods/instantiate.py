"""Turning a method into one concrete run.

The method says *how one goes about it*. Instantiating it produces *this*
calculation: the same procedure, a different system, possibly a different
machine. Three moves, and only the second can need a model.

    resolve   every slot gets a value, and a record of WHO decided it
    review    the person sees the diff against the run that established it
    render    the files and the command, with `{slot}` substituted

**How a value was resolved travels with it.** `typed`, `carried`, `witness` or
`pack:<name>` — because a run whose `derived` values came from a model is not
the same evidence as one where a person typed them, and six months later nothing
else distinguishes a truth run from a suggested one. It is the same discipline as
§5's three warrants, applied to an input rather than to a fact.

**A witness is offered only while the givens have not moved.** Pre-filling a
`derived` slot with the value the originating run used is convenient and is
exactly the mistake the kind exists to prevent — a cutoff that followed
hydrogen's pseudopotential is wrong for nitrogen. So: while every `given` still
matches the reference case, the witnesses are valid and carried; the moment one
changes, they are dropped and the slot is reported as **needing a decision**.
That is the physics, not a policy.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from methods.model import DerivedSlot, FixedSlot, GivenSlot, Method


def digest_bytes(data: bytes) -> str:
    """The same `"sha256:<hex>"` provenance uses. Duplicated rather than
    imported: `methods` must not depend on `provenance` to read its own files."""
    return "sha256:" + hashlib.sha256(data).hexdigest()

#: How a value came to be. Recorded per slot and carried into the capsule.
TYPED = "typed"          #: a person entered it
CARRIED = "carried"      #: copied from a `fixed` slot — the file decided
WITNESS = "witness"      #: the originating run's value, and the givens have not moved
PACK = "pack"            #: a pack was asked; the prefix of `pack:<name>`

_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


@dataclass
class Resolved:
    """One slot, its value, and who decided."""

    name: str
    kind: str
    value: Any = None
    how: str = ""
    #: Why, when a pack decided. Kept so the diff a person approves says more
    #: than "it changed".
    because: str = ""

    @property
    def settled(self) -> bool:
        return self.how != ""


@dataclass
class Resolution:
    method: Method
    slots: dict[str, Resolved] = field(default_factory=dict)
    #: `given` names whose value differs from the reference case's, if one was
    #: supplied. What makes the witnesses stale.
    moved: list[str] = field(default_factory=list)

    @property
    def unsettled(self) -> list[str]:
        """Slots still without a value. Nothing runs while this is non-empty."""
        return [n for n, r in self.slots.items() if not r.settled]

    @property
    def needs_a_pack(self) -> list[str]:
        """Unsettled `derived` slots — the ones a pack has to be asked about."""
        return [
            n
            for n, r in self.slots.items()
            if not r.settled and r.kind == "derived"
        ]

    @property
    def values(self) -> dict[str, Any]:
        return {n: r.value for n, r in self.slots.items() if r.settled}

    def provenance(self) -> dict[str, str]:
        return {n: r.how for n, r in self.slots.items() if r.settled}


def resolve(
    method: Method,
    given: dict[str, Any] | None = None,
    *,
    reference_given: dict[str, Any] | None = None,
    decided: dict[str, tuple[Any, str]] | None = None,
) -> Resolution:
    """Work out every slot's value, and say which ones are still open.

    `given` is what the person supplied. `reference_given` is what the run that
    established the method was given — when it is known and still matches, the
    witnesses hold. `decided` is `{slot: (value, why)}` from a pack that was
    asked.
    """
    given = given or {}
    decided = decided or {}
    resolution = Resolution(method=method)

    if reference_given:
        resolution.moved = sorted(
            name
            for name, value in given.items()
            if name in reference_given and reference_given[name] != value
        )
    else:
        # Nothing to compare against: treat the case as moved, which is the
        # conservative reading. A witness offered against an unknown reference
        # is a number with a story nobody checked.
        resolution.moved = sorted(given)

    for name, slot in method.inputs.items():
        entry = Resolved(name=name, kind=slot.kind)

        if isinstance(slot, FixedSlot):
            entry.value, entry.how = slot.value, CARRIED
        elif isinstance(slot, GivenSlot):
            if name in given:
                entry.value, entry.how = given[name], TYPED
        elif isinstance(slot, DerivedSlot):
            if name in given:
                # A person may decide a derived slot themselves, and it is
                # recorded as TYPED rather than as the pack's answer. This is
                # the deterministic mode: every value comes from a human or from
                # the file, so no model is in the loop and the run is a truth
                # run. Attributing it to the pack would be the more flattering
                # lie and the one that matters — nobody could later tell which
                # values a specialist actually decided.
                entry.value, entry.how = given[name], TYPED
            elif name in decided:
                entry.value, entry.because = decided[name]
                entry.how = f"{PACK}:{slot.owner}"
            elif not resolution.moved and slot.witness is not None:
                # The givens are exactly the reference case's, so the value the
                # originating run used is still the right one — this is the
                # replay-shaped instantiation, and it needs no model.
                entry.value, entry.how = slot.witness.get("value"), WITNESS
                entry.because = slot.rule
        resolution.slots[name] = entry

    return resolution


class Unrendered(ValueError):
    """The template names something the resolution does not hold."""


def render(
    method: Method,
    values: dict[str, Any],
    files_dir: Path | str | None = None,
) -> dict[str, Any]:
    """The concrete inputs and command for these values.

    Every run file is read from `files_dir` — beside the method — and
    **verified against its digest** before anything is substituted. A method
    whose script has been edited since it was validated is not the method that
    was validated, and the difference would surface as a wrong number rather
    than as an error.

    A file carrying `{slot}` placeholders is rendered; one carrying none comes
    through unchanged. Raises rather than leaving a placeholder in place: a
    command still holding `{ecutwfc}` fails far from here, and a FILE that did
    would not fail at all — it would compute from the literal text.
    """
    if method.run is None:
        raise Unrendered(
            f"{method.qualified} carries no `run:` block. It is documentation: "
            f"readable and correctable, and not executable without somebody "
            f"rebuilding the commands from its prose."
        )

    def fill(template: str, where: str) -> str:
        """Substitute the slots and **nothing else**.

        A run file has braces of its own. `integrate.py` writes its result with
        `f"{result:.8f}"`, and `string.Formatter().vformat` parses every field
        it finds — so it looked `result` up among the slots, missed, and the
        rendering died on a method that was perfectly well formed. Worse, the
        two halves of this function disagreed: the check above uses
        `_PLACEHOLDER`, which matches bare identifiers only, so it reported
        nothing missing a line before `vformat` exploded.

        One grammar now, used by both: `{slot}` with a bare identifier is
        substituted, every other brace passes through untouched. A Python
        f-string, a LaTeX macro and a JSON body all survive being a run file.
        """
        missing = sorted(
            {n for n in _PLACEHOLDER.findall(template) if n not in values}
        )
        if missing:
            raise Unrendered(
                f"{where} needs {', '.join(missing)}, which nothing resolved."
            )
        return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), template)

    files: dict[str, str] = {}
    for name, digest in method.run.files.items():
        if files_dir is None:
            raise Unrendered(
                f"{method.qualified} carries run files ({name}) and nothing "
                f"said where they live."
            )
        path = Path(files_dir) / Path(name).name
        if not path.is_file():
            raise Unrendered(f"the run file {name!r} is missing from {files_dir}")
        data = path.read_bytes()
        actual = digest_bytes(data)
        if actual != digest:
            raise Unrendered(
                f"the run file {name!r} has drifted: the method was validated "
                f"against {digest}, the file on disk is {actual}. A method whose "
                f"script has been edited since is not the method that was "
                f"validated."
            )
        files[name] = fill(data.decode("utf-8"), f"file {name}")

    steps = [
        {
            "name": step.name or f"step-{i + 1}",
            "container": step.container,
            "command": fill(step.command, f"the command of step {i + 1}"),
            "outputs": list(step.outputs),
        }
        for i, step in enumerate(method.run.steps)
    ]
    return {
        "files": files,
        "steps": steps,
        "upload": [fill(path, "an upload path") for path in method.run.upload],
        "outputs": list(method.run.outputs),
    }


def uncovered(template: str, concrete: str) -> str | None:
    """The first literal of `template` that is not in `concrete`, in order.

    The *reason*, not the verdict. "its literal parts are not in it, in order"
    states a conclusion nobody can act on; the fragment that failed to match is
    what tells a person whether the script was edited after the run or the
    templating went wrong — two different problems with two different fixes.
    """
    literals = [part for part in _PLACEHOLDER.split(template)[::2] if part]
    position = 0
    for literal in literals:
        found = concrete.find(literal, position)
        if found < 0:
            return literal
        position = found + len(literal)
    return None


def covers(template: str, concrete: str) -> bool:
    """Whether `template` could have produced `concrete` by substitution.

    Checked at promotion, when a method's run file is a template and the capsule
    holds the concrete file that actually ran. The literal parts of the template
    must appear in the concrete file, in order — anything else means the
    templating does not describe what happened, and the method would ship a file
    that never ran.

    It cannot verify the values (they are not in the method), and it is not
    trying to: what it catches is a template edited into something else, which
    is the failure that would otherwise reach a reader as a working method.
    """
    return uncovered(template, concrete) is None


def command_files(method: Method) -> set[str]:
    """The file names the commands mention, across every step.

    What must not be deselected: nothing else would put them in the run
    directory, and the method would fail on its first instantiation.
    """
    if method.run is None:
        return set()
    found: set[str] = set()
    for step in method.run.steps:
        words = re.split(r"[\s;|&<>()]+", step.command)
        found |= {w for w in words if w in method.run.files}
    return found

