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

**The head agent is a pack too** — `packs/conversation/`. The backend composes a
session from three layers: the pack (base), the catalogue (this user's tools),
the deployment (`server_config.yaml` decides the LLM). See
`platform_backend/agent_session.py`.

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
`platform_backend.execution` declares a machine when a sidecar starts and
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
symptom ("no default set") points nowhere near the cause. Every other root in
`Settings` is relative too.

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

## Where things are

```
methods/               the method format — its own package, like provenance/.
                       A method is a first-class object here, not a pack detail:
                       three kinds of slot (given/derived/fixed) as a
                       DISCRIMINATED UNION, so a `derived` slot without an owner
                       and a rule fails to PARSE. Unknown keys forbidden on every
                       model — pydantic ignores them by default, and a `value:`
                       silently dropped from a `given` slot is the worst outcome
                       a hand-edited format has. `template.md` is the reference;
                       `python -m methods <file> --packs-root packs` checks one.
packs/
  _template/            copy this to start a pack; its README is the reference
  conversation/         the head agent
  quantum_espresso/     code specialist — memory built from INPUT_PW.html
  hpc_infrastructure/   infrastructure specialist — memory inherited, already full
  methods/              the method LIBRARY's index. Its ontology is where two
                        rules stop being remembered: `mth:Pitfall` is
                        `owl:disjointWith mth:Method`, so a query for a method
                        CANNOT return a failure; and `mth:decidedBy`/`mth:rule`
                        have `mth:DerivedSlot` as domain, not `mth:Slot`, so a
                        fixed slot cannot claim an owner. Its read tools are
                        wired into packs/conversation TOO — the lookup is the
                        head agent's obligation, not a delegation it must think
                        of, and a delegate's answer would be a paraphrase. The
                        graph is empty: no ingestion until methods exist
  remote_execution/     runs the calculation, local container or HPC. Read its
                        README before touching config.yaml: what is NOT wired is
                        the design
    tools/hpc_remote/   the tools themselves, SHIPPED WITH THE PACK. They used to
                        be installed as `tools-for-agent-hpc` from an untracked
                        directory in the remotemanager checkout — one `git clean`
                        from gone — and were packaged only because the backend
                        imports them too. Both consumers now load them from here:
                        the pack by `file:`, `platform_backend.execution` by path.
                        `tests/check_*.py`, not `test_*.py`: they run their work
                        at import and print a transcript for a human, so pytest
                        collecting them would execute the whole thing
pack-kit/               registry, learn pipeline, maintainer UI, LLM policy
  panels.py             the panel contract + the capability vocabulary
  panels_aom.py         the first provider; entry point `pack_kit.panels`
  containers.py         a pack's container spec, read from its `container:` block
ontologies/             core schemas, UNINSTANTIATED — a design spec, not yet wired
platform-server/        backend (FastAPI) + frontend (React)
agent-runner/           docker-ctrl + gateway-node, the BYOC side
verified_information_apptainer/   measured facts, used as test fixtures
brouillon/              superseded design docs — read, never update
```

Sibling repositories, all editable: `agent-slapsci`, `slapsci`,
`always-on-memory-slapsci`, `tools_for_agent`, `Triplet_extractor_slapsci`,
`Nary_extractor_slapsci`.

## Testing

```bash
uv run python -m pytest -q                              # 359 here
(cd ../agent-slapsci && uv run python -m pytest -q)     # 404 there
(cd platform-server/frontend && npx tsc --noEmit)
uv run agent-slapsci --validate -c packs/<name>/config.yaml   # must exit 0
uv run python -m methods methods/                             # method files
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
| `agent-slapsci` | `AgentPool.attach_agent()`, retained wiring, LLM overrides on pools, CLI overrides reaching pools, delegation memory, `alias` on delegate tools, **`.tool-out` no longer a capped scroller** in `gui/transcript/transcript.css`, **`EventType.USAGE`** (`UsageInfo`, `from_step` keeps LLM_END for its tokens, session totals on the controller, `usage` handled in `transcript.js`), **an interrupted turn is closed in the history** (`_mark_interrupted`) |
| `always-on-memory-slapsci` | import-time config capture, `purge_source`, triplet dedup, `MEMORY_COREFERENCE`, `run_coreference`, **capabilities** (`memory_agent/capabilities.py`, `--capabilities`, `/capabilities`, gated background tasks), `MEMORY_`-prefixed env names accepted by the server, SPA derives its API base from its own URL |
| `tools_for_agent` | `triplet_mode` passed through (it was silently dropped) |
| `slapsci` | `create_tool_from_function` resolves annotations through `get_type_hints` and unwraps `Optional`, so a tool schema stops declaring every parameter a string |

**A pack's container is declared once**, in the `container:` block of its own
`config.yaml` — image, measured digest, code version. It used to be declared
three times: there, in the backend's `tools_config.yaml` (`apptainer.qe`), and in
the runner's `sidecars.yaml`, the last two carrying a mutable `latest` tag where
the pack carries a digest. The backend now reads the pack and **carries the spec**
to `POST /sessions/{id}/sidecars` (`spec:` field); `sidecars.yaml` keeps only the
generic environments — a shell, a Python, a JupyterLab — which belong to nobody in
particular. One consequence worth the trouble: the measured digest was read by no
one and is now verified against the pulled `.sif`.
