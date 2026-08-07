"""Containers a pack's memory knows about — read from the graph, without an LLM.

A catalogue pack does not describe one container: it describes a *shelf* of them.
`diamond_catalog` ingested the DIAMOND/DIADEM site and its graph now holds, for
every code published there, the pull command kept verbatim. That is a list of
installable images, and it costs a `SELECT` to get at.

**Deterministic on purpose.** `query_memory` is a semantic search served by a
process that loads embedding models — tens of seconds on first use, and an
answer that is a paraphrase. Neither is acceptable for filling a list of buttons
whose whole value is that the URL behind each one is exact. So this module reads
the triplet table directly: same graph, two ways in — the agent asks it
questions, the interface reads it structurally.

**Generic, not a DIAMOND branch.** Nothing here knows what DIAMOND is. Any pack
whose memory holds `oras://` references gets the same list, which is the point:
the catalogue is data, and a second publisher costs nothing.

What it does NOT do: decide that an image is worth installing, or that a label is
a good pack name. It reports what the graph says, with the noise the graph
carries, and lets the caller judge.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from pack_kit import registry

#: Image references an installer can act on. The same schemes `containers.py`
#: uses to tell an Apptainer image from an OCI one — declared there, reused here.
_IMAGE_RE = re.compile(r"(?:oras|library|shub)://[^\s'\"`)<>]+")

#: Site titles leak into labels: the extractor sees "CP2K | DIAMOND" in an <h1>
#: and takes the lot. Stripped here rather than in the ontology, because it is a
#: property of how pages are written, not of what the domain is.
_TITLE_NOISE = re.compile(r"\s*[|—–-]\s*(DIAMOND|DIADEM)\s*$", re.IGNORECASE)

#: A ".sif" that is documentation rather than a code. One appears in DIAMOND's
#: own tutorial page, and it is indistinguishable from a real image by shape
#: alone — only by name.
_NOT_A_CODE = {"tutorial", "example", "test", "demo", "hello-world"}


@dataclass(frozen=True)
class KnownContainer:
    """An image this pack's memory says exists, and what is known about it."""

    #: The image reference, verbatim from the graph. Never rebuilt from parts:
    #: a registry path assembled by hand is a registry path that will be wrong.
    image: str
    #: File name without extension — "quantum-espresso" for quantum-espresso.sif.
    #: This is what a pack would be named after, so it is kept separate from the
    #: display label, which is prose.
    slug: str
    #: What the graph calls it, cleaned of page-title noise. May be empty.
    label: str = ""
    #: How many triplets mention this image. A weak confidence signal, and worth
    #: showing: an image named once by one page is not the same claim as one
    #: named by three.
    mentions: int = 1

    @property
    def tag(self) -> str:
        _, _, tail = self.image.rpartition(":")
        return tail if tail and "/" not in tail else ""


def image_key(image: str) -> str:
    """*image* without its tag — what identifies it across two declarations.

    Not `image.split(":")[0]`, which is the obvious version and is wrong: every
    `oras://…` reference splits at its scheme, so every image in a registry
    collapses to the single key "oras" and any comparison says they are all the
    same one. The tag is only the part after a colon that follows the last slash.
    """
    head, sep, tail = image.rpartition(":")
    return head if sep and "/" not in tail else image


def known_containers(pack_name_or_dir: str | Path, root: str | Path | None = None) -> list[KnownContainer]:
    """Every image *pack* knows about, most-mentioned first.

    Returns an empty list — never raises — when the pack has no memory yet, or a
    memory this reader does not recognise. A pack that knows no containers and a
    pack that has not been ingested yet look the same from here, and neither is
    an error worth interrupting a page for.
    """
    db = _memory_db(pack_name_or_dir, root)
    if db is None or not db.exists():
        return []

    try:
        rows = _read_triplets(db)
    except sqlite3.Error:
        return []

    found: dict[str, dict] = {}
    for subject, obj in rows:
        for side, other in ((subject, obj), (obj, subject)):
            for raw in _IMAGE_RE.findall(side or ""):
                image = raw.rstrip(".,;)")
                slug = _slug_of(image)
                if not slug or slug.lower() in _NOT_A_CODE:
                    continue
                entry = found.setdefault(image, {"slug": slug, "labels": [], "mentions": 0})
                entry["mentions"] += 1
                label = _clean_label(other)
                if label:
                    entry["labels"].append(label)

    out = [
        KnownContainer(
            image=image,
            slug=data["slug"],
            label=_best_label(data["labels"], data["slug"]),
            mentions=data["mentions"],
        )
        for image, data in found.items()
    ]
    out.sort(key=lambda c: (-c.mentions, c.slug))
    return out


# ── Reading the store ────────────────────────────────────────────────────


def _memory_db(pack_name_or_dir: str | Path, root: str | Path | None) -> Path | None:
    """The database this pack's own configuration points at.

    Read from `MEMORY_DB`, never guessed from a naming convention: a pack that
    adopted an existing memory keeps whatever path its config declares, and
    guessing would silently read nothing.
    """
    candidate = Path(pack_name_or_dir)
    pack_dir = candidate if candidate.is_dir() else None
    if pack_dir is None:
        pack = registry.find_installed(str(pack_name_or_dir), root)
        if pack is None:
            return None
        pack_dir = pack.root

    import yaml

    config_path = pack_dir / registry.CONFIG_NAME
    if not config_path.is_file():
        return None
    try:
        config = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return None

    for agent in (config.get("agents") or {}).values():
        for entry in ((agent or {}).get("tools") or {}).get("native") or []:
            declared = (entry.get("env") or {}).get("MEMORY_DB")
            if declared:
                return Path(str(declared).replace("{here}", str(pack_dir)))
    return None


def _read_triplets(db: Path) -> list[tuple[str, str]]:
    # Read-only URI: this runs while a maintainer may be ingesting into the same
    # file, and a reader that could write would be a reader that can corrupt.
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as conn:
        return list(conn.execute("SELECT subject_label, object_label FROM triplets"))


# ── Cleaning what the graph carries ──────────────────────────────────────


def _slug_of(image: str) -> str:
    last = image.rstrip("/").rsplit("/", 1)[-1]
    name = last.split(":", 1)[0]
    for suffix in (".sif", ".simg", ".img"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
    return name.strip()


def _clean_label(text: str | None) -> str:
    if not text:
        return ""
    label = _TITLE_NOISE.sub("", text.strip())
    # A command is not a name. The other side of an edge is often the pull
    # command itself, which would make a spectacularly bad pack label.
    if _IMAGE_RE.search(label) or len(label) > 60 or label.lower().endswith(".sif"):
        return ""
    return label


def _best_label(labels: list[str], slug: str) -> str:
    """The most frequent non-empty label, ties broken by length.

    Frequency rather than first-seen: the same code is named on several pages,
    and the spelling that recurs is the one its own documentation uses.
    """
    if not labels:
        return ""
    counts: dict[str, int] = {}
    for label in labels:
        counts[label] = counts.get(label, 0) + 1
    best = max(counts.items(), key=lambda kv: (kv[1], -len(kv[0])))
    return best[0] if best[0].lower() != slug.lower() else best[0]
