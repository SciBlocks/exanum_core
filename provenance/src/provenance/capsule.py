"""A capsule: one run, frozen, self-contained enough to be re-executed.

The method is the class — how one goes about it, editable, generalised. The
capsule is the instance: what ran, immutably, with the bytes that made it run.
See `Architecture.md` §8; this module is the capsule half and knows nothing
about methods.

**The agent is never in the replay path.** A capsule that needs an LLM to be
replayed is not replayable — non-determinism, deprecated models, cost. So the
layout has two watertight zones: `replay/`, which contains no trace of a model
and re-runs with a container runtime and a shell, and the manifest's
`llm_calls`, which is the model's fingerprint for audit and never for execution.

    capsule-<id>/
      manifest.yaml     what ran, where, from which record
      replay/
        run.sh          generated: rebuild a work directory and re-execute
        job.sh          THE ORIGINAL, verbatim — evidence, not convenience
        container.txt   image, digest, and where to obtain it again
        inputs/         the files the run was given
      results/          what came back
      CITATION.cff

**`job.sh` is evidence and `run.sh` is a reconstruction**, and the two must not
be confused. The jobscript that ran carries an absolute `cd <rundir>` into a
directory that no longer exists anywhere; replaying it verbatim fails on the
first line. `run.sh` therefore rewrites that one path to a local work directory
— with `sed`, in the open, so the transformation is auditable rather than baked
into a file that claims to be the original.

**Inputs are complete, outputs are referential** (§8). What determines the
result is small and mandatory; a large trajectory travels as a hash.

**A capsule states what it cannot prove.** `external_references` lists names that
appear in the inputs, look like files, and are not in the capsule. It is a
heuristic and it is meant to over-report: a false entry costs a glance, a false
"complete" costs a retracted result. It is the mechanism that surfaces the
pseudopotentials — the QE image ships none, the `.UPF` files come from the host's
`$HOME`, and a capsule holding only a digest is not replayable and does not say
so.
"""

from __future__ import annotations

import re
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import yaml
from pydantic import BaseModel, Field

from provenance.store import digest_bytes

CAPSULE_SCHEMA_VERSION = "0.1.0"

#: Written by the run wrapper itself, not given to it. Naming one of these as a
#: missing input would report the run's own bookkeeping as a gap.
_PRODUCED = frozenset(
    {"job.sh", "stdout.log", "stderr.log", "exit_code", "pid", "started",
     "finished", "jobid"}
)

#: A reference to the author's home directory. Apptainer auto-mounts `$HOME`,
#: which is how the QE pseudopotentials reach a container that ships none — so a
#: script reaching through it works on the machine that wrote it and nowhere
#: else, and carrying the file into the capsule does NOT fix it: `run.sh`
#: rewrites the run directory, not `$HOME`. Detected at build time because the
#: alternative is discovering it during a replay someone else is running.
_HOME_REF = re.compile(r"\$HOME\b|\$\{HOME\}|(?:^|\s)~/")

#: A filename-looking token: a stem, a dot, a short extension. Deliberately
#: loose — this feeds a list a human reads, not a decision anything takes.
#:
#: The extension must START WITH A LETTER, and that is not cosmetic. Without it
#: a QE deck's `H 1.008 H.pbe-….UPF` reports the atomic mass as a missing file,
#: and so does every version number in every input. A list that cries wolf is
#: read once and then ignored, which costs more than the check buys.
_FILENAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+\-]*\.[A-Za-z][A-Za-z0-9]{0,7}\b")

#: Beyond this, a file is not scanned for references and not assumed textual.
_SCAN_LIMIT = 2 * 1024 * 1024


class FileEntry(BaseModel):
    """A file the capsule holds, addressed the way provenance addresses bytes."""

    path: str = Field(description="relative to the capsule root")
    sha256: str
    size: int
    origin: str | None = Field(
        default=None, description="where it came from, for the record only"
    )


class ContainerRef(BaseModel):
    """What ran the job, and how to obtain it again.

    `archive` and not only `digest`: a digest proves the bytes *were* those, it
    does not promise you can still get them. For an `oras://` image the address
    is the image reference itself; for anything else someone must say where a
    copy is kept, and a capsule that cannot say so is worth knowing about.
    """

    image: str
    digest: str | None = None
    runtime: str | None = None
    archive: str | None = None
    code_version: str | None = None


class CapsuleManifest(BaseModel):
    schema_version: str = CAPSULE_SCHEMA_VERSION
    capsule_id: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    #: The provenance record this capsule freezes. The record keeps the model's
    #: fingerprint; the capsule keeps the bytes.
    run_id: str | None = None
    user_id: str | None = None
    intent: str = ""

    backend: str | None = None
    machine: str | None = None
    scheduler: str | None = None
    job_id: str | None = None

    container: ContainerRef | None = None
    script_hash: str | None = None

    inputs: list[FileEntry] = Field(default_factory=list)
    results: list[FileEntry] = Field(default_factory=list)

    #: Names the inputs refer to that the capsule does not hold. Read it: each
    #: is either satisfied by the container (an executable) or a missing input.
    external_references: list[str] = Field(default_factory=list)

    #: False whenever anything is unresolved. A capsule is allowed to be
    #: incomplete; it is not allowed to look complete.
    replayable: bool = False

    notes: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


def new_capsule_id() -> str:
    return "capsule-" + uuid.uuid4().hex[:12]


def external_references(
    texts: Iterable[tuple[str, str]],
    present: Iterable[str],
) -> list[str]:
    """Names that look like files, occur in `texts`, and are not `present`.

    `texts` is (label, content) so an entry can say where it was seen. A
    heuristic, on purpose over-reporting: an executable living in the container
    lands here too, and that is not a false positive — it is an external
    dependency the reader should confirm the container satisfies.
    """
    have = {Path(name).name for name in present} | _PRODUCED
    seen: dict[str, str] = {}
    for label, content in texts:
        for match in _FILENAME.findall(content):
            name = Path(match).name
            if name in have or name in seen:
                continue
            seen[name] = f"{name} (referenced by {label})"
    return [seen[k] for k in sorted(seen)]


def build_capsule(
    root: Path | str,
    *,
    capsule_id: str | None = None,
    job_script: str | None = None,
    rundir: str | None = None,
    inputs: Iterable[Path | str] = (),
    results: Iterable[Path | str] = (),
    container: ContainerRef | None = None,
    manifest: CapsuleManifest | None = None,
) -> Path:
    """Write a capsule under `root`; return its directory.

    `inputs` are copied whole — they determine the result and are mandatory.
    `results` are copied too when given; a caller with a large output should
    pass the small ones and record the rest as hashes in `manifest.extra`.

    `rundir` is the absolute directory the job ran in. It is what `run.sh`
    rewrites, and without it the generated script cannot promise anything, so
    it is recorded as unresolved rather than guessed.
    """
    capsule_id = capsule_id or new_capsule_id()
    directory = Path(root) / capsule_id
    replay = directory / "replay"
    inputs_dir = replay / "inputs"
    results_dir = directory / "results"
    for path in (inputs_dir, results_dir):
        path.mkdir(parents=True, exist_ok=True)

    man = manifest.model_copy(deep=True) if manifest else CapsuleManifest(
        capsule_id=capsule_id
    )
    man.capsule_id = capsule_id
    man.container = container or man.container

    man.inputs = [_copy_in(Path(src), inputs_dir, directory) for src in inputs]
    man.results = [_copy_in(Path(src), results_dir, directory) for src in results]

    scanned: list[tuple[str, str]] = []
    if job_script is not None:
        (replay / "job.sh").write_text(job_script, encoding="utf-8")
        man.script_hash = man.script_hash or digest_bytes(
            job_script.encode("utf-8")
        )
        scanned.append(("job.sh", job_script))
    scanned.extend(_readable(inputs_dir))

    held = [entry.path for entry in man.inputs] + [
        entry.path for entry in man.results
    ]
    man.external_references = external_references(scanned, held)

    reaching_home = sorted(
        label for label, content in scanned if _HOME_REF.search(content)
    )
    if reaching_home:
        man.notes.append(
            "Reads through the author's home directory ("
            + ", ".join(reaching_home)
            + "). Apptainer auto-mounts $HOME, so this works on the machine "
            "that wrote it and nowhere else — and adding the file to the "
            "capsule does not fix it, because run.sh rewrites the run "
            "directory and not $HOME. The method has to name a path the "
            "capsule can carry."
        )

    if container is not None:
        (replay / "container.txt").write_text(
            _container_text(container), encoding="utf-8"
        )
    else:
        man.notes.append(
            "No container recorded: nothing states what executed this run."
        )

    if rundir:
        (replay / "run.sh").write_text(
            _run_script(rundir, container), encoding="utf-8"
        )
        (replay / "run.sh").chmod(0o755)
    else:
        man.notes.append(
            "No run directory recorded, so no run.sh: the jobscript's absolute "
            "paths cannot be rewritten and replay cannot be scripted."
        )

    # Replayable is a conclusion, never an input. Anything unresolved and the
    # answer is no — a capsule may be incomplete, it may not look complete.
    man.replayable = bool(
        job_script
        and rundir
        and container is not None
        and not man.external_references
        and not reaching_home
    )

    (directory / "manifest.yaml").write_text(
        yaml.safe_dump(
            man.model_dump(mode="json"), sort_keys=False, allow_unicode=True
        ),
        encoding="utf-8",
    )
    (directory / "CITATION.cff").write_text(_citation(man), encoding="utf-8")
    return directory


def load_manifest(capsule: Path | str) -> CapsuleManifest:
    data = yaml.safe_load(
        (Path(capsule) / "manifest.yaml").read_text(encoding="utf-8")
    )
    return CapsuleManifest.model_validate(data)


def verify_capsule(capsule: Path | str) -> list[str]:
    """Re-hash everything the manifest claims; return what does not match.

    An empty list means something only next to a non-empty manifest — the
    `dead_letters = 0` rule: a check that inspected nothing reports what a clean
    check reports.
    """
    directory = Path(capsule)
    man = load_manifest(directory)
    problems = []
    for entry in list(man.inputs) + list(man.results):
        target = directory / entry.path
        if not target.is_file():
            problems.append(f"{entry.path}: missing")
            continue
        actual = digest_bytes(target.read_bytes())
        if actual != entry.sha256:
            problems.append(f"{entry.path}: {actual} != {entry.sha256}")
    return problems


# ── internals ────────────────────────────────────────────────────────────


def _copy_in(source: Path, into: Path, capsule_root: Path) -> FileEntry:
    target = into / source.name
    shutil.copy2(source, target)
    data = target.read_bytes()
    return FileEntry(
        path=str(target.relative_to(capsule_root)),
        sha256=digest_bytes(data),
        size=len(data),
        origin=str(source),
    )


def _readable(directory: Path) -> list[tuple[str, str]]:
    """(name, text) for every file small enough to scan and decodable as UTF-8."""
    out = []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.stat().st_size > _SCAN_LIMIT:
            continue
        try:
            out.append((path.name, path.read_text(encoding="utf-8")))
        except UnicodeDecodeError:
            continue  # binary input: nothing to read references out of
    return out


def _container_text(container: ContainerRef) -> str:
    lines = [f"image      {container.image}"]
    if container.digest:
        lines.append(f"digest     {container.digest}")
    if container.runtime:
        lines.append(f"runtime    {container.runtime}")
    archive = container.archive or (
        "UNKNOWN — nobody states where to obtain this image again"
    )
    lines.append(f"archive    {archive}")
    if container.code_version:
        lines.append(f"code       {container.code_version}")
    return "\n".join(lines) + "\n"


def _run_script(rundir: str, container: ContainerRef | None) -> str:
    """Rebuild a work directory and re-execute the original jobscript.

    The `sed` is the whole point and is deliberately visible: `job.sh` is kept
    verbatim as evidence and carries an absolute path into a run directory that
    no longer exists, so exactly one substitution stands between the evidence
    and a replay. Doing it here, in the open, is what keeps `job.sh` honest.
    """
    if container and container.runtime == "apptainer":
        # The identity bind: one path means the same directory inside and out,
        # which is what lets anything crossing the boundary use one string.
        launch = (
            f'apptainer exec --bind "$WORK:$WORK" --pwd "$WORK" \\\n'
            f'    "${{IMAGE:?set IMAGE to the .sif for {container.image}}}" \\\n'
            f'    bash job.sh'
        )
    elif container and container.runtime == "docker":
        launch = (
            f'docker run --rm -v "$WORK:$WORK" -w "$WORK" \\\n'
            f'    "${{IMAGE:-{container.image}}}" bash job.sh'
        )
    else:
        launch = "bash job.sh   # no container recorded: your shell, your risk"

    return f"""#!/bin/sh
# Re-execute this capsule. No agent, no model, no network beyond fetching the
# image named in container.txt.
#
#   ./run.sh [work-directory]
#
# The original jobscript is job.sh, kept verbatim. It carries an absolute path
# into the run directory it was submitted to:
#
#   {rundir}
#
# That directory does not exist here, so the copy below rewrites it — one
# substitution, in the open, rather than editing the evidence.
set -eu

WORK=$(cd "${{1:-./work}}" 2>/dev/null && pwd || {{ mkdir -p "${{1:-./work}}" && cd "${{1:-./work}}" && pwd; }})
HERE=$(cd "$(dirname "$0")" && pwd)

cp -R "$HERE/inputs/." "$WORK/" 2>/dev/null || true
sed "s|{rundir}|$WORK|g" "$HERE/job.sh" > "$WORK/job.sh"
chmod +x "$WORK/job.sh"

cd "$WORK"
{launch}
"""


def _citation(man: CapsuleManifest) -> str:
    """Minimal CITATION.cff. RO-Crate is the projection at submission time."""
    payload = {
        "cff-version": "1.2.0",
        "message": "If you use this run, please cite it.",
        "title": man.intent[:120] or man.capsule_id,
        "type": "dataset",
        "date-released": man.created_at.date().isoformat(),
        "identifiers": [
            {"type": "other", "value": man.capsule_id, "description": "capsule id"}
        ],
    }
    if man.run_id:
        payload["identifiers"].append(
            {"type": "other", "value": man.run_id, "description": "provenance run"}
        )
    return yaml.safe_dump(payload, sort_keys=False, allow_unicode=True)
