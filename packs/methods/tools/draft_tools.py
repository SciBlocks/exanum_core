"""Writing a method draft — through a signature, not through free text.

The draft used to be a Markdown file the agent composed by hand. Two things were
wrong with that. The front matter is a **schema** — three kinds of slot, required
fields per kind, no unknown keys — and asking a model to reproduce a schema in
prose is asking for a file that does not parse, which the person then discovers
on the review screen with nothing to review. And a model that invents a key gets
a `extra="forbid"` rejection at parse time, i.e. the least useful moment.

So the schema is the **tool's signature**. Every provider knows how to call a
typed tool; none of them needs a JSON mode for it. The body stays prose, because
prose is what a human corrects — the point of the format.

**The `run:` block is what makes a method executable.** The body is prose for a
human; prose does not run. Without a command template, re-using the method needs
a model to read the prose and rebuild the commands every time — including when
there is nothing to decide. With it, a method whose slots are all `given` and
`fixed` runs with no model at all.

**And the run files are COPIED, never rewritten.** They are named by path and
read from disk; a fifty-line script retyped from a model's memory of the session
is a paraphrased script, and it will differ from what ran in ways nobody sees.
The only authoring allowed is naming literal occurrences to replace with a
`{slot}` — and a literal that is not in the file is refused, since a
substitution that silently missed leaves this run's own value frozen inside a
template claiming to be parameterised.

**This grants no reach.** It writes one file into the agent's own compartment,
which `write_file` already does. What it adds is that the file is valid, and that
the agent is told what is wrong with its own draft *before* a person sees it.

It is not a write to the library. Nothing here can reach `methods/`: promotion is
a platform action taken on a human's click, and that is what makes §9's one
structural step structural.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

from methods.model import (
    Checks,
    Method,
    Reference,
    Run,
    dumps,
)
from methods.validate import errors, validate

#: The loader binds `_root` per agent, so the draft lands in the compartment of
#: the agent that wrote it and nowhere else.
SUPPORTS_EXPLICIT_ROOT = True

DRAFT_NAME = "method_draft.md"


def _root_dir(root: Any) -> Path:
    return Path(root) if root else Path.cwd()


def _normalise_slots(inputs: dict) -> tuple[dict, list]:
    """Make the common near-misses fit, and say what was changed.

    A STOPGAP, and it is worth naming as one. The schema for `inputs` reaches
    the model only through this docstring: `create_tool_from_function` emits
    flat types, so a mapping arrives as `{"type": "object"}` with no inner
    shape. Told a field is "an object", a model invents — measured, it put
    `witness` as a plain string on a `given` slot, was refused, retried, and
    produced a different wrong shape each time. It had never been shown one, so
    refusing again could not teach it.

    The real fix is a structured response against a nested schema
    (`agent_slapsci.config.schema_to_pydantic` keeps nesting now). Until the
    distiller is wired onto it, these two coercions turn an unbreakable retry
    loop into a draft a person can correct — and every one of them is reported,
    because a silent adjustment is how a draft comes to say something nobody
    wrote.
    """
    out: dict = {}
    notes: list[str] = []
    for name, slot in (inputs or {}).items():
        if not isinstance(slot, dict):
            out[name] = slot
            continue
        slot = dict(slot)
        kind = slot.get("kind")

        # A witness is a record of one run, so it is a mapping — value, and the
        # case it applied to. Given as prose, it is kept under `value` rather
        # than dropped: the sentence is what the author meant to record.
        if kind == "derived" and isinstance(slot.get("witness"), str):
            notes.append(f"{name}: witness was a string, kept as its `value`")
            slot["witness"] = {"value": slot["witness"]}

        # Only a derived slot has an owner, a rule and a witness — that is what
        # the kind means. On any other kind they describe a decision nobody will
        # make, so they are dropped LOUDLY.
        if kind in {"given", "fixed"}:
            for key in ("witness", "owner", "rule"):
                if key in slot:
                    notes.append(
                        f"{name}: dropped `{key}` — only a `derived` slot has one. "
                        f"If this value is decided by a pack each time, the slot "
                        f"is `derived`, not `{kind}`."
                    )
                    slot.pop(key)
        out[name] = slot
    return out, notes


def _stage_run_files(
    paths: list, substitutions: dict, root: Any
) -> tuple[dict, str]:
    """Copy the real inputs beside the draft; never let a model retype one.

    The bytes come from disk. The only authoring allowed is naming literal
    occurrences to replace with `{slot}` — and a literal that is not there is
    refused, because a substitution that silently missed leaves this run's own
    value frozen inside a file claiming to be parameterised. That is a witness
    used as a default, one level deeper.

    Returns `{name: (digest, bytes)}`, the digest being of what was WRITTEN —
    the templated form — so a later edit is caught against the file that the
    method was validated with.
    """
    base = _root_dir(root).resolve()
    out: dict[str, tuple[str, bytes]] = {}
    for entry in paths:
        name = Path(str(entry)).name
        target = (base / str(entry)).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return {}, (
                f"[REFUSED] {entry!r} is outside your workspace. A run's inputs "
                f"are files you wrote; nothing was written."
            )
        if not target.is_file():
            return {}, (
                f"[REFUSED] no file at {entry!r}. Give the paths of the inputs "
                f"this run was actually given — their bytes are copied, not "
                f"retyped. Nothing was written."
            )
        raw = target.read_bytes()
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            body = None
        # A null byte and not only a decode failure: plenty of binary formats
        # are valid UTF-8 for their first bytes and would come back out as a
        # "template" nobody could read.
        if body is None or "\x00" in body:
            return {}, (
                f"[REFUSED] {entry!r} is not text, so it cannot carry slots. "
                f"Pass it in run_upload instead. Nothing was written."
            )
        for literal, placeholder in (substitutions.get(name) or {}).items():
            if literal not in body:
                return {}, (
                    f"[REFUSED] {literal!r} does not occur in {name}, so "
                    f"{placeholder} would never be substituted and the value "
                    f"this run used would stay frozen in a file claiming to be "
                    f"parameterised. Read the file and quote it exactly. "
                    f"Nothing was written."
                )
            body = body.replace(literal, placeholder)
        data = body.encode("utf-8")
        out[name] = (_digest(data), data)
    return out, ""


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def propose_method(
    id: str,
    version: str,
    title: str,
    requires: list,
    inputs: dict,
    checks_post: list,
    reference_case: str,
    steps: str,
    run_steps: list,
    reference_given: dict = None,
    run_files: list = None,
    run_substitutions: dict = None,
    run_upload: list = None,
    what_did_not_work: str = "",
    checks_pre: list = None,
    checks_gate: list = None,
    uses: list = None,
    container: str = "",
    *,
    _root: Any = None,
) -> str:
    """Write the method draft for this session. Call this instead of writing the file.

    Args:
        id: 'owner/name', lowercase — e.g. 'alice/atomisation-energy-qe'
        version: 'x.y.z'. A first draft is '0.1.0'
        title: one line, in the words someone would search for
        requires: the packs this method needs attached, by name. Every `owner`
            named in a derived slot below MUST appear here
        inputs: the decision points, as {name: slot}. A slot is one of:
            {"kind": "given", "type": "...", "note": "..."}
                — the user supplies it at instantiation. NO value.
            {"kind": "derived", "owner": "<pack>", "rule": "<how it is decided>",
             "witness": {"value": ..., "for": "<the case>"}}
                — re-decided each time by that pack. Record THE RULE, never just
                the number this run used; the number goes in `witness`, and it is
                a record, not a default.
            {"kind": "fixed", "value": ..., "why": "<what verified it>"}
                — frozen. Changing one is a new version of the method.
        checks_post: what would tell a reader the result is implausible — a sign,
            a range, a physical limit. Without it a wrong answer that does not
            crash passes unremarked
        reference_case: the system this was established on, e.g. 'H2'
        reference_given: what THIS run was given, as {slot: value}, for the
            `given` slots only. It is the reference case — offered to whoever
            instantiates the method next, and named as such. Not a default: the
            moment one of these changes, the witnesses of the derived slots are
            dropped, which is what those kinds are for. It belongs here and not
            on the slots, where a value would read as a default nobody agreed to
        steps: the procedure, as Markdown. What was actually done, in order, with
            the commands as they ran. This is for a HUMAN to read and correct
        run_steps: what actually runs, IN ORDER, as a list of
            {"name": ..., "command": ..., "outputs": [...], "container": ...}.
            Commands use `{slot}` placeholders — e.g. "{interpreter}
            integrate.py". A list and not one command because a method usually
            has several executions: a calculation then a rendering, or the same
            code run three times. Steps share one run directory, so a later one
            reads what an earlier one wrote. `container` only when a step runs
            in a different image from the method's
        run_files: PATHS, in your workspace, of every input file this run was
            given — e.g. ["params.txt", "integrate.py"]. Their bytes are copied
            from disk and NEVER retyped: a script that came through a model is a
            paraphrased script, and it will differ from what ran in ways nobody
            sees. They are stored beside the method, not inside it
        run_substitutions: which literals become slots, as
            {filename: {literal: "{slot}"}}. This is the only editing allowed,
            and it is how a parameter file becomes reusable — quote the literal
            exactly as it appears. One that is not in the file is REFUSED rather
            than applied: a substitution that silently missed would leave this
            run's own value frozen in a file claiming to be parameterised.
            A file needing none is carried unchanged.
            Example: {"params.txt": {"0.0 3.0": "{bounds}"}}
        run_upload: extra paths to stage in for what cannot be written — a
            pseudopotential, a structure
        what_did_not_work: what failed, and why. It is what saves the second day
        checks_pre: what must be true before anything runs
        checks_gate: what must be true between steps, so a bad run stops early
        uses: other methods this one calls, each pinned as 'owner/name@x.y.z'
        container: the image by digest, when one ran the work
    Returns:
        Where the draft was written, and what is wrong or weak about it. Read
        that: if it lists errors, fix them and call this again — the person
        reviewing should not be handed a draft you already know is broken.
    """
    files, refusal = _stage_run_files(
        list(run_files or []), dict(run_substitutions or {}), _root
    )
    if refusal:
        return refusal

    inputs, coerced = _normalise_slots(inputs or {})

    # The reference case's values, for the `given` slots and no others. One
    # named on a `derived` slot would smuggle this run's number back in as a
    # given — the failure that kind exists to prevent — and one naming no slot
    # at all is a value nothing would ever offer. Both are dropped LOUDLY.
    case_values = {}
    for name, value in (reference_given or {}).items():
        slot = inputs.get(name)
        kind = slot.get("kind") if isinstance(slot, dict) else None
        if kind == "given":
            case_values[name] = value
        else:
            coerced.append(
                f"{name}: dropped from reference_given — "
                + (
                    f"it is a `{kind}` slot, and only a `given` one has a "
                    f"reference value. A derived slot records its `witness` "
                    f"instead."
                    if kind
                    else "there is no slot of that name."
                )
            )

    try:
        method = Method(
            id=id,
            version=version,
            title=title,
            requires=list(requires or []),
            uses=list(uses or []),
            container=container or None,
            inputs=inputs or {},
            checks=Checks(
                pre=list(checks_pre or []),
                gate=list(checks_gate or []),
                post=list(checks_post or []),
            ),
            reference=Reference(case=reference_case, given=case_values),
            run=Run(
                steps=list(run_steps or []),
                files={name: digest for name, (digest, _) in files.items()},
                upload=list(run_upload or []),
            ),
        )
    except Exception as exc:
        # The schema refused. Handed back verbatim rather than summarised: the
        # model has to see which field and why to fix it in one more call.
        return (
            "[REFUSED] the draft does not match the method schema, nothing was "
            f"written:\n{exc}\n\nFix the field named above and call "
            "propose_method again."
        )

    body = "\n## Steps\n\n" + (steps.strip() or "…") + "\n"
    if what_did_not_work.strip():
        body += "\n## What did not work\n\n" + what_did_not_work.strip() + "\n"
    method.body = body

    target = _root_dir(_root) / DRAFT_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(dumps(method), encoding="utf-8")

    # Beside the draft, in a directory named after it — the same shape the
    # library uses, so promotion is a move rather than a rearrangement.
    beside = target.with_suffix("")
    if beside.exists():
        shutil.rmtree(beside)
    beside.mkdir(parents=True)
    for name, (_, data) in files.items():
        (beside / name).write_bytes(data)

    problems = validate(method)
    lines = [f"Draft written to {DRAFT_NAME} ({method.qualified})."]
    if coerced:
        lines.append(
            "Adjusted to fit the schema — check these on the review screen:"
        )
        lines += [f"  {c}" for c in coerced]
    if not problems:
        lines.append("No errors, no warnings.")
    else:
        blocking = errors(problems)
        if blocking:
            lines.append(
                "ERRORS — the library will refuse this. Fix and call again:"
            )
            lines += [f"  {p}" for p in blocking]
        warnings = [p for p in problems if p.level == "warning"]
        if warnings:
            lines.append(
                "Warnings — expected on a draft, the person resolves them:"
            )
            lines += [f"  {p}" for p in warnings]
    lines.append(
        "Now say in ONE sentence that the draft is written. The person reads the "
        "file, not a summary of it."
    )
    return "\n".join(lines)
