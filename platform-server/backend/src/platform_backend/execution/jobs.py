"""A user's jobs: their registry, the backend that serves them, their collection.

Every job a user submits is an `execution_kit.JobRecord` in
`<execution_root>/<user>/jobs/`, and that registry is the only place the
platform reads a job's facts from — provenance, capsules, the agent's report.

**The agents' tools are execution-kit's** (`execution_kit.tools`), named by the
packs like any native tool. What the platform contributes is the RESOLVER
installed here: the agent's working directory -> the user (its first
component under `workspace_root`) -> their default target and API key, read
from the backend's stores. The key stays in this process; `os.environ`,
shared by every user of it, is never used.

Outputs come home without being asked. An output buffer is destroyed one hour
at most after submission, read or not, so the collector runs on a timer in the
backend and writes every finished job's outputs where its record says
(`destination`, fixed at submission: the directory the inputs came from). That
destination is a parameter, never assumed to be the workspace: it will be a
mount point later (design note, §9 point 4).
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from execution_kit import (
    Backend,
    Context,
    ContextRefused,
    ExecutionError,
    JobRecord,
    JobStore,
    set_resolver,
)
from execution_kit.context import advance_job as _advance, backend_for_target
from fastapi import APIRouter, Depends, HTTPException

from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings
from platform_backend.execution import targets

log = logging.getLogger(__name__)


def store(settings: Settings, user_id: str) -> JobStore:
    return JobStore(settings.execution_root / user_id / "jobs")


def backend(settings: Settings, user_id: str, name: str | None = None) -> Backend | None:
    """The backend for the user's target *name* (default: their default), or None."""
    return backend_for_target(user_id, targets.target(settings, user_id, name))


def within(settings: Settings, user_id: str, path: Path) -> bool:
    """Whether *path* lies inside this user's workspace."""
    root = (settings.workspace_root / user_id).resolve()
    return Path(path).resolve().is_relative_to(root)


def _unavailable(settings: Settings, user_id: str) -> str:
    data = targets.load(settings, user_id)
    if not data.targets:
        return ("[NO TARGET] no execution target is declared, so nothing can run. Ask the user "
                "to declare one on the platform's Execution page: a HAPS server and their API key.")
    if data.default is None:
        return ("[NO TARGET] execution targets are declared but none is the default. Ask the "
                "user to choose one on the platform's Execution page.")
    return (f"[NO KEY] the default target {data.default!r} has no API key yet. Ask the user "
            "to enter it on the platform's Execution page.")


def context(settings: Settings, user_id: str) -> Context:
    """What execution-kit's tools and the collector need for one user."""
    return Context(
        store=store(settings, user_id),
        backend_for=lambda name: backend(settings, user_id, name),
        unavailable=lambda: _unavailable(settings, user_id),
        may_write=lambda path: within(settings, user_id, path),
        tags=(f"user::{user_id}",),
    )


def resolve(root: Path) -> Context:
    """The platform's resolver: an agent's working directory -> its user's context."""
    settings = get_settings()
    try:
        relative = Path(root).resolve().relative_to(settings.workspace_root.resolve())
    except ValueError:
        raise ContextRefused("this agent's working directory is outside the platform's "
                             "workspaces: nothing can be submitted from it") from None
    if not relative.parts:
        raise ContextRefused("this agent's working directory names no user")
    return context(settings, relative.parts[0])


def install_resolver() -> None:
    """Make execution-kit's tools serve this platform's users. Called at startup."""
    set_resolver(resolve)


def advance_job(settings: Settings, user_id: str, record: JobRecord) -> JobRecord:
    """Poll the job and collect it if it finished; saved, and returned.

    execution-kit's `advance_job`, so the collector and an agent's `run_result`
    take the same lock on the same job.
    """
    return _advance(context(settings, user_id), record)


def collect_user(settings: Settings, user_id: str) -> list[JobRecord]:
    changed = []
    for record in store(settings, user_id).unsettled():
        updated = advance_job(settings, user_id, record)
        if updated != record:
            changed.append(updated)
    return changed


def collect_all(settings: Settings) -> None:
    root = settings.execution_root
    if not root.is_dir():
        return
    for user_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        try:
            collect_user(settings, user_dir.name)
        except Exception:                       # one user's problem must not stop the rest
            log.exception("collection failed for %s", user_dir.name)


class Collector(threading.Thread):
    """`collect_all` every `execution_collect_interval_s` seconds."""

    def __init__(self, settings: Settings | None = None) -> None:
        super().__init__(name="exanum-collector", daemon=True)
        self.settings = settings or get_settings()
        self._stop_event = threading.Event()

    def run(self) -> None:
        interval = self.settings.execution_collect_interval_s
        while not self._stop_event.wait(interval):
            collect_all(self.settings)

    def stop(self) -> None:
        self._stop_event.set()


_collector: Collector | None = None


def start_collector(settings: Settings) -> None:
    global _collector
    if settings.execution_collect_interval_s <= 0 or _collector is not None:
        return
    _collector = Collector(settings)
    _collector.start()


def stop_collector() -> None:
    global _collector
    if _collector is not None:
        _collector.stop()
        _collector = None


# ── routes: what the Execution page reads ──────────────────────────────────

router = APIRouter(prefix="/execution", tags=["execution"])


@router.get("/targets/{name}/applications")
def target_applications(name: str, user: AuthenticatedUser = Depends(require_user),
                        settings: Settings = Depends(get_settings)) -> dict:
    """What a target publishes for this user: also the check that it answers."""
    if targets.load(settings, user.user_id).get(name) is None:
        raise HTTPException(404, f"no target {name!r}")
    b = backend(settings, user.user_id, name)
    if b is None:
        raise HTTPException(409, f"target {name!r} has no API key yet")
    try:
        apps = b.applications()
    except ExecutionError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"target": name, "applications": [a.model_dump(mode="json") for a in apps]}


@router.get("/jobs")
def list_jobs(limit: int = 50, user: AuthenticatedUser = Depends(require_user),
              settings: Settings = Depends(get_settings)) -> dict:
    records = sorted(store(settings, user.user_id), key=lambda r: r.submitted_at, reverse=True)
    return {"jobs": [{
        "handle": r.handle, "target": r.target, "application": r.application.ref,
        "argv": r.argv, "status": r.status.value, "transport_status": r.transport_status,
        "transport_detail": r.transport_detail, "results": r.results,
        "submitted_at": r.submitted_at.isoformat(),
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "collected": r.collected, "collection_error": r.collection_error,
        "outputs": sum(len(files) for files in r.outputs.values()),
    } for r in records[:max(1, min(limit, 500))]]}
