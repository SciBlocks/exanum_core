"""The method format: a procedure with named decision points.

A method is the *class* — how one goes about it. The capsule is the instance.
See `Architecture.md` §8.

**It is not a parameterised script**, and the difference is the whole design. The
naive form fails on its first re-use and fails quietly: an atomisation energy
that worked for H2, replayed for N2 by "changing the atoms", keeps hydrogen's
cutoff, keeps a cell that does not hold the N≡N bond, and keeps an unpolarised
atomic reference for a species with three unpaired 2p electrons. Every one of
those produces a number and none of them crashes.

So a slot says **who decides it and when**:

* `given` — the user supplies it at instantiation: the system, the chemistry;
* `derived` — the owning pack is asked again at instantiation. The method records
  **the rule and its owner**, never the number. The value the originating run
  used stays beside it as a *witness*, so a reader sees both;
* `fixed` — verified once and frozen. Changing one is not a run variant, it is a
  new version of the method.

> A script freezes the numbers. A method freezes the decisions and their owners.

The kinds are a discriminated union rather than one model with optional fields:
a `derived` slot with no `owner` and no `rule` is then a *parse* error and not a
lint, which is the difference between a rule that holds and a rule that is
remembered. It is also exactly what a frozen number pretending to be a decision
would look like.

**Markdown with front-matter, and that is a decision.** The executor is an agent,
not a DAG engine; what is needed is a procedure document a physicist will
actually correct. The body is preserved byte for byte through a load/dump cycle,
because a format that reflows someone's prose is a format they stop editing.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

SCHEMA_VERSION = "0.1.0"

#: `owner/name`, both lowercase slugs. Namespaced from the first local file:
#: renaming two hundred methods once a library exists is the expensive part, and
#: the day methods are shared the namespace is what keeps two people's
#: `atomisation-energy-qe` apart.
ID = re.compile(r"^[a-z0-9][a-z0-9_-]*/[a-z0-9][a-z0-9._-]*$")

#: Semantic version. `fixed` slots moving is what increments it.
VERSION = re.compile(r"^\d+\.\d+\.\d+$")

#: A `uses:` entry: an id, pinned to a version. An unpinned dependency makes a
#: method mean something different next month with nothing to show for it.
USES = re.compile(r"^(?P<id>[a-z0-9][a-z0-9_-]*/[a-z0-9][a-z0-9._-]*)@(?P<version>\d+\.\d+\.\d+)$")

_FRONT_MATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)


class GivenSlot(BaseModel):
    """Supplied by the user at instantiation."""

    # Unknown keys are refused, here and on every model below. Pydantic ignores
    # them by default, which means a `value:` written on a `given` slot vanishes
    # and the author believes it took — a default nobody agreed to, under the
    # word "given". This is a format humans hand-edit; a silently dropped key is
    # the worst outcome available.
    model_config = ConfigDict(extra="forbid")

    kind: Literal["given"] = "given"
    type: str | None = Field(default=None, description="structure, float, path…")
    unit: str | None = None
    note: str | None = None


class DerivedSlot(BaseModel):
    """Re-decided at instantiation by the pack that owns the question.

    `owner` and `rule` are required, and that is the point of this class: a
    derived slot recording only a number is a frozen value wearing the word
    "derived". The `witness` is what the originating run used — kept so a reader
    can see the rule and an instance of it at once, never so it can be reused as
    a default.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["derived"] = "derived"
    owner: str = Field(description="the pack that decides this, by name")
    rule: str = Field(description="how it is decided, in words the owner can act on")
    witness: dict[str, Any] | None = Field(
        default=None, description="the value the originating run used, and for what"
    )


class FixedSlot(BaseModel):
    """Verified once and frozen. Changing one is a new version of the method."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["fixed"] = "fixed"
    value: Any
    why: str | None = Field(default=None, description="what verified it")

    @field_validator("value")
    @classmethod
    def _frozen_on_something(cls, value: Any) -> Any:
        """A frozen slot with nothing frozen is a name.

        Refused at CONSTRUCTION, and that is the point. `dumps` writes with
        `exclude_none`, so a `value: None` vanished from the file — and the
        draft that came back could not be re-read at all: "2 validation errors
        for Method", on a file this code had just written, with the field it was
        complaining about nowhere in sight. A shape that cannot survive its own
        serialisation must not be constructible.
        """
        if value is None:
            raise ValueError(
                "a `fixed` slot needs a value — it is what was verified and "
                "frozen. If the value is not known here, the slot is `given`; "
                "if a pack decides it each time, it is `derived`."
            )
        return value


Slot = Annotated[Union[GivenSlot, DerivedSlot, FixedSlot], Field(discriminator="kind")]


class Step(BaseModel):
    """One execution of a method. A method usually has more than one.

    An atomisation energy is a total energy run three times; a calculation
    followed by a rendering is two containers. A single command was the wrong
    shape, and the format carries the list rather than making every multi-step
    procedure a composition of methods that are not separately meaningful.

    Steps run **in order, in the same run directory**, so a later one reads what
    an earlier one wrote. `container` defaults to the method's; naming another
    is what a post-processing step does.
    """

    model_config = ConfigDict(extra="forbid")

    name: str = ""
    #: The image this step runs in, when it is not the method's own.
    container: str | None = None
    #: The command line, as a template. One line or several.
    command: str
    #: What this step is expected to produce, by name.
    outputs: list[str] = Field(default_factory=list)


class Run(BaseModel):
    """The executable half of a method: what to write, and what to launch.

    The body of a method is prose, on purpose — it is what a person corrects.
    But prose does not execute, so re-running a method for another case needed a
    model to read it and rebuild the commands, every time, even when there was
    nothing to decide. This block is what makes that mechanical.

    `{slot}` placeholders are substituted with the resolved value of the slot of
    that name — and only with slots: nothing here reaches the environment, the
    host or a path of its own. A method that could interpolate `$HOME` would be
    a method that works on one desk.
    """

    model_config = ConfigDict(extra="forbid")

    #: The run's input files: name → `sha256:…`. The bytes live BESIDE the
    #: method, in a directory named after it, and the digest catches a copy that
    #: has drifted since the method was validated.
    #:
    #: Beside and never inline. Fifty lines of Python inside this front matter
    #: would cost the format its first property — that a person reads and
    #: corrects it — and a file is what people already know how to diff.
    #:
    #: One mechanism for both kinds. A file carrying `{slot}` placeholders is
    #: rendered from the resolved values; one carrying none renders to itself.
    #: Whether a file varies is a property of its content, not a second list to
    #: keep in step.
    files: dict[str, str] = Field(default_factory=dict)
    #: Extra paths to stage in, for what cannot be written — a pseudopotential,
    #: a structure. Slots may name them.
    upload: list[str] = Field(default_factory=list)
    #: Files carried with the method for a READER and never staged: a README, a
    #: note on the physics, a plotting script. Same `name → sha256:…`, same
    #: directory beside the method.
    #:
    #: Separate from `files` because they are not the same object. Changing
    #: `files` changes what executes; changing these changes nothing. Put a
    #: README in `files` and it lands in the run directory, becomes an input of
    #: the next capsule, and muddies the input/output split that took real work
    #: to get right.
    docs: dict[str, str] = Field(default_factory=dict)
    #: The executions, in order. Empty means the method is documentation.
    steps: list[Step] = Field(default_factory=list)

    @property
    def containers(self) -> list[str | None]:
        return [step.container for step in self.steps]

    @property
    def outputs(self) -> list[str]:
        """Everything the run produces, across its steps."""
        seen: list[str] = []
        for step in self.steps:
            for name in step.outputs:
                if name not in seen:
                    seen.append(name)
        return seen


class Checks(BaseModel):
    """What must hold before, during and after. Prose: a human reads these, and
    an agent turns them into calls at instantiation."""

    model_config = ConfigDict(extra="forbid")

    pre: list[str] = Field(default_factory=list)
    gate: list[str] = Field(default_factory=list)
    post: list[str] = Field(default_factory=list)


class Reference(BaseModel):
    """The run that produced this method, and its test.

    A method ships its own test: re-running the reference case is the cheapest
    honest answer to "does this still work", and the only mechanical way to
    notice that a new container digest changed something.
    """

    model_config = ConfigDict(extra="forbid")

    case: str = Field(description="the system it was established on, e.g. H2")
    capsule: str | None = Field(
        default=None, description="the capsule id that froze that run"
    )
    #: What the originating run was GIVEN, by slot name.
    #:
    #: It lives here and not on the slots, and that is the whole point: a `given`
    #: slot carrying a `value:` would be a default nobody agreed to, under the
    #: word "given". The same numbers stated as *the reference case's* are what
    #: they are — the values of one run, shown to somebody who is about to
    #: describe another.
    #:
    #: It is also what makes the witnesses work at all. `resolve()` calls every
    #: witness stale unless it can compare the givens against the reference's,
    #: and until this existed a method captured from a session had nothing to
    #: compare against — so the replay-shaped instantiation was impossible for
    #: exactly the methods the capitalisation gesture produces.
    given: dict[str, Any] = Field(
        default_factory=dict,
        description="what that run was given, by slot name — a record, not a default",
    )
    result: dict[str, Any] | None = None
    literature: Any | None = None


class Method(BaseModel):
    # `extra:` below is the forward-compatibility hatch, so an unknown top-level
    # key is a typo and is reported as one.
    model_config = ConfigDict(extra="forbid")

    schema_version: str = SCHEMA_VERSION

    id: str
    version: str
    title: str = ""

    #: Packs this method needs attached. Plain names — never a path: a method is
    #: content a model reads, and a `requires:` that could name a directory
    #: would be a config outside the packs root away from being one.
    requires: list[str] = Field(default_factory=list)
    #: Other methods this one calls, each pinned. Composition is what makes a
    #: library grow in depth rather than in width.
    uses: list[str] = Field(default_factory=list)

    container: str | None = None
    inputs: dict[str, Slot] = Field(default_factory=dict)
    #: How it runs. Absent means the method is documentation: readable,
    #: correctable, and not executable without somebody rebuilding the commands.
    run: Run | None = None
    checks: Checks = Field(default_factory=Checks)
    reference: Reference | None = None

    validated_by: str | None = None
    validated_on: date | None = None

    extra: dict[str, Any] = Field(default_factory=dict)

    #: Everything after the front matter, verbatim. Not part of the front
    #: matter, and never reformatted.
    body: str = ""

    @property
    def owner(self) -> str:
        return self.id.split("/", 1)[0] if "/" in self.id else ""

    @property
    def slug(self) -> str:
        return self.id.split("/", 1)[1] if "/" in self.id else self.id

    @property
    def qualified(self) -> str:
        return f"{self.id}@{self.version}"

    def slots(self, kind: str) -> dict[str, Slot]:
        return {n: s for n, s in self.inputs.items() if s.kind == kind}

    @property
    def executable(self) -> bool:
        """Whether this method can be instantiated without rebuilding it."""
        return self.run is not None and bool(self.run.steps)

    @property
    def deterministic(self) -> bool:
        """Whether instantiating it needs no model at all.

        No `derived` slot means nothing to re-decide: the values come from the
        person and the file, and two runs of the same inputs are the same run.
        """
        return self.executable and not self.slots("derived")


def parse(text: str) -> Method:
    """Read a method from Markdown with YAML front matter."""
    match = _FRONT_MATTER.match(text)
    if match is None:
        raise ValueError(
            "no YAML front matter: a method starts with a '---' line, the "
            "machine-readable contract, and a closing '---'"
        )
    data = yaml.safe_load(match.group(1)) or {}
    if not isinstance(data, dict):
        raise ValueError("the front matter must be a mapping")
    data = dict(data)
    data.pop("body", None)  # the body is the document, never a front-matter key
    method = Method.model_validate(data)
    method.body = text[match.end() :]
    return method


def dumps(method: Method) -> str:
    """Serialise back to Markdown. The body is returned untouched."""
    front = method.model_dump(mode="json", exclude={"body"}, exclude_none=True)
    return (
        "---\n"
        + yaml.safe_dump(front, sort_keys=False, allow_unicode=True)
        + "---\n"
        + method.body
    )


def load(path: Path | str) -> Method:
    return parse(Path(path).read_text(encoding="utf-8"))


def save(method: Method, path: Path | str) -> None:
    Path(path).write_text(dumps(method), encoding="utf-8")
