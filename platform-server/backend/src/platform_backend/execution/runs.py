"""What a turn actually executed, recorded from the job registry.

Provenance covered the conversation — prompts, tool calls, tokens — and nothing
of the calculation: `ProvenanceRecord.remote_executions` was written by nobody,
so a record could say a job had been submitted without saying which script went
to which machine. This module fills it.

**Read from the registry, never from the tool's answer.** `hpc_submit` returns
prose for a model: a handle, a run directory, a clipped message. Parsing that
would be the `fetch_url` mistake one layer down — an agent-facing string is not a
pipeline API. `hpc_remote` keeps its own record in `jobs.json` at submit time,
with the machine already resolved (an unnamed call landed on the default, and
the registry knows which), and that is what is read here, through the module's
own `_load_jobs` rather than a second reader of the same path.

**Which jobs belong to this turn** is answered by difference: the handles known
before the turn, subtracted from the handles known after. No timestamps, no
correlation with tool names, nothing to drift — a job appears in the registry
exactly when it is submitted.

**`stdout_hash` and `stderr_hash` stay empty on purpose.** The output is
available through `hpc_output`, which clips it for a model to read, and a hash
over a clipped stream is a wrong measurement where a missing one is an honest
gap. They are filled when the run directory is fetched whole — the capsule's
job, not this one's.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from execution_kit import JobStore
from provenance import ObjectStore, RemoteExecution

from platform_backend.execution.machines import hpc_remote_module

log = logging.getLogger(__name__)

#: What produced these records. Not the machine, not the scheduler — the
#: implementation of the four verbs, which `Architecture.md` §2 expects to be
#: replaced without anything above it moving.
BACKEND = "hpc_remote"


def known_handles() -> set[str]:
    """The job handles already in the registry.

    Call before a turn starts. An empty set is also what an absent registry and
    an unavailable `hpc_remote` return: in both cases nothing was submitted
    before, which is the question being asked.
    """
    jobs = _jobs()
    return set(jobs)


def records_for_new_jobs(
    before: Iterable[str],
    store: ObjectStore,
) -> list[RemoteExecution]:
    """The executions that appeared since `before`, with their scripts kept.

    The jobscript goes into the object store, so `script_hash` resolves to the
    bytes that ran rather than naming them. A store failure loses the bytes and
    not the record — same trade as everywhere else in provenance: a gap you can
    find beats a record you never wrote.
    """
    jobs = _jobs()
    fresh = [h for h in jobs if h not in set(before)]
    records = []
    for handle in sorted(fresh):
        entry = jobs[handle] or {}
        records.append(
            RemoteExecution(
                backend=BACKEND,
                # The machine as resolved at submit time. A call that named no
                # machine went to the default, and the default may have changed
                # since — the registry holds what was true when it mattered.
                url=str(entry.get("machine") or "unknown"),
                dataset_id=handle,
                # None when the job ran detached on the login node rather than
                # through a scheduler, which is a real distinction and not a
                # missing value.
                scheduler=entry.get("scheduler"),
                job_id=str(entry["jobid"]) if entry.get("jobid") else None,
                script_hash=_keep_script(store, entry),
            )
        )
    return records


def haps_records(jobs: JobStore, before: Iterable[str],
                 store: ObjectStore) -> list[RemoteExecution]:
    """The HAPS jobs that appeared in a user's registry since `before`.

    Same rule as above: read from the registry, never from `run_submit`'s
    answer. The published command goes into the object store, so `script_hash`
    resolves to what was fixed when the application was published — the
    closest thing a HAPS job has to a jobscript, and exactly what ran. The
    whole record (arguments as sent, digest of every file) stays in the
    registry under `dataset_id`.
    """
    seen = set(before)
    records = []
    for record in jobs:
        if record.handle in seen:
            continue
        code = record.application.code
        script = None
        if code:
            try:
                script = store.put_text(code)
            except OSError as exc:
                log.error("could not store the command of %s: %s", record.handle, exc)
        records.append(RemoteExecution(
            backend=record.backend,
            url=record.endpoint or f"target:{record.target}",
            dataset_id=record.handle,
            job_id=record.job_id,
            script_hash=script,
        ))
    return records


def _keep_script(store: ObjectStore, entry: dict[str, Any]) -> str | None:
    """Store the jobscript; return its digest, or None if there is none.

    None rather than a digest over `command`: the command is what was asked for
    and the script is what ran, and quietly substituting one for the other would
    make a replay reconstruct something that was never submitted.
    """
    script = entry.get("script")
    if not script:
        return None
    try:
        return store.put_text(script)
    except OSError as exc:
        log.error("could not store the jobscript for %s: %s", entry, exc)
        return None


def _jobs() -> dict[str, Any]:
    hpc = hpc_remote_module()
    if hpc is None:
        return {}
    try:
        return hpc._load_jobs() or {}
    except OSError as exc:
        # `_load_jobs` swallows a malformed file but still touches the state
        # directory, which can fail on a read-only home. Not a reason to fail a
        # turn that has already run.
        log.warning("job registry unreadable: %s", exc)
        return {}
