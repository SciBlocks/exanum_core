"""A user's jobs: their registry, the backend that serves them, their collection.

Every job a user submits is an `execution_kit.JobRecord` in
`<execution_root>/<user>/jobs/`, and that registry is the only place the
platform reads a job's facts from — provenance, capsules, the agent's report.

Outputs come home without being asked. An output buffer is destroyed one hour
at most after submission, read or not, so the collector runs on a timer in the
backend and writes every finished job's outputs where its record says
(`destination`, fixed at submission: the directory the inputs came from). That
destination is a parameter, never assumed to be the workspace: it will be a
mount point later (design note, §9 point 4).
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Callable
from pathlib import Path

from execution_kit import (
    Backend,
    ExecutionError,
    HapsBackend,
    JobRecord,
    JobStore,
    Target,
    advance,
)
from fastapi import APIRouter, Depends, HTTPException

from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings
from platform_backend.execution import targets

log = logging.getLogger(__name__)

#: Builds the backend for a target. Replaced in tests by one returning a
#: `FakeBackend`: what is worth testing here is the bridge, not HAPS.
BackendFactory = Callable[[Target], Backend]
_factory: BackendFactory = HapsBackend
_backends: dict[tuple[str, str], Backend] = {}
_backends_lock = threading.Lock()
#: One lock per job: the collector and an agent's `run_result` may both try to
#: collect the same job, and two writers of one record lose one write.
_job_locks: dict[str, threading.Lock] = {}
_job_locks_lock = threading.Lock()


def set_backend_factory(factory: BackendFactory | None) -> None:
    global _factory
    _factory = factory or HapsBackend
    with _backends_lock:
        _backends.clear()


def store(settings: Settings, user_id: str) -> JobStore:
    return JobStore(settings.execution_root / user_id / "jobs")


def _fingerprint(target: Target) -> str:
    """Changes whenever the target or its credential does — so an edited target
    or a new key gets a new client without anybody having to invalidate one."""
    secret = target.api_key or target.password
    raw = target.model_dump_json(exclude={"api_key", "password"})
    raw += hashlib.sha256((secret.get_secret_value() if secret else "").encode()).hexdigest()
    return hashlib.sha256(raw.encode()).hexdigest()


def backend(settings: Settings, user_id: str, name: str | None = None) -> Backend | None:
    """The backend for the user's target *name* (default: their default), or None."""
    target = targets.target(settings, user_id, name)
    if target is None:
        return None
    key = (user_id, target.name)
    fingerprint = _fingerprint(target)
    with _backends_lock:
        cached = _backends.get(key)
        if cached is not None and getattr(cached, "_exanum_fingerprint", None) == fingerprint:
            return cached
        built = _factory(target)
        built._exanum_fingerprint = fingerprint  # type: ignore[attr-defined]
        _backends[key] = built
        return built


def _lock(handle: str) -> threading.Lock:
    with _job_locks_lock:
        return _job_locks.setdefault(handle, threading.Lock())


def within(settings: Settings, user_id: str, path: Path) -> bool:
    """Whether *path* lies inside this user's workspace."""
    root = (settings.workspace_root / user_id).resolve()
    return Path(path).resolve().is_relative_to(root)


def advance_job(settings: Settings, user_id: str, record: JobRecord) -> JobRecord:
    """Poll the job and collect it if it finished; saved, and returned."""
    with _lock(record.handle):
        current = store(settings, user_id).get(record.handle) or record
        if current.settled:
            return current
        b = backend(settings, user_id, current.target)
        if b is None:
            return current            # its target is gone, or has no key any more
        destination = Path(current.destination or "")
        if not current.destination or not within(settings, user_id, destination):
            # Defence in depth: the destination was checked at submission, and a
            # record edited since must not choose where the collector writes.
            log.error("%s: destination %r is outside %s's workspace; not collected",
                      current.handle, current.destination, user_id)
            return current
        updated = advance(current, b, destination)
        if updated != current:
            store(settings, user_id).save(updated)
        return updated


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
