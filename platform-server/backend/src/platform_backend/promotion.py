"""Turning a run that worked into a method — the promotion gesture.

`Architecture.md` §8, *promoting a run into a method*. Three moves, and all the
value is in the second:

1. **click** — the head agent distils the session into a *draft*, written into
   its own workspace with the `write_file` it already has. No new capability, no
   access to the library, nothing added to the model's reach;
2. **review** — a person sees the slots, corrects the justifications, and strikes
   out whatever the agent laundered into a rule that was in fact an accident;
3. **validation writes** — this module moves the file into the library.

**The write is not a tool**, and that is the whole design. Every other pack's
memory is taught from documentation written by people who know the code; this one
would learn from its own successes, and its only guard is a human validating each
method once. A `store_method` in a model's hands would put one tool call between
an accident and a prescription with authority 100. So the agent writes a draft
into its compartment, and the *platform* is what promotes it.

**A draft with errors is refused.** Warnings are not: a draft is by definition
unvalidated and has no capsule yet, and failing on that would make the gesture
impossible to complete. Errors are different — a `derived` slot naming a pack
that will not be attached is a number nobody will re-decide, and letting it into
the library would be worse than losing the draft.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from methods.library import load_library, neighbours
from methods.model import Method, dumps, parse
from methods.validate import Problem, errors, refusal, validate

log = logging.getLogger(__name__)

#: Where the agent is asked to write. One name, so the review screen knows where
#: to look without the agent having to report a path back through its prose.
DRAFT_NAME = "method_draft.md"

#: What the button sends into the conversation. Server-side on purpose: it is a
#: prompt, it will be corrected as we learn what a good draft looks like, and a
#: prompt living in TSX is a prompt nobody versions. The user sees it in the
#: transcript, which is right — they should know what the agent was asked.
DISTILLATION_PROMPT = f"""Distil this session into a draft method.

Write it to `{DRAFT_NAME}` in your workspace, in the format of
`methods/template.md`. Read that template first if you have not.

What matters, in order:

1. **Classify every input as `given`, `derived` or `fixed`, and justify the
   fixed ones.** A `derived` slot must name the pack that decides it and the
   rule it decides by — never just the number we used. Put the number we used in
   `witness`, with the case it applied to.
2. **Do not launder an accident into a rule.** If a value was chosen because it
   was the default, or because it happened to work, say so under
   `## What did not work` or in the slot's own words. A justification you cannot
   give is not a justification to invent.
3. **`checks.post` is the one that matters**: what would tell a reader the
   result is implausible. Without it a wrong answer that does not crash passes
   unremarked.
4. **Record what failed**, under `## What did not work`. It is what saves the
   second day.

Leave `validated_by` and `validated_on` as `null` — those are not yours to fill,
and a draft that named its own validator would be signing for somebody. Leave
`reference.capsule` as `null` too: the person attaches the frozen run on the
review screen, from what actually executed.

Answer with one sentence saying the draft is written; the person will read the
file, not your summary of it."""

_SLUG = re.compile(r"[^a-z0-9._-]+")


def draft_path(workspace: Path | str) -> Path:
    return Path(workspace) / DRAFT_NAME


def library_filename(method: Method) -> str:
    """`owner__name-version.md`. Flat, and the name says what it holds.

    The directory is the index (there is no manifest), so a filename that does
    not carry the id and the version makes a library nobody can read with `ls` —
    and `ls` is what someone reaches for first.
    """
    owner = _SLUG.sub("-", method.owner or "unknown")
    slug = _SLUG.sub("-", method.slug)
    return f"{owner}__{slug}-{method.version}.md"


class PromotionRefused(ValueError):
    """The draft may not enter the library, with the reasons attached."""

    def __init__(self, message: str, problems: list[Problem] | None = None):
        super().__init__(message)
        self.problems = problems or []


def review(
    content: str,
    methods_root: Path | str,
    capsules: list[dict] | None = None,
) -> dict:
    """Everything the review screen needs, from the draft's text.

    Never raises on a bad draft: the screen exists to show what is wrong, and a
    500 would leave the person with nothing to correct.

    `capsules` are the runs this user has frozen. They travel with the review so
    the person can attach one — a method without a reference capsule is a claim,
    and this screen is the only moment at which somebody knows which run the
    draft was distilled from.
    """
    try:
        method = parse(content)
    except Exception as exc:
        return {
            "parsed": False,
            "reason": str(exc).split("\n")[0],
            "problems": [],
            "neighbours": [],
        }

    library = load_library(methods_root)
    existing = library.by_id(method.id)
    return {
        "parsed": True,
        "id": method.id,
        "version": method.version,
        "title": method.title,
        "qualified": method.qualified,
        # The three outcomes the screen offers, in the order that makes the
        # library grow in depth: the most frequent correct answer to "save this
        # method" is adding a reference case to one that already exists.
        "already_exists": bool(existing),
        "existing_versions": [m.version for m in existing],
        "problems": [
            {"level": p.level, "where": p.where, "message": p.message}
            for p in validate(method)
        ],
        "neighbours": [
            {
                "qualified": n.method.qualified,
                "title": n.method.title,
                "score": n.score,
                "because": n.because,
                "path": str(library.path_of(n.method) or ""),
            }
            for n in neighbours(method, library)
        ],
        "slots": {
            name: {"kind": slot.kind, **slot.model_dump(exclude={"kind"})}
            for name, slot in method.inputs.items()
        },
        "capsule": method.reference.capsule if method.reference else None,
        # Offered, never chosen for them: which run a draft describes is a
        # judgement, and attaching the wrong one would make the method's own
        # test pass against something it does not describe.
        "available_capsules": capsules or [],
    }


def promote(
    content: str,
    methods_root: Path | str,
    *,
    validated_by: str | None = None,
    capsule: str | None = None,
    packs_root: Path | str | None = None,
    overwrite: bool = False,
) -> Path:
    """Write a reviewed draft into the library; return where it landed.

    `validated_by` is stamped here and not taken from the draft: it is the one
    thing the gesture establishes, and a draft that named its own validator
    would be signing for somebody.
    """
    try:
        method = parse(content)
    except Exception as exc:
        raise PromotionRefused(f"not a method: {str(exc).split(chr(10))[0]}") from exc

    problems = validate(method)
    blocking = errors(problems)
    if blocking:
        raise PromotionRefused(
            "the draft has errors and would mislead in the library", blocking
        )

    if packs_root is not None:
        refused = refusal(method, packs_root)
        if refused:
            raise PromotionRefused(refused)

    stamped = False
    if capsule:
        # The reference capsule is attached here rather than trusted from the
        # draft, for the same reason as the validator: it is what turns a claim
        # into a reproducible one, and it must come from what this session knows
        # was frozen — not from a line an agent wrote.
        if method.reference is None:
            raise PromotionRefused(
                "no `reference:` block to attach a capsule to — a method states "
                "which case it was established on before it states which run "
                "froze it."
            )
        method.reference.capsule = capsule
        stamped = True
    if validated_by:
        from datetime import date

        method.validated_by = validated_by
        method.validated_on = date.today()
        stamped = True
    if stamped:
        content = dumps(method)

    root = Path(methods_root)
    root.mkdir(parents=True, exist_ok=True)
    target = root / library_filename(method)
    if target.exists() and not overwrite:
        raise PromotionRefused(
            f"{method.qualified} already exists at {target.name}. Publish a new "
            f"version rather than replacing one: a method that changed under a "
            f"version somebody cited is the failure versions exist to prevent."
        )
    target.write_text(content, encoding="utf-8")
    log.info("method %s promoted into %s", method.qualified, target)
    return target
