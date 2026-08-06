"""The maintainer's window onto a pack's memory.

Writes nothing new: always-on-memory already ships a complete web UI — 25 routes
and a single-page front end — and this module only points it at a pack.

What it gives a maintainer, which no agent tool does:

    see        /memories /triplets /graph /dead-letters /artifacts /status
    inject     /ingest /ingest-file /add-triplet
    arbitrate  /pending-merges /approve-merge /reject-merge /reprocess-dead-letter
    operate    /consolidate /detect-coreferences /reload-ontology /settings

The last two rows matter more than they look. `/pending-merges` is where a human
settles a coreference the machine would not: the arbitration our own design
called for, already implemented. `/dead-letters` is where the triplets the
ontology could not express have been piling up — the signal that a schema is too
narrow, which is only useful if somebody looks at it.

Everything is read from the pack's `config.yaml`, so the server opens the same
database, under the same ontology and the same extraction mode, as the agents and
the learning pipeline. A maintainer inspecting a graph built differently from the
one in production would be worse than no window at all.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import webbrowser
from pathlib import Path

from . import panels, panels_aom

DEFAULT_PORT = 8888


def serve(
    pack_dir: Path,
    port: int = DEFAULT_PORT,
    *,
    open_browser: bool = True,
    consolidate_every: int = 0,
) -> int:
    pack_dir = Path(pack_dir).resolve()
    if not (pack_dir / "config.yaml").exists():
        print(f"No config.yaml in {pack_dir}", file=sys.stderr)
        return 2

    resolved = panels_aom.resolve(pack_dir)
    if resolved is None:
        print(
            "Could not locate always-on-memory's agent.py from this pack's memory "
            "tool. The pack must point at always-on-memory's own memory_tools.py.",
            file=sys.stderr,
        )
        return 1
    _, env = resolved

    # A maintainer at a terminal gets everything — that is what this command is
    # for. The same launch under a restricted set is what the platform asks for,
    # through the same provider: one definition of how to start this server,
    # two callers, no chance of the web panel and the CLI diverging.
    launch = panels_aom.launch(pack_dir, panels.MAINTAINER, port)
    cmd = list(launch.argv)
    if consolidate_every:
        # Explicit override of the pack's own MEMORY_AUTO_CONSOLIDATE.
        cmd += ["--consolidate-every", str(consolidate_every)]

    db = env.get("MEMORY_DB", "")
    ontology = env.get("MEMORY_ONTOLOGY", "")
    if db and not Path(db).exists():
        print(f"warning: {db} does not exist yet — the UI will open on an empty memory")

    print(f"pack     : {pack_dir.name}")
    print(f"memory   : {db}")
    print(f"ontology : {ontology or '(none)'}")
    print(f"URL      : http://localhost:{port}")
    print("\nStop with Ctrl-C.\n")

    if open_browser:
        try:
            webbrowser.open(f"http://localhost:{port}")
        except Exception:
            pass

    try:
        return subprocess.call(cmd, env={**os.environ, **launch.env})
    except KeyboardInterrupt:
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m pack_kit.serve",
        description="Open a pack's memory in always-on-memory's maintainer UI.",
    )
    parser.add_argument("pack_dir", help="path to the pack directory")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--consolidate-every", type=int, default=0,
        help="background consolidation interval in minutes (0 = off, the default)",
    )
    args = parser.parse_args(argv)
    return serve(
        Path(args.pack_dir),
        args.port,
        open_browser=not args.no_browser,
        consolidate_every=args.consolidate_every,
    )


if __name__ == "__main__":
    sys.exit(main())
