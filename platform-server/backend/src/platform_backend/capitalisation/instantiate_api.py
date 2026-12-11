"""Running a method for a new case.

    POST /methods/{owner}/{slug}/plan       what would run, and what is missing
    POST /methods/{owner}/{slug}/instantiate  render, stage, submit

**The plan is a separate call, and that is the point.** It resolves the slots
and answers with the diff against the run that established the method — which
values moved, which are still open, and who would have to decide them. A person
approves that, once, and only then does anything run. §9's human step, applied
to an instantiation rather than to a method.

**A method with no `derived` slot never needs a model.** Its values come from
the person and from the file, so `plan` comes back settled and `instantiate`
submits. That is the deterministic path, and it is what makes a run citable
without an LLM anywhere in it.

**How each value was decided is recorded** — `typed`, `carried`, `witness` or
`pack:<name>` — and travels into the capsule. A run whose derived values came
from a model is not the same evidence as one where a person typed them, and
nothing else would tell them apart six months later.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel

from methods.instantiate import Unrendered, render, resolve
from methods.library import load_library
from methods.model import Method
from provenance.capsule import load_manifest

from platform_backend.execution import runs
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings

log = logging.getLogger(__name__)

router = APIRouter(prefix="/methods", tags=["methods"])

#: Where rendered inputs are staged, inside the user's workspace. Dotted so it
#: does not clutter the tree they browse, and inside the workspace because that
#: is the only place `hpc_submit` will read an upload from.
STAGE_DIR = ".instantiations"


class PlanRequest(BaseModel):
    #: What the person supplied, by slot name.
    given: dict[str, Any] = {}
    #: `{slot: [value, why]}` from a pack that was asked. The person confirms
    #: these before they get here — a pack proposes, it does not decide.
    decided: dict[str, list] = {}


class RunRequest(PlanRequest):
    #: Where to run. The route's parameter and not the method's business: the
    #: container belongs to a method, the machine does not. None lands on the
    #: default, which is the container the user mounted.
    machine: str | None = None
    name: str = ""


def _method(
    settings: Settings, owner: str, slug: str, version: str = ""
) -> tuple[Method, Path | None]:
    """The method, and where its run files live — beside it, named after it."""
    library = load_library(settings.methods_root)
    reference = f"{owner}/{slug}" + (f"@{version}" if version else "")
    method = library.resolve(reference)
    if method is None:
        raise HTTPException(404, f"no method {reference!r}")
    return method, library.files_dir(method)


def _reference_given(method: Method, settings: Settings, user_id: str) -> dict:
    """What the run that established the method was given, if it can be known.

    Two sources, and the order is the order of authority.

    The capsule first: when the run came from an instantiation, `capsules_api`
    kept the resolution in the manifest's `extra.instantiation`, and that is a
    measurement — it is what the platform resolved and submitted. It used to be
    looked for at `<capsule>/instantiation.json`, a file nothing has ever
    written, so this always answered "unknown" and every witness was stale.

    Then the method's own `reference.given`: the values the distiller recorded
    off the session. Weaker — a model read them out of a transcript — but it is
    the ONLY source for a method captured from a hand-run session, which is
    every method the capitalisation gesture produces.

    Empty when neither answers, and the caller then treats every witness as
    stale. That stays the conservative reading: a witness offered against a
    reference nobody checked is a number with a story attached.
    """
    if method.reference is None:
        return {}
    if method.reference.capsule:
        stage = Path(settings.capsule_root) / user_id / method.reference.capsule
        # Kept as a legacy path: a capsule frozen before the manifest carried
        # the resolution may still hold the file beside itself.
        record = stage / "instantiation.json"
        if record.is_file():
            try:
                given = json.loads(record.read_text(encoding="utf-8")).get("given", {})
                if given:
                    return given
            except Exception:
                pass
        if (stage / "manifest.yaml").is_file():
            try:
                extra = load_manifest(stage).extra.get("instantiation") or {}
                given = extra.get("given") or {}
                if given:
                    return given
            except Exception as exc:  # a broken capsule must not 500 a plan
                log.warning("unreadable manifest for %s: %s", stage, exc)
    return dict(method.reference.given)


@router.post("/{owner}/{slug}/plan")
def plan(
    owner: str,
    slug: str,
    request: PlanRequest = Body(...),
    version: str = "",
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """What would run, what moved, and what is still open."""
    method, files_dir = _method(settings, owner, slug, version)
    reference_given = _reference_given(method, settings, user.user_id)
    resolution = resolve(
        method,
        request.given,
        reference_given=reference_given,
        decided={k: (v[0], v[1] if len(v) > 1 else "") for k, v in request.decided.items()},
    )

    rendered: dict | None = None
    problem = None
    if not resolution.unsettled:
        try:
            rendered = render(method, resolution.values, files_dir)
        except Unrendered as exc:
            problem = str(exc)

    return {
        "method": method.qualified,
        "executable": method.executable,
        "deterministic": method.deterministic,
        "reference_case": method.reference.case if method.reference else "",
        # What the establishing run was given, by slot. Travels so the form can
        # OFFER it — named as the reference case's, never presented as a
        # default: somebody instantiating a method is describing another system,
        # and a field silently holding the first one's value is how they end up
        # re-running it without noticing.
        "reference_given": reference_given,
        # Which givens differ from the run that established this. It is what
        # makes the witnesses stale, so it is the first thing a reader needs.
        "moved": resolution.moved,
        "unsettled": resolution.unsettled,
        "needs_a_pack": resolution.needs_a_pack,
        "slots": {
            name: {
                "kind": r.kind,
                "value": r.value,
                "how": r.how,
                "because": r.because,
                "witness": (
                    method.inputs[name].witness
                    if r.kind == "derived" and getattr(method.inputs[name], "witness", None)
                    else None
                ),
                "rule": getattr(method.inputs[name], "rule", "") or "",
                "reference": reference_given.get(name),
            }
            for name, r in resolution.slots.items()
        },
        "rendered": rendered,
        "problem": problem,
    }


@router.post("/{owner}/{slug}/instantiate")
def instantiate(
    owner: str,
    slug: str,
    request: RunRequest = Body(...),
    version: str = "",
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Render the method for these values, stage the inputs, and submit."""
    method, files_dir = _method(settings, owner, slug, version)
    if not method.executable:
        raise HTTPException(
            400,
            f"{method.qualified} carries no `run:` block. It is documentation: "
            f"readable and correctable, and not executable without somebody "
            f"rebuilding the commands from its prose.",
        )

    resolution = resolve(
        method,
        request.given,
        reference_given=_reference_given(method, settings, user.user_id),
        decided={k: (v[0], v[1] if len(v) > 1 else "") for k, v in request.decided.items()},
    )
    if resolution.unsettled:
        raise HTTPException(
            400,
            {
                "message": "nothing runs while a slot has no value",
                "unsettled": resolution.unsettled,
                "needs_a_pack": resolution.needs_a_pack,
            },
        )

    try:
        rendered = render(method, resolution.values, files_dir)
    except Unrendered as exc:
        raise HTTPException(400, str(exc)) from exc

    hpc = runs.hpc_remote_module()
    if hpc is None:
        raise HTTPException(503, "hpc_remote is unavailable — nothing can run")

    workspace = settings.workspace_root / user.user_id
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    relative = f"{STAGE_DIR}/{method.slug}-{stamp}"
    stage = workspace / relative
    stage.mkdir(parents=True, exist_ok=True)
    for name, body in rendered["files"].items():
        # Basename only: a rendered file name is content, and a slot that
        # expanded to `../..` must not choose where this writes.
        (stage / Path(name).name).write_text(body, encoding="utf-8")

    uploads = [f"{relative}/{Path(n).name}" for n in rendered["files"]]
    uploads += list(rendered["upload"])

    # STEPS SHARING A CONTAINER BECOME ONE JOB, in order, in one run directory —
    # which is what lets a later step read what an earlier one wrote.
    #
    # Steps that name DIFFERENT containers are refused rather than half-run. A
    # calculation followed by a rendering means waiting for the first, then
    # submitting the second on another machine: that is orchestration, it
    # belongs in a background task, and an HTTP request that tried it would hold
    # a worker for the length of a calculation. Owed, and said out loud instead
    # of submitting the first step and calling it done.
    containers = {step["container"] for step in rendered["steps"]}
    if len(containers) > 1:
        raise HTTPException(
            501,
            f"{method.qualified} has steps in different containers "
            f"({', '.join(sorted(str(c) for c in containers))}). Chaining across "
            f"containers is not orchestrated yet: it means waiting for one job "
            f"and submitting the next elsewhere, which is a background task and "
            f"not a request. Nothing was submitted.",
        )

    command = "\n".join(step["command"] for step in rendered["steps"])
    answer = hpc.hpc_submit(
        command,
        machine=request.machine or None,
        name=request.name or method.slug,
        upload=uploads,
        _root=str(workspace),
    )
    # A returned string is not a success — these tools report failure as
    # ordinary text and exit 0 regardless.
    if answer.startswith("ERROR") or answer.startswith("[SECURITY]"):
        raise HTTPException(502, answer.splitlines()[0])

    handle = next(
        (line.split(":", 1)[1].strip() for line in answer.splitlines() if "handle" in line),
        "",
    )

    # The resolution, kept beside the staged inputs and picked up when the run
    # is frozen. Without it a capsule would say what ran and not how its values
    # were decided, which is the difference between a truth run and a suggested
    # one.
    (stage / "instantiation.json").write_text(
        json.dumps(
            {
                "method": method.qualified,
                "handle": handle,
                "steps": [s["name"] for s in rendered["steps"]],
                "machine": request.machine or "(default)",
                "given": request.given,
                "values": resolution.values,
                "how": resolution.provenance(),
                "moved": resolution.moved,
                "deterministic": method.deterministic
                and not any(h.startswith("pack:") for h in resolution.provenance().values()),
            },
            indent=2,
            ensure_ascii=False,
            default=str,
        ),
        encoding="utf-8",
    )

    return {
        "handle": handle,
        "method": method.qualified,
        "steps": [
            {"name": s["name"], "command": s["command"]} for s in rendered["steps"]
        ],
        "staged": str(stage),
        "how": resolution.provenance(),
        "answer": answer,
    }
