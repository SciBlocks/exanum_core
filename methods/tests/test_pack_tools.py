"""The tools `system_packs/methods` exposes, and the head agent holds directly.

Two properties carry this file. `read_method` returns the file **byte for byte**
— a summarised procedure is a wrong procedure, and this is the tool that exists
to make the difference structural. And it resolves through the library, so it
cannot be talked into reading something that is not a method: an agent's tool
argument is data, and this one names an id rather than a path.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

PACK_TOOLS = (
    Path(__file__).resolve().parents[2]
    / "system_packs"
    / "methods"
    / "tools"
    / "method_tools.py"
)

GOOD = """---
id: yopla/converged-total-energy-qe
version: 1.1.0
title: Converged total energy with Quantum ESPRESSO
requires: [quantum_espresso]
inputs:
  system:
    kind: given
    type: structure
  ecutwfc:
    kind: derived
    owner: quantum_espresso
    rule: 8-12x the cutoff the pseudopotential suggests
    witness: {value: 60, unit: Ry, for: hydrogen}
checks:
  post: [the energy is negative]
reference:
  case: H2
  capsule: capsule-7f3a11
validated_by: yopla
validated_on: 2026-08-08
---

## Steps

1. Write the deck.
2. Converge the cutoff.
"""

OTHER = GOOD.replace(
    "yopla/converged-total-energy-qe", "alice/band-structure-abinit"
).replace("requires: [quantum_espresso]", "requires: [abinit]").replace(
    "owner: quantum_espresso", "owner: abinit"
).replace("Converged total energy with Quantum ESPRESSO", "Band structure with ABINIT")


@pytest.fixture()
def tools(tmp_path, monkeypatch):
    """The module as a `native:` entry loads it, with its root captured at import.

    Loaded by path and under a private name, because that is how both consumers
    reach it — the pack by `file:` and `system_packs/conversation` by `file:` — and
    because `METHODS_ROOT` is read at import: a fixture that imported once and
    monkeypatched afterwards would be testing something else.
    """
    library = tmp_path / "library"
    library.mkdir()
    (library / "total-energy.md").write_text(GOOD)
    (library / "band-structure.md").write_text(OTHER)

    monkeypatch.setenv("METHODS_ROOT", str(library))
    monkeypatch.setenv("METHODS_PACKS_ROOT", str(tmp_path / "packs"))

    name = "methods_tools_under_test"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, PACK_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    module._library_dir = library
    yield module
    sys.modules.pop(name, None)


def test_list_methods_names_what_exists(tools) -> None:
    out = tools.list_methods()

    assert "yopla/converged-total-energy-qe@1.1.0" in out
    assert "alice/band-structure-abinit@1.1.0" in out
    assert "quantum_espresso" in out


def test_read_method_returns_the_file_byte_for_byte(tools) -> None:
    """The whole point. A summarised procedure is a wrong procedure."""
    assert tools.read_method("yopla/converged-total-energy-qe") == GOOD


def test_read_method_takes_a_pin_or_a_bare_id(tools) -> None:
    assert tools.read_method("yopla/converged-total-energy-qe@1.1.0") == GOOD
    assert "No method" in tools.read_method("yopla/converged-total-energy-qe@9.0.0")


def test_read_method_cannot_be_talked_into_reading_anything_else(tools) -> None:
    """It names an id, never a path, and resolves through the library.

    A tool argument is data — a model chose it, possibly from something it read.
    Nothing here joins a string to a filesystem path, so there is no traversal
    to defend against: the id either indexes a method or it does not.
    """
    for wanted in (
        "../../../etc/passwd",
        "/etc/passwd",
        "yopla/../../../etc/passwd",
        "..",
    ):
        answer = tools.read_method(wanted)
        assert answer.startswith("No method"), wanted
        assert "root:" not in answer


def test_an_unknown_method_is_not_guessed_at(tools) -> None:
    """Running the wrong procedure produces a number, not an error."""
    answer = tools.read_method("yopla/does-not-exist")

    assert "No method" in answer
    assert "list_methods" in answer


def test_find_method_ranks_and_gives_paths(tools) -> None:
    out = tools.find_method("total energy quantum_espresso")

    assert "yopla/converged-total-energy-qe" in out
    assert str(tools._library_dir) in out
    # And it tells the caller not to work from the listing.
    assert "read_method" in out


def test_finding_nothing_is_a_real_answer(tools) -> None:
    out = tools.find_method("molecular dynamics with lammps")

    assert "Nothing in the library matches" in out
    assert "from scratch" in out


def test_check_method_separates_errors_from_warnings(tools, tmp_path) -> None:
    """And reports the refusal: a method needing a pack nobody installed cannot
    run, and saying so early is cheaper than finding out three steps in."""
    out = tools.check_method("yopla/converged-total-energy-qe")

    # `quantum_espresso` is not under this test's packs root.
    assert "refused" in out and "not installed" in out


def test_similar_methods_explains_why(tools) -> None:
    out = tools.similar_methods("yopla/converged-total-energy-qe")

    assert "alice/band-structure-abinit" in out or "Nothing in the library" in out


def test_a_broken_file_is_reported_in_the_listing(tools) -> None:
    """Not skipped: skipping answers "no such method" for one that exists and is
    broken, and sends someone to write it twice."""
    (tools._library_dir / "notes.md").write_text("# just notes\n")

    out = tools.list_methods()
    assert "are not methods" in out and "notes.md" in out


def test_an_empty_library_says_so_rather_than_failing(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("METHODS_ROOT", str(tmp_path / "empty"))
    name = "methods_tools_empty"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, PACK_TOOLS)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)

    assert "empty" in module.list_methods()
    assert "empty" in module.find_method("anything")
    sys.modules.pop(name, None)
