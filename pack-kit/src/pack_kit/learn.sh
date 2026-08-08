#!/usr/bin/env bash
# Fill a pack's memory from the sources declared in its sources.yaml.
#
# ONE copy, shared by every pack: each pack symlinks to this file. It had been
# duplicated between two packs within a day of being written, which is the same
# drift already documented in Packs_backlog.md §2.1 — two copies of one thing
# diverge, and nobody is told which one they are running.
#
# For the MAINTAINER, not for users. A user's agent cannot reach the network or
# write to the memory at all (see any pack's config.yaml).
#
#   ./learn.sh                     every source in sources.yaml
#   ./learn.sh qe-input-pw         one source, by id
#   ./learn.sh --list              what is declared, without running anything
#   ./learn.sh --coreference       merge duplicate entities (slow; put it on a cron)
#   ./learn.sh --append            keep what a previous run learned from the same pages
#
# RE-READING A PAGE REPLACES ITS PREVIOUS READING. Running this twice leaves the
# graph as running it once, which is what a deterministic pipeline should mean.
# Without it, a page ingested again asserted its old and its new facts side by
# side and nothing flagged the contradiction — the whole point of re-learning a
# documentation site is that it changed. Only pages that were actually fetched
# are replaced, so a page that has gone missing leaves its memories alone.
#
#   PROVIDER=ollama MODEL=qwen3:14b ./learn.sh
#         run the per-page filter on your own LLM. This does NOT move the
#         EXTRACTION model, pinned by MEMORY_PROVIDER in config.yaml: ingestion
#         calls a model of its own.
#
# The work is done by `pack_kit.learn` — fetch, then one stateless LLM call per
# page with the ontology in the prompt, then one add_text per page. Not an agent,
# deliberately: an agent told to "learn this site" crawls, reads one file and
# writes a single summary of its own making. That was tried; it produced one
# memory from a 41 KB page.
set -uo pipefail

# Resolve through the symlink to find the pack, not pack-kit.
PACK_DIR="$(cd "$(dirname "$0")" && pwd)"
# And through the symlink's TARGET to find the code. `$PACK_DIR/../..` only ever
# worked while every pack sat under the repository's own packs/ — a pack built
# elsewhere, or published on its own, resolved to a directory with no project in
# it and every `uv run` failed on a repository that was not there.
LEARN_TARGET="$(readlink -f "$0" 2>/dev/null || echo "$0")"
REPO_ROOT="$(cd "$(dirname "$LEARN_TARGET")/../../.." && pwd)"
LOG="$PACK_DIR/memory/learned.log"

# The database is wherever this pack's config says it is — never guessed.
DB="$(cd "$REPO_ROOT" && uv run python - "$PACK_DIR" <<'PY'
import sys, yaml
from pathlib import Path
pack = Path(sys.argv[1])
cfg = yaml.safe_load((pack / "config.yaml").read_text()) or {}
for agent in (cfg.get("agents") or {}).values():
    for e in ((agent.get("tools") or {}).get("native") or []):
        env = e.get("env") or {}
        if env.get("MEMORY_DB"):
            print(str(env["MEMORY_DB"]).replace("{here}", str(pack)))
            raise SystemExit
print("")
PY
)"

case "${1:-}" in
    -h|--help) sed -n '2,34p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
esac

command -v uv >/dev/null || { echo "uv not found in PATH" >&2; exit 1; }
mkdir -p "$PACK_DIR/memory" "$PACK_DIR/knowledge"

OVERRIDE=()
[ -n "${PROVIDER:-}" ] && OVERRIDE+=(--provider "$PROVIDER")
[ -n "${MODEL:-}" ]    && OVERRIDE+=(--model "$MODEL")
[ ${#OVERRIDE[@]} -gt 0 ] && echo "filter LLM override: ${OVERRIDE[*]}"

# --- Success is measured in the database, not in an exit code -----------------
# agent-slapsci and its tools report failure as ordinary text, and a first
# version of this script announced "learned: 1, failed: 0" over a run where every
# write had failed on a missing module. So the effect is measured where it shows.
counts() {
    uv run --project "$REPO_ROOT" python - "$DB" <<'PY'
import os, sqlite3, sys
path = sys.argv[1]
if not path or not os.path.exists(path):
    print("0 0"); raise SystemExit
try:
    db = sqlite3.connect(path)
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    n = lambda t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] if t in have else 0
    print(n("memories"), n("triplets"))
except Exception:
    print("0 0")
PY
}

read -r m0 t0 <<< "$(counts)"
started=$(date -Is)

( cd "$REPO_ROOT" && uv run python -m pack_kit.learn "$PACK_DIR" "$@" "${OVERRIDE[@]}" )
rc=$?

# --list and --coreference change nothing and report for themselves.
case " $* " in *" --list "*|*" --coreference "*) exit $rc ;; esac

read -r m1 t1 <<< "$(counts)"
dm=$((m1 - m0)); dt=$((t1 - t0))

# What the run says it did. The delta above stopped being a verdict the day a
# re-read replaced its previous reading: purging 29 memories and writing 29
# leaves dm=0, which is a successful refresh and not a silent failure.
read -r ingested replaced <<< "$(uv run --project "$REPO_ROOT" python - "$PACK_DIR/memory/last_run.json" <<'PY'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
try:
    d = json.loads(path.read_text())
    print(d.get("ingested", 0), d.get("replaced", 0))
except Exception:
    print(-1, 0)      # unknown: fall back on the delta
PY
)"
[ "$ingested" -gt 0 ] || [ "$dm" -gt 0 ] || [ "$dt" -gt 0 ] && status="ok" || status="NO-CHANGE"
printf '%s\t%s\t%s\t%d ingested\t%d replaced\t%+d memories\t%+d triplets\n' \
    "$started" "${*:-all}" "$status" "$ingested" "$replaced" "$dm" "$dt" >> "$LOG"

echo
echo "────────────────────────────────────────────────────────"
printf 'run     : %d page(s) ingested, %d memory(ies) replaced\n' "$ingested" "$replaced"
printf 'database: %+d memories, %+d triplets   (now %d / %d)\n' "$dm" "$dt" "$m1" "$t1"
echo "memory  : $DB"
echo "log     : $LOG"

if [ "$ingested" -eq 0 ] && [ "$dm" -le 0 ] && [ "$dt" -le 0 ]; then
    echo
    echo "⚠ Nothing was ingested." >&2
    echo "  Either every page was already known — the fetchers skip unchanged" >&2
    echo "  pages — or every write failed silently. Read the per-page lines" >&2
    echo "  above; do not assume it landed." >&2
    exit 1
fi

if [ "$replaced" -gt 0 ] && [ "$dm" -le 0 ]; then
    echo
    echo "This run REPLACED what it re-read, so the totals barely moved. That is"
    echo "a refresh, not a failure: $ingested page(s) were read again and their"
    echo "previous reading dropped."
fi

uv run --project "$REPO_ROOT" python - "$DB" <<'PY'
import sqlite3, sys
db = sqlite3.connect(sys.argv[1])
have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
for table in ("memories", "triplets", "consolidations", "dead_letters"):
    if table in have:
        print(f"{table:16s} {db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]}")
if "dead_letters" in have:
    n = db.execute("SELECT COUNT(*) FROM dead_letters").fetchone()[0]
    if n:
        print(f"\n{n} rejected triplet(s): the ontology did not cover them.")
        print("Inspect them before widening it — they are the signal it is too narrow.")
PY

exit $rc
