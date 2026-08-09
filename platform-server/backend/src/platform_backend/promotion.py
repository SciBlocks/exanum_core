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
import shutil
from pathlib import Path

from dataclasses import dataclass, field

from methods.instantiate import covers, command_files
from methods.library import load_library, neighbours
from provenance import ObjectStore, digest_bytes, load_yaml
from methods.model import Method, Run, dumps, parse
from methods.validate import Problem, errors, refusal, validate

log = logging.getLogger(__name__)

#: Where the agent is asked to write. One name, so the review screen knows where
#: to look without the agent having to report a path back through its prose.
DRAFT_NAME = "method_draft.md"

#: What the distiller is asked, in ITS OWN session.
#:
#: It used to be sent into the ongoing conversation, and that was wrong twice
#: over. It **polluted the context**: reading a template and writing a draft are
#: machinery, they have nothing to do with the science, and every later turn
#: re-sent them to the model as if they did. And it read as if the user had
#: typed a wall of directives, hiding what they had actually asked for.
#:
#: So the distillation runs on its own controller, with its own history, seeded
#: with the session reconstructed below. The conversation is never touched.
DISTILLATION_PROMPT = """You are distilling a finished session into a draft method.

The session is reproduced below, rebuilt from its provenance record. Read it,
then call **`propose_method`** — do not write a file by hand: that tool carries
the schema in its signature and tells you what is wrong with your draft before a
person sees it.

What matters, in order:

1. **Classify every input as `given`, `derived` or `fixed`, and justify the
   fixed ones.** A `derived` slot must name the pack that decides it and the
   rule it decides by — never just the number this run used. That number goes in
   `witness`, with the case it applied to, as a record and not a default.
2. **Do not launder an accident into a rule.** If a value was chosen because it
   was the default, or because it happened to work, say so in
   `what_did_not_work` or in the slot's own words. A justification you cannot
   give is not a justification to invent.
3. **`checks_post` is the one that matters**: what would tell a reader the
   result is implausible. Without it, a wrong answer that does not crash passes
   unremarked.
4. **The machine is `given`, never `fixed`.** Where the work ran is an
   execution target chosen each time — the same container on a laptop, on a
   cluster, on a national centre. Freezing it makes the method unusable
   everywhere except the desk it was written at. The **container** is the
   opposite: it fixes the code version, which is what the results depend on, so
   it belongs to the method.
5. **Give `run_command`, and name the input files by PATH in `run_files`.** The
   prose under `steps` is for a person; prose does not execute. The command
   template — with `{slot}` placeholders — is what lets this method be re-run
   for another case, and a method whose slots are all `given` and `fixed` then
   runs with **no model at all**.

   **Never retype a file's content.** `run_files` takes paths and the tool reads
   the bytes off disk: a script retyped from your memory of the session is a
   paraphrased script, and it will differ from what ran in ways nobody sees. To
   turn a file into a template, use `run_substitutions` — quote the literal that
   should become a slot, exactly as it appears. A literal that is not in the
   file is refused rather than applied.
6. **Record what failed.** It is what saves the second day.

If `propose_method` reports errors, fix them and call it again. Then answer with
**one sentence**: the person reads the file, not your summary of it.

---

"""


def session_digest(
    provenance_root: Path | str,
    object_root: Path | str,
    user_id: str,
    session_id: str,
    max_chars: int = 24000,
) -> str:
    """Rebuild a session from its provenance records and the object store.

    This is what the object store was for. A record names its prompt, its reply
    and every tool call by digest; until the store existed those names referred
    to nothing, and a distiller would have had to be handed the live
    conversation — which is what polluted it.

    Ordered oldest first, and bounded: a distiller reading a session does not
    need every byte of every tool result, and an unbounded digest would cost
    more than the session it describes.
    """
    directory = Path(provenance_root) / user_id
    if not directory.is_dir():
        return "(no provenance for this session — nothing to distil from)"

    store = ObjectStore(Path(object_root) / user_id)
    records = []
    for path in sorted(directory.glob("*.yaml")):
        try:
            record = load_yaml(path)
        except Exception:
            continue
        if session_id and record.session_id != session_id:
            continue
        records.append(record)
    records.sort(key=lambda r: r.timestamp)
    if not records:
        return "(no turns recorded for this session)"

    def text(digest: str | None, cap: int) -> str:
        if not digest:
            return ""
        try:
            return store.get_text(digest)[:cap]
        except Exception:
            # The bytes were not kept — an honest gap, and saying so beats
            # showing nothing where something was.
            return "(not kept)"

    lines: list[str] = []
    for record in records:
        lines.append(f"### Turn — {record.timestamp.isoformat(timespec='seconds')}")
        lines.append(f"**User:** {record.intent}")
        for call in record.tool_calls:
            args = text(call.arguments_hash, 800)
            out = text(call.result_hash, 1500)
            status = "" if call.error is None else f"  FAILED: {call.error}"
            lines.append(f"- tool `{call.name}`({args}){status}")
            if out:
                lines.append(f"  → {out}")
        for run in record.remote_executions:
            # The HANDLE, named as such: the draft chooses which runs the method
            # is made of by naming them, so a line that only said "ran on
            # python" left it nothing to point at.
            lines.append(
                f"- job `{run.dataset_id or 'unrecorded'}` on **{run.url}**"
            )
            script = text(run.script_hash, 2000)
            if script:
                lines.append("  jobscript:\n```\n" + script + "\n```")
        reply = next(
            (text(c.response_hash, 2000) for c in record.llm_calls if c.response_hash),
            "",
        )
        if reply:
            lines.append(f"**Assistant:** {reply}")
        lines.append("")

    digest_text = "\n".join(lines)
    if len(digest_text) > max_chars:
        # Cut from the FRONT: the end of a session is where the thing that
        # worked is, and a distiller reading only the opening would describe the
        # attempts rather than the method.
        digest_text = (
            "(earlier turns omitted — this session was longer than the digest)\n\n"
            + digest_text[-max_chars:]
        )
    return digest_text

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


@dataclass
class Selection:
    """Which files travel with the method, and where their bytes come from.

    **The run files come from the CAPSULE, not from the workspace.** After a
    freeze, `replay/inputs/` holds the exact bytes that ran, hashed; the
    workspace may have moved on — an agent rewriting a script between two
    attempts is the normal case. Taking the selection from the capsule is what
    makes a method carry what actually produced its reference result.

    A file the draft templated keeps the DRAFT's version — the capsule holds the
    concrete values, and copying those would ship a method frozen on its own
    reference case. It is checked instead: the template's literal parts must
    appear, in order, in what ran. A template that cannot have produced the
    concrete file is refused.

    `docs` come from the workspace and are never staged into a run. A README in
    `files` would land in the run directory, become an input of the next
    capsule, and muddy the input/output split.
    """

    capsule_inputs: Path
    run_files: list[str] = field(default_factory=list)
    docs: list[Path] = field(default_factory=list)
    #: Where the draft staged its templated versions, when it did.
    draft_files: Path | None = None

    def collect(self, method: Method) -> tuple[dict[str, bytes], dict[str, bytes]]:
        named = command_files(method) if method.run else set()
        chosen = {Path(n).name for n in self.run_files}
        absent = sorted(named - chosen)
        if absent:
            raise PromotionRefused(
                f"the command names {', '.join(absent)}, which you have not "
                f"selected. Nothing would put those files in the run directory, "
                f"and the method would fail on its first instantiation."
            )

        files: dict[str, bytes] = {}
        for entry in self.run_files:
            name = Path(entry).name
            ran = self.capsule_inputs / name
            if not ran.is_file():
                raise PromotionRefused(
                    f"{name!r} is not among the frozen run's inputs. A method "
                    f"carries what actually ran, and the capsule is what says "
                    f"what that was."
                )
            concrete = ran.read_bytes()
            templated = None
            if self.draft_files is not None:
                candidate = self.draft_files / name
                if candidate.is_file():
                    templated = candidate.read_bytes()
            if templated is None or templated == concrete:
                files[name] = concrete
                continue
            try:
                if not covers(templated.decode("utf-8"), concrete.decode("utf-8")):
                    raise PromotionRefused(
                        f"the template for {name!r} could not have produced the "
                        f"file that ran: its literal parts are not in it, in "
                        f"order. The method would ship a file that never ran."
                    )
            except UnicodeDecodeError:
                files[name] = concrete
                continue
            files[name] = templated

        carried: dict[str, bytes] = {}
        for path in self.docs:
            source = Path(path)
            if not source.is_file():
                raise PromotionRefused(f"no file at {source}")
            carried[source.name] = source.read_bytes()
        return files, carried


class PromotionRefused(ValueError):
    """The draft may not enter the library, with the reasons attached."""

    def __init__(self, message: str, problems: list[Problem] | None = None):
        super().__init__(message)
        self.problems = problems or []


def run_inputs(
    workspace: Path | str, staged: list[str], max_chars: int = 12000
) -> str:
    """The files the session's runs were GIVEN, so the distiller needs no tools.

    It has to name them in `run_files` and quote literals from them in
    `substitutions`, and quoting a literal it has not read is guessing. Given in
    the message rather than fetched through a tool: everything in one place is
    what makes a single structured answer possible instead of a loop that may
    not converge.

    **`staged` is the list `hpc_submit` recorded**, not the workspace's
    contents. This used to list every text file at the workspace root, which is
    a *desk*, not a run: a distillation shipped two empty notebooks and an
    unrelated Mandelbrot script into the context, and a model reading them has
    to work out for itself which of them the calculation used. It is the same
    rule the capsule splits on — an input is what the run was given, and only
    the tool that staged it knows.

    Empty means empty. A method distilled from a session whose runs staged
    nothing has no input files, and saying so beats offering a list to guess
    from.
    """
    base = Path(workspace)
    if not base.is_dir():
        return ""
    parts: list[str] = []
    budget = max_chars
    seen: set[Path] = set()
    for entry in staged:
        # Recorded absolute or relative to the workspace, depending on how the
        # agent called `hpc_submit`. Both resolve; anything landing outside the
        # workspace is left out rather than read.
        path = (base / str(entry)).resolve()
        try:
            path.relative_to(base.resolve())
        except ValueError:
            continue
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        try:
            body = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if "\x00" in body:
            continue
        clipped = body[: max(0, budget)]
        if not clipped:
            break
        budget -= len(clipped)
        cut = " (clipped)" if len(clipped) < len(body) else ""
        # The name as the run knew it: `run_files` is answered with these.
        shown = path.relative_to(base.resolve())
        parts.append(f"### {shown}{cut}\n```\n{clipped}\n```")
    if not parts:
        return ""
    return "\n\n## The files these runs were given\n\n" + "\n\n".join(parts) + "\n"


def review(
    content: str,
    methods_root: Path | str,
    capsules: list[dict] | None = None,
    session_id: str = "",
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
        #
        # `this_session` travels per capsule rather than filtering the list. A
        # run from elsewhere is probably the wrong one — it may postdate a
        # change, and the method would then point at something that did not
        # produce it — but the person is the one who knows, and a list that
        # silently dropped candidates leaves them hunting for their run.
        "available_capsules": [
            {**c, "this_session": bool(session_id) and c.get("session_id") == session_id}
            for c in (capsules or [])
        ],
    }


def promote(
    content: str,
    methods_root: Path | str,
    *,
    validated_by: str | None = None,
    capsule: str | None = None,
    packs_root: Path | str | None = None,
    overwrite: bool = False,
    selection: "Selection | None" = None,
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

    files: dict[str, bytes] = {}
    docs: dict[str, bytes] = {}
    if selection is not None:
        files, docs = selection.collect(method)
        if method.run is None:
            # A method may carry files without being executable — a draft with
            # notes and inputs but no command is documentation that ships what
            # it describes. `executable` stays false, which is the honest state.
            method.run = Run()
        method.run.files = {n: digest_bytes(b) for n, b in files.items()}
        method.run.docs = {n: digest_bytes(b) for n, b in docs.items()}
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

    # Beside the method, in a directory named after it. A method separated from
    # what it runs is documentation with a command line at the top.
    if selection is not None:
        beside = target.with_suffix("")
        if beside.exists():
            shutil.rmtree(beside)
        beside.mkdir(parents=True)
        for name, data in {**files, **docs}.items():
            (beside / name).write_bytes(data)

    log.info("method %s promoted into %s", method.qualified, target)
    return target
