"""The promotion gesture's HTTP surface, and reading the library.

Four routes, and the shape of them is the design (`Architecture.md` §8):

    GET  /methods/promotion/prompt   what the button sends into the conversation
    GET  /methods/promotion/draft    the draft the agent wrote, reviewed
    POST /methods/promotion/promote  a reviewed draft, into the library
    GET  /methods                    the library

**The agent never reaches the library.** It writes a draft into its own
workspace with the `write_file` it already has — no new tool, no new capability —
and `promote` is what moves it. The write is a platform action taken on a human's
click, which is what makes §9's one structural step structural.

**The prompt is served, not written in the frontend.** It is a prompt: it will be
corrected as we learn what a good draft looks like, and one living in TSX is one
nobody versions. The client sends it through the ordinary chat stream, so the
person sees in the transcript what the agent was asked — which they should.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from methods.library import load_library

import logging

from platform_backend.conversation import agent_session

from platform_backend.capitalisation import capsules

from platform_backend.capitalisation import distiller

from platform_backend.capitalisation import promotion
from platform_backend.core.server_config import load_server_config
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings

log = logging.getLogger(__name__)

router = APIRouter(prefix="/methods", tags=["methods"])


class PromptResponse(BaseModel):
    prompt: str
    draft_name: str


class DistilRequest(BaseModel):
    session_id: str | None = None


class PromoteRequest(BaseModel):
    content: str
    #: The frozen run this method was distilled from. Attached here rather than
    #: read from the draft: it is what turns a claim into a reproducible one.
    capsule: str | None = None
    #: Which of the frozen run's inputs the method carries as ITS inputs. Names,
    #: taken from `GET /capsules/{id}/inputs`. Empty means the draft's own
    #: staging is used unchanged.
    run_files: list[str] | None = None
    #: Paths in the workspace carried for a reader — a README, a note. Never
    #: staged into a run: they change nothing about what executes.
    docs: list[str] = []
    #: False refuses to replace an existing version, which is the default and the
    #: safe answer: a method that changed under a version somebody cited is the
    #: failure versions exist to prevent.
    overwrite: bool = False


def _workspace(settings: Settings, user: AuthenticatedUser) -> Path:
    return settings.workspace_root / user.user_id


def _runs_of_session(
    settings: Settings, user_id: str, session_id: str
) -> dict[str, distiller.SubmittedRun]:
    """What this session submitted, from the registry — by handle.

    The link from session to handle is provenance's (`runs.py` writes it into
    `RemoteExecution.dataset_id`); what each handle was is `hpc_submit`'s own
    record. Neither goes through a model, and neither is a paraphrase: this is
    the difference between a method that carries what ran and one that carries
    a plausible account of it.
    """
    found: dict[str, distiller.SubmittedRun] = {}
    for handle in sorted(
        capsules.handles_of_session(settings.provenance_root, user_id, session_id)
    ):
        job = capsules._job(handle)
        if job is None or not job.get("command"):
            continue
        machine = str(job.get("machine") or "")
        container = capsules.container_for_machine(machine, settings.packs_root)
        found[handle] = distiller.SubmittedRun(
            handle=handle,
            command=str(job["command"]),
            uploads=[str(name) for name in (job.get("uploads") or [])],
            machine=machine,
            # The image and not the machine: the container fixes the code
            # version, which is what the results depend on. Where it runs is
            # chosen again every time.
            container=container.image if container else None,
        )
    return found


def _selection(
    request: "PromoteRequest", settings: Settings, user: AuthenticatedUser
) -> promotion.Selection:
    """What travels with the method.

    Always a selection, never `None`. It used to return `None` without a
    capsule — "nothing authoritative to copy from" — and `promote` then copied
    nothing at all while keeping the draft's digests, so a method could enter the
    library naming files it did not carry. Without a capsule the draft's own
    staging is the source: those bytes were read off the disk from the run's
    recorded uploads, which is one degree less attested and not nothing.
    """
    workspace = _workspace(settings, user)
    inputs = (
        Path(settings.capsule_root)
        / user.user_id
        / request.capsule
        / "replay"
        / "inputs"
        if request.capsule
        else None
    )
    docs = []
    for entry in request.docs:
        # Confined: a path here is a client's string, and a method carrying
        # /etc/passwd because somebody typed it is not a scenario to allow.
        candidate = (workspace / entry).resolve()
        try:
            candidate.relative_to(workspace.resolve())
        except ValueError:
            raise HTTPException(400, f"{entry!r} is outside your workspace") from None
        docs.append(candidate)
    return promotion.Selection(
        capsule_inputs=inputs,
        # None means "everything the method names", resolved in `collect` where
        # the parsed method is. The client only sends a list when a person ticked
        # boxes over a frozen run's inputs.
        run_files=None if request.run_files is None else list(request.run_files),
        docs=docs,
        draft_files=promotion.draft_path(workspace).with_suffix(""),
    )


@router.get("/promotion/prompt", response_model=PromptResponse)
def promotion_prompt() -> PromptResponse:
    """What the distiller is asked. Read by the popup so a person can see it."""
    return PromptResponse(
        prompt=promotion.DISTILLATION_PROMPT, draft_name=promotion.DRAFT_NAME
    )


@router.post("/promotion/distil")
async def promotion_distil(
    request: DistilRequest = Body(...),
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Distil a session into a draft, **in a session of its own, with a schema**.

    Its own session: reading a template and writing a draft are machinery, and
    replaying them into every later turn of the science conversation is how a
    context fills with things nobody asked about — and how a wall of directives
    comes to look like something the user typed.

    Its own schema: the draft's shape is `methods/draft_schema.yaml`, turned
    into a pydantic model and handed to the agent as `output_schema:`. It used
    to go through a typed tool, whose schema generator emits flat types — so the
    model was told a field was "an object" and invented the rest, was refused,
    and retried forever. It had never been shown a shape.

    The material is the session **rebuilt from provenance and the object
    store**, plus the run's own input files. Nothing else is needed, so the
    distiller has no tools at all.
    """
    cfg = load_server_config()
    session_id = request.session_id or f"sess-{user.user_id}-0001"
    key = f"{user.user_id}:{session_id}:capitalise"
    workspace = _workspace(settings, user)

    # THE FACTS, read from the platform's own record and never asked of the
    # model. What it submitted, with which files, in which image: `hpc_submit`
    # wrote all of it into `jobs.json`. Asked for the command, a model answered
    # `hpc_submit(command=…)` with a `{job_handle}` placeholder naming no slot;
    # asked for the input files, it named results it had fetched. Both were in
    # the registry, exact, the whole time.
    runs = _runs_of_session(settings, user.user_id, session_id)
    staged: list[str] = []
    for run in runs.values():
        staged += [name for name in run.uploads if name not in staged]

    message = (
        distiller.PROMPT
        + promotion.session_digest(
            settings.provenance_root, settings.object_root, user.user_id, session_id
        )
        + promotion.run_inputs(workspace, staged)
    )

    generated = distiller.build_config(
        settings.preferences_root / user.user_id / "agent", cfg
    )
    controller = await agent_session.controller_for(key, generated)
    # A fresh history every time: a second capitalisation must not read the
    # first one's answer as if it were part of the session being distilled.
    controller.clear()

    #: Why no draft was written, when none was. Kept so it can be SAID: the
    #: failure used to go to a log line and the screen simply came back empty,
    #: which reads as "the gesture does nothing" and leaves nobody anything to
    #: correct. A model answering with an incomplete draft is an ordinary
    #: outcome, not an incident — it has to arrive where the person is looking.
    failure: dict[str, str] = {}

    def _on_finished(reply: str, calls: list, usage: list) -> str:
        """Turn the structured answer into the draft file.

        Here rather than in the agent: the write is the platform's, which is
        what makes §9's one structural human step structural.
        """
        try:
            outcome = distiller.write_draft(
                distiller.parse_answer(reply),
                workspace,
                owner=user.user_id,
                runs=runs,
            )
        except Exception as exc:
            log.warning("the distiller's answer was not a draft: %s", exc)
            failure["reason"] = str(exc)
            return ""
        log.info("draft written: %s", outcome["qualified"])
        return ""

    async def _with_the_reason():
        """The turn, then why it produced nothing — on the same stream.

        `error` is a frame the transcript renderer already knows, so this lands
        under the answer that caused it, which is the only place it can be read
        against what the model actually said.
        """
        async for chunk in agent_session.stream_turn(
            controller,
            message,
            meta={
                "session_id": key,
                "model": cfg.slapsci_server.model,
                "tools_enabled": [],
            },
            on_finished=_on_finished,
        ):
            yield chunk
        if failure:
            yield agent_session._sse(
                {
                    "type": "error",
                    "error": (
                        "No draft was written — the answer above is not one: "
                        + failure["reason"]
                    ),
                }
            )

    return StreamingResponse(
        _with_the_reason(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/promotion/draft")
def promotion_draft(
    session_id: str = "",
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """The draft in the user's workspace, with everything the review needs.

    `found: false` rather than a 404: "the agent has not written it yet" is an
    ordinary state of this screen, not an error, and the client polls it.
    """
    path = promotion.draft_path(_workspace(settings, user))
    if not path.is_file():
        return {"found": False, "path": str(path)}
    content = path.read_text(encoding="utf-8")
    return {
        "found": True,
        "path": str(path),
        "content": content,
        **promotion.review(
            content,
            settings.methods_root,
            capsules.list_capsules(settings.capsule_root, user.user_id),
            session_id=session_id,
            # Where the draft staged its files. Their BYTES are what says
            # whether a slot decides anything: a file with no {placeholder} is
            # frozen on the reference case, and nothing else can see that.
            files_dir=promotion.draft_path(_workspace(settings, user)).with_suffix(""),
        ),
    }


class SlotEdit(BaseModel):
    #: The draft as it stands in the editor — unsaved edits included. The route
    #: is pure: text in, text out, nothing written. `promote` takes the content
    #: the same way, so there is one story about where the draft lives while it
    #: is being corrected.
    content: str
    name: str
    kind: str
    fields: dict = {}


@router.post("/promotion/draft/slot")
def promotion_edit_slot(
    request: SlotEdit = Body(...),
    session_id: str = "",
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Correct one slot through the model rather than through the YAML.

    The review screen is where a person fixes what the distiller got wrong, and
    the two mistakes it actually makes — a `derived` slot with no owner, a
    `fixed` slot with no value — are both *shape* mistakes. Editing them by hand
    in a textarea means retyping YAML under a validator's error message; editing
    them as a form means the shape cannot be wrong. Doing that in the browser
    would need a second implementation of the format, so it happens here.
    """
    try:
        content = promotion.apply_slot(
            request.content, request.name, request.kind, request.fields
        )
    except promotion.PromotionRefused as exc:
        raise HTTPException(400, {"message": str(exc), "problems": []}) from exc

    return {
        "content": content,
        **promotion.review(
            content,
            settings.methods_root,
            capsules.list_capsules(settings.capsule_root, user.user_id),
            session_id=session_id,
            # Where the draft staged its files. Their BYTES are what says
            # whether a slot decides anything: a file with no {placeholder} is
            # frozen on the reference case, and nothing else can see that.
            files_dir=promotion.draft_path(_workspace(settings, user)).with_suffix(""),
        ),
    }


@router.post("/promotion/promote")
def promotion_promote(
    request: PromoteRequest = Body(...),
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Write a reviewed draft into the library.

    The validator's name is stamped here, from the authenticated user — never
    read from the draft, which would let a file sign for somebody.
    """
    try:
        target = promotion.promote(
            request.content,
            settings.methods_root,
            validated_by=user.user_id,
            capsule=request.capsule,
            packs_root=settings.packs_root,
            overwrite=request.overwrite,
            selection=_selection(request, settings, user),
        )
    except promotion.PromotionRefused as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "message": str(exc),
                "problems": [
                    {"level": p.level, "where": p.where, "message": p.message}
                    for p in exc.problems
                ],
            },
        ) from exc
    return {"ok": True, "path": str(target), "name": target.name}


@router.get("")
def list_library(
    q: str = Query("", description="filter on id, title or required pack"),
    settings: Settings = Depends(get_settings),
) -> dict:
    """The library, for the Methods panel.

    Broken files travel with it rather than being dropped: a library that hides
    what it could not read answers "no such method" for one that exists and is
    broken.
    """
    library = load_library(settings.methods_root)
    needle = q.strip().lower()

    def matches(method) -> bool:
        if not needle:
            return True
        hay = " ".join([method.id, method.title, " ".join(method.requires)]).lower()
        return needle in hay

    return {
        "root": str(library.root),
        "methods": [
            {
                "id": m.id,
                "version": m.version,
                "qualified": m.qualified,
                "title": m.title,
                "requires": m.requires,
                "uses": m.uses,
                "validated_by": m.validated_by,
                "validated_on": m.validated_on.isoformat() if m.validated_on else None,
                "capsule": m.reference.capsule if m.reference else None,
                "slots": {n: s.kind for n, s in m.inputs.items()},
                "path": str(library.path_of(m) or ""),
            }
            for m in sorted(library.methods, key=lambda m: m.qualified)
            if matches(m)
        ],
        "broken": [{"path": str(b.path), "reason": b.reason} for b in library.broken],
        "unresolved_uses": [
            {"method": caller, "needs": needed}
            for caller, needed in library.unresolved_uses()
        ],
    }


@router.get("/{owner}/{slug}")
def read_one(
    owner: str,
    slug: str,
    version: str = Query("", description="empty for the newest"),
    settings: Settings = Depends(get_settings),
) -> dict:
    """One method's file, verbatim.

    The id is resolved through the library and never joined to a path, so this
    route cannot be walked into reading something that is not a method.
    """
    library = load_library(settings.methods_root)
    reference = f"{owner}/{slug}" + (f"@{version}" if version else "")
    method = library.resolve(reference)
    if method is None:
        raise HTTPException(404, f"no method {reference!r}")
    path = library.path_of(method)
    if path is None or not path.is_file():
        raise HTTPException(410, f"{method.qualified} is indexed but its file is gone")
    return {
        "qualified": method.qualified,
        "path": str(path),
        "content": path.read_text(encoding="utf-8"),
    }
