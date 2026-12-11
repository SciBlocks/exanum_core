"""The packs root every test sees.

The backend tests need a pack with a container (quantum_espresso) and a pack
with a memory (hpc_infrastructure). Neither ships in this repository, so they
used to pass only on a disk that happened to hold the real packs — 29 tests
failed on a clean clone. They now run against:

    the system packs of system_packs/ and packs/   (listed below, by name)
  + tests/fixtures/packs/                           (frozen copies of the two)

composed as symlinks in a temporary directory, which PLATFORM_PACKS_ROOT then
names for the whole session. Listed by name rather than globbed, so that a local
copy of a real specialist pack in packs/ cannot change what a test sees.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
FIXTURE_PACKS = REPO / "tests" / "fixtures" / "packs"

# The packs this repository ships: the platform's own, in system_packs/, and
# the two still tracked in packs/ (remote_execution is to be replaced by HAPS
# execution, diamond_catalog moves to the packs repository).
SYSTEM_PACKS = ("conversation", "methods")
SHIPPED_PACKS = ("remote_execution", "diamond_catalog")

_composed: Path | None = None


def pytest_configure(config) -> None:
    global _composed
    _composed = Path(tempfile.mkdtemp(prefix="exanum-test-"))
    packs = _composed / "packs"
    packs.mkdir()
    for name in SYSTEM_PACKS:
        (packs / name).symlink_to(REPO / "system_packs" / name)
    for name in SHIPPED_PACKS:
        (packs / name).symlink_to(REPO / "packs" / name)
    for pack in sorted(FIXTURE_PACKS.iterdir()):
        if pack.is_dir():
            (packs / pack.name).symlink_to(pack)
    os.environ["PLATFORM_PACKS_ROOT"] = str(packs)
    os.environ["PLATFORM_SYSTEM_PACKS_ROOT"] = str(REPO / "system_packs")


def pytest_unconfigure(config) -> None:
    if _composed is not None:
        shutil.rmtree(_composed, ignore_errors=True)
