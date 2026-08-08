"""Check method files. `python -m methods <file|directory>...`

Exit 1 on any error, 0 otherwise — warnings are printed and do not fail, because
a draft the capture gesture wrote has to exist before a human turns it into
something the warnings stop complaining about.

`--strict` makes warnings fail too: that is what a shared library would gate on,
not what a working directory should.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from methods.library import method_files
from methods.model import load
from methods.validate import errors, refusal, validate


def _files(targets: list[str]) -> list[Path]:
    found: list[Path] = []
    for target in targets:
        path = Path(target)
        if path.is_dir():
            found.extend(method_files(path))
        else:
            found.append(path)
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m methods",
        description="Validate method files, and say whether they may be attached.",
    )
    parser.add_argument("targets", nargs="+", help="method files or directories")
    parser.add_argument(
        "--packs-root",
        default=None,
        help="also check that every required pack exists and may be attached",
    )
    parser.add_argument(
        "--strict", action="store_true", help="treat warnings as failures"
    )
    args = parser.parse_args(argv)

    failed = False
    for path in _files(args.targets):
        try:
            method = load(path)
        except Exception as exc:  # a malformed file is a failure with a reason
            print(f"{path}\n  error   parse: {exc}")
            failed = True
            continue

        problems = validate(method)
        refused = (
            refusal(method, args.packs_root) if args.packs_root else None
        )
        if not problems and not refused:
            print(f"{path}\n  ok      {method.qualified}")
            continue

        print(f"{path}  ({method.qualified})")
        for problem in problems:
            print(f"  {problem}")
        if refused:
            print(f"  refused {refused}")
        if errors(problems) or refused or (args.strict and problems):
            failed = True

    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
