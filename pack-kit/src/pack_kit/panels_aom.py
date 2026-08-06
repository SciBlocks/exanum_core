"""The always-on-memory panel: a pack's memory, as its own library renders it.

First implementation of the :mod:`pack_kit.panels` contract, and the argument for
the contract's shape. always-on-memory already ships everything the panel needs —
the graph over the database *and* the ontology, the dead letters, the merge
arbitration — so nothing here draws anything. It answers two questions and stops:
does this pack have a memory, and how would one start a server over it with these
capabilities.

**Nothing here describes always-on-memory's settings.** An earlier version
translated the pack's ``MEMORY_*`` block into ``--ontology``, ``--provider``,
``--triplet-mode`` and the rest, which put one library's command-line surface
inside another library's source: rename a flag over there and this file breaks,
silently, in the direction of a server started with the wrong extraction mode.
always-on-memory now reads the ``MEMORY_``-prefixed names itself, so the pack's
declaration travels **as the environment it already is**.

What stays on the command line is what the *host* decides rather than the kit:
the port to listen on, the capabilities to grant, and the folder to watch — the
last because ``knowledge/`` is a pack-kit layout convention, not something
always-on-memory could know. That is the line: the kit carries its configuration,
the host carries its own. A kit that grows a new ``MEMORY_`` setting tomorrow
needs no change here at all.

Where this file lives is a compromise worth naming. Ideally always-on-memory
would publish it, since a library ought to declare its own interface. But
detection means reading an agent-slapsci ``config.yaml``, and teaching
always-on-memory that format would couple it to a library it does not otherwise
depend on. So it sits on pack-kit's entry point instead. The discovery mechanism
does not care: the host enumerates the group, not the distribution, so a third
party publishing its own provider works identically.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

from . import panels
from .learn import _memory_entry
from .panels import Launch, PanelSpec

PANEL_ID = "memory"

#: always-on-memory implements all six, which is why it is the component that
#: proves the vocabulary. A provider for something simpler would list fewer.
_CAPABILITIES = (
    panels.READ, panels.INGEST, panels.CURATE,
    panels.PURGE, panels.CONFIGURE, panels.OPTIMIZE,
)

AOM_ENTRY = "always-on-memory-slapsci/src/always-on-memory-slapsci/agent.py"


def _read_config(pack_dir: Path) -> dict | None:
    path = pack_dir / "config.yaml"
    if not path.exists():
        return None
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return None


def _find_entry(module_path: Path) -> Path | None:
    """Locate always-on-memory's server from the tool module the pack points at.

    The pack declares ``memory_tools.py``; the server is ``agent.py`` beside it.
    Deriving one from the other is what keeps a pack down to a single file —
    there is no ``server:`` key to add, and so no second source of truth to drift.
    """
    candidate = module_path.parent / "agent.py"
    if candidate.exists():
        return candidate
    for parent in module_path.parents:
        candidate = parent / AOM_ENTRY
        if candidate.exists():
            return candidate
    return None


def resolve(pack_dir: Path) -> tuple[Path, dict[str, str]] | None:
    """``(server entry, memory env)`` for this pack, or ``None`` if it has none.

    Resolved first: ``{here}`` expands to whatever is passed, so a relative pack
    directory would put a relative ``MEMORY_DB`` in a subprocess that does not
    share this one's working directory.
    """
    pack_dir = Path(pack_dir).resolve()
    config = _read_config(pack_dir)
    if config is None:
        return None
    try:
        module_path, env = _memory_entry(config, pack_dir)
    except RuntimeError:
        return None  # a pack without a memory: not ours, and not an error
    entry = _find_entry(module_path)
    return None if entry is None else (entry, env)


def detect(pack_dir: Path) -> PanelSpec | None:
    resolved = resolve(Path(pack_dir))
    if resolved is None:
        return None
    _, env = resolved
    db = env.get("MEMORY_DB", "")
    return PanelSpec(
        id=PANEL_ID,
        label="Memory",
        kind="process",
        capabilities=_CAPABILITIES,
        description=(
            "This pack's knowledge graph: the ontology it was built against and "
            "the facts extracted under it."
            + (f" ({Path(db).name})" if db else "")
        ),
    )


def launch(pack_dir: Path, granted: frozenset[str], port: int) -> Launch:
    """How to run always-on-memory over this pack, limited to *granted*.

    Returns the command; starting it is the host's business — see
    :class:`pack_kit.panels.Launch` for why the split is there.
    """
    pack_dir = Path(pack_dir).resolve()
    resolved = resolve(pack_dir)
    if resolved is None:
        raise LookupError(f"{pack_dir} declares no always-on-memory tool")
    entry, env = resolved

    argv = [
        sys.executable, str(entry),
        "--port", str(port),
        "--capabilities", ",".join(sorted(granted)),
        # Only read when INGEST is granted — agent.py gates the task — but passed
        # regardless so the server's banner shows the pack's folder rather than a
        # stray ./inbox. `knowledge/` is this repository's layout, which is why
        # this one flag is legitimately ours to set.
        "--watch", str(pack_dir / "knowledge"),
    ]
    return Launch(argv=argv, env=dict(env), health_path="/capabilities")
