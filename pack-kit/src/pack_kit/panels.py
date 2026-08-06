"""Kit panels — how a pack's web surfaces are discovered, not authored.

A pack is machinery assembled from libraries, and several of those libraries
already ship a user interface of their own. always-on-memory has a complete web
UI over the graph; agent-slapsci renders its transcript from three files the
desktop GUI and this platform both embed verbatim. Rewriting either in the
platform's front end would create a second source of truth for something already
working, and would have to be done again for every library added afterwards.

So the platform composes rather than authors. Each library declares what it can
show through the ``pack_kit.panels`` entry-point group; the host enumerates what
is installed, asks each provider whether it recognises a given pack, and builds
the page from the answers. A kit that arrives with a component nobody here has
heard of brings its own panel with it — no change to the platform, which is the
whole point.

**The pack declares nothing.** There is no ``panels:`` block to add to
``config.yaml``: the provider infers what it needs from what the pack already
says. always-on-memory's provider finds its database because the pack points a
``native:`` tool at ``memory_tools.py`` and gives it ``MEMORY_DB`` — the same
single declaration ``learn.py`` and ``serve.py`` read. One file per pack, still.

**Two transports, one descriptor.** always-on-memory is an aiohttp server that
has to run as a process and be proxied; a config editor is static assets the
host serves itself. Forcing one abstraction over both would mean rewriting
always-on-memory as an ASGI app for no gain. What is uniform is the descriptor —
identity, label, the capabilities the panel understands — and the host reads
``kind`` to know what to do with it.

**Capabilities are a wire vocabulary, not a shared object.** The names below are
the same strings always-on-memory's ``memory_agent.capabilities`` implements.
They are duplicated here on purpose: pack-kit must not import a sibling library
that may not be installed, and a provider for some future component will
implement the same words its own way. The host maps roles to capabilities once,
and every panel of every kit obeys the same vocabulary.

The host, and only the host, decides who gets what. Nothing in this module knows
about users.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Protocol, runtime_checkable

#: The entry-point group a library publishes its panel providers under.
ENTRY_POINT_GROUP = "pack_kit.panels"

# ── The capability vocabulary ─────────────────────────────────────────────
# Kept deliberately small. A host mapping roles to capabilities should use the
# same words for every component it embeds rather than learn one dialect per
# library.

READ = "read"          #: see the content — always granted, never enough alone
INGEST = "ingest"      #: add to it
CURATE = "curate"      #: reshape what is there: consolidate, arbitrate, merge
PURGE = "purge"        #: destroy — alone because it is the irreversible one
CONFIGURE = "configure"  #: change how the component itself behaves
OPTIMIZE = "optimize"  #: maintainer workbenches, experiment labs

CAPABILITIES: tuple[str, ...] = (READ, INGEST, CURATE, PURGE, CONFIGURE, OPTIMIZE)

#: What an ordinary user gets on their own kit: everything to look at, no levers.
READ_ONLY = frozenset({READ})

#: What the person who maintains the kit gets.
MAINTAINER = frozenset(CAPABILITIES)


def normalise(granted: Iterable[str] | None) -> frozenset[str]:
    """Clean a capability set: drop what is not in the vocabulary, keep READ.

    Unknown names are dropped rather than raised on, unlike always-on-memory's
    own parser. The difference is deliberate: there, the names come from a
    maintainer's command line and a typo must stop the server; here they come
    from a role mapping that may legitimately mention a capability only some
    components implement.
    """
    if granted is None:
        return READ_ONLY
    return frozenset(c for c in granted if c in CAPABILITIES) | {READ}


# ── The descriptor ────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PanelSpec:
    """What a provider says about one panel of one pack."""

    #: Stable within a pack — it is what the host puts in a URL.
    id: str
    label: str
    #: ``"process"`` — must be started and proxied; ``"assets"`` — a directory
    #: the host serves itself. Only these two exist today.
    kind: str
    #: Which capabilities this panel does something with. A host may grant more;
    #: it just means this panel ignores the rest.
    capabilities: tuple[str, ...] = CAPABILITIES
    description: str = ""
    #: Filled in by :func:`panels_for` — the entry-point name that produced it,
    #: so the host can route a later call back to the same provider.
    provider: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "kind": self.kind,
            "capabilities": list(self.capabilities),
            "description": self.description,
            "provider": self.provider,
        }


@dataclass(frozen=True)
class Launch:
    """How to start a ``kind="process"`` panel — not the running process.

    The provider says how; the host decides when, whether, and for how long. It
    has to: it is the host that must stop a panel, restart it under a different
    capability set, or refuse to start it at all. A provider that spawned its own
    process would take that away and own a lifetime it cannot see the end of.
    """

    argv: list[str]
    env: dict[str, str] = field(default_factory=dict)
    #: Path to poll until the server answers, before proxying anything to it.
    health_path: str = "/capabilities"


@runtime_checkable
class PanelProvider(Protocol):
    """What a library publishes under :data:`ENTRY_POINT_GROUP`."""

    def detect(self, pack_dir: Path) -> PanelSpec | None:
        """Return a spec if this provider recognises *pack_dir*, else ``None``."""

    def launch(self, pack_dir: Path, granted: frozenset[str], port: int) -> Launch:
        """How to run this panel for *pack_dir*, limited to *granted*.

        Only meaningful for ``kind="process"``. Providers of ``kind="assets"``
        raise :class:`NotImplementedError` and expose ``assets_dir`` instead.
        """


# ── Discovery ─────────────────────────────────────────────────────────────

def discover_providers() -> dict[str, PanelProvider]:
    """Every installed provider, keyed by entry-point name.

    A provider that fails to import is skipped rather than fatal: one broken
    third-party panel must not take the whole page down with it.
    """
    from importlib.metadata import entry_points

    found: dict[str, PanelProvider] = {}
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        try:
            found[ep.name] = ep.load()
        except Exception:  # noqa: BLE001 — see the docstring
            continue
    return found


def panels_for(pack_dir: str | Path) -> list[PanelSpec]:
    """Ask every provider what it can show for this pack.

    A provider raising during detection is treated as "does not recognise it",
    for the same reason a failed import is skipped: the pack may simply not be
    shaped the way that provider expects.
    """
    pack_dir = Path(pack_dir).resolve()
    specs: list[PanelSpec] = []
    for name, provider in sorted(discover_providers().items()):
        try:
            spec = provider.detect(pack_dir)
        except Exception:  # noqa: BLE001
            continue
        if spec is not None:
            specs.append(
                spec if spec.provider else PanelSpec(**{**spec.__dict__, "provider": name})
            )
    return specs


def launch_for(
    panel_id: str,
    pack_dir: str | Path,
    granted: Iterable[str] | None,
    port: int,
) -> Launch:
    """Resolve *panel_id* back to its provider and ask how to start it."""
    pack_dir = Path(pack_dir).resolve()
    granted = normalise(granted)
    for name, provider in sorted(discover_providers().items()):
        try:
            spec = provider.detect(pack_dir)
        except Exception:  # noqa: BLE001
            continue
        if spec is not None and spec.id == panel_id:
            return provider.launch(pack_dir, granted, port)
    raise LookupError(f"no panel '{panel_id}' for pack at {pack_dir}")
