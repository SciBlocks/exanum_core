#!/usr/bin/env bash
# serve.sh — a LAUNCHER written by pack_kit.scaffold, not the script itself.
# The work is done by pack-kit's own serve.sh, found at run time wherever
# pack-kit is installed. Do not edit: change pack-kit, or rewrite this file with
#     python -m pack_kit.scaffold --relink <pack>
# Not a symlink: a link into site-packages spells one machine's Python version.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"

candidates=("${PACK_KIT_PYTHON:-}" "${VIRTUAL_ENV:+$VIRTUAL_ENV/bin/python}")
dir="$here"
for _ in 1 2 3 4 5 6; do
    candidates+=("$dir/.venv/bin/python")
    [ "$dir" = / ] && break
    dir="$(dirname "$dir")"
done
candidates+=(python3)

for py in "${candidates[@]}"; do
    [ -n "$py" ] || continue
    lib="$("$py" -c 'import importlib.util as u; print(u.find_spec("pack_kit").submodule_search_locations[0])' 2>/dev/null)" || continue
    [ -f "$lib/serve.sh" ] || continue
    PACK_KIT_PACK_DIR="$here" exec bash "$lib/serve.sh" "$@"
done

echo "serve.sh: no Python found that can import pack_kit. Install pack-kit, or run" >&2
echo "  PACK_KIT_PYTHON=/path/to/python $0" >&2
exit 1
