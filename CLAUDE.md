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

**Never fork `public/transcript/`.** Those three files are copied verbatim from
`agent_slapsci/gui/transcript` and the desktop GUI renders from the same source.
The file was written to be embedded: a browser calls
`window.transcript.setHost(obj)` and needs no modification. Events therefore
travel **raw** — native names, no translation layer.

---

## Where things are

```
packs/
  _template/            copy this to start a pack; its README is the reference
  conversation/         the head agent
  quantum_espresso/     code specialist — memory built from INPUT_PW.html
  hpc_infrastructure/   infrastructure specialist — memory inherited, already full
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
uv run python -m pytest -q                              # 124 here
(cd ../agent-slapsci && uv run python -m pytest -q)     # 404 there
(cd platform-server/frontend && npx tsc --noEmit)
uv run agent-slapsci --validate -c packs/<name>/config.yaml   # must exit 0
```

Tests mock **the controller**, not the LLM (`tests/_fake_agent.py`): what is
worth testing here is the bridge, not slapsci. Never declare an agent system
finished before `--validate` exits 0.

## Changes outside this repository

Not visible in a diff of this repo, and nothing is committed anywhere:

| repository | change |
|---|---|
| `agent-slapsci` | `AgentPool.attach_agent()`, retained wiring, LLM overrides on pools, CLI overrides reaching pools, delegation memory, `alias` on delegate tools |
| `always-on-memory-slapsci` | import-time config capture, `purge_source`, triplet dedup, `MEMORY_COREFERENCE`, `run_coreference`, **capabilities** (`memory_agent/capabilities.py`, `--capabilities`, `/capabilities`, gated background tasks), `MEMORY_`-prefixed env names accepted by the server, SPA derives its API base from its own URL |
| `tools_for_agent` | `triplet_mode` passed through (it was silently dropped) |

**A pack's container is declared once**, in the `container:` block of its own
`config.yaml` — image, measured digest, code version. It used to be declared
three times: there, in the backend's `tools_config.yaml` (`apptainer.qe`), and in
the runner's `sidecars.yaml`, the last two carrying a mutable `latest` tag where
the pack carries a digest. The backend now reads the pack and **carries the spec**
to `POST /sessions/{id}/sidecars` (`spec:` field); `sidecars.yaml` keeps only the
generic environments — a shell, a Python, a JupyterLab — which belong to nobody in
particular. One consequence worth the trouble: the measured digest was read by no
one and is now verified against the pulled `.sif`.
