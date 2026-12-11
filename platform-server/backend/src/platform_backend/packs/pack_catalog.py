"""Installed packs, shown among the tools — and switchable off.

A pack is not a tool and never becomes one: the head agent discovers packs with
`list_packs` and attaches one with `use_pack`, on demand, for the turn that needs
it. Loading every installed pack into every conversation is exactly what that
design avoids.

But from where the user sits, "what this assistant can do" is one question, and
answering it in two places — Tools for tools, Packs for packs — meant an
installed pack appeared nowhere in the screen where capabilities are managed.
So packs are *listed* here, as ordinary catalogue entries, with one difference
that is the whole point:

    ticking a tool ADDS it to the agent's toolset;
    unticking a pack REMOVES it from the agent's reach.

Enabled is therefore the default, and the checkbox is a way to say *not this
one* — a specialist whose vocabulary is in the way, an infrastructure pack
answering about queues while the user is writing an input file. What the
preference produces is `PACK_KIT_DISABLED_PACKS` on the session, which
`pack_kit.tools` honours by hiding the pack from `list_packs` **and** refusing it
in `use_pack`. Hiding alone would not do: a model that saw the pack earlier in
the conversation would attach it by name.
"""
from __future__ import annotations

import logging
from pathlib import Path

from pack_kit import registry
from platform_backend.conversation.agent_session import HEAD_PACK
from platform_backend.packs.tools import CatalogEntry

log = logging.getLogger(__name__)

#: Catalogue ids are prefixed so a pack named like a tool cannot collide with it,
#: and so the prefix alone tells the session layer which entries to read.
ID_PREFIX = "pack."

#: Its own category, rather than folded into "ecosystem": a pack is a different
#: kind of thing from a memory or a chat tool, and the screen should say so.
CATEGORY = "packs"


def entry_id(pack_name: str) -> str:
    return f"{ID_PREFIX}{pack_name}"


def pack_entries(packs_root: Path | None) -> list[CatalogEntry]:
    """One catalogue entry per installed pack, minus the head pack itself.

    The head pack is the platform, not a specialist to connect — the same
    exclusion `GET /packs` already makes, for the same reason.
    """
    try:
        installed = registry.list_installed(packs_root)
    except Exception as exc:  # a broken pack must not take the tools screen down
        log.warning("could not list packs for the catalogue: %s", exc)
        return []

    entries: list[CatalogEntry] = []
    for pack in installed:
        if pack.root.name == HEAD_PACK:
            continue
        entries.append(
            CatalogEntry(
                id=entry_id(pack.name),
                kind="pack",
                category=CATEGORY,
                display_name=pack.name,
                icon="◈",
                description=pack.description or "No description in this pack's lead prompt.",
                # Installed means available. The tick is there to take it away.
                default_enabled=True,
            )
        )
    return entries


def disabled_packs(prefs: dict, packs_root: Path | None) -> list[str]:
    """Which packs this user has switched off.

    Read as an absence, not as a flag: the preferences file only records what was
    touched, so a pack installed after the user last opened the screen has no
    entry at all — and must stay available. Only an entry that exists and says
    `module: false` counts as switched off.
    """
    enabled = (prefs or {}).get("enabled") or {}
    off: list[str] = []
    for entry in pack_entries(packs_root):
        stored = enabled.get(entry.id)
        if stored is not None and not stored.get("module", True):
            off.append(entry.display_name)
    return off
