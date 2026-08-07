#!/usr/bin/env bash
# Open this pack's memory in the maintainer's web UI.
#
# ONE copy, shared by every pack: each pack symlinks to this file, exactly as it
# does for learn.sh. A pack that only shipped learn.sh left its maintainer with
# ingestion and nothing else — no way to see what came in, and no way to settle a
# merge the machine would not.
#
#   ./serve.sh                  open the UI on http://localhost:8888
#   ./serve.sh --port 9000      elsewhere
#   ./serve.sh --no-browser     do not open a browser
#
# What it gives you, which no agent tool does:
#
#   see        /memories /triplets /graph /dead-letters /artifacts /status
#   inject     /ingest /ingest-file /add-triplet
#   arbitrate  /pending-merges /approve-merge /reject-merge
#   operate    /consolidate /detect-coreferences /reload-ontology
#
# The last two rows matter more than they look. /pending-merges is where a human
# settles a coreference the machine would not; /dead-letters is where the
# triplets the ontology could not express have piled up — the signal that a
# schema is too narrow, useful only if somebody looks.
#
# Everything is read from this pack's config.yaml, so the server opens the same
# database, under the same ontology and the same extraction mode, as the agents
# and the learning pipeline.
set -uo pipefail

# The pack is where this SYMLINK sits; the code is where its TARGET sits. Both
# are needed, and neither can be derived from the other: a pack may live far
# from the repository that installed it, and `../..` — which is what learn.sh
# used to assume — only ever worked while every pack sat under packs/.
PACK_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET="$(readlink -f "$0" 2>/dev/null || echo "$0")"
REPO_ROOT="$(cd "$(dirname "$TARGET")/../../.." && pwd)"

case "${1:-}" in
    -h|--help) sed -n '2,27p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
esac

command -v uv >/dev/null || { echo "uv not found in PATH" >&2; exit 1; }

exec uv run --project "$REPO_ROOT" python -m pack_kit.serve "$PACK_DIR" "$@"
