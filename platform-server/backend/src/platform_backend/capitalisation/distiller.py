"""The distiller: one agent, no tools, a schema it must answer with.

The draft used to be written through `propose_method`, a typed tool — and
"the signature is the schema" turned out to hold for scalars and nothing else.
`create_tool_from_function` emits flat types, so a `dict` parameter reached the
model as `{"type": "object"}` with no inner shape. Told a field was "an object",
it invented: `witness` as a plain sentence on a `given` slot, refused, retried,
a different wrong shape each time. It had never been shown one, so refusing
again could not teach it.

Now the shape **is** the contract. `methods/draft_schema.yaml` describes the
draft as data, `schema_from_yaml` turns it into a pydantic model, and its JSON
Schema goes into this agent's `output_schema:` — where agent-slapsci rebuilds a
model and holds the provider to it. Nesting survives the whole trip, which is
what `schema_to_pydantic` had to be fixed for.

**No tools at all.** Everything the distiller needs is in the message: the
session rebuilt from provenance, and the run's input files. So there is nothing
to call, nothing to loop on, and the answer is one structured object rather than
a conversation that may or may not converge.

The write stays the platform's. The agent answers; this module turns the answer
into a `Method`, stages the run files beside the draft, and reports what the
conversion had to change — because a draft that quietly lost a field is a draft
that says something nobody wrote.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from methods.draft import MethodDraft, json_schema, substitutions_by_file, to_method
from methods.model import Step, dumps, parse
from methods.validate import errors, validate

from platform_backend.conversation.agent_session import GeneratedConfig, provider_and_model
from platform_backend.core.server_config import ServerConfig

log = logging.getLogger(__name__)

DRAFT_NAME = "method_draft.md"

#: What the distiller is asked. Short, because the contract is the schema now:
#: the field descriptions in `draft_schema.yaml` are the instructions the model
#: actually reads, and repeating them here would be two places to correct.
PROMPT = """You are distilling a finished session into a draft method.

The session is reproduced below, rebuilt from its provenance record, followed by
the files its runs were given. Read it and answer with the draft.

**You are not transcribing the session — the platform has it.** The commands,
the input files, the container, the handles and who is publishing are read from
its own record and written for you. Answering with any of them again could only
introduce a difference nobody would see. What is asked of you is the part no
record holds:

1. **Classify every input honestly.** `derived` is for what a pack must re-decide
   for another case — a cutoff that follows the pseudopotential, an interpreter
   path that follows the image. Recording the number this run used instead of
   the rule is a frozen value wearing the word.
2. **A `derived` slot must name a pack from `requires`.** If the decision was
   yours — your own analysis, not a specialist's — the slot is `given` and its
   rule goes in `note`. A rule nobody owns is refused, and rightly: nothing
   would re-decide it for the next case.
3. **Choose which runs are the method.** `run_handles` takes the handles, in
   order, of the runs that established the result. A session contains attempts;
   a method is not everything that was submitted.
4. **Say which literals become slots.** `substitutions` is what turns the file
   that ran into one the next case can use — quote the literal exactly as it
   appears. A slot that appears in no file and no command decides nothing.
5. **Do not launder an accident into a rule.** If a value was chosen because it
   was the default, or because it happened to work, say so in
   `what_did_not_work`. A justification you cannot give is not one to invent.

---

"""


def build_config(directory: Path | str, cfg: ServerConfig) -> GeneratedConfig:
    """Write the distiller's own agent config and return it.

    Its own config, and not the head agent's: an `output_schema` binds every
    answer an agent gives, and the head agent has a conversation to hold.

    Its own config, and the SAME provider — through `provider_and_model`, which
    is the one place that reads `provider/model`. This used to hardcode
    `provider="anthropic"` and pass the configured name whole, so the API was
    asked for a model called `anthropic/claude-sonnet-5`: the turn died at the
    provider, the reply was empty, nothing parsed, and the review screen came
    back with no draft and no reason. A deployment routing through
    slapsci-server (`openai`, a bare model name) reached the wrong endpoint
    entirely. Which provider serves an agent is a deployment question, and it
    is answered once.
    """
    directory = Path(directory)
    provider, model = provider_and_model(cfg)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "distiller.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "agents": {
                    "distiller": {
                        "provider": provider,
                        "model": model,
                        # Only for the proxy route: on `openai` the endpoint and
                        # the key are ours, and without them slapsci resolves
                        # its own credentials and talks to somewhere else.
                        **(
                            {
                                "api_url": cfg.slapsci_server.base_url,
                                "api_key": cfg.slapsci_server.api_key,
                            }
                            if provider == "openai" and cfg.slapsci_server.base_url
                            else {}
                        ),
                        "system_prompt": (
                            "You turn a finished session into a draft method. You "
                            "answer with the structured draft and nothing else."
                        ),
                        "max_history_messages": 4,
                        "model_params": {"temperature": 0.1},
                        # No tools. Everything is in the message, so there is
                        # nothing to call and no loop to fail to converge.
                        "tools": {},
                        "output_schema": json_schema(),
                    }
                },
                "pool": {"entry_agent": "distiller", "max_depth": 1},
            },
            sort_keys=False,
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    return GeneratedConfig(path=path)


class NotADraft(ValueError):
    """The answer did not parse as a draft, with what came back."""


def parse_answer(text: str) -> MethodDraft:
    """The agent's answer, as a draft.

    agent-slapsci returns a validated JSON string when an output model is set,
    but a provider may still wrap it in prose or a fence — so the first JSON
    object is taken rather than assuming the whole reply is one.
    """
    candidate = text.strip()
    if not candidate.startswith("{"):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start < 0 or end <= start:
            raise NotADraft(
                f"no JSON object in the answer. It began: {candidate[:200]!r}"
            )
        candidate = candidate[start : end + 1]
    try:
        payload = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise NotADraft(f"the answer is not JSON ({exc})") from exc
    return MethodDraft.model_validate(payload)


@dataclass
class SubmittedRun:
    """One run of the session, as the platform recorded it.

    Everything here is a measurement — `hpc_submit` wrote it into `jobs.json`
    when it submitted. None of it goes through the model, which is the point:
    asked for the command, a model answered `hpc_submit(command=…)`; asked for
    the input files, it answered paths to result files it had fetched. Both were
    in the registry, exact, all along.
    """

    handle: str
    command: str
    uploads: list[str] = field(default_factory=list)
    machine: str = ""
    #: The image, when the machine is a pack's container. It fixes the code
    #: version, which is what the results depend on — so it belongs to the
    #: method, while the machine does not.
    container: str | None = None

    @property
    def label(self) -> str:
        """A step name a person can read, from the handle's middle part."""
        parts = self.handle.split("-")
        return "-".join(parts[1:-2]) if len(parts) > 3 else self.handle


def write_draft(
    draft: MethodDraft,
    workspace: Path | str,
    *,
    owner: str = "",
    runs: dict[str, SubmittedRun] | None = None,
) -> dict:
    """Turn the draft into a method file, and stage its run files beside it.

    `runs` is the session's submitted runs by handle; the draft names which of
    them ARE the method, and everything else about them is read from here. The
    model chooses; the platform transcribes.

    Returns what a caller has to show a person: where it landed, what the
    conversion changed, and what is still wrong or weak with it.
    """
    workspace = Path(workspace)
    runs = runs or {}

    chosen: list[SubmittedRun] = []
    notes: list[str] = []
    for handle in draft.run_handles or []:
        run = runs.get(str(handle).strip())
        if run is None:
            # Named a run this session did not submit. Reported rather than
            # invented: a step whose command nobody has is a step that cannot run.
            notes.append(
                f"run_handles: {handle!r} is not a run of this session, dropped. "
                f"The handles are the ones on the `job` lines of the digest."
            )
            continue
        chosen.append(run)

    steps = [
        Step(name=run.label, command=run.command, container=run.container)
        for run in chosen
    ]

    method, converted = to_method(draft, owner=owner, steps=steps)
    notes += converted

    # The files those runs were GIVEN — `hpc_submit`'s own `uploads`, in order,
    # deduplicated. Never a list a model answered with: it named fetched results
    # as inputs, and a replay that copies the answer in before recomputing it
    # proves nothing.
    named: list[str] = []
    for run in chosen:
        for entry in run.uploads:
            if entry not in named:
                named.append(entry)

    staged, refusal = _stage(named, substitutions_by_file(draft), workspace)
    if refusal:
        raise NotADraft(refusal)
    if method.run is not None:
        method.run.files = {name: _digest(data) for name, data in staged.items()}

    # The container of the runs that make up the method, when they agree. Two
    # different images is not a method, it is two.
    images = {run.container for run in chosen if run.container}
    if len(images) == 1:
        method.container = images.pop()

    # What we write, we must be able to read back. A slot whose required field
    # serialised to nothing produced a file the review screen refused with "2
    # validation errors for Method" — on a file this code had just written, with
    # the missing field nowhere in it, and a person asked to correct it by hand.
    # A draft that does not round-trip is not a draft.
    text = dumps(method)
    try:
        parse(text)
    except Exception as exc:
        raise NotADraft(
            f"the draft did not survive being written: {str(exc).split(chr(10))[0]}"
        ) from exc

    target = workspace / DRAFT_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")

    # Beside the draft, in a directory named after it — the shape the library
    # uses, so promotion is a move rather than a rearrangement.
    beside = target.with_suffix("")
    if beside.exists():
        shutil.rmtree(beside)
    beside.mkdir(parents=True)
    for name, data in staged.items():
        (beside / name).write_bytes(data)

    problems = validate(method)
    return {
        "path": str(target),
        "qualified": method.qualified,
        "adjusted": notes,
        "errors": [str(p) for p in errors(problems)],
        "warnings": [str(p) for p in problems if p.level == "warning"],
        "files": sorted(staged),
    }


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _stage(
    paths: list[str], substitutions: dict[str, dict[str, str]], workspace: Path
) -> tuple[dict[str, bytes], str]:
    """Read the run's inputs and template them. Never let a model retype one.

    The bytes come from disk; the only authoring allowed is naming literals to
    replace with a `{slot}`. A literal that is not there is refused, because a
    substitution that silently missed leaves this run's own value frozen inside
    a file claiming to be parameterised — a witness used as a default, one level
    deeper.
    """
    base = workspace.resolve()
    out: dict[str, bytes] = {}
    for entry in paths:
        name = Path(str(entry)).name
        target = (base / str(entry)).resolve()
        try:
            target.relative_to(base)
        except ValueError:
            return {}, f"{entry!r} is outside the workspace; nothing was written."
        if not target.is_file():
            return {}, (
                f"no file at {entry!r}. `run_files` names the inputs this run was "
                f"given — their bytes are copied, not retyped."
            )
        raw = target.read_bytes()
        try:
            body = raw.decode("utf-8")
        except UnicodeDecodeError:
            body = None
        if body is None or "\x00" in body:
            return {}, (
                f"{entry!r} is not text, so it cannot carry slots. Put it in the "
                f"run's `upload` instead."
            )
        for literal, placeholder in (substitutions.get(name) or {}).items():
            if literal not in body:
                return {}, (
                    f"{literal!r} does not occur in {name}, so {placeholder} would "
                    f"never be substituted and this run's own value would stay "
                    f"frozen in a file claiming to be parameterised."
                )
            body = body.replace(literal, placeholder)
        out[name] = body.encode("utf-8")
    return out, ""
