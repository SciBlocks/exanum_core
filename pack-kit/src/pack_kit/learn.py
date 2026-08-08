"""Filling a pack's memory from declared sources.

A deterministic Python pipeline, not an agent:

    fetch (pure Python) → stateless LLM filter, ONE call PER PAGE → add_text per page
                          the ontology is IN the prompt · "SKIP" for off-topic pages

The pattern is HPC_center_monitoring's ``run.py``, generalised. It is worth
saying why it is not an agent, because the agent version was tried first and
produced one memory out of a 41 KB page: an agent given "learn this site" crawls,
reads one file, and writes a single summary of its own making. The content never
lands. Here each page gets its own short call with no history, so a hundred pages
cost a hundred small calls instead of one context that fills up and forgets.

Nothing here is specific to Quantum ESPRESSO. A pack supplies its sources, its
ontology and its extraction guidance; this module supplies the loop.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONTENT_LIMIT = 20_000


# ---------------------------------------------------------------------------
# What a page is, and what a run produced
# ---------------------------------------------------------------------------


@dataclass
class Page:
    url: str
    content: str
    title: str = ""


@dataclass
class SourceResult:
    source_id: str
    fetched: int = 0
    chunks: int = 0
    skipped: int = 0
    ingested: int = 0
    #: Memories dropped because their page was ingested again. Counted and shown:
    #: a re-run that silently doubled a graph was the reason this exists.
    replaced: int = 0
    errors: int = 0
    urls: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.ingested > 0

    def line(self) -> str:
        replaced = f"  replaced {self.replaced:3d}" if self.replaced else ""
        return (
            f"{self.source_id:24s} pages {self.fetched:3d}  parts {self.chunks:4d}  "
            f"skipped {self.skipped:3d}  ingested {self.ingested:3d}{replaced}  "
            f"errors {self.errors:3d}"
        )


# ---------------------------------------------------------------------------
# The pack's own configuration is the single source of truth
# ---------------------------------------------------------------------------


def _resolve_here(value: str, here: Path) -> str:
    return str(value).replace("{here}", str(here))


def _memory_entry(config: dict, here: Path) -> tuple[Path, dict[str, str]]:
    """Locate the memory tool the pack's agents already use, and its env.

    Read from config.yaml rather than hardcoded, so this pipeline writes into
    exactly the database the agents will later read — MEMORY_DB and
    MEMORY_ONTOLOGY are declared once, where the agent uses them.
    """
    for agent_cfg in (config.get("agents") or {}).values():
        for entry in ((agent_cfg.get("tools") or {}).get("native") or []):
            path = entry.get("file", "")
            if "always-on-memory" in str(path):
                env = {k: _resolve_here(v, here) for k, v in (entry.get("env") or {}).items()}
                return Path(_resolve_here(path, here)).resolve(), env
    raise RuntimeError(
        "No always-on-memory tool found in this pack's config.yaml. The learning "
        "pipeline writes into the same database the agents read, and takes its "
        "location from there rather than duplicating it."
    )


def _import_memory(module_path: Path):
    """Import always-on-memory.py by path — its filename has a hyphen in it."""
    spec = importlib.util.spec_from_file_location("always_on_memory", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _make_filter_provider(config: dict, provider: str | None, model: str | None):
    """A stateless provider for the per-page calls.

    Defaults to the entry agent's own LLM, so the filter reasons with the same
    model the pack was written for, and can be overridden like everything else.
    """
    from slapsci import get_llm_provider  # imported late: heavy, and optional here

    agents = config.get("agents") or {}
    entry = (config.get("pool") or {}).get("entry_agent") or next(iter(agents), "")
    cfg = agents.get(entry, {})
    params = dict(cfg.get("model_params") or {})
    return get_llm_provider(
        provider or cfg.get("provider", "anthropic"),
        model or cfg.get("model", ""),
        enable_history=False,
        **params,
    )


# ---------------------------------------------------------------------------
# The ontology, as the filter must see it
# ---------------------------------------------------------------------------


def ontology_digest(ttl_path: Path, max_chars: int = 3500) -> str:
    """Turn the pack's schema into the class list the filter prompt needs.

    Derived from the TTL rather than written by hand: an extraction guide that
    drifts from the schema silently teaches the model a vocabulary the validator
    will then reject, and the rejects land in dead letters where nobody looks.
    """
    try:
        from rdflib import OWL, RDF, RDFS, Graph
    except ImportError:
        return "(rdflib unavailable — ontology not summarised)"

    g = Graph()
    g.parse(str(ttl_path), format="turtle")
    local = lambda u: str(u).rsplit("#", 1)[-1].rsplit("/", 1)[-1]  # noqa: E731

    classes = set(g.subjects(RDF.type, OWL.Class))
    domains = set(g.objects(None, RDFS.domain))

    def described(cls) -> str:
        label = g.value(cls, RDFS.label) or local(cls)
        comment = g.value(cls, RDFS.comment)
        first = ""
        if comment:
            first = " ".join(str(comment).split())
            first = first.split(". ")[0][:150]
        return f"  {local(cls):22s} {label}{' — ' + first if first else ''}"

    frames = sorted((c for c in classes if c in domains), key=local)
    leaves = sorted((c for c in classes if c not in domains), key=local)

    out = ["SITUATIONS to extract (each groups several roles at once):"]
    out += [described(c) for c in frames]
    out += ["", "ENTITIES to name (shared across situations — reuse the exact term):"]
    out += [described(c) for c in leaves]
    text = "\n".join(out)
    return text[:max_chars]


def extraction_guide(pack_dir: Path) -> str:
    """Editorial guidance a schema cannot carry: canonical spellings, what to ignore."""
    path = pack_dir / "extraction_guide.md"
    return path.read_text(encoding="utf-8").strip() if path.exists() else ""


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

_CORPUS_RE = re.compile(r"directory='([^']+)'")


def _fetch_text(url: str, timeout: int = 30) -> tuple[str, str, str | None]:
    """Fetch a page and return its FULL text as (text, final_url, error).

    Deliberately not ``fetch_url``. That tool is agent-facing: past ~30 000
    characters it spills the body to disk and returns a preview plus a path, so
    that a model is never handed a megabyte. Correct for an agent, wrong here —
    a pipeline fed that preview summarises a spill notice instead of the page.
    That is exactly what happened on a 455 KB reference page: 336 characters of
    output, one triplet, and nothing to show it had gone wrong.

    So the lower layer is used directly. `_get` still handles redirects, private
    address refusal and encoding; only the agent-facing packaging is skipped.
    """
    from agent_slapsci.tools.web import _decode, _get, _html_to_text, _is_html

    response, final_url, error = _get(url, timeout)
    if error:
        return "", url, error.splitlines()[0]
    if response.status_code >= 400:
        return "", final_url, f"HTTP {response.status_code}"

    content_type, body = _decode(response)
    if _is_html(content_type, body):
        body = _html_to_text(body)
    elif content_type and not content_type.startswith("text/") and "json" not in content_type:
        return "", final_url, f"not text ({content_type})"
    return body, final_url, None


def _pages_from_fetcher(source: dict, here: Path) -> tuple[list[Page], list[str]]:
    """Call a pack-supplied fetcher instead of the generic crawler.

    Declared as ``fetcher: "<path to .py>::<function>"``. The function returns a
    list of dicts carrying at least ``url`` and ``content``; ``section`` becomes
    the title, and ``changed`` — when the fetcher does content-hash change
    detection — lets an unchanged page be skipped without an LLM call.

    A pack brings its own fetcher when the generic crawl cannot do the job: four
    hand-written scrapers that know each HPC centre's documentation layout, and
    that skip what has not moved, are worth more than one crawler that re-reads
    everything every time.
    """
    spec = _resolve_here(source["fetcher"], here)
    if "::" not in spec:
        return [], [f"fetcher '{spec}' must be written as <path.py>::<function>"]
    path_str, func_name = spec.rsplit("::", 1)
    path = Path(path_str).resolve()
    if not path.exists():
        return [], [f"fetcher module not found: {path}"]

    # Set before the import: a fetcher that reads its configuration from the
    # environment does so at module load, exactly as agent-slapsci's `env:` block
    # does for native tools.
    for key, value in (source.get("fetcher_env") or {}).items():
        os.environ[key] = _resolve_here(str(value), here)

    module_spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    func = getattr(module, func_name, None)
    if func is None:
        return [], [f"{path.name} has no function '{func_name}'"]

    raw = func(**(source.get("fetcher_args") or {}))
    if not isinstance(raw, list):
        return [], [f"{func_name} returned {type(raw).__name__}, expected a list"]

    pages, errors, unchanged = [], [], 0
    for item in raw:
        if not isinstance(item, dict):
            continue
        if item.get("status") == "no_changes":
            return [], []                      # nothing moved; not an error
        if item.get("error"):
            errors.append(f"{item.get('url', '?')} — {item['error']}")
            continue
        if item.get("changed") is False:
            unchanged += 1
            continue
        content = item.get("content", "")
        if not content.strip():
            continue
        pages.append(
            Page(url=item.get("url", ""), content=content, title=item.get("section", ""))
        )
    if unchanged:
        print(f"    {unchanged} page(s) unchanged since the last run — skipped")
    return pages, errors


def _pages_from_source(source: dict, anchor: Path, here: Path) -> tuple[list[Page], list[str]]:
    """Fetch one source. Returns (pages, errors)."""
    from agent_slapsci import state
    from agent_slapsci.tools.web import crawl_site

    state.init(str(anchor))          # anchors where crawl_site spills its corpus

    if source.get("fetcher"):
        return _pages_from_fetcher(source, here)

    url = source["url"]
    mode = source.get("mode", "page")
    errors: list[str] = []

    if mode == "page":
        text, final_url, error = _fetch_text(url)
        if error:
            return [], [f"{url} — {error}"]
        return [Page(url=final_url, content=text)], errors

    # `url_prefix` is worth the extra key: crawl_site's default boundary is the
    # start URL's DIRECTORY, and a documentation index is often one level below
    # the pages it lists. Measured on the DIAMOND catalogue — starting from
    # /codes/home/, the default prefix keeps 1 link out of 107; /codes/ keeps 28,
    # which is every code published. And /codes/ cannot be the start URL: it is a
    # 404. Without this, the only way to widen the crawl was to start somewhere
    # that does not exist.
    index = crawl_site(
        url,
        max_pages=int(source.get("max_pages", 25)),
        max_depth=int(source.get("max_depth", 2)),
        url_prefix=str(source.get("url_prefix", "") or ""),
    )
    if index.startswith("[CRAWL]") or index.startswith("[ERROR]"):
        return [], [f"{url} — {index.splitlines()[0]}"]

    match = _CORPUS_RE.search(index)
    if not match:
        return [], [f"{url} — could not locate the crawl corpus in the returned index"]

    corpus = Path(match.group(1))
    pages: list[Page] = []
    for file in sorted(corpus.glob("*")):
        if not file.is_file():
            continue
        try:
            raw = file.read_text(encoding="utf-8")
        except OSError as e:
            errors.append(f"{file} — {e}")
            continue
        # Each file opens with '# <url>' then '# depth N — title'.
        lines = raw.splitlines()
        page_url = lines[0][2:].strip() if lines and lines[0].startswith("# ") else url
        title = ""
        if len(lines) > 1 and lines[1].startswith("# depth") and " — " in lines[1]:
            title = lines[1].split(" — ", 1)[1].strip()
        pages.append(Page(url=page_url, content=raw, title=title))
    return pages, errors


# ---------------------------------------------------------------------------
# The stateless per-page filter
# ---------------------------------------------------------------------------


def _chunks(text: str, limit: int) -> list[str]:
    """Split a page into filter-sized pieces, on blank lines.

    A reference page is read section by section or not at all. Truncating it at
    the limit keeps the first tenth and drops the rest without saying so — which
    is worse than a visible failure, because the run still reports success.

    Splitting on blank lines rather than at a character count keeps a parameter's
    description with the parameter: cutting mid-entry produces two fragments that
    each look complete and neither of which is.
    """
    if len(text) <= limit:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    size = 0
    for block in text.split("\n\n"):
        block_size = len(block) + 2
        if size + block_size > limit and current:
            chunks.append("\n\n".join(current))
            current, size = [], 0
        # A single block bigger than the limit is cut on character count: there
        # is nothing finer to split on, and dropping it would be worse.
        while block_size > limit:
            chunks.append(block[:limit])
            block, block_size = block[limit:], len(block) - limit + 2
        current.append(block)
        size += block_size
    if current:
        chunks.append("\n\n".join(current))
    return [c for c in chunks if c.strip()]


def _filter_prompt(
    page: Page, source: dict, schema: str, guide: str, chunk: str, part: str
) -> str:
    return f"""You extract facts for a knowledge graph. You are called once per page,
with no memory of any other page.

ONTOLOGY — extract only what fits these, and reuse these exact terms:
{schema}

{guide}

WHAT THIS SOURCE IS FOR:
{' '.join((source.get('about') or '').split())}

WHAT TO EXTRACT FROM IT:
{(source.get('learn') or '').strip()}

PAGE
  url   : {page.url}
  title : {page.title or '(none)'}
  part  : {part}

RAW CONTENT:
{chunk}

TASK
Write a dense, structured summary of the facts on this page that match the
ontology above. Use full sentences naming the entities explicitly, so that each
fact stands on its own without the page around it. Keep commands, exact numeric
values and code verbatim — never paraphrase those.

If this page carries none of what is asked for — navigation, changelog, licence,
installation notes, contact details — reply with exactly: SKIP

Reply with SKIP or with the summary, nothing else."""


async def _filter_page(
    page: Page, source: dict, schema: str, guide: str, provider, chunk: str, part: str
) -> str | None:
    try:
        response = await provider.generate_response(
            _filter_prompt(page, source, schema, guide, chunk, part),
            tools=[],
            max_tool_iterations=0,
        )
    except Exception as e:
        print(f"    [filter-error] {type(e).__name__}: {e}")
        return None

    text = (response or "").strip()
    if not text or text.upper().startswith("SKIP"):
        return None

    # Provenance header: a fact whose page is unknown cannot be superseded when
    # the page changes, nor checked when it is doubted.
    return (
        f"Source URL: {page.url}\n"
        f"{f'Page title: {page.title}' if page.title else ''}\n"
        f"{f'Part: {part}' if part != '1/1' else ''}\n"
        f"Retrieved: {date.today().isoformat()}\n\n{text}"
    )


# ---------------------------------------------------------------------------
# The loop
# ---------------------------------------------------------------------------


def _purge_page(memory, url: str) -> int:
    """Drop what a previous run learned from *url*. Returns the count removed.

    Called after the page has been fetched and before it is ingested, which is
    the order always-on-memory's own `purge_source` prescribes: re-ingesting
    without it leaves the old and the new facts asserted side by side, and
    nothing flags the contradiction. Because the fetch has already succeeded,
    a page that has gone missing is never purged — its failure leaves the
    memory as it was.

    Note that the sibling monitoring agent solves the same problem the other way
    round: its prompt asks the graph whether a DOI is already known and skips it.
    That works when items carry a stable identifier. A documentation page has no
    such key — its content changes under the same URL — so here the URL is the
    identity and the old reading is replaced rather than kept.
    """
    purge = getattr(memory, "purge_source", None)
    if purge is None:
        return 0
    try:
        answer = str(purge(url))
    except Exception as e:      # never let cleanup stop an ingestion
        print(f"    [purge-failed] {url} — {type(e).__name__}: {e}")
        return 0
    match = re.search(r"(\d+)", answer)
    return int(match.group(1)) if match else 0


async def learn_source(
    source: dict, pack_dir: Path, config: dict, memory, provider, limit: int,
    *, replace: bool = True,
) -> SourceResult:
    result = SourceResult(source_id=source.get("id", source.get("url", "?")))
    schema_path = pack_dir / "ontology" / "schema.ttl"
    schema = ontology_digest(schema_path) if schema_path.exists() else ""
    guide = extraction_guide(pack_dir)

    where = source.get("url") or source.get("fetcher", "?")
    print(f"\n── {result.source_id} — {where}")
    pages, errors = _pages_from_source(source, pack_dir / "knowledge", pack_dir)
    result.errors += len(errors)
    for err in errors:
        print(f"    [fetch-error] {err}")
    print(f"    {len(pages)} page(s) fetched")

    for page in pages:
        result.fetched += 1
        if replace:
            dropped = _purge_page(memory, page.url)
            if dropped:
                result.replaced += dropped
                print(f"    [replace] {page.url} — {dropped} memory(ies) dropped")
        parts = _chunks(page.content, limit)
        label = (page.title or page.url)[:56]
        note = f" [{len(page.content) // 1000} KB → {len(parts)} part(s)]" if len(parts) > 1 else ""
        print(f"    {label}{note}")

        for i, chunk in enumerate(parts, 1):
            part = f"{i}/{len(parts)}"
            result.chunks += 1
            print(f"      [filter {part}] …", end=" ", flush=True)

            structured = await _filter_page(
                page, source, schema, guide, provider, chunk, part
            )
            if structured is None:
                print("SKIP")
                result.skipped += 1
                continue

            try:
                await memory.add_text(structured, source=page.url)
            except Exception as e:
                print(f"INGEST FAILED — {type(e).__name__}: {e}")
                result.errors += 1
                continue
            print(f"ok ({len(structured)} chars)")
            result.ingested += 1
            if page.url not in result.urls:
                result.urls.append(page.url)

    return result


def _write_run_summary(pack_dir: Path, results: list[SourceResult]) -> None:
    """Record what this run actually did, as a fact on disk.

    `learn.sh` used to judge a run by whether the database had grown. That stopped
    being a signal the day a re-read REPLACED its previous reading: purging 29
    memories and writing 29 leaves a delta of zero, which the script reported as
    "nothing landed, or every write failed silently". The counts are known here —
    so they are written here, rather than inferred from a difference that no
    longer means what it did.
    """
    import json

    summary = {
        "at": date.today().isoformat(),
        "sources": [
            {
                "id": r.source_id,
                "fetched": r.fetched,
                "ingested": r.ingested,
                "replaced": r.replaced,
                "skipped": r.skipped,
                "errors": r.errors,
            }
            for r in results
        ],
        "ingested": sum(r.ingested for r in results),
        "replaced": sum(r.replaced for r in results),
        "errors": sum(r.errors for r in results),
    }
    path = pack_dir / "memory" / "last_run.json"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    except OSError as e:      # never fail a run over its own bookkeeping
        print(f"warning: could not write {path}: {e}")


async def learn_pack(
    pack_dir: Path,
    source_id: str | None = None,
    *,
    provider: str | None = None,
    model: str | None = None,
    content_limit: int | None = None,
    consolidate: bool = True,
    replace: bool = True,
) -> list[SourceResult]:
    pack_dir = Path(pack_dir).resolve()
    config = yaml.safe_load((pack_dir / "config.yaml").read_text(encoding="utf-8")) or {}
    doc = yaml.safe_load((pack_dir / "sources.yaml").read_text(encoding="utf-8")) or {}

    sources = [s for s in (doc.get("sources") or []) if not source_id or s.get("id") == source_id]
    if not sources:
        raise SystemExit(f"No source matching '{source_id}' in {pack_dir / 'sources.yaml'}")

    limit = content_limit or int(doc.get("content_limit", DEFAULT_CONTENT_LIMIT))

    module_path, env = _memory_entry(config, pack_dir)
    os.environ.update(env)           # before the module is imported, as agent-slapsci does
    memory = _import_memory(module_path)
    llm = _make_filter_provider(config, provider, model)

    print(f"pack     : {pack_dir.name}")
    print(f"memory   : {env.get('MEMORY_DB', '(default)')}")
    print(f"ontology : {env.get('MEMORY_ONTOLOGY', '(none — knowledge-graph mode off)')}")
    print(f"sources  : {len(sources)}   content limit: {limit} chars")

    if replace and not hasattr(memory, "purge_source"):
        print(
            "warning: this pack's memory wrapper has no purge_source, so a "
            "re-ingested page will pile up next to its previous reading. Point "
            "the pack at always-on-memory's own memory_tools.py."
        )

    results = [
        await learn_source(s, pack_dir, config, memory, llm, limit, replace=replace)
        for s in sources
    ]

    _write_run_summary(pack_dir, results)

    if consolidate and any(r.ingested for r in results):
        print("\nconsolidating …", end=" ", flush=True)
        try:
            await memory.consolidate_memories()
            print("done")
        except Exception as e:
            print(f"FAILED — {type(e).__name__}: {e}")

    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


async def run_coreference(pack_dir: Path) -> str:
    """Merge duplicate entity nodes in a pack's graph. A maintainer operation.

    Kept out of the ingestion path and out of the agents' tool lists on purpose:
    it compares every node of a class with every other and spends an LLM call per
    surviving candidate, so on a graph of any size it costs more than the
    ingestion that produced it. It belongs on a schedule.

    Cheap when idle — the pass skips entirely if the graph has not changed since
    the last run, so a frequent cron is harmless.
    """
    pack_dir = Path(pack_dir).resolve()
    config = yaml.safe_load((pack_dir / "config.yaml").read_text(encoding="utf-8")) or {}
    module_path, env = _memory_entry(config, pack_dir)
    os.environ.update(env)
    memory = _import_memory(module_path)

    if not hasattr(memory, "run_coreference"):
        return (
            "This pack points at a memory wrapper without run_coreference. Use "
            "always-on-memory's own memory_tools.py, not the copy in tools_for_agent."
        )
    return await memory.run_coreference()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pack_kit.learn",
        description="Fill a pack's memory from the sources declared in its sources.yaml.",
    )
    parser.add_argument("pack_dir", help="path to the pack directory")
    parser.add_argument("source_id", nargs="?", help="learn one source only")
    parser.add_argument(
        "--list", action="store_true", dest="list_sources",
        help="show the declared sources and exit",
    )
    parser.add_argument(
        "--coreference", action="store_true",
        help="merge duplicate entities instead of learning (slow; for a cron)",
    )
    parser.add_argument("--provider", help="override the LLM provider for the filter")
    parser.add_argument("--model", help="override the LLM model for the filter")
    parser.add_argument("--content-limit", type=int, help="max characters sent per page")
    parser.add_argument("--no-consolidate", action="store_true")
    parser.add_argument(
        "--append", action="store_true",
        help="keep what a previous run learned from the same pages. Off by "
             "default: re-reading a page REPLACES its previous reading, so "
             "running this twice leaves the graph as running it once. Use this "
             "only to add a second reading of the same page on purpose.",
    )
    args = parser.parse_args(argv)

    if args.list_sources:
        doc = yaml.safe_load(
            (Path(args.pack_dir) / "sources.yaml").read_text(encoding="utf-8")
        ) or {}
        for s in doc.get("sources", []):
            # A source is reached either by URL or by a pack-supplied fetcher;
            # printing s["url"] unconditionally is how this first broke.
            where = s.get("url") or s.get("fetcher", "?").rsplit("::", 1)[-1] + "()"
            how = s.get("mode", "fetcher" if s.get("fetcher") else "page")
            print(f"  {s['id']:24s} {how:8s} {where}")
            print(f"  {'':24s}          {' '.join((s.get('about') or '').split())}")
        return 0

    if args.coreference:
        print(asyncio.run(run_coreference(Path(args.pack_dir))))
        return 0

    results = asyncio.run(
        learn_pack(
            Path(args.pack_dir),
            args.source_id,
            provider=args.provider,
            model=args.model,
            content_limit=args.content_limit,
            consolidate=not args.no_consolidate,
            replace=not args.append,
        )
    )

    print("\n" + "─" * 68)
    for r in results:
        print(r.line())
    ingested = sum(r.ingested for r in results)
    errors = sum(r.errors for r in results)
    print(f"\ningested {ingested} page(s), {errors} error(s)")

    # Non-zero when nothing landed: an LLM filter that SKIPs everything and a
    # broken ingest look the same in the console, and must not look the same to
    # a caller.
    return 0 if ingested and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
