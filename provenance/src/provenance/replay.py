"""Replay a capsule in an environment that owes it nothing.

The acceptance test of `Architecture.md` §8, step 2c: **a clean machine with an
empty `$HOME`**. Anything weaker cannot see the gap that matters, because the
gap is invisible from where the capsule was made.

The failure this exists to catch is not a crash. It is a capsule that runs for
its author, runs for the colleague with the same `$HOME`, and returns something
else for the referee — because a file it needed was never in it. Apptainer
auto-mounts the host's `$HOME`, which is how the QE pseudopotentials reach a
container that ships none (§7). So a replay that keeps the author's `$HOME`
proves nothing at all: it proves the author's machine still works.

Three things are therefore taken away:

* **the environment**, rebuilt from a handful of variables rather than inherited.
  `PATH` survives — a clean machine has one, and without it a shell cannot find
  `cp`. Everything else goes, including whatever a pack set at load time;
* **`$HOME`**, pointed at an empty directory. This is the one that finds
  pseudopotentials;
* **the neighbourhood**. The capsule is copied somewhere fresh, so a relative
  path cannot walk back into the tree it came from.

**Then the results are compared, not merely produced.** A replay that exits 0 has
shown that a script ran, which is not the claim. The claim is that the same
inputs give the same bytes, so every result the manifest recorded is re-hashed
against what came back — and the ones that cannot match are named as such rather
than counted as failures: a pid, a start time and an end time differ on every
run of anything, and reporting them as regressions is how a check stops being
read.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from provenance.capsule import CapsuleManifest, load_manifest, verify_capsule
from provenance.store import digest_bytes

#: Cannot match, by construction rather than by drift. A pid, a start time and
#: an end time differ on every run of anything; `job.sh` differs because the
#: replay itself rewrote it — the one `sed` over the run directory is the whole
#: mechanism, so comparing the rewritten copy against the original would report
#: the transformation we asked for as a regression.
#:
#: Named rather than silently skipped: "volatile" is a verdict a reader can
#: disagree with, an unexplained absence from the comparison is not.
VOLATILE = frozenset({"pid", "started", "finished", "job.sh"})

#: The environment a clean machine has. `PATH` is the one concession, and it is
#: what a fresh login shell would give you too.
_KEEP = ("PATH",)

DEFAULT_TIMEOUT = 600


@dataclass
class Comparison:
    """One recorded result, against what the replay produced."""

    path: str
    status: str  # match | differ | missing | volatile
    expected: str | None = None
    actual: str | None = None

    def __str__(self) -> str:
        return f"{self.status:8} {self.path}"


@dataclass
class ReplayResult:
    capsule: Path
    work: Path
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    #: Digest mismatches inside the capsule itself. A tampered capsule is not
    #: worth replaying, and the answer must say so rather than blame the run.
    integrity: list[str] = field(default_factory=list)
    comparisons: list[Comparison] = field(default_factory=list)
    skipped: str | None = None

    @property
    def reproduced(self) -> bool:
        """Every non-volatile recorded result came back byte for byte.

        A conclusion, like `replayable` on the manifest: false whenever anything
        is unresolved, including the case where nothing was compared.
        """
        if self.skipped or self.integrity or self.returncode != 0:
            return False
        checked = [c for c in self.comparisons if c.status != "volatile"]
        return bool(checked) and all(c.status == "match" for c in checked)

    def report(self) -> str:
        lines = [f"capsule   {self.capsule}", f"work      {self.work}"]
        if self.skipped:
            lines.append(f"SKIPPED   {self.skipped}")
            return "\n".join(lines)
        for problem in self.integrity:
            lines.append(f"CORRUPT   {problem}")
        lines.append(f"exit      {self.returncode}")
        lines.extend("  " + str(c) for c in self.comparisons)
        lines.append(
            "REPRODUCED" if self.reproduced else "NOT REPRODUCED — read the above"
        )
        return "\n".join(lines)


def clean_environment(home: Path, tmp: Path) -> dict[str, str]:
    """What the replay runs with. Built up, never filtered down.

    An allowlist and not a blocklist: a blocklist has to be updated every time
    something new leaks in, and the thing that leaks is by definition the thing
    nobody thought of.
    """
    env = {name: os.environ[name] for name in _KEEP if name in os.environ}
    env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
    env["HOME"] = str(home)
    env["TMPDIR"] = str(tmp)
    env["LANG"] = "C"
    env["LC_ALL"] = "C"
    return env


def replay(
    capsule: Path | str,
    into: Path | str | None = None,
    *,
    timeout: int = DEFAULT_TIMEOUT,
) -> ReplayResult:
    """Re-execute a capsule away from everything it was made next to.

    `into` is where the whole thing is staged; a temporary directory when not
    given. It is left in place so a failure can be read — a replay that cleans
    up after itself is a replay you cannot debug.
    """
    source = Path(capsule).resolve()
    manifest = load_manifest(source)

    base = Path(into) if into else Path(tempfile.mkdtemp(prefix="replay_"))
    base.mkdir(parents=True, exist_ok=True)
    staged = base / source.name
    if staged.exists():
        shutil.rmtree(staged)
    shutil.copytree(source, staged)

    home = base / "home"
    tmp = base / "tmp"
    work = base / "work"
    for path in (home, tmp, work):
        path.mkdir(parents=True, exist_ok=True)

    result = ReplayResult(capsule=source, work=work)
    result.integrity = verify_capsule(staged)

    script = staged / "replay" / "run.sh"
    if not script.is_file():
        result.skipped = (
            "no replay/run.sh: the capsule records no run directory, so the "
            "jobscript's absolute paths cannot be rewritten"
        )
        return result

    done = subprocess.run(
        ["sh", str(script), str(work)],
        env=clean_environment(home, tmp),
        cwd=str(base),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    result.returncode = done.returncode
    result.stdout = done.stdout
    result.stderr = done.stderr
    result.comparisons = compare_results(manifest, source, work)
    return result


def compare_results(
    manifest: CapsuleManifest,
    capsule: Path,
    work: Path,
) -> list[Comparison]:
    """Re-hash every recorded result against what the replay produced."""
    out = []
    for entry in manifest.results:
        name = Path(entry.path).name
        produced = work / name
        if name in VOLATILE:
            out.append(Comparison(path=entry.path, status="volatile"))
            continue
        if not produced.is_file():
            out.append(
                Comparison(path=entry.path, status="missing", expected=entry.sha256)
            )
            continue
        actual = digest_bytes(produced.read_bytes())
        out.append(
            Comparison(
                path=entry.path,
                status="match" if actual == entry.sha256 else "differ",
                expected=entry.sha256,
                actual=actual,
            )
        )
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m provenance.replay",
        description="Replay a capsule with an empty $HOME and a bare environment.",
    )
    parser.add_argument("capsule", help="path to a capsule directory")
    parser.add_argument("--into", default=None, help="where to stage it")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    args = parser.parse_args(argv)

    outcome = replay(args.capsule, args.into, timeout=args.timeout)
    print(outcome.report())
    if outcome.stderr.strip():
        print("\n--- stderr ---")
        print(outcome.stderr.rstrip())
    return 0 if outcome.reproduced else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
