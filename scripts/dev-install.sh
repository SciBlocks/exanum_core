#!/usr/bin/env bash
# Install the l_sim ecosystem from LOCAL checkouts, editable.
#
# `uv sync` handles everything it can resolve. Two packages cannot go through it:
# agent-slapsci and always-on-memory pin their own dependencies to
# `git+https://gitlab.com/...` inside their pyproject, and uv reads the sources
# of path dependencies too — declaring them makes resolution fail with
# "conflicting URLs for package `slapsci`".
#
# So they are installed here with --no-deps, on top of an already-synced
# environment. Their dependencies are the ones uv resolved from the local
# checkouts pinned in ../pyproject.toml, which is the point.
#
# Re-run after `uv sync` if a sync ever removes them.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(cd .. && pwd)"

uv sync --all-packages

# packs/_template is a symlink into the pack-kit checkout and is not tracked —
# it would dangle in a clone without the sibling. `scaffold.template_dir` reads
# the output root FIRST, so the link (never a copy) is what makes
# `create_pack(root=packs)` use the templates everybody edits.
if [ -d "$ROOT/pack-kit/src/pack_kit/_template" ] && [ ! -e packs/_template ]; then
    ln -sfn ../../pack-kit/src/pack_kit/_template packs/_template
    echo "→ packs/_template linked to ../pack-kit"
fi

# The AOM bricks read by the memory panel and by query_memory. Their git sources
# pin tags, so they are installed from the checkouts here, editable, --no-deps.
# AOM_ingest (the write side) is deliberately not installed: it pulls the whole
# extraction stack, and the read path does not need it.
for pkg in agent-slapsci always-on-memory-slapsci \
           Triplet_extractor_slapsci Nary_extractor_slapsci \
           AOM_format AOM_query AOM_web; do
    if [ -d "$ROOT/$pkg" ]; then
        echo "→ $pkg (editable, --no-deps)"
        uv pip install -e "$ROOT/$pkg" --no-deps --quiet
    else
        echo "⚠ $ROOT/$pkg not found — skipped" >&2
    fi
done

# --no-deps above skipped what the extractors need for KNOWLEDGE-GRAPH mode.
# Installed here by name, from PyPI: none of them carries a git source, so they
# cannot drag a published slapsci in and displace the local editable one.
#
# Without these, always-on-memory imports but every add_text fails at write time
# with "No module named 'triplet_extractor'" — and the agent above it still exits
# 0, reporting an ingestion that never happened.
echo "→ knowledge-graph extraction dependencies"
uv pip install --quiet \
    "rdflib>=7.0" "gliner>=0.2" "sentence-transformers>=2.2" \
    "pdfminer.six>=20221105" "pydantic>=2" "pyyaml" \
    "onnxruntime>=1.17" "tokenizers>=0.15" "huggingface-hub>=0.20" \
    "pandas" "plotly"   # tools of packs (Pack_BigDFT's visualizer) load them at import

# always-on-memory's `server` extra, minus what is already above. Needed by the
# maintainer UI (`python -m pack_kit.serve`), which is always-on-memory's own
# HTTP API: without aiohttp it fails at import with ModuleNotFoundError.
echo "→ maintainer web UI dependencies"
uv pip install --quiet "aiohttp>=3.9" "pyvis>=0.3"

echo
echo "Verifying every l_sim package resolves to a local checkout:"
uv run python - <<'PY'
import importlib, sys

# Module names, not distribution names: tools_for_agent ships `materials_tools`,
# `coding_tools`, … and always-on-memory ships `memory_agent`. Importing the
# distribution name would fail while the install is perfectly fine.
mods = [
    "slapsci",            # slapsci
    "agent_slapsci",      # agent-slapsci
    "materials_tools",    # tools-for-agent
    "memory_agent",       # always-on-memory-agent
    "triplet_extractor",  # triplet-extractor-slapsci  — KG mode needs it
    "nary_extractor",     # nary-extractor-slapsci
    "pack_kit",           # pack-kit — a SIBLING checkout since the split, not this repo
    "aom_format",         # the base contract — read by aom_web's status route
    "aom_query",          # the read-only base — read by aom_web and query_memory
    "aom_web",            # the memory panel every pack shows — pack-kit finds it via the entry point
]
ok = True
for name in mods:
    try:
        m = importlib.import_module(name)
    except Exception as e:
        print(f"  ✗ {name}: {type(e).__name__}: {e}")
        ok = False
        continue
    path = getattr(m, "__file__", None) or getattr(m, "__path__", [""])[0]
    local = "site-packages" not in str(path)
    print(f"  {'✓' if local else '✗'} {name:16s} {path}")
    ok = ok and local
sys.exit(0 if ok else 1)
PY
