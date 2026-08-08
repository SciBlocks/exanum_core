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
from pydantic import BaseModel

from methods.library import load_library

from platform_backend import capsules, promotion
from platform_backend.auth import AuthenticatedUser, require_user
from platform_backend.config import Settings, get_settings

router = APIRouter(prefix="/methods", tags=["methods"])


class PromptResponse(BaseModel):
    prompt: str
    draft_name: str


class PromoteRequest(BaseModel):
    content: str
    #: The frozen run this method was distilled from. Attached here rather than
    #: read from the draft: it is what turns a claim into a reproducible one.
    capsule: str | None = None
    #: False refuses to replace an existing version, which is the default and the
    #: safe answer: a method that changed under a version somebody cited is the
    #: failure versions exist to prevent.
    overwrite: bool = False


def _workspace(settings: Settings, user: AuthenticatedUser) -> Path:
    return settings.workspace_root / user.user_id


@router.get("/promotion/prompt", response_model=PromptResponse)
def promotion_prompt() -> PromptResponse:
    """What the *save this method* button sends into the conversation."""
    return PromptResponse(
        prompt=promotion.DISTILLATION_PROMPT, draft_name=promotion.DRAFT_NAME
    )


@router.get("/promotion/draft")
def promotion_draft(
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
