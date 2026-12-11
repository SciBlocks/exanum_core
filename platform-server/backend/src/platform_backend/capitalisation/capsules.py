"""Assemble a capsule from a run this platform executed.

`provenance.capsule` knows the format and nothing else. This module knows where
the pieces are: the job registry, the pack that owns the container, the run
directory `hpc_fetch` brought back, the object store holding the jobscript.

**What counts as an input is declared, not guessed.** The run directory is
authoritative for what was staged into it and what came out, and the jobscript
is recorded. Everything else a job read — a deck prepared elsewhere in the
workspace, the pseudopotentials that come from the host's `$HOME` and not from
the image — is passed in by the caller. Nothing here tries to infer it, because
a closure inferred wrongly is exactly the failure the capsule exists to prevent:
it would look complete.

The gap is not left silent. `build_from_job` scans what it holds for names it
does not have, and the capsule carries them as `external_references` with
`replayable: false`. That is how the pseudopotentials surface without anyone
having taught this module what a pseudopotential is.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from provenance import ObjectStore, ProvenanceRecord, load_yaml
from provenance.capsule import (
    CapsuleManifest,
    ContainerRef,
    build_capsule,
    load_manifest,
    new_capsule_id,
)

from platform_backend.execution import runs
from platform_backend.execution.machines import machine_name

log = logging.getLogger(__name__)

#: Files the run wrapper writes. Results, never inputs.
_WRAPPER_FILES = frozenset(
    {"stdout.log", "stderr.log", "exit_code", "pid", "started", "finished",
     "jobid", "job.sh"}
)


def capsule_root(root: Path | str, user_id: str) -> Path:
    return Path(root) / user_id


def build_from_job(
    handle: str,
    *,
    root: Path | str,
    user_id: str,
    store: ObjectStore,
    fetched: Path | str | None = None,
    extra_inputs: list[Path | str] | None = None,
    container: ContainerRef | None = None,
    record: ProvenanceRecord | None = None,
) -> Path | None:
    """Freeze a job into a capsule; return its directory, or None if unknown.

    `fetched` is the local copy of the run directory — what `hpc_fetch`
    retrieved. Its contents are split by name: what the wrapper writes is a
    result, everything else was an input to the run.
    """
    job = _job(handle)
    if job is None:
        log.warning("no job %r in the registry — nothing to freeze", handle)
        return None

    # A fetched file is an input only if the run was GIVEN it — the names
    # `hpc_submit` staged in. Everything else the run directory holds came out
    # of the run, including the outputs a code invents (`pw.out`, an `.xml`)
    # that no fixed list could ever enumerate. Splitting the other way round —
    # "an output is one of these known names" — files a code's own answer under
    # `inputs/`, and the replay then copies the answer in before recomputing it,
    # so a comparison of the two proves nothing.
    staged = set(job.get("uploads") or ())
    inputs: list[Path] = [Path(p) for p in (extra_inputs or [])]
    results: list[Path] = []
    if fetched is not None:
        for path in sorted(Path(fetched).iterdir()):
            if not path.is_file():
                continue
            given = path.name in staged and path.name not in _WRAPPER_FILES
            (inputs if given else results).append(path)

    manifest = CapsuleManifest(
        capsule_id=new_capsule_id(),
        run_id=record.run_id if record else None,
        user_id=user_id,
        intent=record.intent if record else "",
        backend=runs.BACKEND,
        machine=job.get("machine"),
        scheduler=job.get("scheduler"),
        job_id=str(job["jobid"]) if job.get("jobid") else None,
    )

    # Two copies of the jobscript reach a capsule: the registry's, written when
    # the job was submitted, and the one `hpc_fetch` retrieved from the machine.
    # They should agree. When they do not, something rewrote the script between
    # submission and execution, and that is the single most important thing a
    # capsule could tell a reader — so it is stated rather than resolved.
    script = job.get("script")
    retrieved = next((p for p in results if p.name == "job.sh"), None)
    if script and retrieved is not None:
        if retrieved.read_text(encoding="utf-8", errors="replace") != script:
            manifest.notes.append(
                "The jobscript retrieved from the machine differs from the one "
                "recorded at submission: replay/job.sh is what we submitted, "
                "results/job.sh is what was found on the machine."
            )
    if script:
        # Into the store as well: the capsule is a copy for a reader, the store
        # is what the provenance record's `script_hash` resolves through.
        try:
            store.put_text(script)
        except OSError as exc:
            log.error("could not store the jobscript for %s: %s", handle, exc)

    return build_capsule(
        capsule_root(root, user_id),
        capsule_id=manifest.capsule_id,
        job_script=script,
        rundir=job.get("rundir"),
        inputs=inputs,
        results=results,
        container=container,
        manifest=manifest,
    )


def container_for_machine(machine: str, packs_root: Path | str) -> ContainerRef | None:
    """What ran the job, read from the pack whose container the machine is.

    A machine is a mounted container named after its sidecar, and a sidecar of a
    pack is named for that pack — so the pack's `container:` block is the one
    declaration of the image, its measured digest and its code version
    (§3, *the container, declared once*). None when the machine is not a pack's
    container: an HPC centre is not one, and inventing an image for it would be
    worse than saying nothing.
    """
    from pack_kit.containers import container_for
    from pack_kit.registry import list_installed

    try:
        for pack in list_installed(packs_root):
            spec = container_for(pack)
            if spec is not None and machine_name(spec.name) == machine:
                return ContainerRef(
                    image=spec.image,
                    # The pack measures the .sif, so the digest is of the file
                    # that was pulled — not of a registry manifest that a
                    # mutable tag could move under.
                    digest=(
                        f"sha256:{spec.sif_sha256}" if spec.sif_sha256 else None
                    ),
                    runtime=spec.runtime,
                    # For an `oras://` reference the address IS the archive.
                    # Anything else has to be stated by a human, and until it is
                    # the capsule says UNKNOWN rather than implying permanence.
                    archive=spec.image if "://" in spec.image else None,
                    code_version=spec.code_version or None,
                )
    except Exception as exc:  # a broken pack must not stop a capsule
        log.warning("could not resolve a container for %r: %s", machine, exc)
    return None


#: Where a fetched run directory lands, inside the user's workspace. Dotted so
#: it does not clutter the file tree the user browses, and inside the workspace
#: because that is the one directory bind-mounted everywhere — `hpc_fetch`
#: refuses to write outside it, and rightly.
FETCH_DIR = ".capsules"


def fetch_run(handle: str, workspace: Path | str) -> Path | None:
    """Bring a job's run directory back, into the user's workspace.

    The **backend** does the fetch rather than waiting for the agent to have
    done one: a capsule needs the run directory, and "the agent may have fetched
    it somewhere" is not a closure anybody can build on. `_root` is passed
    explicitly — `hpc_remote` confines local writes to it, and the server has no
    business writing anywhere else either.

    None with a reason logged, never an exception: a capsule that cannot be
    built is an ordinary outcome, and a job whose machine is gone is the common
    case rather than a bug.
    """
    hpc = runs.hpc_remote_module()
    if hpc is None:
        log.warning("hpc_remote unavailable — cannot fetch %s", handle)
        return None
    root = Path(workspace)
    root.mkdir(parents=True, exist_ok=True)
    relative = f"{FETCH_DIR}/{handle}"
    try:
        answer = hpc.hpc_fetch(handle, local_dir=relative, _root=str(root))
    except Exception as exc:  # a broken machine must not 500 the route
        log.warning("fetch of %s failed: %s", handle, exc)
        return None
    # A returned string is not a success: these tools report failure as ordinary
    # text and would otherwise leave an empty directory looking like a run.
    if answer.startswith("ERROR") or answer.startswith("[SECURITY]"):
        log.warning("fetch of %s refused: %s", handle, answer.splitlines()[0])
        return None
    destination = root / FETCH_DIR / handle
    return destination if destination.is_dir() else None


def find_instantiation(workspace: Path | str, handle: str) -> dict | None:
    """The resolution that produced this run, if it came from a method.

    Staged beside the rendered inputs rather than uploaded with them: how a
    value was decided is a fact about the instantiation, not an input to the
    calculation, and a job has no business reading it. Read here at freeze time
    so the capsule can say whether a person typed the values or a pack proposed
    them — nothing else would tell a truth run from a suggested one.
    """
    root = Path(workspace) / ".instantiations"
    if not root.is_dir():
        return None
    for record in sorted(root.glob("*/instantiation.json")):
        try:
            data = json.loads(record.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("unreadable instantiation record %s: %s", record, exc)
            continue
        if data.get("handle") == handle:
            return data
    return None


def handles_of_session(
    provenance_root: Path | str, user_id: str, session_id: str
) -> set[str]:
    """The job handles submitted during one session.

    A capsule must be the run that ESTABLISHED the method, and freezing one
    afterwards is not the same thing: it may come from another session, after
    something changed, and the method would then point at a run that did not
    produce it. The link is therefore drawn from provenance — `runs.py` writes
    the handle into `RemoteExecution.dataset_id`, and the record carries the
    session — rather than left to whoever is clicking.
    """
    directory = Path(provenance_root) / user_id
    if not directory.is_dir():
        return set()
    found: set[str] = set()
    for path in directory.glob("*.yaml"):
        try:
            record = load_yaml(path)
        except Exception:
            continue
        if session_id and record.session_id != session_id:
            continue
        found |= {r.dataset_id for r in record.remote_executions if r.dataset_id}
    return found


def find_run_id(handle: str, provenance_root: Path | str, user_id: str) -> str | None:
    """The provenance record that submitted this job, if one did.

    `runs.py` writes the handle into `RemoteExecution.dataset_id`, so the link
    exists in the record and nowhere else. Scanned rather than indexed: there is
    no index, and inventing one would be a second source of truth over a
    directory that already states it.
    """
    directory = Path(provenance_root) / user_id
    if not directory.is_dir():
        return None
    for path in sorted(directory.glob("*.yaml"), reverse=True):
        try:
            record = load_yaml(path)
        except Exception:  # a malformed record must not stop the search
            continue
        if any(r.dataset_id == handle for r in record.remote_executions):
            return record.run_id
    return None


def list_capsules(root: Path | str, user_id: str) -> list[dict]:
    """Every capsule this user has, newest first, with what it admits to.

    `replayable` and `external_references` travel with the listing on purpose: a
    list that showed only names would let someone pick the capsule that does not
    carry its pseudopotentials without ever seeing that it says so.
    """
    directory = capsule_root(root, user_id)
    if not directory.is_dir():
        return []
    out = []
    for path in sorted(directory.iterdir()):
        if not path.is_dir() or not (path / "manifest.yaml").is_file():
            continue
        try:
            man = load_manifest(path)
        except Exception as exc:
            out.append({"capsule_id": path.name, "broken": str(exc).split("\n")[0]})
            continue
        out.append(
            {
                "capsule_id": man.capsule_id,
                "path": str(path),
                "created_at": man.created_at.isoformat(),
                "intent": man.intent,
                "machine": man.machine,
                "job_id": man.job_id,
                "run_id": man.run_id,
                # Written by the freeze route so a second click finds this
                # capsule instead of making a second one of the same run.
                "job_handle": man.extra.get("job_handle"),
                # Which session this run belongs to. The review screen needs it
                # to say whether a capsule established the method being written,
                # or merely happens to exist.
                "session_id": man.extra.get("session_id"),
                "replayable": man.replayable,
                "external_references": man.external_references,
                "notes": man.notes,
                "inputs": len(man.inputs),
                "results": len(man.results),
            }
        )
    out.sort(key=lambda entry: entry.get("created_at") or "", reverse=True)
    return out


def _job(handle: str) -> dict | None:
    hpc = runs.hpc_remote_module()
    if hpc is None:
        return None
    try:
        return (hpc._load_jobs() or {}).get(handle)
    except OSError as exc:
        log.warning("job registry unreadable: %s", exc)
        return None
