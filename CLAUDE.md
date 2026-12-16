# Working on this repository

A web platform where a head agent talks to the user and connects **packs** —
specialist agents that know one code, one infrastructure, one job — as the
conversation needs them.

Read `Architecture.md` for the architecture and its status — it is the single
working document. This file is how not to lose a day rediscovering something
already paid for. `brouillon/` holds what came before, superseded.

---

## Running it

```bash
./scripts/dev-install.sh     # ALWAYS this, never a bare `uv sync`
./scripts/dev.sh             # the stack: :5173 front, :8000 back, :9000/:9001 runner
```

**`uv sync` alone breaks the environment.** Four l_sim packages are installed
with `--no-deps` and a plain sync removes them; the backend then fails on
`ModuleNotFoundError: agent_slapsci`. `dev-install.sh` syncs, puts them back, and
verifies every l_sim package resolves to a local checkout. `dev.sh` calls it.

Why `--no-deps` at all: `agent-slapsci`, `always-on-memory` and the extractors
pin `slapsci` to a **git URL** in their own `pyproject.toml`, and uv reads the
sources of path dependencies too. Declaring them normally fails with
`conflicting URLs for package slapsci`. The alternative — editing their
pyprojects to point at local paths — would break a fresh clone of each for
everyone else.

## Language

Everything produced here is in **English**: code, TTL ontologies (comments
included), documents, prompts, configs. Two exceptions: conversation with the
user, and `brouillon/Plan_implementation.md`.

---

## The pack model

A pack is a specialist agent shipped as **machinery** — prompts, an ontology, a
memory, tools. It never ships a model: the host decides which LLM serves it, the
user's own choice first (`pack_kit/llm_policy.py`).

**Four surfaces, four audiences.** Copy `packs/_template/` to start one; its
README is the reference.

| | who | what |
|---|---|---|
| `config.yaml` | user | read-only on the memory, no network |
| `config_admin.yaml` | maintainer | web, ingestion, purge — exploration |
| `learn.sh` | maintainer | bulk ingestion, deterministic (symlink, never a copy) |
| `python -m pack_kit.serve <pack>` | maintainer | inspect the graph, arbitrate merges, inject |
| the **Packs** page | both | the panels each library declares, under the capabilities the role grants |

`use_pack` loads **only `config.yaml`**. A user's conversation cannot reach the
scraper — structurally, not by policy, and now checked at the attach: a pack
declaring `web`, `external`, `shell` or `shell_background` is refused unless its
`pack:` block says `surface: privileged` in writing. Those four and no others —
they are the ones that leave the sandbox; writing files does not, being confined
by `_validate_path`.

**The panels are discovered, never listed.** Each library publishes a provider on
the `pack_kit.panels` entry-point group; the backend enumerates the group and the
frontend renders tabs from the response. A kit with a new component grows a tab
without a line of TSX changing — that is the whole point of the contract, and the
one rule not to break when editing `components/Packs.tsx`.

**A pack's container is declared once**, in its `container:` block. The backend
carries the spec to docker-ctrl (`spec:` on `POST /sessions/{id}/sidecars`);
`sidecars.yaml` keeps only the generic environments. A *specialist* container
belongs to its pack, a *generic* one (alpine, python, jupyterlab) belongs to
nobody and gets no pack — it would have no ontology, no memory, no prompt.

**One file per pack.** The `pack:` block lives at the top of `config.yaml`;
agent-slapsci ignores keys it does not know. There is no `pack.yaml`: the
ontology path, the database path and the description already exist in
`MEMORY_ONTOLOGY`, `MEMORY_DB` and the first paragraph of the lead's prompt.
Repeating them would create a second source of truth.

**The head agent is a pack too** — `system_packs/conversation/`. The backend composes a
session from three layers: the pack (base), the catalogue (this user's tools),
the deployment (`server_config.yaml` decides the LLM). See
`platform_backend/conversation/agent_session.py`.

It is a **pool of one**, deliberately: `use_pack` calls
`AgentPool.attach_agent()`, and an `Agent` has no such method.

---

## Traps, each of which cost real time

**Agent-facing tools are not pipeline APIs.** `fetch_url` spills past ~30 000
characters and returns a preview plus a path. A pipeline that consumes it
summarises the spill notice: 336 characters out of a 455 KB page, one triplet,
no error. `pack_kit.learn._fetch_text` goes one layer down. The rule generalises
to `crawl_site` and `run_command`.

**`MEMORY_*` is process-global; the modules are not.** Two packs in one process
would share whichever configuration was imported last — a QE agent answering
from the HPC graph, a pack set to `nary` ingesting in `binary`. The wrapper now
captures its configuration **at import**, which is per-pack because agent-slapsci
gives each `native:` entry its own module object.

**`triplet_mode` is per pack, decided by the shape of the domain.** `nary` when
facts tie several things together in one context (a prescription: *8 to 12×
**for a PAW***); `binary` when they are naturally pairwise (*this node has that
CPU*). Measured on QE: 133 domain violations out of 211 triplets in binary, 0 out
of 198 in n-ary.

**A `✅` means the tool returned.** Tools report failure as ordinary text
(`[ERROR]`, `[DENIED]`, `[SECURITY]`), and an agent exits 0 regardless. Measure
the effect, not the exit code — `learn.sh` counts rows in the database, because
a first version announced "learned: 1, failed: 0" over a run where every write
had failed.

**`dead_letters = 0` is a question, not an answer.** The validator coerces by
fuzzy match above ~85 %, so zero rejects can equally mean the extractor proposed
nothing. For contrast, the HPC pack's database holds 75 over 895 triplets.

**A tool created mid-turn does not exist until the next turn.** A turn's tool
list is fixed when it starts — the Claude Code CLI receives it once, an API
provider re-sends the same list at each iteration — so the `delegate_to_<pack>`
that `use_pack` creates was refused with "No such tool available" when the head
agent called it right away, which it always does. `pack_kit.tools.delegate(pack,
task)` exists from the first turn and forwards to it through the head's own
registry. The Claude SDK offers no way round it: its in-process MCP bridge drops
`tools/list_changed`.

**A native item's `env:` is process-global, for good.** agent-slapsci writes
it into `os.environ` while loading the tools and never takes it back. The head
agent's pack tools used to get `PACK_KIT_PACKS_ROOT`, `PACK_KIT_WORKSPACE` and
the switched-off packs that way, so with two users the LAST session built
decided for both — one user's `use_pack` listing another's packs and writing
into another's workspace, and, with users bringing their own model, calling it
with another's key. They travel as `pack_kit.SessionSettings` now, bound with
the pool by `stream_turn` (`pool_context(runner, settings)`); when settings are
bound pack-kit does not read the environment at all. Anything per-user that a
tool needs goes the same way, never through `env:`.

**Tool names must be unique.** The catalogue's `workspace.coding` exposes
`read_file`, `write_file`, `search_files` — the same names as agent-slapsci's
`files` and `search` groups — and a provider refuses the whole call. The builtin
wins; the catalogue function is dropped and reported in `tools_skipped`.

**A delegated agent's history is cleared before every task**, on purpose, so
unrelated work does not bleed together. It sees your task and nothing else, so
every task must be self-contained.

**A capability that only hides a button is decoration.** always-on-memory answers
on `Access-Control-Allow-Origin: *` with no authentication, so a route that
exists is callable by anyone reaching the port. `memory_agent/capabilities.py`
gates at **route registration** — a read-only server has no `/clear` to call.
And gate the background tasks with it: the watch folder ingests without going
through `/ingest`, the consolidation loop rewrites without going through
`/consolidate`. Both are now conditioned on the same words. Watch for
`asyncio.gather()` on the resulting empty list — it returns at once and takes the
`finally` straight to `runner.cleanup()`.

**Gating a control by removing it makes every read of it optional.** The
maintainer UI deletes `[data-capability]` elements the server did not grant.
`graphUrl()` still read the ontology-override input, got `null`, threw, and
`loadGraph()` died before assigning `src`: the graph never appeared, with no
visible error. Removal stays the right call — a greyed-out "Clear All" invites a
question whose answer is "that route does not exist in this process" — but every
`getElementById` on a gated element must tolerate `null`.

**pyvis fetches from the network unless told otherwise.** Its default
`cdn_resources="local"` emits a relative `<script src="lib/bindings/utils.js">`
beside a file `render_net` reads and then deletes, plus vis-network from cdnjs.
Use `in_line`. On a closed network the failure is not an error but a hang: each
request waits out its timeout, and a graph that takes twenty seconds reads as
broken.

**`position: absolute; inset: 0` anchors to the viewport when nothing else is
positioned.** `.terminal-host` and `.web-pane-iframe` rely on `.terminal-hosts`
being `position: relative`. Dropped into a new container without one, they
covered the entire screen — which looks like a bug in the new component and is a
missing line in it.

**Tool `workdir` is a boundary for builtins, a `cwd` for the shell, and nothing
at all for native tools.** `tools/_sandbox.py:_validate_path` resolves before
comparing and is bound per agent, so a pack's compartment genuinely holds.
`run_command` only sets `cwd`. Catalogue `native:` entries are ordinary Python in
the process and pass through none of it.

**slapsci records only the user input and the final text.** The `tool_result`
blocks go with the turn — so a delegation's answer used to vanish, and the
assistant appeared to forget mid-conversation. `make_delegate_tool(caller=…)`
now writes it into the caller's history, whole by default
(`pool.delegation_memory_chars` bounds it if ever needed).

**Never bind a directory under a different name.** docker-ctrl mounts the
workspace at its own path (`--bind <dir>:<dir>`), not at `/workspace`. A
renaming bind gives one directory two names, and anything crossing the container
boundary then has to know which one it holds: remotemanager `mkdir -p`s through
the container and then rsyncs to **the same string** on the host, because rsync
cannot address a container. Under the old bind the second half wrote to a host
`/workspace` that does not exist.

**`apptainer instance start` rejects `--pwd`; `exec` requires it.** Hence
`bind_args` and `pwd_args` as two helpers in `docker_ctrl/apptainer.py` rather
than the one convenient helper — which fails at the only step with no fallback,
with `unknown flag: --pwd`. And an `exec` inherits the *caller's* directory, not
the instance's, so dropping `--pwd` there opens terminals in whatever directory
the server was started from.

**A sidecar must be an instance, not a series of `exec`s.** A detached process
started inside a one-shot `apptainer exec` dies with that exec, so "submit and
poll" had nothing left to poll. `_pull_and_start` starts the instance in the
same background thread as the pull, and its failure marks the handle `failed` —
a pulled `.sif` is not yet a sidecar. Corollary for tests: monkeypatch
`_launch_pull_thread` to call the real `_pull_and_start`, never to reimplement
it; the previous helper duplicated the body and went on passing after the real
one grew this step.

**The attach-time refusal reads builtin groups, not native modules.**
`Pack.refusal()` builds `declared_forbidden` from `tools.builtin`, so a pack that
leaves the sandbox through a `native:` entry passes unseen —
`packs/remote_execution` runs remote shell through `hpc_run`/`hpc_submit` and
would attach with or without the `surface: privileged` it declares. Write the
declaration anyway, and do not mistake it for a gate.

**A tool schema is built from the signature, so `from __future__ import
annotations` used to make every parameter a string.** Under PEP 563 the
annotation is the *text* `"int"`, and `create_tool_from_function` compared it to
`int`, missed, and fell through to its `{"type": "string"}` default — for every
parameter of every tool in every module using that import, which is most of
them. The model then sent `"40"` for a timeout and the failure surfaced far
away: `'<=' not supported between instances of 'str' and 'int'`, raised inside
remotemanager. Fixed in slapsci with `get_type_hints`, plus unwrapping
`Optional[X]` which had never mapped either. If a tool ever misbehaves on a
value's *type* rather than its content, print its schema before reading its
code.

**`SUPPORTS_EXPLICIT_ROOT` is read off the module you named, so name the
submodule.** `module: hpc_remote` imports a package that re-exports every
function and the tools work — but the flag lives on `hpc_remote.hpc_remote`, so
the loader sees `False`, binds no `_root`, resolves the sandbox from
process-global state and drops the agent out of concurrent execution. Nothing
fails; `--validate` prints one warning line, and that is the entire signal.
Now moot for this entry, structurally: `packs/remote_execution` loads
`file: {here}/tools/hpc_remote/hpc_remote.py`, which names the module file and
cannot name the re-exporting package by accident. The warning `--validate` still
prints on that pack comes from `memory_tools.py`, which declares no flag — the QE
pack prints it identically, and that is how you tell which module is meant.

**The list of run targets is written by the host, at mount time.**
`platform_backend.execution.machines` declares a machine when a sidecar starts and
withdraws it when it stops — because `hpc_add_machine` is deliberately absent
from `packs/remote_execution`, so if the host does not write `machines.yaml`
nobody does, and the agent correctly answers "no default set". Register on the
POST, not on the listing poll: the poll is not guaranteed to have run before the
next turn. An apptainer sidecar is still `pulling` at that moment and has no live
instance, but its instance *name* is already fixed, so the declaration is right
and an early command fails honestly.

**A native function is registered under its own `__name__`.** Two `native:`
entries exposing `query_memory` — a pack's own memory and another pack's — do not
coexist: the second overwrites the first, silently, and the agent then answers
from a graph nobody meant. One per agent until a rename mechanism exists. It is
why `remote_execution` wires DIAMOND's database and not its own.

**Never fork `public/transcript/`.** Those three files are copied verbatim from
`agent_slapsci/gui/transcript` and the desktop GUI renders from the same source.
The file was written to be embedded: a browser calls
`window.transcript.setHost(obj)` and needs no modification. Events therefore
travel **raw** — native names, no translation layer.

`index.html` is the one exception, and it is a subtraction, not a fork: the copy
drops upstream's `<script src="qrc:///qtwebchannel/qwebchannel.js">`, which only
resolves inside Qt. Copy `transcript.css` and `transcript.js` over; diff
`index.html` and expect exactly that one line.

**A scrollable box inside the transcript makes the page unscrollable.** The
browser latches a wheel gesture to whatever element first consumes it, so with
the pointer over a capped `overflow: auto` block the page stops dead once that
block hits its own end — until the gesture is released and restarted. Measured
on `.tool-out`: 320px tall, 43 % of the viewport, six of them in one
conversation, and the user reported it as "the chat freezes and I cannot reach
the bottom". Fixed upstream by removing the cap; the `<details>` around it was
already doing the job the cap was there for. `.ask-preview` keeps its cap on
purpose — its card's buttons must stay on screen — and that is the trade to
repeat if another block ever needs one.

**Aborting the fetch does not stop the turn.** The turn is an `asyncio.Task` on
the controller, not on the HTTP request, so `AbortController.abort()` only drops
the SSE reader: the agent keeps calling tools and paying for tokens with nobody
watching. Stop calls `POST /chat/cancel` **first** — `controller.cancel()`, which
also releases a pending approval or menu, since a task suspended on a future
nobody will resolve has nothing to interrupt. The stream then ends by itself,
because cancelling publishes `TURN_ENDED`; the abort is kept only for the case
where the cancel request itself fails.

**An interrupted turn used to leave the history ending on a question.** The
provider writes the user message *before* calling the model
(`openai_provider.py:164`) and the reply only *after* the tool loop returns
(`:321`) — cut in between and the next turn appends a second consecutive `user`
message, which an OpenAI-compatible endpoint swallows and the Anthropic Messages
API rejects outright, a turn later and far from the cause. Worse, the tool calls
never reach the history at all (they live in a list local to the call), so an
agent that wrote files or submitted a job before the Stop has no record of it and
will cheerfully do it twice. `SessionController._mark_interrupted` closes the
turn with one assistant line saying so. Cancelling still never clears the
context: `clear` is a different command.

**A hash is not a record, and a tool's prose is not an API.** `ProvenanceRecord`
named bytes — `prompt_hash`, `arguments_hash`, `script_hash` — that nothing kept,
and `remote_executions` was written by nobody at all: the record said a job had
been submitted without saying which script went where. `provenance/store.py` now
holds the bytes, on the exact digest format `chat.py` was already writing
(`"sha256:" + sha256(text.encode())`) so older records still index it. And what a
turn executed is read from `hpc_remote`'s own `jobs.json`, never from
`hpc_submit`'s return — that string is a clipped message for a model, the
`fetch_url` trap one layer down. Two rules that fall out and are easy to lose:
which jobs belong to a turn is a **set difference over handles taken before the
turn**, so moving the snapshot into the completion callback records nothing and
looks identical; and `stdout_hash` stays **absent** rather than hashing what
`hpc_output` clipped, because a missing measurement is honest and a wrong one is
not.

**Docker was making a renaming bind, and it broke submission.** `apptainer.py`
states the rule — *never bind a directory under a different name* — and
`sidecars.py`/`sessions.py` mounted the workspace at `/workspace` anyway. Two
things then held different names for one directory: `execution.register()`
declares the machine's workdir and can only know the HOST path, so a job did
`mkdir /home/<user>/…` **inside** the container and got "Permission denied" —
which reads as a rights problem and is a naming one; and `hpc_fetch` rsyncs on
the host, so it would have pulled from a host `/workspace` that does not exist.
Docker now uses the identity bind, like apptainer: one path, both sides.

**`raise_errors=False` covers what a transport reports, not what it hits on the
way.** An OSError from inside `transport.transfer()` reached the agent as a
traceback, which it cannot act on and which contradicts what the module
promises. `_push` and `_pull` return the message instead.

**A generic environment had no way to be started at all.** `session.tsx` fetched
`/sidecars/catalog` into the context and **no component read it**, so Python,
JupyterLab and Alpine were unreachable from the interface — and `startSidecar`
had never had a caller. They are not on the Packs page for a good reason (a
generic container wraps no code: no ontology, no memory, no pack), but "not
there" had become "nowhere". They live on the **Terminal** tab now, which is
where you go when what you want is a shell. Starting one also declares it as the
default machine, so this is what unblocks the head agent.

**Mounting a container declares the machine; the HEAD AGENT could not see it.**
`platform_backend.execution.machines` writes machines.yaml and makes the new container
the default — but the head agent had to attach `remote_execution` and delegate
just to find out whether anything could run. So it planned against a target it
could not name, and could not tell the user to mount one because it did not know
none was there. `hpc_check_machine` is now given to the head agent as a
`native:` read — the target, its workdir, whether it schedules — by the HOST
(`agent_session.py`), since the head pack moved to system_packs/ and can no
longer name `../remote_execution`. It starts nothing: the four verbs stay in
the pack with its `surface: privileged`.

**A method's `run:` is a LIST of steps, and its files live beside it.** One
command was the wrong shape: an atomisation energy is a total energy run three
times, a calculation followed by a rendering is two images. Steps share one run
directory so a later one reads what an earlier wrote; those sharing a container
become one job, and steps in *different* containers are **refused** rather than
half-run — chaining them means waiting for a job and submitting the next
elsewhere, which is a background task and not a request. The files are
`name → sha256` with the bytes in a directory beside the method: fifty lines of
script inside a front matter costs the format the one property it is built on.

**A method carries what actually ran, taken from the CAPSULE.** After a freeze,
`replay/inputs/` holds the exact bytes; the workspace may have moved on, and an
agent rewriting a script between two attempts is the normal case. A file the
draft templated keeps the draft's version — the capsule holds concrete values,
and copying those would ship a method frozen on its own reference case — but the
template must *cover* what ran: its literal parts, in order, in the concrete
file. And `docs` are separate from `files`: a README in `files` lands in the run
directory, becomes an input of the next capsule, and muddies the input/output
split.

**A witness is offered only while the givens have not moved.** Pre-filling a
`derived` slot with the originating run's value is the convenient thing and
exactly what the kind exists to prevent. The moment a `given` changes, witnesses
are dropped and the slot is reported as needing a decision. And **how each value
was resolved travels with it** — `typed`, `carried`, `witness`, `pack:<name>` —
into the capsule: a person may decide a derived slot themselves (that is the
deterministic mode, no model in the loop), and attributing it to the pack would
be the flattering lie, the one that makes it impossible to tell later which
values a specialist actually decided.

**A witness compared against nothing is stale forever, and that made the
staleness rule unobservable.** `resolve()` drops every witness unless it can
compare the givens against the reference run's — and the reference run's were
read from `<capsule>/instantiation.json`, a file **nothing has ever written**:
`capsules_api` keeps the resolution in `manifest.extra.instantiation`. So the
comparison always answered "unknown", every witness was always dropped, and the
rule looked like it worked because its conservative branch is indistinguishable
from its correct one. Worse for the methods that matter most: a run done by hand
in a conversation has no instantiation record at all, so **every method the
capitalisation gesture produces** had nothing to compare with. The reference
case's values are now recorded by the distiller into `reference.given` — under
`reference:`, never on the slot, where a value on a `given` slot would be the
default nobody agreed to that `extra="forbid"` exists to refuse. The capsule
still outranks it: a manifest is a measurement, `reference.given` is a model's
reading of a transcript.

**A run file has braces of its own, and they are not slots.** `integrate.py`
writes its result with `f"{result:.8f}"`. `render`'s `fill` checked for missing
slots with `_PLACEHOLDER` — bare identifiers only, so `{result:.8f}` is not one
— and then substituted with `string.Formatter().vformat`, which parses **every**
field it finds: it looked `result` up among the slots, missed, and killed the
rendering of a well-formed method one line after reporting nothing missing. Two
grammars in one function. Now `_PLACEHOLDER.sub` does the substituting too, so a
Python f-string, a LaTeX macro and a JSON body all survive being run files. Any
`{bare_name}` a file holds is still a slot by construction — that ambiguity is
unavoidable and it fails honestly, at instantiation, naming what it could not
resolve.

**A model writes a slot's name without the braces about as often as with them.**
Measured: `slot: "integrand_expression"`, which replaced `math.exp(-x * x)` with
the WORD `integrand_expression` in a Python file. Nothing downstream could tell
a templated file from a frozen one — the staged file had no placeholders at all,
so `render` would substitute nothing and the method would compute from the
literal text. `methods.draft.placeholder` normalises to `{name}` and refuses
anything that is not a bare identifier. Only `covers` had caught it, one screen
later, and its message stated a conclusion — *"its literal parts are not in it,
in order"* — which nobody can act on: `uncovered` returns the **fragment** that
failed to match, because a script edited after the run and a substitution that
replaced the wrong thing are two different problems with two different fixes.

**A file with no `{slot}` is the one mechanical proof that a draft describes a
CASE.** Measured: a distiller handed 24 000 characters of session — the
derivation of `f⁗`, the error bound, the convergence check, three job lines to
choose from — answered with **one** slot and left `params.txt` holding
`0.0 3.0 200` verbatim. Nothing refused it: the file is valid, the digests
match, the method publishes, and instantiating it for another integral would
silently recompute this one. `promotion.frozen_on_its_own_case` warns per file,
and it cannot live in `methods.validate` — that judges a `Method`, which holds
digests and not bytes. Two things learned with it: the **most important field
had the thinnest description** (`inputs` was four words while every other field
had three lines, and field descriptions are what a structured-output model
actually reads), and a method whose `reference.given` is empty is now flagged
too, because the instantiation form then opens on empty fields and every witness
is stale by construction.

**Never ask a model for what the platform already holds.** The distiller was
asked for the whole method, and every field that was a *fact* came back
paraphrased: `hpc_submit(command=…)` as a step's command with a `{job_handle}`
placeholder naming no slot, fetched `result.txt` files listed as inputs, and
`simpson_integration_via_remote_execution` as an id — a name with no namespace,
where inventing one would have signed for somebody. All three were in
`jobs.json` and the session, exact, the whole time. The split now runs on one
line: **what the runs were is a fact, which of them the method is made of is a
judgement.** The draft answers `run_handles` (and the slots, the rules, the
checks, the substitutions, the prose); the platform reads the command, the
uploads, the image and the owner from its own record. A model cannot introduce a
difference in what it is never asked to repeat.

**`output_schema:` bound the delegation path and nothing else.** An agent
declared with one builds its `output_model` at construction — and only
`run_as_tool()` ever passed it to the provider. `Agent.run()`, which is what a
`SessionController` drives and therefore what every host UI uses, sent the turn
without it: the schema was built, held, and never mentioned in the call.
Measured on the distiller — which exists to answer one structured object — a
fenced **YAML** document of its own invention, with fields (`goal:`,
`procedure:`, `open_questions:`) that appear in no schema anywhere. Fixed in
agent-slapsci: `run()` passes `pydantic_model` when the agent has no tools (the
case the provider honours) and serialises a model answer, because the signature
says `str` and every caller treats it as one. The rule to carry: **a declared
constraint that is never handed to the call is decoration** — the same shape as
a capability that only hides a button.

**A workspace is a desk, not a run.** `workspace_inputs` listed every text file
at the root of the user's workspace and put it in the distiller's context: two
empty notebooks and an unrelated Mandelbrot script travelled with a Simpson
integration, and the model was left to work out which of them the calculation
had used. What a run was given is what `hpc_submit` staged — `uploads` in
`jobs.json`, the same split the capsule builds on — so `run_inputs` takes that
list and reads nothing else. Empty means empty: a list to guess from is worse
than no list, because a guess reaches the method as a run file.

**A second agent needs the deployment's provider, not a plausible default.**
`distiller.build_config` hardcoded `provider="anthropic"` and passed
`slapsci_server.model` **whole** — so the API was asked for a model named
`anthropic/claude-sonnet-5`, the prefix `provider_and_model()` exists to strip.
The turn died at the provider, the reply came back empty, `parse_answer` found
no JSON, and the capitalisation screen showed **no draft and no reason** —
indistinguishable from a button that does nothing. A deployment on the proxy
route (a bare model name, `openai`) was worse: right prefix, wrong endpoint, no
key. One function reads `provider/model`, and every agent this backend generates
goes through it. The second half of the lesson: the failure was caught, logged,
and dropped. It travels on the stream now, as an `error` frame the transcript
already renders, under the answer that caused it — and `distil()` stays on the
step showing that transcript instead of advancing to an empty editor.

**A `useCallback` with `[]` freezes the props of the FIRST render, and the chat
learns its session id from the first `meta` frame.** `MethodReview` is mounted
with the page, long before a session exists, so its `load` closed over
`sessionId = null` for good: every request went out with an empty `session_id`,
the backend answered `this_session: false` for every job, and step 3 announced
"aucun run à geler dans cette session" about a session that had just run two.
`distil()` reads `sessionId` from the render scope, so the draft carried the very
runs the freeze screen could not see — which is the shape of the bug to
recognise: **one part of a dialog right and another wrong about the same fact
means a stale closure, not a backend.** The reset-to-step-1 lives in its own
effect now, or reloading on a late session id would send you back to step 1
while you were reading step 3.

**A reload that re-reads the file undoes what the click just attached.** The
review screen's `freeze()` set `capsule` and then called `load()`, which assigns
`capsule` from the DRAFT's `reference.capsule` — null on a fresh draft. The gel
attached a capsule and the refresh detached it, silently; `promote` then posted
`capsule: null` and `run_files: null` behind it, and the method landed in the
library "sans capsule" with none of the frozen run's files. Reload first, attach
after. The general shape: in a dialog where a state is both *fetched* and
*chosen*, every fetch must be told which of the two it is allowed to win.

**A root two components must agree on cannot default to a relative path.** Every
store in `Settings` is written and read by the backend alone, so a cwd-relative
default merely puts it wherever the backend was launched — `.gitignore` says as
much. `methods_root` is different: the packs read it too, through
`METHODS_ROOT: "{here}/../../method_library"`. Left relative it published into
`platform-server/backend/method_library/` (dev.sh runs the backend from there)
while every agent read `<repo>/method_library` — two libraries, and `find_method`
could not see what the review screen had just written. It now DERIVES from
`packs_root`, which is the packs' own expression, so they agree by construction.
Consequence for tests: deriving one root from another means pinning one no longer
isolates the other, and a fixture pointing `packs_root` at the real repository
published into the real library until it pinned both.

**A capsule must be the run that ESTABLISHED the method, so it is attached at
capitalisation and never afterwards.** A run frozen later may come from another
session, after something changed, and the method would then point at a run that
did not produce it. `handles_of_session` draws the link from provenance —
`runs.py` writes the handle into `RemoteExecution.dataset_id` and the record
carries the session — rather than leaving it to whoever is clicking.

**The container belongs to a method; the machine does not.** The image fixes the
code version, which is what the results depend on. WHERE it runs is chosen each
time — the same container on a laptop, a cluster, a national centre — so a slot
naming a machine is `given`, never `fixed`, and the validator warns when one is
frozen. A method that fixed its target would be unusable everywhere except the
desk it was written at.

**A cut tool result must say it was cut.** `MAX_RESULT_CHARS = 4000` bounds what
travels to a UI, and `ToolResultInfo` carries `truncated`, `total_chars` and the
whole text as `full` — but `transcript.js` rendered only `result`, so a file
simply ended mid-sentence and a reader took the truncation for the content. Fixed
upstream in `agent-slapsci/gui/transcript/transcript.js` and copied over: never
patch `public/transcript/`, the desktop GUI renders from the same file.

**A gesture the platform initiates must not run in the user's conversation.**
The capitalisation prompt used to be sent as a chat message: it read as a wall of
directives the user appeared to have typed, and — worse — reading a template and
writing a draft stayed in the history and were re-sent to the model on every
later turn. It now runs on its own controller key (`<session>:capitalise`), fed
the session **rebuilt from provenance and the object store**, which is what that
store was built for. The rule generalises: machinery belongs in its own session.

**"The signature is the schema" holds for scalars and nothing else.**
`create_tool_from_function` emits FLAT types: a `dict` parameter reaches the
model as `{"type": "object"}` with no `properties`, a `list` as an array with no
`items`. Asked for a mapping of typed slots through a tool, a model was told
"an object" and invented — `witness` as a plain sentence on a `given` slot,
refused, retried, a different wrong shape each time. It had never been shown one,
so refusing again could not teach it.

The draft is a **structured answer** now, not a tool call. `methods/
draft_schema.yaml` describes it AS DATA — a Python class would be a second
definition of a format `model.py` already owns — `schema_from_yaml` (copied from
lara-hpc, self-contained) turns it into a pydantic model, and its JSON Schema is
the distiller's `output_schema:`. The trip survives because agent-slapsci's
`schema_to_pydantic` keeps nesting now; while it flattened, every link undid the
one before.

Two consequences worth keeping. The transfer shape is **flat and list-based**
because no structured schema expresses a free-key mapping of a discriminated
union — so `to_method` is where it meets the strict model, and what the schema
cannot forbid it **reports**: a `witness_value` on a `given` slot is dropped
loudly. And the distiller has **no tools at all** — the session digest and the
run's own files are in the message — so there is no loop that can fail to
converge.

**`pack_kit.panels` is for a LIBRARY'S OWN interface, not for platform pages.**
The contract exists so always-on-memory's graph UI and agent-slapsci's transcript
are composed rather than rewritten. A page the platform itself serves — Methods,
over its own `/methods` and `/capsules` routes — has no provider to write and no
process to proxy: routing it through the entry point would add an indirection and
nothing else. The rule "never hand-write a tab" is about a **kit's panels** in
`Packs.tsx`; a sidebar page beside Workspace and Terminal is a different object.

**`apiFetch` already prefixes `/api`, and TypeScript will never tell you.**
`auth.ts:buildRequest` does `fetch(`/api${path}`)`, so `apiFetch("/api/methods")`
requests `/api/api/methods` — it typechecks, it builds, and it 404s at runtime
only. Every call goes `apiFetch("/methods/…")`. The bare `fetch` in `Chat.tsx`
for the SSE stream is the exception and writes the prefix itself.

**A relative root becomes cwd-dependent the moment you stop importing.**
`Settings.packs_root` defaults to `./packs`, which was harmless while
`hpc_remote` was an installed distribution — an import does not care where the
process stands. Loading it *by path* from the pack made the loader silently
return `None` after any `chdir`: no machine declared, no run recorded, one
`log.info`. It is resolved absolutely now and cached on first success, and the
miss logs a **warning** naming the resolved path and the cwd, because the
symptom ("no default set") points nowhere near the cause.

The other roots in `Settings` stayed relative, and the same trap closed on
them: agent-slapsci chdirs the WHOLE PROCESS into a pack's workspace while one
of its tools runs (`workdir_scope`, for modules that take no `_root` —
`memory_tools` is one), and `get_settings()` builds a fresh Settings per call.
`run_applications`, called by pybigdft, read the user's targets from
`<workspace>/<user>/pybigdft/execution_store` and answered "[NO TARGET]" a few
minutes after the Execution page had checked that very target. Every relative
path setting is now anchored on the directory the backend was started from,
captured once at import (`config._STARTUP_CWD`).

**A root derived from `__file__` is a bet on where the code lives, and moving
the code collects it.** The same failure one layer up, found while splitting
pack-kit out: `packs_root()` and `scaffold.REPO_TEMPLATE_DIR` both read
`Path(__file__).parents[3]`, which was the monorepo root while the package sat
in `pack-kit/`. As a sibling library it is whatever directory happens to sit
above the checkout — or above `site-packages` — so `list_installed()` returns an
empty list, no pack is found and nothing raises. "There are no packs" is the
same shape as "no default set": a true sentence pointing nowhere near its cause.
Both now take an explicit root, an env var, then the cwd, with a warning on the
last. And the templates a library **cannot run without** moved inside the
package, because data reached through `parents[n]` does not survive being
installed — `packs/_template` here is a symlink into it, kept because
`template_dir` reads the output root first and a copy would silently win.

**What a library EXPORTS is what sits inside its package, and everything else
is a checkout requirement nobody wrote down.** always-on-memory shipped
`include = ["memory_agent*"]`, so its wheel carried the library and not the two
files a consumer actually runs: `memory_tools.py` — the wrapper every pack names
in its `native:` block — and `agent.py`, the server behind `serve.sh`, which sat
at the ROOT of the source tree. Both were one directory outside the package, and
that directory is the difference between `pip install` and `git clone`. A pack
maintainer therefore had to clone a library they had already installed, and the
`config.yaml` had to name a path — `{here}/../../../always-on-memory-slapsci/…`
— which is a bet on how somebody else's disk is arranged.

Three fixes, and the third is the one that generalises. The wheel now ships both
files plus `web/index.html` (read through `parents[3]`, so an installed server
answered **404 on `/`** and looked like a broken UI). And a pack now writes
`file: "{module:memory_tools}"`: agent-slapsci locates the module with
`find_spec` and then loads it **by path**, because the two branches are not
interchangeable — `file:` builds a fresh module object per entry, which is what
makes the `MEMORY_*` capture-at-import per pack, while `module:` returns the
process-wide singleton. Adding a spelling inside `file:` rather than changing
`module:` is why the five existing `module:` entries — `pack_kit.tools` among
them, which is `use_pack` — did not move at all.

**The capsule's honesty rules, each of which is a decision and not a detail.**
`job.sh` is evidence and `run.sh` is a reconstruction — the jobscript carries an
absolute `cd <rundir>` that exists nowhere else, so exactly one `sed` stands
between them and it is written in the open rather than baked into a file
claiming to be the original. What counts as an input is **declared, never
inferred**: the run directory is split by name, and what the wrapper wrote
(`stdout.log`, `exit_code`, `pid`…) is a result — copy it into `inputs/` and a
replay starts from its own answer. `replayable` is a **conclusion**, false while
anything is unaccounted for: a capsule may be incomplete, it may not look
complete. And `external_references` over-reports on purpose; it is what surfaces
the `.UPF` a QE deck names and the capsule lacks, with nothing having been taught
what a pseudopotential is. One measured calibration there: the extension must
start with a letter, or `H 1.008 H.pbe-….UPF` reports the atomic mass as a
missing file and the list stops being read.

**A replay that keeps the author's `$HOME` proves the author's machine still
works.** Apptainer auto-mounts it, which is how the QE pseudopotentials reach a
container that ships none — so `provenance/replay.py` rebuilds the environment
from an allowlist (only `PATH` survives), empties `$HOME`, and stages the capsule
away from its own tree. Two rules earned there. **Compare the results, never the
exit code**: measured, a job reaching into `$HOME` for a file the capsule never
carried replays with **returncode 0**, because the wrapper runs the command in a
subshell and records its status in `exit_code` — only re-hashing `energy.out`
against the manifest catches it. And **carrying the file does not fix it**:
`run.sh` rewrites the run directory, not `$HOME`, so the capsule flags `$HOME`
and `~` in a jobscript at build time and says the method must name a path a
capsule can carry.

**An input is what the run was GIVEN, and only the tool that staged it knows.**
Splitting a fetched run directory by "everything not on this list of wrapper
files is an input" files a code's own output — `pw.out`, an `.xml` — under
`inputs/`; the replay then copies the answer in before recomputing it and the
comparison proves nothing. `hpc_submit` records its `upload:` names in
`jobs.json` and the capsule splits on those. No list of output names could work:
nothing on the host knows what files a code invents.

**The token counts existed all along and reached nobody.** Every provider
attaches them to its `LLM_END` step, `AgentTrace` sums them — and `from_step`
dropped `LLM_END` whole, so no client could ever see what a conversation had
cost, and `_write_provenance` had `input_tokens`/`output_tokens` parameters that
were always `None` on the streamed path. Now an `EventType.USAGE` per model round
trip, carrying the split (input and output never summed away — different prices,
different energy) and the model that produced it, because a delegate may run on
another one. Two rules that look like details and are not: a step whose `tokens`
is `None` emits **nothing** rather than a row of zeroes — `cea_mistral_provider`
passes `tokens=None` explicitly, and a counter reading 0 is a wrong measurement
where a missing one is an honest gap; and the input counts of one turn overlap
heavily, because a tool-using turn re-sends the whole conversation at each
iteration. That is not double counting — it is what is billed, and what was
actually computed.

---

**Execution on HAPS: the tools are a library's, the resolver is the host's.**
A pack names `module: execution_kit.tools` (`run_applications`, `run_submit`,
`run_result`, `run_cancel`) like it names `memory_tools`; pack-kit allows that
one module and nothing else of execution-kit. What the platform contributes is
the RESOLVER `jobs.install_resolver()` sets at startup: agent-slapsci binds the
agent's working directory as `_root`, a model cannot override it, so the user
is its first component under `workspace_root`, and their target and API key are
read from the stores there. Never route a credential through `env:` —
`os.environ` is one per process and every user shares it, the `MEMORY_*` trap
with a password in it. Two things that look like details: the resolver lives
in `execution_kit.context`, imported by name, and `tools.py` uses absolute
imports — a `file:` spelling loads a fresh module object, which with relative
imports did not load at all, and with the resolver kept in it would have run
on the local files of whatever machine hosts it. And the host injecting tools
into a pack was the first design (note §5); it needed agent-slapsci to grow a
hook, where a library the pack names needed one line in pack-kit. Two
measured facts about the transport, recorded in the design note §10: a
buffer's lifespan (≤ 3600 s) bounds the job's QUEUE time too, since inputs
expire unread; and ebuffer serves a deleted buffer's bytes for ~2 s in state
-1, so execution-kit treats a negative state as lost rather than collect from
a race.

**The applications are served by `SciBlocks-packs/haps`, before the platform
starts.** A pack declares its HAPS applications (`pack: applications:`) and
never ships what runs them: `haps publish --env FILE` reads every pack of the
organisation, matches each application to a service of its `services/` by
MIME type and publishes it, once; `haps serve --env FILE` runs the runtimes on
the administrator's machine and, on Ctrl-C, stops them and LEAVES the
applications published. Publishing and serving were one gesture, the demo's
`serve_remote.sh`, which unpublished on the way out: every restart gave the
applications and their runtimes new UUIDs. Now they stay the same from one
`serve` to the next, and a job posted while nothing serves waits PENDING — for
the hour its input buffers live. `haps unpublish` retires the applications;
the next `publish` gets new UUIDs. What
a platform user then declares on the Execution page must agree with that
file: `publisher` = `HAPS_MAINTAINER_EMAIL`, `instance` =
`HAPS_APPLICATION_INSTANCE`, and `username` when the server logs in by
account (the password goes in the key field). A shared server may cap a
buffer below the 1024 MB the target reserves for outputs: the measured test
server caps at 500, hence `output_reserve_mb` on the form. And live buffers
count against the ACCOUNT: seven output buffers of 256 MB, kept for their
hour, and every later write was refused (HTTP 409 `BackendWriteError`) — an
agent's burst of dry runs filled it in a minute. execution-kit 0.2.1 deletes
each buffer once nothing will read it; keep the reserve near what the
application writes (a BigDFT log for a small molecule is ~40 KB).

**A pack is downloaded as a RELEASE, because its memory is not in git.**
The Packs page lists what `pack_catalogues` offers (`github:SciBlocks-packs` by
default): every public repository whose latest non-draft release carries a
`.tar.gz`, read in a background thread at startup and hourly, so a closed
network costs an empty list with a reason and never a backend that will not
start. The archive holds the pack AND `memory/<pack>.db` — the database is
gitignored, so a repository archive would install a specialist that answers
"not in memory" to everything. Download is the existing `POST /packs/install`
with the archive URL; installing never overwrites, so an update is not a
button yet. Before publishing a memory, look in its `system_state`: it
records the absolute path the ontology was read from.

**The AOM chain runs from its tags, never from the checkouts beside it.** The
hopa_aom checkouts carry the 1.x format in preparation (`db_info`, `nodes`);
every pack's memory is in the schema of the 0.x tags (`system_state`, "schéma
v1"). `dev-install.sh` used to overlay them like any other sibling, so the
platform silently read the new format and refused every memory — `no
db_info.schema_version: this is not an AOM 1.0.1 database`, while CI, on the
tags, passed. The pins were right all along; the overlay was not. aom-format,
aom-query, aom-ingest and aom-web are now taken from `uv.lock` unless
`EXANUM_OVERLAY_AOM=1`, and stay so until the memories are migrated.

## Where things are

```
method_library/        THE LIBRARY — the method files themselves, and a separate
                       directory from the package below. Merged, `template.md`
                       and every `.md` under `src/`/`tests/` were indexed as
                       methods and a head agent planned from placeholders. A
                       leading `_` means "not a method" (`_template.md`), the
                       convention `packs/_template/` already uses.
methods/               the method format — its own package, like provenance/.
                       A method is a first-class object here, not a pack detail:
                       three kinds of slot (given/derived/fixed) as a
                       DISCRIMINATED UNION, so a `derived` slot without an owner
                       and a rule fails to PARSE. Unknown keys forbidden on every
                       model — pydantic ignores them by default, and a `value:`
                       silently dropped from a `given` slot is the worst outcome
                       a hand-edited format has. `template.md` is the reference;
                       `python -m methods <file> --packs-root packs` checks one.
system_packs/          the packs the PLATFORM is made of — code, versioned here,
                       never installed or removed by a user. The backend
                       mounts each into packs/ as a link at startup
                       (`platform_backend/packs/system_packs.py`), because use_pack,
                       the Packs page and the catalogue read one root; the
                       head agent itself is read from HERE, so a directory
                       named `conversation` in packs/ cannot become it. What
                       they used to find by walking up from `{here}` — the
                       library, the packs root — the host now EXPORTS
                       (METHODS_ROOT, METHODS_PACKS_ROOT): pack-kit and
                       agent-slapsci resolve a config's real path through the
                       link, so `{here}/..` names system_packs/, not packs/
  conversation/         the head agent
  methods/              the method LIBRARY's index. Its ontology is where two
                        rules stop being remembered: `mth:Pitfall` is
                        `owl:disjointWith mth:Method`, so a query for a method
                        CANNOT return a failure; and `mth:decidedBy`/`mth:rule`
                        have `mth:DerivedSlot` as domain, not `mth:Slot`, so a
                        fixed slot cannot claim an owner. Its read tools are
                        wired into system_packs/conversation TOO — the lookup is the
                        head agent's obligation, not a delegation it must think
                        of, and a delegate's answer would be a paraphrase. The
                        graph is empty: no ingestion until methods exist
packs/                 DATA, mostly: installed and local packs. Still tracked
                       here: remote_execution (to be replaced by HAPS
                       execution) and diamond_catalog (moving to the packs
                       repository); the specialist packs below live there
  _template/            copy this to start a pack; its README is the reference.
                        A SYMLINK into ../../pack-kit — the templates ship with
                        that library, because `create_pack` refuses to run
                        rather than fall back on strings baked into Python and
                        must therefore work from an installed wheel. Kept here
                        as a link and not a copy for the usual reason, and
                        because `scaffold.template_dir` reads the output root
                        FIRST: a second copy would silently win over the one
                        everybody edits
  quantum_espresso/     code specialist — memory built from INPUT_PW.html
  hpc_infrastructure/   infrastructure specialist — memory inherited, already full
  remote_execution/     runs the calculation, local container or HPC. Read its
                        README before touching config.yaml: what is NOT wired is
                        the design
    tools/hpc_remote/   the tools themselves, SHIPPED WITH THE PACK. They used to
                        be installed as `tools-for-agent-hpc` from an untracked
                        directory in the remotemanager checkout — one `git clean`
                        from gone — and were packaged only because the backend
                        imports them too. Both consumers now load them from here:
                        the pack by `file:`, `platform_backend.execution.machines` by path.
                        `tests/check_*.py`, not `test_*.py`: they run their work
                        at import and print a transcript for a human, so pytest
                        collecting them would execute the whole thing
tests/                  what THIS repository ships, as opposed to what pack-kit
                        does: the packs' own content (a digest, a version, the
                        description a head agent routes on) and that no pack
                        symlink dangles
ontologies/             core schemas, UNINSTANTIATED — a design spec, not yet wired
platform-server/        backend (FastAPI) + frontend (React). The backend is one
                       sub-package per domain — core, stores, conversation,
                       packs, runner, execution, capitalisation — mapped in
                       platform-server/backend/README.md. A root derived from
                       `__file__` must anchor on the PACKAGE
                       (`platform_backend.__file__`), never count parents from
                       a module: moving `tools.py` one level down emptied the
                       catalogue, and only five tests noticed
agent-runner/           docker-ctrl + gateway-node, the BYOC side
verified_information_apptainer/   measured facts, used as test fixtures
brouillon/              superseded design docs — read, never update
```

`execution-kit` (SciBlocks, GitHub) owns the four verbs on HAPS, the job
record and the agents' `run_*` tools; dev-install overlays `../execution-kit`
like the l_sim checkouts. Specialist packs live one repository each in the
`SciBlocks-packs` GitHub organisation (pybigdft first).

Sibling repositories, all editable: `agent-slapsci`, `slapsci`,
`always-on-memory-slapsci`, `tools_for_agent`, `Triplet_extractor_slapsci`,
`Nary_extractor_slapsci`, and **`pack-kit`**.

`pack-kit` was `pack-kit/` here until it became a sibling of its own. It holds
the machinery a pack maintainer needs and nothing this platform is made of —
scaffold, learn, serve, the registry, `panels.py` (the panel contract and the
capability vocabulary), `panels_aom.py` (the first provider), `containers.py`,
`llm_policy.py`. This repository is now one of its consumers: the backend
imports `pack_kit` in six modules, every pack's `learn.sh`/`serve.sh` symlink
crosses over into it, and `packs/_template` is a link into it. The reason for
the split is the one the pack model is built on — machinery travels, and needing
a FastAPI backend checked out to fill a knowledge graph made a pack
unmaintainable anywhere else.

## Testing

```bash
uv run python -m pytest -q                              # 387 here
(cd ../pack-kit && uv run --project ../The_big_one python -m pytest -q)   # 70 there
(cd ../agent-slapsci && uv run python -m pytest -q)     # 419 there
(cd platform-server/frontend && npx tsc --noEmit)
uv run agent-slapsci --validate -c packs/<name>/config.yaml   # must exit 0
uv run python -m methods method_library/                      # method files
#   add --packs-root packs on real methods; the template names placeholders
uv run python -m provenance.replay <capsule>                  # empty $HOME
```

Tests mock **the controller**, not the LLM (`tests/_fake_agent.py`): what is
worth testing here is the bridge, not slapsci. Never declare an agent system
finished before `--validate` exits 0.

## Changes outside this repository

Not visible in a diff of this repo, and nothing is committed anywhere:

| repository | change |
|---|---|
| `agent-slapsci` | **`schema_to_pydantic` keeps nesting** — arrays of objects, nested objects, `enum` as `Literal`, `anyOf` for `Optional`, `$ref` against `$defs` — so `output_schema:` finally hands a provider a shape instead of the word "object"; `AgentPool.attach_agent()`, retained wiring, LLM overrides on pools, CLI overrides reaching pools, delegation memory, `alias` on delegate tools, **`.tool-out` no longer a capped scroller** in `gui/transcript/transcript.css`, **`EventType.USAGE`** (`UsageInfo`, `from_step` keeps LLM_END for its tokens, session totals on the controller, `usage` handled in `transcript.js`), **an interrupted turn is closed in the history** (`_mark_interrupted`), **`output_schema:` binds `Agent.run()`** and not only `run_as_tool` — a schema declared for a controller-driven agent was built and never passed to the provider, **`file: "{module:name}"`** — an installed module named instead of a path, located by `find_spec` and then loaded BY PATH, so the fresh module object per entry survives (`module:` returns the process-wide singleton, which is a different contract and is left alone) |
| `always-on-memory-slapsci` | import-time config capture, `purge_source`, triplet dedup, `MEMORY_COREFERENCE`, `run_coreference`, **capabilities** (`memory_agent/capabilities.py`, `--capabilities`, `/capabilities`, gated background tasks), `MEMORY_`-prefixed env names accepted by the server, SPA derives its API base from its own URL, **the wheel now carries what a consumer actually needs**: `memory_tools.py` as a py-module, the server moved from the source-tree root into `memory_agent/server.py` (with `agent.py` left as a three-line shim and a console script `always-on-memory`), and `web/index.html` moved into the package — it was read through `Path(__file__).parents[3]`, so an installed copy served a 404 on `/` |
| `tools_for_agent` | `triplet_mode` passed through (it was silently dropped) |
| `slapsci` | `create_tool_from_function` resolves annotations through `get_type_hints` and unwraps `Optional`, so a tool schema stops declaring every parameter a string. **Still emits FLAT types**: a `dict` parameter is `{"type": "object"}` with no `properties`, a `list` is an array with no `items` — so "the signature is the schema" holds for scalars and for nothing else |

**A pack's container is declared once**, in the `container:` block of its own
`config.yaml` — image, measured digest, code version. It used to be declared
three times: there, in the backend's `tools_config.yaml` (`apptainer.qe`), and in
the runner's `sidecars.yaml`, the last two carrying a mutable `latest` tag where
the pack carries a digest. The backend now reads the pack and **carries the spec**
to `POST /sessions/{id}/sidecars` (`spec:` field); `sidecars.yaml` keeps only the
generic environments — a shell, a Python, a JupyterLab — which belong to nobody in
particular. One consequence worth the trouble: the measured digest was read by no
one and is now verified against the pulled `.sif`.
