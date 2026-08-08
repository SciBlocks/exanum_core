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
from pydantic import BaseModel, ConfigDict, Field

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


Slot = Annotated[Union[GivenSlot, DerivedSlot, FixedSlot], Field(discriminator="kind")]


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
