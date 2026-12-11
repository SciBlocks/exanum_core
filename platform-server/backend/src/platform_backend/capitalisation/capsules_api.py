"""The capsule's trigger, and reading what has been frozen.

    GET  /capsules              what this user has frozen, and what it admits to
    POST /capsules              freeze a job: fetch the run directory, build
    GET  /capsules/{id}         one manifest
    POST /capsules/{id}/replay  the acceptance — empty $HOME, results compared

Until this router existed a capsule was built by calling a function, so in
practice nobody built one. `Architecture.md` §8 asks the promotion gesture to
bind to a run that demonstrably executed; this is the half that makes such a run
exist as an object.

**The server does the fetch.** It could have waited for the agent to have
fetched the run directory somewhere, but "somewhere" is not a closure anybody can
build on, and the tool's answer would have to be parsed to find out where.
`hpc_fetch` takes an explicit `_root`, so the backend writes into the user's
workspace and nowhere else — the same confinement the agent gets, applied to the
server.

**Freezing is idempotent per job, not per click.** A second POST for a handle
already frozen returns the existing capsule rather than a second copy: two
capsules of one run are two citations of one thing, and the day someone compares
them the difference will be a timestamp.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel

from provenance import ObjectStore, load_yaml
from provenance.capsule import load_manifest
from provenance.replay import replay

from platform_backend.capitalisation import capsules

from platform_backend.execution import runs
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings

router = APIRouter(prefix="/capsules", tags=["capsules"])

#: A replay runs the job again. Bounded so a route cannot hang a worker; a real
#: calculation will exceed it, and the honest answer then is that the acceptance
#: belongs in a job rather than in a request.
REPLAY_TIMEOUT = 300


class FreezeRequest(BaseModel):
    #: The job handle `hpc_submit` returned. Named rather than guessed: freezing
    #: "the last job" would pick the wrong one the moment two ran.
    handle: str
    #: Files the run also read and that the run directory does not hold — a deck
    #: prepared elsewhere, the pseudopotentials that come from the host's $HOME.
    #: Declared, never inferred: a closure guessed wrongly looks complete.
    extra_inputs: list[str] = []


def _workspace(settings: Settings, user: AuthenticatedUser) -> Path:
    return settings.workspace_root / user.user_id


def _capsule_dir(settings: Settings, user: AuthenticatedUser, capsule_id: str) -> Path:
    root = capsules.capsule_root(settings.capsule_root, user.user_id)
    # Resolved and compared, because the id arrives from a client: a capsule
    # directory is named, never pathed.
    target = (root / capsule_id).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        raise HTTPException(400, f"{capsule_id!r} does not name a capsule") from None
    if not (target / "manifest.yaml").is_file():
        raise HTTPException(404, f"no capsule {capsule_id!r}")
    return target


@router.get("")
def list_capsules(
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    return {"capsules": capsules.list_capsules(settings.capsule_root, user.user_id)}


@router.post("")
def freeze(
    request: FreezeRequest = Body(...),
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Fetch a job's run directory and freeze it into a capsule."""
    existing = next(
        (
            entry
            for entry in capsules.list_capsules(settings.capsule_root, user.user_id)
            if entry.get("job_handle") == request.handle
        ),
        None,
    )
    if existing:
        return {"created": False, **existing}

    fetched = capsules.fetch_run(request.handle, _workspace(settings, user))
    if fetched is None:
        raise HTTPException(
            502,
            f"could not bring back the run directory of {request.handle!r}. The "
            f"machine may be gone, or the job may never have run — a capsule "
            f"without its outputs would be a citation of nothing.",
        )

    record = None
    run_id = capsules.find_run_id(
        request.handle, settings.provenance_root, user.user_id
    )
    if run_id:
        path = Path(settings.provenance_root) / user.user_id / f"{run_id}.yaml"
        if path.is_file():
            record = load_yaml(path)

    job = capsules._job(request.handle) or {}
    container = capsules.container_for_machine(
        str(job.get("machine") or ""), settings.packs_root
    )

    directory = capsules.build_from_job(
        request.handle,
        root=settings.capsule_root,
        user_id=user.user_id,
        store=ObjectStore(settings.object_root / user.user_id),
        fetched=fetched,
        extra_inputs=list(request.extra_inputs),
        container=container,
        record=record,
    )
    if directory is None:
        raise HTTPException(404, f"no job {request.handle!r} in the registry")

    # The handle, so a second click finds this capsule instead of making another.
    manifest = load_manifest(directory)
    manifest.extra["job_handle"] = request.handle
    if record is not None and record.session_id:
        manifest.extra["session_id"] = record.session_id
    instantiation = capsules.find_instantiation(
        _workspace(settings, user), request.handle
    )
    if instantiation is not None:
        manifest.extra["instantiation"] = instantiation
    import yaml

    (directory / "manifest.yaml").write_text(
        yaml.safe_dump(manifest.model_dump(mode="json"), sort_keys=False,
                       allow_unicode=True),
        encoding="utf-8",
    )

    return {
        "created": True,
        "capsule_id": manifest.capsule_id,
        "path": str(directory),
        "replayable": manifest.replayable,
        "external_references": manifest.external_references,
        "notes": manifest.notes,
        "run_id": manifest.run_id,
    }


# Declared BEFORE `/{capsule_id}`: FastAPI matches in declaration order, and
# `jobs` would otherwise be read as a capsule id.
@router.get("/jobs")
def list_jobs(
    session_id: str = "",
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """What has been submitted, what is already frozen, and what belongs here.

    The freeze route takes a handle rather than "the last job", so somebody has
    to see the list — picking the last one silently would pick the wrong one the
    moment two ran.

    `this_session` is the field that matters when capitalising. A method's
    capsule must be the run that ESTABLISHED it; a run from another session may
    postdate a change and would make the method point at something that did not
    produce it.
    """
    mine = (
        capsules.handles_of_session(settings.provenance_root, user.user_id, session_id)
        if session_id
        else set()
    )
    hpc = runs.hpc_remote_module()
    registry = {}
    if hpc is not None:
        try:
            registry = hpc._load_jobs() or {}
        except OSError:
            registry = {}
    frozen = {
        entry.get("job_handle")
        for entry in capsules.list_capsules(settings.capsule_root, user.user_id)
    }
    return {
        "jobs": [
            {
                "handle": handle,
                "machine": job.get("machine"),
                "label": job.get("label") or job.get("command"),
                "submitted": job.get("submitted"),
                "job_id": job.get("jobid"),
                "frozen": handle in frozen,
                "this_session": handle in mine,
            }
            for handle, job in sorted(
                registry.items(),
                key=lambda kv: kv[1].get("submitted") or "",
                reverse=True,
            )
        ]
    }


@router.get("/{capsule_id}")
def read_capsule(
    capsule_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    directory = _capsule_dir(settings, user, capsule_id)
    manifest = load_manifest(directory)
    return {"path": str(directory), **manifest.model_dump(mode="json")}


@router.get("/{capsule_id}/inputs")
def capsule_inputs(
    capsule_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """What this run was given — the candidates a method carries.

    Read from the capsule rather than from the workspace: these are the bytes
    that actually ran, hashed, while the workspace may have moved on. An agent
    rewriting a script between two attempts is the normal case, not an edge one.
    """
    directory = _capsule_dir(settings, user, capsule_id)
    manifest = load_manifest(directory)
    return {
        "capsule_id": capsule_id,
        "inputs": [
            {
                "name": Path(e.path).name,
                "size": e.size,
                "sha256": e.sha256,
                "origin": e.origin,
            }
            for e in manifest.inputs
        ],
    }


@router.post("/{capsule_id}/replay")
def replay_capsule(
    capsule_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Re-execute the capsule with an empty `$HOME` and a rebuilt environment.

    The answer is `reproduced`, and it is not the exit code: a job reaching for
    a file the capsule never carried replays with returncode 0 and a wrong
    result, so what is reported is the per-result comparison.
    """
    directory = _capsule_dir(settings, user, capsule_id)
    try:
        outcome = replay(directory, timeout=REPLAY_TIMEOUT)
    except Exception as exc:
        raise HTTPException(500, f"the replay could not be run: {exc}") from exc
    return {
        "capsule_id": capsule_id,
        "reproduced": outcome.reproduced,
        "returncode": outcome.returncode,
        "skipped": outcome.skipped,
        "integrity": outcome.integrity,
        "work": str(outcome.work),
        "stderr": outcome.stderr[-4000:],
        "comparisons": [
            {"path": c.path, "status": c.status} for c in outcome.comparisons
        ],
        "report": outcome.report(),
    }
