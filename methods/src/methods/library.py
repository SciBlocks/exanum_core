"""Finding methods on disk — the analogue of `pack_kit.registry` for methods.

A directory of Markdown files is the library. There is no index file and no
database: a second listing of what the directory already states is a second
source of truth, and it is the one that drifts. The graph `system_packs/methods` will
hold says *what is said about* a method — quantity, code, system class,
fingerprint, capsule — and points back here; the file stays the truth.

**A malformed file is reported, never skipped.** A library that quietly drops
what it could not read answers "no such method" for a method that exists and is
broken, which sends someone to write it a second time.

`neighbours` is the one piece with judgement in it, and it exists for one moment:
the review screen, when someone has just clicked *save this method*. Making
capture pleasant manufactures a pile — forty near-identical methods within six
months, one of them wrong — so the screen has to show what already covers this
ground **before** it offers a blank file. The ranking is a heuristic feeding a
human choice, like `external_references` on a capsule: it is allowed to be
approximate, it is not allowed to be silent.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from methods.model import USES, Method, load

SUFFIX = ".md"


def method_files(root: Path | str) -> list[Path]:
    """Every candidate under `root`, skipping what is not anybody's library.

    Two exclusions, both learned the hard way.

    **Dot-directories.** `.git`, `.pytest_cache` and `.venv` all carry Markdown,
    and reporting `.pytest_cache/README.md` as a malformed method is how a check
    that runs on a directory stops being run on a directory.

    **Names beginning with `_`.** A template is not a method. Measured: with
    `_template.md` indexed, a head agent asked to look for existing methods
    found `owner/what-this-computes`, read it, and started planning from a file
    whose every value is the string `<a placeholder>`. The convention is the one
    `packs/_template/` already uses.
    """
    base = Path(root)
    return sorted(
        path
        for path in base.rglob(f"*{SUFFIX}")
        if not any(
            part.startswith(".") or part.startswith("_")
            for part in path.relative_to(base).parts
        )
    )


@dataclass(frozen=True)
class Broken:
    """A file that is in the library and is not a method."""

    path: Path
    reason: str

    def __str__(self) -> str:
        return f"{self.path}: {self.reason}"


@dataclass(frozen=True)
class Library:
    root: Path
    methods: list[Method]
    broken: list[Broken]
    #: Where each method was read from, by qualified name.
    paths: dict[str, Path]

    def by_id(self, method_id: str) -> list[Method]:
        """Every version of that id, newest first."""
        found = [m for m in self.methods if m.id == method_id]
        return sorted(found, key=lambda m: _version_key(m.version), reverse=True)

    def latest(self, method_id: str) -> Method | None:
        found = self.by_id(method_id)
        return found[0] if found else None

    def resolve(self, reference: str) -> Method | None:
        """`owner/name@x.y.z`, or `owner/name` for the newest version."""
        match = USES.match(reference)
        if match is None:
            return self.latest(reference)
        return next(
            (
                m
                for m in self.methods
                if m.id == match.group("id") and m.version == match.group("version")
            ),
            None,
        )

    def path_of(self, method: Method) -> Path | None:
        return self.paths.get(method.qualified)

    def files_dir(self, method: Method) -> Path | None:
        """Where a method's run files live: beside it, named after it.

        `devuser__simpson-1.0.0.md` -> `devuser__simpson-1.0.0/`. Beside rather
        than inlined, because a fifty-line script inside the front matter costs
        the format its first property — that a person reads and corrects it —
        and beside rather than in a content store, because the library is one
        directory and a method must travel with what it runs.
        """
        path = self.path_of(method)
        return path.with_suffix("") if path else None

    def unresolved_uses(self) -> list[tuple[str, str]]:
        """(method, dependency) for every `uses:` this library cannot satisfy.

        A method calling one nobody has is not an error in the file — the
        dependency may live in someone else's library — but running it will stop
        at that line, and a caller had better know before it does.
        """
        missing = []
        for method in self.methods:
            for reference in method.uses:
                if self.resolve(reference) is None:
                    missing.append((method.qualified, reference))
        return missing


def load_library(root: Path | str) -> Library:
    methods: list[Method] = []
    broken: list[Broken] = []
    paths: dict[str, Path] = {}
    base = Path(root)
    if not base.is_dir():
        return Library(root=base, methods=[], broken=[], paths={})

    for path in method_files(base):
        try:
            method = load(path)
        except Exception as exc:
            broken.append(Broken(path=path, reason=str(exc).split("\n")[0]))
            continue
        methods.append(method)
        paths[method.qualified] = path
    return Library(root=base, methods=methods, broken=broken, paths=paths)


@dataclass(frozen=True)
class Neighbour:
    method: Method
    score: float
    because: list[str]


def neighbours(
    candidate: Method,
    library: Library,
    limit: int = 5,
) -> list[Neighbour]:
    """What already covers this ground, most similar first.

    Shown before a blank file is offered, so the most frequent outcome of "save
    this method" can be the correct one: **adding a reference case to a method
    that exists**. A library that grows in depth stays usable; one that grows in
    width does not.

    Scored on what actually makes two methods the same job — the packs they
    need, the slots they decide, the container — with the title last, because
    two people naming the same thing differently is the normal case and is
    precisely what a human is being asked to judge.
    """
    ranked: list[Neighbour] = []
    for other in library.methods:
        if other.qualified == candidate.qualified:
            continue
        score = 0.0
        because: list[str] = []

        same_id = other.id == candidate.id
        if same_id:
            score += 5.0
            because.append("the same id at another version")

        shared_packs = set(other.requires) & set(candidate.requires)
        if shared_packs and candidate.requires:
            ratio = len(shared_packs) / len(set(candidate.requires) | set(other.requires))
            score += 3.0 * ratio
            because.append("needs " + ", ".join(sorted(shared_packs)))

        shared_slots = set(other.inputs) & set(candidate.inputs)
        if shared_slots and candidate.inputs:
            ratio = len(shared_slots) / len(set(candidate.inputs) | set(other.inputs))
            score += 2.0 * ratio
            because.append("decides " + ", ".join(sorted(shared_slots)))

        if candidate.container and other.container == candidate.container:
            score += 1.0
            because.append("the same container")

        words = _words(candidate.title) & _words(other.title)
        if words:
            score += 0.5 * len(words) / max(len(_words(candidate.title)), 1)
            because.append("title: " + ", ".join(sorted(words)))

        if score > 0:
            ranked.append(Neighbour(method=other, score=round(score, 3), because=because))

    ranked.sort(key=lambda n: (-n.score, n.method.qualified))
    return ranked[:limit]


_STOPWORDS = frozenset(
    {"a", "an", "the", "of", "with", "for", "and", "in", "on", "to", "from"}
)


def keywords(text: str) -> set[str]:
    """The words of `text` worth matching on.

    Stopwords removed, and that is not cosmetic: "with" appears in half the
    titles a simulation library will ever hold, so a query containing it matches
    everything. A search that returns everything is worse than one that returns
    nothing here — the head agent is told to call it before planning, and a
    false match sends it to read a method for another problem.
    """
    return {
        word
        for word in "".join(c.lower() if c.isalnum() else " " for c in text).split()
        if word not in _STOPWORDS and len(word) > 2
    }


#: Kept as the old private name for the ranking below.
_words = keywords


def _version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in version.split("."))
    except ValueError:
        return (0,)
