#!/usr/bin/env bash
# Install the platform — from a bare clone, or on top of local l_sim checkouts.
#
# 1. `uv sync --locked` installs exactly what uv.lock names: every l_sim package
#    from its published repository, at a tag. This is what anybody who clones
#    the repository gets, and it needs nothing beside it.
#
# 2. Then, for each l_sim package whose checkout sits beside this repository
#    (../slapsci, ../pack-kit, ../hopa_aom/aom_ingest, …), that checkout is
#    installed on top, editable and --no-deps — so a change made there is live
#    here without a tag. EXANUM_PUBLISHED_ONLY=1 skips this step and runs on the
#    published tags alone, which is what CI does.
#
# A plain `uv sync` or `uv run` puts the published versions back over the
# checkouts — it compares the environment to the lock and "repairs" it. dev.sh
# exports UV_NO_SYNC=1 for that reason; do the same in a shell where you work
# on a checkout, or re-run this script after a sync.
#
# The table at the end says, package by package, which of the two is running.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="${EXANUM_CHECKOUTS_ROOT:-$(cd .. && pwd)}"

uv sync --all-packages --locked

# packs/_template is a symlink into the pack-kit checkout and is not tracked —
# it would dangle in a clone without the sibling. `scaffold.template_dir` reads
# the output root FIRST, so the link (never a copy) is what makes
# `create_pack(root=packs)` use the templates everybody edits. Without a
# checkout, pack-kit falls back on the templates it ships, which is right.
if [ -d "$ROOT/pack-kit/src/pack_kit/_template" ] && [ ! -e packs/_template ]; then
    ln -sfn ../../pack-kit/src/pack_kit/_template packs/_template
    echo "→ packs/_template linked to ../pack-kit"
fi

# distribution  →  checkout directory, relative to $ROOT. The hopa_aom group is
# the reference home of AOM and of the extractors.
CHECKOUTS=(
    "slapsci                   slapsci"
    "agent-slapsci             agent-slapsci"
    "pack-kit                  pack-kit"
    "execution-kit             execution-kit"
    "tools-for-agent           tools_for_agent"
    "remotemanager             remotemanager"
    "aom-format                hopa_aom/aom_format"
    "aom-query                 hopa_aom/aom_query"
    "aom-ingest                hopa_aom/aom_ingest"
    "aom-web                   hopa_aom/aom_web"
    "triplet-extractor-slapsci hopa_aom/extractor/triplet_extractor_slapsci"
    "nary-extractor-slapsci    hopa_aom/extractor/nary_extractor_slapsci"
)

# Taken from their published tag even when a checkout sits beside us. The AOM
# chain is one FORMAT GENERATION: every pack's memory is written in the schema
# of the 0.x tags (schéma v1, `system_state`), while the checkouts carry the
# 1.x format in preparation (`db_info`, `nodes`), which refuses those bases —
# "no db_info.schema_version: this is not an AOM 1.0.1 database". Overlaying
# one brick would mix the two; overlaying all would make every memory
# unreadable. Remove a name here only once the packs' memories are migrated.
# EXANUM_OVERLAY_AOM=1 overlays them anyway, to work on the new format.
FROM_TAG=" aom-format aom-query aom-ingest aom-web "

if [ "${EXANUM_PUBLISHED_ONLY:-0}" != 1 ]; then
    for entry in "${CHECKOUTS[@]}"; do
        read -r dist dir <<<"$entry"
        if [[ "$FROM_TAG" == *" $dist "* && "${EXANUM_OVERLAY_AOM:-0}" != 1 ]]; then
            [ -f "$ROOT/$dir/pyproject.toml" ] && \
                echo "→ $dist from its tag in uv.lock (checkout $ROOT/$dir left out: AOM format generation)"
            continue
        fi
        if [ -f "$ROOT/$dir/pyproject.toml" ]; then
            echo "→ $dist from $ROOT/$dir (editable, --no-deps)"
            uv pip install -e "$ROOT/$dir" --no-deps --quiet
        fi
    done
fi

# The daemon of the thin server (documentation/design/thin-server.md). It is
# not in uv.lock: it depends on THIS repository's relay protocol, and a git
# source for exanum-relay beside the workspace member would be a "conflicting
# URLs" error. Its other dependencies are all here already, so it goes on top,
# --no-deps: the checkout beside us, else its published `thin-server` branch.
# Every repository keeps `main` single-user and the multi-user work on a
# branch of the same name, `thin-server`.
if [ "${EXANUM_PUBLISHED_ONLY:-0}" != 1 ] && [ -f "$ROOT/exanum_daemon/pyproject.toml" ]; then
    echo "→ exanum-daemon from $ROOT/exanum_daemon (editable, --no-deps)"
    uv pip install -e "$ROOT/exanum_daemon" --no-deps --quiet
else
    # EXANUM_DAEMON_REF: another branch or a tag — `exanum-daemon setup
    # --daemon-ref` passes its own, so the daemon installed is the one asked for.
    DAEMON_REF="${EXANUM_DAEMON_REF:-thin-server}"
    echo "→ exanum-daemon from github.com/SciBlocks/exanum_daemon@$DAEMON_REF (--no-deps)"
    uv pip install --no-deps --quiet --reinstall-package exanum-daemon \
        "exanum-daemon @ git+https://github.com/SciBlocks/exanum_daemon.git@$DAEMON_REF"
fi

# What actually answers each import. Module names, not distribution names:
# tools-for-agent ships `materials_tools`, aom-ingest ships `memory_tools`.
echo
echo "Which copy of each l_sim package is running:"
uv run --no-sync python - <<'PY'
import importlib.util as u, sys

mods = [
    ("slapsci", "slapsci"), ("agent-slapsci", "agent_slapsci"),
    ("pack-kit", "pack_kit"), ("tools-for-agent", "materials_tools"),
    ("remotemanager", "remotemanager"), ("aom-format", "aom_format"),
    ("aom-query", "aom_query"), ("aom-ingest", "aom_ingest"),
    ("aom-web", "aom_web"), ("triplet-extractor-slapsci", "triplet_extractor"),
    ("nary-extractor-slapsci", "nary_extractor"), ("execution-kit", "execution_kit"),
]
ok = True
for dist, mod in mods:
    spec = u.find_spec(mod)
    if spec is None:
        print(f"  ✗ {dist:26s} NOT IMPORTABLE")
        ok = False
        continue
    where = spec.origin or next(iter(spec.submodule_search_locations or []), "?")
    kind = "published" if "site-packages" in where else "checkout "
    print(f"  ✓ {dist:26s} {kind}  {where}")

# Every pack names `file: "{module:memory_tools}"`; agent-slapsci resolves it
# with find_spec. It must be aom-ingest's module: tools-for-agent ships a
# `memory_tools` PACKAGE too, and a package wins over a module of the same name.
spec = u.find_spec("memory_tools")
origin = spec.origin if spec else None
if not origin or not origin.endswith("memory_tools.py"):
    print(f"  ✗ memory_tools resolves to {origin} — not aom-ingest's memory_tools.py;"
          " every pack would load the wrong module")
    ok = False
else:
    print(f"  ✓ memory_tools               {origin}")
sys.exit(0 if ok else 1)
PY
