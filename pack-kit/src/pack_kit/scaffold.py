"""Write a pack's directory tree, from ``packs/_template/``.

A pack is ten files, and nine of them look the same from one pack to the next:
the two agent-slapsci configurations, the two prompts, the ontology, the sources,
the README, the ``.gitignore`` and the links to ``learn.sh`` and ``serve.sh``.
What changes fits in a handful of values — the name, what the pack knows, its
container if it wraps one, the pages it learns from. This module writes the nine,
substitutes the handful, and stops there: it produces a pack that **runs**, not a
pack that is **finished**.

Why template files rather than a YAML generator. This repository's configurations
are commented line by line, and those comments are half of what a maintainer
receives — why ``web`` lives only in the admin configuration, why the digest and
never the tag, why the triplet mode must match in both files. A ``yaml.safe_dump``
of a dictionary would throw all of them away. The templates carry them, and the
``cp -r packs/_template`` its README documents becomes true again.

This module has no network dependency and will not gain one: downloading a memory
or an ontology from a URL is the host's job — see ``scaffold_web``. Here we only
ever take local paths (``adopt_memory``).
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pack_kit.registry import CONFIG_NAME, packs_root

#: A pack's name is also its directory, its agent key (``<slug>_lead``) and its
#: ontology prefix. The three do not accept the same characters; this pattern is
#: their intersection, stricter than any of them taken alone. It also rules out,
#: mechanically, anything that could escape the packs directory.
SLUG_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

#: Where the templates live. Beside the packs, not inside the Python package:
#: they are files a maintainer reads, compares and edits.
TEMPLATE_DIR_NAME = "_template"

#: Where ``learn.sh`` and ``serve.sh`` live, shared by every pack. The links laid
#: down in a pack are **relative**, so a repository that is moved or mounted
#: elsewhere keeps working.
SHARED_SCRIPTS = Path(__file__).resolve().parent


class PackExists(FileExistsError):
    """The target directory already exists — a pack is never overwritten."""


class InvalidPackName(ValueError):
    """The name cannot be a directory, an agent key and a prefix at once."""


class TemplateMissing(FileNotFoundError):
    """No ``_template/`` to copy from, here or in the installation."""


@dataclass(frozen=True)
class Source:
    """A page this pack will learn from. See ``sources.yaml`` and ``pack_kit.learn``."""

    id: str
    url: str
    #: ``page`` = this URL only; ``site`` = crawl under this prefix.
    mode: str = "page"
    about: str = ""
    #: The instruction handed to the reader verbatim. Vague here, vague in memory.
    learn: str = ""


@dataclass(frozen=True)
class Container:
    """The container this pack wraps, if it wraps one.

    ``digest`` is the identity; ``tag`` is informational. A pack without a
    container is not a lesser pack: ``hpc_infrastructure`` knows everything about
    machines it does not run.
    """

    registry: str
    digest: str = ""
    tag: str = "latest"
    code_version: str = ""


@dataclass(frozen=True)
class PackSpec:
    """What the maintainer decides; everything else comes from the templates."""

    slug: str
    display_name: str = ""
    #: First paragraph of ``prompts/lead.md`` — hence the pack's description
    #: everywhere, including the docstring a head agent reads to decide whether to
    #: delegate. It is a routing rule, not a decoration.
    description: str = ""
    version: str = "0.1.0"
    aliases: tuple[str, ...] = ()
    provider: str = "anthropic"
    model: str = "claude-sonnet-5"
    #: The model that extracts triplets. Smaller: it runs once per ingested page,
    #: not once per question.
    memory_model: str = "claude-haiku-4-5"
    #: ``nary`` when a fact ties several things together in one context,
    #: ``binary`` when facts are naturally pairwise. Per pack — and changing it
    #: later means re-ingesting everything.
    triplet_mode: str = "nary"
    container: Container | None = None
    sources: tuple[Source, ...] = ()

    def resolved_display_name(self) -> str:
        return self.display_name or self.slug.replace("_", " ")


#: The repository's templates, for when the output root carries none.
#: ``pack-kit/src/pack_kit/scaffold.py`` -> repo root -> ``packs/_template``, the
#: same convention as :func:`registry.packs_root`.
REPO_TEMPLATE_DIR = Path(__file__).resolve().parents[3] / "packs" / TEMPLATE_DIR_NAME


def template_dir(base: Path) -> Path:
    """Where to find the templates when writing under *base*.

    Those of *base* first — a packs repository may want its own, and this is the
    only way to adapt them. The installation's otherwise: without that fallback,
    writing a pack anywhere other than ``packs/`` failed on missing templates,
    which is a false problem since they always sit at the same place in the
    installation.
    """
    local = base / TEMPLATE_DIR_NAME
    if (local / f"{CONFIG_NAME}.tmpl").exists():
        return local
    if (REPO_TEMPLATE_DIR / f"{CONFIG_NAME}.tmpl").exists():
        return REPO_TEMPLATE_DIR
    raise TemplateMissing(
        f"no template under {local} nor under {REPO_TEMPLATE_DIR} — they carry "
        f"the comments a generated pack inherits, and they are not replaced by "
        f"strings baked into Python."
    )


def create_pack(spec: PackSpec, root: str | Path | None = None) -> Path:
    """Write *spec*'s tree under *root* and return its path.

    Never replaces an existing pack: the second call raises, it does not merge.
    A half-overwritten pack would be indistinguishable from one being written.
    """
    if not SLUG_RE.match(spec.slug or ""):
        raise InvalidPackName(
            f"'{spec.slug}' cannot name a pack. Expected lowercase letters, "
            f"digits and underscores, starting with a letter, 2 to 40 characters "
            f"— it is at once a directory, an agent key (<name>_lead) and an "
            f"ontology prefix."
        )

    base = Path(root).resolve() if root else packs_root()
    template = template_dir(base)

    pack_dir = base / spec.slug
    if pack_dir.exists():
        raise PackExists(f"{pack_dir} already exists")

    values = _values_for(spec)

    # Everything is written under a temporary name and swapped in one move: an
    # interrupted write would otherwise leave a directory `list_installed` can
    # see — a pack with no prompt, whose description a head agent would read as
    # empty.
    staging = base / f".{spec.slug}.partial"
    if staging.exists():
        shutil.rmtree(staging)
    try:
        (staging / "prompts").mkdir(parents=True)
        (staging / "ontology").mkdir()

        _render(template / f"{CONFIG_NAME}.tmpl", staging / CONFIG_NAME, values)
        _render(template / "config_admin.yaml.tmpl", staging / "config_admin.yaml", values)
        _render(template / "sources.yaml.tmpl", staging / "sources.yaml", values)
        _render(template / "gitignore.tmpl", staging / ".gitignore", values)
        _render(template / "ontology" / "schema.ttl.tmpl", staging / "ontology" / "schema.ttl", values)
        _render(template / "prompts" / "lead.md.tmpl", staging / "prompts" / "lead.md", values)
        _render(template / "prompts" / "curator.md.tmpl", staging / "prompts" / "curator.md", values)
        _render(template / "README.md.tmpl", staging / "README.md", values)

        # Links, never copies: a fix in learn.sh or serve.sh holds for every pack.
        # Relative, to survive a moved repository. serve.sh matters as much as
        # learn.sh — a pack that shipped only the latter left its maintainer
        # ingesting without ever seeing what had gone in.
        for script in ("learn.sh", "serve.sh"):
            os.symlink(os.path.relpath(SHARED_SCRIPTS / script, staging), staging / script)

        # Created empty rather than left to the first writer: `memory/` must exist
        # when always-on-memory opens its database, and `.gitignore` already keeps
        # both out of the repository.
        (staging / "memory").mkdir()
        (staging / "sandbox").mkdir()

        staging.rename(pack_dir)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    return pack_dir


def adopt_memory(
    pack_dir: str | Path,
    db_path: str | Path | None = None,
    ontology_path: str | Path | None = None,
) -> dict[str, str]:
    """Install an already-built memory into a freshly created pack.

    The case of the pack without a container: what it brings is not an image but a
    graph, and that graph sometimes already exists. The files are **copied** — a
    pack depending on a file left elsewhere on the machine would break the day
    somebody tidies their disk.

    The ontology replaces the template's: keeping both would give the pack two
    schemas of which only one is read, and that is the kind of ambiguity that
    costs half a day.
    """
    pack = Path(pack_dir).resolve()
    written: dict[str, str] = {}

    if db_path:
        source = Path(db_path).resolve()
        if not source.is_file():
            raise FileNotFoundError(f"database not found: {source}")
        target = pack / "memory" / f"{pack.name}.db"
        target.parent.mkdir(exist_ok=True)
        shutil.copy2(source, target)
        written["db"] = str(target)

    if ontology_path:
        source = Path(ontology_path).resolve()
        if not source.is_file():
            raise FileNotFoundError(f"ontology not found: {source}")
        target = pack / "ontology" / "schema.ttl"
        target.parent.mkdir(exist_ok=True)
        shutil.copy2(source, target)
        written["ontology"] = str(target)

    return written


#: The line the template leaves behind when no digest was known. Anchoring on it
#: is what lets the measurement land exactly where the placeholder promised it
#: would, comments and all.
_DIGEST_PLACEHOLDER = '# digest: "sha256:…"'


def record_measured_digest(pack_dir: str | Path, sha256: str, *, source: str = "") -> bool:
    """Write a digest measured on the received bytes into *pack_dir*'s config.

    Returns True when the file was changed. Called after a pull, which is the
    only moment the bytes are in hand: a pack built around an image nobody had
    yet cannot state its identity, and the template says so in a comment rather
    than pretending. This turns that comment into the fact.

    Never rewrites the file through a YAML dumper. The configuration is
    commented line by line and those comments are half of what a maintainer
    receives; `yaml.safe_dump` would return a semantically identical file with
    all of it gone. So this is a targeted text edit, and it refuses rather than
    guesses when it cannot find where to write.
    """
    pack = Path(pack_dir)
    config_path = pack / CONFIG_NAME
    if not config_path.is_file():
        return False

    text = config_path.read_text(encoding="utf-8")
    if re.search(r"^\s*digest:\s*\S", text, re.MULTILINE):
        # Already stated. A measurement never overwrites a declaration: if the
        # two disagree, that is a mismatch the puller must report, not a value
        # to quietly correct.
        return False

    value = sha256 if sha256.startswith("sha256:") else f"sha256:{sha256}"
    provenance = f"    # Measured on this machine at pull time"
    if source:
        provenance += f", from {source}"
    provenance += ".\n"
    replacement = f'{provenance}    digest: "{value}"\n'

    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        if _DIGEST_PLACEHOLDER in line:
            # Drop the placeholder and the explanation that went with it — it
            # says "no measured digest", which has just stopped being true.
            end = index + 1
            while end < len(lines) and lines[end].lstrip().startswith("#"):
                end += 1
            lines[index:end] = [replacement]
            config_path.write_text("".join(lines), encoding="utf-8")
            return True

    for index, line in enumerate(lines):
        if re.match(r"^\s*registry:\s*\S", line):
            lines.insert(index + 1, replacement)
            config_path.write_text("".join(lines), encoding="utf-8")
            return True

    return False


# ── Rendering ────────────────────────────────────────────────────────────
#
# One `{{key}}` substitution, and nothing more. No template engine: the templates
# are YAML, Markdown and Turtle files that are valid down to the comma, and a
# control syntax would make them unreadable in the editor of whoever edits them.
# The few variable parts — the container block, the source list — are rendered in
# Python and injected already indented.


def _render(template_path: Path, target: Path, values: dict[str, str]) -> None:
    text = template_path.read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    leftovers = re.findall(r"\{\{(\w+)\}\}", text)
    if leftovers:
        # A forgotten placeholder would ship as a literal `{{slug}}` inside a
        # prompt: the model would read it as text and say nothing about it.
        raise KeyError(
            f"{template_path.name} leaves unsubstituted markers: "
            f"{sorted(set(leftovers))}"
        )
    target.write_text(text, encoding="utf-8")


def _values_for(spec: PackSpec) -> dict[str, str]:
    return {
        "slug": spec.slug,
        "display_name": spec.resolved_display_name(),
        "description": spec.description.strip() or _default_description(spec),
        "version": spec.version,
        "aliases": "[" + ", ".join(spec.aliases) + "]",
        "provider": spec.provider,
        "model": spec.model,
        "memory_model": spec.memory_model,
        "triplet_mode": spec.triplet_mode,
        "container_block": _container_block(spec.container),
        "sources_block": _sources_block(spec.sources),
    }


def _default_description(spec: PackSpec) -> str:
    # Written as a sentence to be replaced, not one to keep: it goes into the
    # docstring a head agent routes on.
    return (
        f"Specialist agent for {spec.resolved_display_name()}. "
        f"TO BE WRITTEN — say what this pack knows and when to call it; this "
        f"paragraph is what the head agent reads to decide whether to delegate."
    )


def _container_block(container: Container | None) -> str:
    if container is None:
        return (
            "\n  # No `container:` — this pack informs, it does not execute.\n"
            "  # Not a lack: hpc_infrastructure knows everything about the national\n"
            "  # machines without running one. To wrap an image, uncomment:\n"
            "  #\n"
            "  # container:\n"
            "  #   registry: \"oras://…/my-image.sif\"\n"
            "  #   digest: \"sha256:…\"   # measured; this is the identity\n"
            "  #   tag: \"latest\"        # informational only\n"
            "  #   code_version: \"\"\n"
        )

    digest_line = (
        f'    digest: "{container.digest}"'
        if container.digest
        else (
            "    # digest: \"sha256:…\"\n"
            "    # NO MEASURED DIGEST. The tag below is mutable: two pulls six months\n"
            "    # apart are not comparable, and the runner has nothing to verify.\n"
            "    # Pull the image, hash the .sif, and write it here."
        )
    )
    return (
        "\n  container:\n"
        f'    registry: "{container.registry}"\n'
        f"{digest_line}\n"
        f'    tag: "{container.tag}"                   # informational only\n'
        f'    code_version: "{container.code_version}"\n'
    )


def _sources_block(sources: tuple[Source, ...]) -> str:
    if not sources:
        return (
            "  # No source declared: `learn.sh` will have nothing to do and the\n"
            "  # memory will stay empty. An entry looks like this —\n"
            "  #\n"
            "  # - id: doc-index\n"
            "  #   url: \"https://…\"\n"
            "  #   mode: page          # page | site\n"
            "  #   about: >-\n"
            "  #     What this page is, in one sentence.\n"
            "  #   learn: |\n"
            "  #     What to take from it, and what will be asked of it later.\n"
        )

    out: list[str] = []
    for source in sources:
        out.append(f"\n  - id: {source.id}")
        out.append(f'    url: "{source.url}"')
        out.append(f"    mode: {source.mode}")
        if source.about.strip():
            out.append("    about: >-")
            out.extend(f"      {line}" for line in _wrapped(source.about))
        if source.learn.strip():
            out.append("    learn: |")
            out.extend(f"      {line}" for line in source.learn.strip().splitlines())
    return "\n".join(out) + "\n"


def _wrapped(text: str, width: int = 74) -> list[str]:
    """Plain word wrapping — a YAML `>-` block takes no leading blank line and
    reads badly in a diff when its lines run long."""
    words = " ".join(text.split()).split(" ")
    lines: list[str] = []
    current = ""
    for word in words:
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines or [""]


def main(argv: list[str] | None = None) -> int:
    """`python -m pack_kit.scaffold` — the form, or a pack in one line.

    Both exist for the reason ``learn.sh`` and ``pack_kit.serve`` coexist: a
    ``sources.yaml`` with three entries types badly as arguments, and a scripted
    creation types badly in a browser.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m pack_kit.scaffold",
        description="Write a pack's tree from packs/_template/.",
    )
    parser.add_argument("--web", action="store_true", help="open the local form")
    parser.add_argument("--port", type=int, default=None, help="port for the form")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--root", default=None, help="packs root (default: the repository's)")
    parser.add_argument("--name", help="pack name — lowercase, digits, underscores")
    parser.add_argument("--display-name", default="")
    parser.add_argument("--description", default="")
    parser.add_argument("--alias", action="append", default=[])
    parser.add_argument("--triplet-mode", choices=("nary", "binary"), default="nary")
    parser.add_argument("--container", default="", help="image URL (oras://, docker…)")
    parser.add_argument("--digest", default="", help="measured digest of the .sif")
    parser.add_argument("--code-version", default="")
    parser.add_argument(
        "--source", action="append", default=[],
        help="a source to declare: url=…[,mode=page|site][,id=…]. Repeatable. "
             "The `learn:` text is then written in sources.yaml — it does not fit "
             "on a command line, and it is what makes the ingestion any good.",
    )
    args = parser.parse_args(argv)

    root = Path(args.root).resolve() if args.root else None

    if args.web:
        from . import scaffold_web

        return scaffold_web.serve(
            root,
            port=args.port or scaffold_web.DEFAULT_PORT,
            open_browser=not args.no_browser,
        )

    if not args.name:
        parser.error("--name is required (or --web for the form)")

    container = (
        Container(registry=args.container, digest=args.digest, code_version=args.code_version)
        if args.container
        else None
    )
    spec = PackSpec(
        slug=args.name,
        display_name=args.display_name,
        description=args.description,
        aliases=tuple(args.alias),
        triplet_mode=args.triplet_mode,
        container=container,
        sources=tuple(_source_from_cli(raw, i) for i, raw in enumerate(args.source)),
    )

    try:
        pack_dir = create_pack(spec, root=root)
    except (InvalidPackName, PackExists, TemplateMissing) as exc:
        print(f"error: {exc}")
        return 2

    print(pack_dir)
    print(f"  validate : uv run agent-slapsci --validate -c {pack_dir / CONFIG_NAME}")
    print(f"  declared : (cd {pack_dir} && ./learn.sh --list)")
    print(f"  memory   : (cd {pack_dir} && ./serve.sh)")
    return 0


def _source_from_cli(raw: str, index: int) -> Source:
    fields = dict(
        part.split("=", 1) for part in raw.split(",") if "=" in part
    )
    return Source(
        id=fields.get("id") or f"source-{index + 1}",
        url=fields.get("url", "").strip(),
        mode=fields.get("mode", "page"),
        about=fields.get("about", ""),
    )


def spec_from_dict(payload: dict[str, Any]) -> PackSpec:
    """Build a :class:`PackSpec` from JSON — the web form's path in.

    What is not recognised is ignored rather than refused: the form may gain a
    field before this module knows about it, and the opposite would be an outage.
    """
    container_raw = payload.get("container") or None
    container = (
        Container(
            registry=str(container_raw.get("registry", "")).strip(),
            digest=str(container_raw.get("digest", "") or "").strip(),
            tag=str(container_raw.get("tag", "") or "latest").strip(),
            code_version=str(container_raw.get("code_version", "") or "").strip(),
        )
        if container_raw and str(container_raw.get("registry", "")).strip()
        else None
    )

    sources = tuple(
        Source(
            id=str(raw.get("id") or f"source-{index + 1}"),
            url=str(raw.get("url", "")).strip(),
            mode=str(raw.get("mode", "page") or "page"),
            about=str(raw.get("about", "") or ""),
            learn=str(raw.get("learn", "") or ""),
        )
        for index, raw in enumerate(payload.get("sources") or [])
        if str(raw.get("url", "")).strip()
    )

    defaults = PackSpec(slug="x")
    return PackSpec(
        slug=str(payload.get("name", "")).strip(),
        display_name=str(payload.get("display_name", "") or "").strip(),
        description=str(payload.get("description", "") or ""),
        version=str(payload.get("version") or defaults.version),
        aliases=tuple(
            str(a).strip() for a in (payload.get("aliases") or []) if str(a).strip()
        ),
        provider=str(payload.get("provider") or defaults.provider),
        model=str(payload.get("model") or defaults.model),
        memory_model=str(payload.get("memory_model") or defaults.memory_model),
        triplet_mode=str(payload.get("triplet_mode") or defaults.triplet_mode),
        container=container,
        sources=sources,
    )


if __name__ == "__main__":
    import sys

    sys.exit(main())
