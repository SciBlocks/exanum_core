# Test fixtures — not the shipped packs

`quantum_espresso/` and `hpc_infrastructure/` are frozen, trimmed copies of two
specialist packs (no memory, no launchers, no sources), kept here because the
backend tests need a pack with a container and a pack with a memory, and the
real packs do not live in this repository.

They are a **fixture**: they describe the shape the platform is tested
against, and they are not updated when the real packs change. Edit them only
when a test needs a different shape.

The root `conftest.py` composes the packs root every test sees: the system packs
of this repository's `packs/`, plus these. A local copy of a real specialist
pack in `packs/` is ignored by the tests, so a run gives the same answer on any
machine.
