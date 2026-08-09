"""Finding methods, and finding the ones that already cover the ground.

`neighbours` exists for exactly one moment: the review screen, after someone
clicks *save this method*. If it does not surface what already exists, the most
frequent outcome of a pleasant capture gesture is a pile of near-identical files
— which is the duplication trap at the scale of a library.
"""

from pathlib import Path

import pytest

from methods.library import load_library, neighbours

TEMPLATE = """---
id: {id}
version: {version}
title: {title}
requires: [{requires}]
uses: [{uses}]
inputs:
{inputs}
---

## Steps
"""

SLOT = """  {name}:
    kind: derived
    owner: {owner}
    rule: decided by the pack
"""


def _write(
    root: Path,
    method_id: str,
    version="1.0.0",
    title="Total energy with Quantum ESPRESSO",
    requires="quantum_espresso, remote_execution",
    uses="",
    slots=("ecutwfc",),
    owner="quantum_espresso",
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    body = "".join(SLOT.format(name=s, owner=owner) for s in slots) or "  {}\n"
    path = root / f"{method_id.replace('/', '__')}-{version}.md"
    path.write_text(
        TEMPLATE.format(
            id=method_id,
            version=version,
            title=title,
            requires=requires,
            uses=uses,
            inputs=body,
        )
    )
    return path


@pytest.fixture()
def library(tmp_path):
    _write(tmp_path, "yopla/converged-total-energy-qe", "1.0.0")
    _write(tmp_path, "yopla/converged-total-energy-qe", "1.1.0")
    _write(
        tmp_path,
        "yopla/atomisation-energy-qe",
        "1.2.0",
        title="Atomisation energy with Quantum ESPRESSO",
        uses="yopla/converged-total-energy-qe@1.1.0",
    )
    _write(
        tmp_path,
        "alice/band-structure-abinit",
        "0.3.0",
        title="Band structure with ABINIT",
        requires="abinit",
        slots=("kpoints",),
        owner="abinit",
    )
    return load_library(tmp_path)


def test_the_directory_is_the_index(library) -> None:
    assert len(library.methods) == 4
    assert library.broken == []


def test_a_missing_directory_is_an_empty_library_not_a_crash(tmp_path) -> None:
    assert load_library(tmp_path / "nothing-here").methods == []


def test_a_malformed_file_is_reported_not_skipped(tmp_path) -> None:
    """Skipping it answers 'no such method' for a method that exists and is
    broken, and sends someone to write it a second time."""
    _write(tmp_path, "yopla/fine")
    (tmp_path / "notes.md").write_text("# just notes, no front matter\n")

    lib = load_library(tmp_path)
    assert len(lib.methods) == 1
    assert len(lib.broken) == 1 and "front matter" in lib.broken[0].reason


def test_dot_directories_are_not_anybodys_library(tmp_path) -> None:
    """`.git`, `.pytest_cache` and `.venv` all carry Markdown.

    Reporting `.pytest_cache/README.md` as a malformed method is how a check
    that runs on a directory stops being run on a directory — measured, on the
    command written into CLAUDE.md.
    """
    _write(tmp_path, "yopla/real")
    (tmp_path / ".pytest_cache").mkdir()
    (tmp_path / ".pytest_cache" / "README.md").write_text("# cache dir\n")

    lib = load_library(tmp_path)
    assert [m.id for m in lib.methods] == ["yopla/real"]
    assert lib.broken == []


def test_a_template_is_not_a_method(tmp_path) -> None:
    """Measured, and it reached a user.

    With `_template.md` indexed, a head agent told to look for existing methods
    found `owner/what-this-computes`, read it, and started planning from a file
    whose every value is a placeholder. A template is machinery; the `_` prefix
    is the convention `packs/_template/` already uses.
    """
    _write(tmp_path, "yopla/real")
    (tmp_path / "_template.md").write_text(
        (Path(__file__).resolve().parents[2] / "method_library" / "_template.md").read_text()
    )

    lib = load_library(tmp_path)
    assert [m.id for m in lib.methods] == ["yopla/real"]
    assert lib.broken == []


def test_the_shipped_library_never_indexes_its_template(tmp_path) -> None:
    """The repository's own library, whatever else it holds.

    Asserted against the template rather than against emptiness: the library
    fills up as people capitalise, and a test that demanded it stay empty would
    fail the day the feature started working. What must never change is that
    `_template.md` is not offered as something to run.
    """
    root = Path(__file__).resolve().parents[2] / "method_library"
    lib = load_library(root)

    assert (root / "_template.md").is_file()
    assert all(m.id != "owner/what-this-computes" for m in lib.methods)
    assert all("_template" not in str(p) for p in lib.paths.values())
    assert lib.broken == []


def test_latest_picks_the_highest_version(library) -> None:
    latest = library.latest("yopla/converged-total-energy-qe")
    assert latest is not None and latest.version == "1.1.0"


def test_resolve_takes_a_pin_or_a_bare_id(library) -> None:
    pinned = library.resolve("yopla/converged-total-energy-qe@1.0.0")
    assert pinned is not None and pinned.version == "1.0.0"

    bare = library.resolve("yopla/converged-total-energy-qe")
    assert bare is not None and bare.version == "1.1.0"

    assert library.resolve("yopla/converged-total-energy-qe@9.9.9") is None


def test_a_dependency_nobody_has_is_reported(tmp_path) -> None:
    """Not an error in the file — it may live in someone else's library — but
    running it stops at that line, and a caller should know first."""
    _write(tmp_path, "yopla/a", uses="yopla/absent@1.0.0")

    assert load_library(tmp_path).unresolved_uses() == [
        ("yopla/a@1.0.0", "yopla/absent@1.0.0")
    ]


def test_a_satisfied_dependency_is_not_reported(library) -> None:
    assert library.unresolved_uses() == []


# ---------------------------------------------------------------------------
# What the review screen shows before it offers a blank file
# ---------------------------------------------------------------------------


def test_the_nearest_neighbour_is_the_same_job(tmp_path, library) -> None:
    """A draft that duplicates an existing method must not reach a blank form."""
    draft_path = _write(
        tmp_path / "draft",
        "yopla/converged-total-energy-qe",
        "1.2.0",
        title="Total energy with Quantum ESPRESSO",
    )
    from methods.model import load

    ranked = neighbours(load(draft_path), library)

    assert ranked[0].method.id == "yopla/converged-total-energy-qe"
    assert any("the same id" in reason for reason in ranked[0].because)


def test_a_different_code_ranks_below_the_same_one(tmp_path, library) -> None:
    """The packs a method needs are what make two of them the same job; the
    title comes last, because two people naming one thing differently is the
    normal case and is what the human is there to judge."""
    from methods.model import load

    draft = load(
        _write(
            tmp_path / "draft2",
            "yopla/relaxation-qe",
            title="Structure relaxation with Quantum ESPRESSO",
        )
    )
    ranked = neighbours(draft, library)

    assert ranked[0].method.requires == ["quantum_espresso", "remote_execution"]
    assert all(n.method.id != "alice/band-structure-abinit" for n in ranked[:2])


def test_an_unrelated_draft_surfaces_nothing_strongly(tmp_path, library) -> None:
    from methods.model import load

    draft = load(
        _write(
            tmp_path / "draft3",
            "alice/phonons-abinit",
            title="Phonon dispersion",
            requires="abinit",
            slots=("qpoints",),
            owner="abinit",
        )
    )
    ranked = neighbours(draft, library)

    # It finds the other ABINIT method and nothing from the QE family scores on
    # packs or slots — the point being that "nothing close" is a real answer.
    assert ranked[0].method.id == "alice/band-structure-abinit"
    assert ranked[0].score < 5.0


def test_a_method_is_never_its_own_neighbour(library) -> None:
    method = library.latest("yopla/atomisation-energy-qe")
    assert all(n.method.qualified != method.qualified for n in neighbours(method, library))
