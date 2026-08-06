"""Finding packs on disk, and the seam where fetching a missing one will go.

A pack is a directory holding **one** agent-slapsci ``config.yaml``. What a pack
adds over a plain agent config — its version, its aliases, the container it
wraps — lives in a top-level ``pack:`` block of that same file. agent-slapsci
reads only ``agents:`` and ``pool:`` and ignores the rest, so nothing needs a
second manifest.

That matters more than it looks. A separate manifest would have had to repeat the
ontology path, the memory path and the description, all three of which already
exist in the config: the first two as ``MEMORY_ONTOLOGY`` and ``MEMORY_DB`` in
the memory tool's env, the third as the first paragraph of the entry agent's
prompt, which agent-slapsci already turns into its delegation docstring. Repeated
values drift; these ones are read from where they are used.

A pack carries machinery — tools, prompts, an ontology, a memory — never a model.
Which LLM serves it is decided by the host; see :mod:`pack_kit.llm_policy`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

CONFIG_NAME = "config.yaml"
DEFAULT_PACKS_ROOT_ENV = "PACK_KIT_PACKS_ROOT"


class PackNotFound(LookupError):
    """Raised when a pack is neither installed nor fetchable."""


@dataclass
class Pack:
    """An installed pack, read from its ``config.yaml``."""

    name: str
    root: Path
    config_path: Path
    version: str = ""
    description: str = ""
    aliases: list[str] = field(default_factory=list)
    container: dict[str, Any] = field(default_factory=dict)
    #: What the publisher offers as an LLM, if anything. Used only as a fallback
    #: — the user's own choice comes first. See :mod:`pack_kit.llm_policy`.
    provides_llm: dict[str, Any] = field(default_factory=dict)

    @property
    def container_digest(self) -> str:
        return str(self.container.get("digest", ""))

    def matches(self, wanted: str) -> bool:
        """Whether *wanted* names this pack — by name, directory or alias."""
        target = _normalise(wanted)
        known = {_normalise(self.name), _normalise(self.root.name)}
        known |= {_normalise(a) for a in self.aliases}
        return target in known

    def summary(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "aliases": self.aliases,
            "config": str(self.config_path),
            "container_digest": self.container_digest,
            "offers_llm": bool(self.provides_llm),
        }


def _normalise(text: str) -> str:
    return "".join(c for c in str(text).lower() if c.isalnum())


def _first_paragraph(text: str) -> str:
    """The description agent-slapsci itself derives: up to the first blank line.

    Read from the entry agent's prompt so that a pack states what it is for in
    exactly one place — the same place the model reads it from.
    """
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#"):      # a markdown title is not the description
            continue
        if not line:
            if lines:
                break
            continue
        lines.append(line)
    return " ".join(lines)[:400]


def packs_root(explicit: str | Path | None = None) -> Path:
    """Where installed packs live.

    Order: the explicit argument, then ``$PACK_KIT_PACKS_ROOT``, then a ``packs``
    directory beside the repository root.
    """
    if explicit:
        return Path(explicit).resolve()
    from_env = os.environ.get(DEFAULT_PACKS_ROOT_ENV)
    if from_env:
        return Path(from_env).resolve()
    # pack-kit/src/pack_kit/registry.py -> repo root -> packs/
    return (Path(__file__).resolve().parents[3] / "packs").resolve()


def _entry_agent_description(config: dict[str, Any], pack_dir: Path) -> str:
    """First paragraph of the entry agent's prompt — the single source."""
    agents = config.get("agents") or {}
    if not agents:
        agents = {"agent": config.get("agent") or {}}
    entry = (config.get("pool") or {}).get("entry_agent") or next(iter(agents), "")
    cfg = agents.get(entry) or {}

    prompt_file = cfg.get("prompt_file")
    if prompt_file:
        path = Path(str(prompt_file).replace("{here}", str(pack_dir)))
        if path.exists():
            return _first_paragraph(path.read_text(encoding="utf-8"))
    return _first_paragraph(cfg.get("system_prompt", ""))


def _read_pack(pack_dir: Path) -> Pack:
    config_path = (pack_dir / CONFIG_NAME).resolve()
    if not config_path.exists():
        return Pack(name=pack_dir.name, root=pack_dir, config_path=config_path)

    config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    block = config.get("pack") or {}

    return Pack(
        name=block.get("name", pack_dir.name),
        root=pack_dir,
        config_path=config_path,
        version=str(block.get("version", "")),
        description=_entry_agent_description(config, pack_dir),
        aliases=list(block.get("aliases") or []),
        container=block.get("container") or {},
        provides_llm=block.get("provides_llm") or {},
    )


def list_installed(root: str | Path | None = None) -> list[Pack]:
    """Every pack directory that carries a usable agent config."""
    base = packs_root(root)
    if not base.is_dir():
        return []
    found: list[Pack] = []
    for entry in sorted(base.iterdir()):
        if not entry.is_dir() or entry.name.startswith((".", "_")):
            continue
        pack = _read_pack(entry)
        if pack.config_path.exists():
            found.append(pack)
    return found


def find_installed(name: str, root: str | Path | None = None) -> Pack | None:
    """Look a pack up by name, directory or declared alias.

    Aliases matter: a user says "QE", the directory is ``quantum_espresso``, and
    failing on that would send a perfectly installed pack down the not-found path.
    """
    for pack in list_installed(root):
        if pack.matches(name):
            return pack
    return None


def fetch(name: str, root: str | Path | None = None) -> Pack:
    """Download a pack that is not installed yet.

    NOT IMPLEMENTED. There is no pack registry to fetch from: DIADEM publishes
    container images, not agent bundles, and asking it to do so is a separate
    conversation (see ``Ontology_architecture.md`` §10).

    This function exists as the seam where that will land, and it raises rather
    than returning something plausible: a fetch that silently produced an empty
    pack would surface three turns later as an agent that knows nothing.
    """
    raise PackNotFound(
        f"Pack '{name}' is not installed under {packs_root(root)}, and remote "
        f"fetching is not available yet — no agent-bundle registry exists. "
        f"Install it locally, or ask for one of: "
        f"{[p.name for p in list_installed(root)] or 'none installed'}."
    )


def resolve(name: str, root: str | Path | None = None) -> Pack:
    """Return an installed pack, fetching it if that ever becomes possible."""
    pack = find_installed(name, root)
    if pack is not None:
        return pack
    return fetch(name, root)
