# 2 — The real architecture

Everything below is read from the source tree. Paths are relative to the
repository root.

---

## 2.1 The three layers, and the one coupling rule

```mermaid
flowchart TB
    I["INTENTION<br/>'Is this electrolyte stable up to 800 K, and where do I run it?'"]

    subgraph AG["AGENTS — ephemeral: the turn, the delegation, the reasoning"]
        HEAD["head agent<br/>system_packs/conversation"]
        SPEC["specialist packs<br/>connected as the talk needs them"]
        HEAD <-->|"delegate_to_*"| SPEC
    end

    subgraph EX["EXECUTION — boring and robust"]
        AP["Apptainer / Docker locally"]
        RM["remotemanager → SLURM/PBS"]
    end

    subgraph MP["MEMORY &amp; PROOF — durable and correctable"]
        MEM["one ontological memory per pack"]
        PROV["provenance + object store"]
        CAPS["capsules, methods"]
    end

    I --> AG
    AG -->|"the four verbs"| EX
    AG -->|"writes / reads back"| MP
    EX --> MP
```

**The coupling rule.** The agent layer never talks to SLURM. It talks to four
verbs — `submit`, `poll`, `fetch`, `cancel` — implemented today by
`packs/remote_execution/tools/hpc_remote/hpc_remote.py` over `remotemanager`.

**What goes through the graph, and what does not.** A triplestore is not a
message bus: no useful transactionality, no notification, no backpressure. Agents
coordinating by SPARQL polling is an N² storm.

| through the graph | direct call |
|---|---|
| what outlives the session: methods, results, provenance, justified decisions, human corrections | the control flow of a turn: who calls whom, with what prompt |

---

## 2.2 Process map

```mermaid
flowchart LR
    subgraph BROWSER["Browser"]
        SPA["React + Vite SPA<br/>:5173"]
    end

    subgraph CENTRAL["Central server — advise, compose, record"]
        BE["platform_backend<br/>FastAPI :8000"]
        PAN["panel processes<br/>always-on-memory, loopback, ephemeral port"]
        BE -->|"spawn + reverse proxy"| PAN
    end

    subgraph USERSIDE["User machine — BYOC: compute and credentials"]
        GW["gateway-node<br/>Node + ws + node-pty :9000"]
        DC["docker-ctrl<br/>FastAPI + docker-py :9001"]
        SH["shell container"]
        SC["sidecars: alpine, python, jupyterlab,<br/>pack containers — QE, ParaView…"]
        WS[("/workspace/&lt;user&gt;<br/>identity bind, shared by all")]
        DC --> SH
        DC --> SC
        SH --- WS
        SC --- WS
    end

    LLM["LLM providers<br/>anthropic / openai / ollama / cea_mistral<br/>or slapsci-server :8001"]

    SPA -->|"HTTPS /api/*"| BE
    SPA -->|"WebSocket PTY /pty/*"| GW
    SPA -->|"iframe /web/*"| GW
    BE -->|"REST"| DC
    GW -->|"resolve PTY target"| DC
    BE -->|"agent turns"| LLM
    BE -.->|"reads jobs.json, machines.yaml"| DC
```

At the MVP, "central server" and "user machine" are the same host. The split is
in the code, not yet in the deployment.

| process | source | port | role |
|---|---|---|---|
| frontend | `platform-server/frontend/` | 5173 (dev) | the SPA: Chat, Packs, Methods, Terminal, Workspace |
| backend | `platform-server/backend/src/platform_backend/` | 8000 | auth, chat/agents, packs, methods, capsules, provenance, proxying panels |
| gateway-node | `agent-runner/gateway-node/src/server.ts` | 9000 | PTY over WebSocket, `/web/*` reverse proxy for containerised UIs |
| docker-ctrl | `agent-runner/docker-ctrl/src/docker_ctrl/` | 9001 | sessions, sidecars, images, workspace API — Docker **and** Apptainer |
| panels | spawned by `platform_backend/packs/panels.py` | ephemeral, loopback | one always-on-memory server per (user, pack, panel), capability-gated |
| slapsci-server | sibling repo, optional | 8001 | OpenAI-compatible LLM proxy, only for deployments that want it |

Start everything with `./scripts/dev.sh` — never a bare `uv sync`; see §2.8.

---

## 2.3 Repository map

```
platform-server/
  backend/src/platform_backend/    the central server
  frontend/src/                    the SPA
agent-runner/
  docker-ctrl/                     container lifecycle, both runtimes
  gateway-node/                    PTY + web proxy
packs/                             the packs themselves (see 03-packs.md).
                                   `_template/` is a SYMLINK into pack-kit
tests/                             what this repo ships: the packs' own content
methods/src/methods/               the method FORMAT — its own package
method_library/                    the LIBRARY — the method files
provenance/src/provenance/         record schema, object store, capsule, replay
ontologies/                        core schemas, uninstantiated
container-image/                   the user "shell" container
infra/                             Keycloak compose, dev compose
verified_information_apptainer/    measured facts, used as test fixtures
```

Sibling repositories, all editable installs, all required:

| repo | what ExaNum uses from it |
|---|---|
| `agent-slapsci` | agent/pool/session layer: `SessionController`, `AgentPool.attach_agent`, event protocol, transcript renderer, `--validate` |
| `slapsci` | provider abstraction, `ConversationHistory`, `create_tool_from_function` |
| `always-on-memory-slapsci` | the ontological memory: ingest / consolidate / query, the graph UI, capabilities |
| `tools_for_agent` | domain tool suites (materials, HPC scrapers) |
| `remotemanager` | transports, `URL`, script generation for HPC |
| `Triplet_extractor_slapsci`, `Nary_extractor_slapsci` | the two extraction modes behind `triplet_mode` |
| `pack-kit` | **all the pack machinery** — registry, scaffold, learn pipeline, maintainer UI, panel contract, LLM policy, `use_pack` |

`pack-kit` was a directory of this repository until it became a sibling of its
own. The reason is the one the pack model is built on: machinery travels, and
needing a FastAPI backend checked out to fill a knowledge graph made a pack
unmaintainable anywhere else. Nothing about the platform changed — the backend
imports `pack_kit` in six modules exactly as before — but a maintainer with one
code and one directory of notes now installs one library instead of a stack.

---

## 2.4 How a session is composed

The head agent is **a pack like any other** — `system_packs/conversation/` — versioned,
editable, and checkable with `agent-slapsci --validate`. The backend composes a
session from three layers, in order of specificity
(`platform_backend/conversation/agent_session.py::build_agent_config`):

```mermaid
flowchart TB
    L1["1 — THE PACK<br/>system_packs/conversation/config.yaml<br/>prompt, builtin tools, options, pool"]
    L2["2 — THE CATALOGUE<br/>tools_config.yaml filtered by role<br/>+ this user's preferences and API keys"]
    L3["3 — THE DEPLOYMENT<br/>server_config.yaml → provider/model<br/>+ per-session paths: workspace, packs root"]
    OUT["preferences_store/&lt;user&gt;/agent/agent.yaml<br/>a real agent-slapsci config on disk"]
    L1 --> OUT
    L2 --> OUT
    L3 --> OUT
    OUT --> CTRL["ControllerManager.open → SessionController<br/>keyed '&lt;user&gt;:&lt;session&gt;'"]
```

Three rules fall out of this, and each was paid for:

- **Tool names must be unique.** The catalogue's `workspace.coding` exposes
  `read_file`, `write_file`, `search_files` — the same names as agent-slapsci's
  builtin `files` and `search` groups, and a provider refuses the whole call with
  *"Tool names must be unique"*. The builtin wins; the catalogue function is
  dropped and reported to the client in `tools_skipped`.
- **Per-user tool aliases are gone.** A catalogue entry with `expose_as` cannot be
  expressed as a `native:` block. Those entries are skipped, with the reason —
  packs supersede them, since a memory reached through `delegate_to_hpc_infrastructure`
  is already named.
- **`{here}` is resolved against the pack's own directory** before the generated
  config is written elsewhere.

A **pool of one**, deliberately: `use_pack` calls `AgentPool.attach_agent()`, and
a bare `Agent` has no such method. The head agent starts alone and gains company.

---

## 2.5 The life of a turn

```mermaid
sequenceDiagram
    participant U as Browser
    participant BE as backend /chat/stream
    participant SC as SessionController
    participant AG as head agent
    participant PK as pack_kit.tools
    participant SP as specialist pack
    participant HR as hpc_remote
    participant PV as provenance

    U->>BE: POST /chat/stream {session_id, message}
    BE->>BE: load catalogue, prefs, secrets → build agent.yaml
    BE->>PV: known_handles() — snapshot BEFORE the turn
    BE->>SC: send(message) inside pool_context(runner)
    SC->>AG: run turn
    AG->>PK: use_pack("quantum_espresso")
    PK->>PK: resolve pack, refusal(), llm_policy, compartment
    PK->>SC: pool.attach_agent(...) → delegate_to_quantum_espresso
    AG->>SP: delegate task (self-contained — history cleared)
    SP-->>AG: answer + absolute PATH of what it wrote
    AG->>HR: hpc_submit(...)
    HR-->>AG: handle, run directory
    SC-->>BE: events: assistant_text, tool_call, tool_result, usage, turn_ended
    BE-->>U: SSE frames, pass-through, native names
    BE->>PV: records_for_new_jobs(before) + ToolCall/LLMCall + object store
    BE-->>U: {"type":"done","run_id":"..."}
```

Points that are easy to get wrong and are load-bearing:

- **`pool_context` must be active when `send()` creates its task.** asyncio copies
  the context at task creation, so the binding survives after the block exits.
  Without it `use_pack` cannot find its pool.
- **Events travel raw.** No translation layer: `public/transcript/` is copied
  verbatim from `agent_slapsci/gui/transcript`, and the desktop GUI renders from
  the same source. A rename here would fork a shared asset in order to un-translate it.
- **Stop is a server call.** `POST /chat/cancel` → `controller.cancel()`. Aborting
  the fetch only drops the SSE reader; the turn is an `asyncio.Task` on the
  controller and would keep spending tokens. Cancelling also releases a pending
  approval or menu, and an interrupted turn is **closed in the model history**, so
  the roles keep alternating and the agent knows which tools already ran.
- **Which jobs belong to a turn is a set difference over handles** taken before it
  starts — no timestamps, no name matching.

---

## 2.6 Where a calculation becomes possible

The list of run targets is written by the **host**, at mount time
(`platform_backend/execution/machines.py`). `hpc_add_machine` is deliberately absent from
`packs/remote_execution`, so if the host does not write `machines.yaml`, nobody
does — and the agent correctly answers "no default set".

```mermaid
sequenceDiagram
    participant UI as Packs / Terminal tab
    participant BE as backend /sessions/{id}/sidecars
    participant DC as docker-ctrl
    participant EX as platform_backend.execution.machines
    participant HR as hpc_remote

    UI->>BE: POST {name, pack?}
    BE->>BE: pack_kit.containers.container_for(pack) → spec + measured digest
    BE->>DC: POST /sessions/{id}/sidecars {spec}
    DC-->>BE: handle (status "pulling" for apptainer)
    BE->>EX: register(entry, workspace_root/user)
    EX->>HR: hpc_add_machine(name, exec_prefix, workdir, make_default=True)
    Note over EX,HR: exec_prefix = "apptainer exec instance://X bash -c"<br/>or "docker exec NAME bash -c"
    UI->>BE: GET /sidecars (poll) → "running", sif_sha256 measured
    BE->>BE: record_measured_digest into the pack
```

Registration happens on the **POST**, not on the listing poll: the poll is not
guaranteed to have run before the next turn. An apptainer sidecar is still
`pulling` at that moment and has no live instance, but its instance *name* is
already fixed — so the declaration is right and an early command fails honestly.

---

## 2.7 Stores

Every store is a directory of plain files. There is no database in the backend.

| store | default | per user | what it holds |
|---|---|---|---|
| `provenance_store/` | `./provenance_store` | yes | one YAML per turn: intent, LLM calls with tokens, tool calls, remote executions |
| `object_store/` | `./object_store` | yes | the **bytes** the digests name — prompts, replies, tool args/results, jobscripts |
| `capsule_store/` | `./capsule_store` | yes | one directory per frozen run: manifest, `replay/`, `results/`, `CITATION.cff` |
| `method_library/` | `<packs_root>/../method_library` | **no** | the methods themselves; sharing is the point, `owner/name` keeps them apart |
| `preferences_store/` | `./preferences_store` | yes | enabled tools/functions, generated `agent.yaml`, `distiller.yaml` |
| `secrets_store/` | `./secrets_store` | yes | API keys, mode 0600, never re-served in clear |
| `audit_store/` | `./audit_store` | yes | append-only record of tool activations |
| workspace | `./.dev/workspace/<user>` | yes | **the neutral ground** — bind-mounted into every container at its own path |
| packs | `./packs` | no | installed packs |

`methods_root` **derives from `packs_root`** rather than defaulting on its own:
the packs read the library too, through `METHODS_ROOT: "{here}/../../method_library"`.
Left independent and relative, the backend published into
`platform-server/backend/method_library/` while every agent read the one at the
repository root — two libraries, and `find_method` could not see what the review
screen had just written.

---

## 2.8 Running it

```bash
./scripts/dev-install.sh     # ALWAYS this, never a bare `uv sync`
./scripts/dev.sh             # :5173 front, :8000 back, :9000/:9001 runner
```

`uv sync` alone breaks the environment. Four l_sim packages are installed with
`--no-deps` and a plain sync removes them; the backend then fails on
`ModuleNotFoundError: agent_slapsci`. The reason for `--no-deps`:
`agent-slapsci`, `always-on-memory` and the extractors pin `slapsci` to a **git
URL** in their own `pyproject.toml`, and uv reads the sources of path dependencies
too — declaring them normally fails with `conflicting URLs for package slapsci`.

### Verification suite

```bash
uv run python -m pytest -q                                    # 455 here, all passing
(cd ../agent-slapsci && uv run python -m pytest -q)            # ~421 there
(cd platform-server/frontend && npx tsc --noEmit)
uv run agent-slapsci --validate -c packs/<name>/config.yaml    # must exit 0
uv run python -m methods method_library/ --packs-root packs    # method files
uv run python -m provenance.replay <capsule>                   # empty $HOME
```

Tests mock **the controller**, not the LLM (`tests/_fake_agent.py`): what is worth
testing here is the bridge, not slapsci.

---

## 2.9 Cross-cutting invariants

These hold across components, and breaking any one of them produces a failure far
from its cause.

**Never bind a directory under a different name.** docker-ctrl mounts the
workspace at its own path (`--bind <dir>:<dir>`). A renaming bind gives one
directory two names, and anything crossing the container boundary then has to know
which one it holds — remotemanager `mkdir -p`s *through* the container and then
rsyncs to **the same string** on the host, because rsync cannot address a
container.

**A `✅` means the tool returned.** Tools report failure as ordinary text
(`[ERROR]`, `[DENIED]`, `[SECURITY]`) and exit 0 regardless. Measure the effect,
not the exit code.

**Agent-facing tools are not pipeline APIs.** `fetch_url` spills past ~30 000
characters and returns a preview plus a path. Anything consuming it
programmatically must go one layer down (`pack_kit.learn._fetch_text`,
`hpc_remote._load_jobs`).

**A capability that only hides a button is decoration.** Panels are gated at
**route registration**: a read-only memory server has no `/clear` to call.

**A declared constraint that is never handed to the call is decoration too.**
`output_schema:` used to bind only the delegation path; `Agent.run()` sent turns
without it, so the distiller answered with a YAML document of its own invention.
Fixed upstream in agent-slapsci.

**Machinery belongs in its own session.** The capitalisation gesture runs on its
own controller key (`<session>:capitalise`), fed the session rebuilt from
provenance — not injected into the user's conversation, where it would read as a
wall of directives the user appeared to have typed and be re-sent to the model on
every later turn.
</content>
