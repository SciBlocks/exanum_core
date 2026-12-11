# 3 — The pack model

A **pack** is a specialist agent shipped as *machinery*: prompts, an ontology, a
memory, tools, and — when it wraps a real code — a container declaration. It never
ships a model.

---

## 3.1 System packs vs. added packs

The distinction is **what git tracks**. Packs that follow the commit are the ones
a deployment starts with: they are the platform's own machinery. Everything else
under `packs/` was added afterwards, either by a maintainer or by the platform
itself.

### System packs — tracked, shipped, not user-editable

| pack | role | container | memory |
|---|---|---|---|
| `packs/_template/` | a **symlink** into the pack-kit checkout, where the `.tmpl` sources `pack_kit.scaffold` copies now live. The leading `_` keeps it out of `list_installed()` | — | — |
| `system_packs/conversation/` | **the head agent** — the platform itself, filtered out of the Packs page | — | none: what it knows, it knows by asking |
| `system_packs/methods/` | the method library's index and read tools; three of them wired into the head agent directly | — | empty by design until methods exist |
| `packs/remote_execution/` | the four verbs over `remotemanager`; the only pack marked `surface: privileged` | — (it *drives* containers) | reads DIAMOND's graph, not its own |
| `packs/diamond_catalog/` | the catalogue of DIAMOND container images — the shelf other packs are built from | — | its own graph, holds `oras://` references |

### Added packs — what a deployment or the platform grows

Present in the working tree, untracked:

| pack | role | note |
|---|---|---|
| `packs/quantum_espresso/` | code specialist, memory built from `INPUT_PW.html` | 198 n-ary triplets; container digest measured locally |
| `packs/hpc_infrastructure/` | infrastructure specialist — centres, partitions, nodes | 895 triplets, 767 embeddings, inherited; `binary` mode |
| `packs/paraview/` | visualisation specialist | |

Three ways a pack appears:

```mermaid
flowchart LR
    A["Maintainer<br/>python -m pack_kit.scaffold --web"] --> P["packs/&lt;name&gt;/"]
    B["Packs page<br/>'+' over an available container"] --> P
    C["Head agent<br/>add_pack_for_container(image)"] --> P
    P --> D["./learn.sh<br/>fill the memory from declared sources"]
    P --> E["agent-slapsci --validate<br/>must exit 0"]
```

The third route is gated by the **host**, not by the conversation:
`PACK_KIT_MAY_BUILD_PACKS` is injected per session from
`pack_install._may_install(user, settings)`. A tool that writes into a shared
packs directory must not be governed from inside the conversation that calls it.

What comes out of any of the three **runs**; what it **knows** is still to be
written. The scaffold says so and lists what is left: the ontology's vocabulary,
the first paragraph of `prompts/lead.md` (which becomes the pack's description
everywhere), and the `learn:` text of each source.

---

## 3.2 Anatomy

```
packs/<name>/
  config.yaml            THE user surface — read-only on the memory, no network
  config_admin.yaml      the maintainer surface — web, ingestion, purge
  sources.yaml           what to learn, and the verbatim instruction per source
  learn.sh               SYMLINK into the pack-kit CHECKOUT — never a copy
  serve.sh               SYMLINK — the maintainer UI over the graph
  ontology/schema.ttl    the vocabulary; its shape decides what can be extracted
  prompts/lead.md        first paragraph = the pack's description everywhere
  prompts/curator.md     the maintainer-side agent
  memory/<name>.db       the graph — created by learn.sh, never committed
  tools/                 optional, when the pack ships its own tools
  sandbox/               fallback workdir when no shared workspace is configured
```

**One file per pack.** The `pack:` block sits at the top of `config.yaml`;
agent-slapsci ignores keys it does not know. There is no `pack.yaml` — the
ontology path, the database path and the description already exist as
`MEMORY_ONTOLOGY`, `MEMORY_DB` and the first paragraph of the lead's prompt.
Repeating them would create a second source of truth.

```yaml
pack:
  version: "0.1.0"
  aliases: [qe, quantum-espresso, espresso, pwscf]
  admin_config: config_admin.yaml
  container:
    digest: "sha256:f523a1bb…"      # MEASURED, ours — DIAMOND publishes only `latest`
    registry: "oras://gricad-registry…/quantum-espresso.sif"
    tag: "latest"                    # informational only
    code_version: "7.5"
    ships_pseudopotentials: false    # verified: the image carries none
```

---

## 3.3 Four surfaces, four audiences

| | who | what |
|---|---|---|
| `config.yaml` | **user** | read-only on the memory, no network |
| `config_admin.yaml` | maintainer | web, ingestion, purge — exploration and curation |
| `learn.sh` | maintainer | bulk ingestion, deterministic |
| `python -m pack_kit.serve <pack>` | maintainer | inspect the graph, arbitrate merges, inject |
| the **Packs** page | both | the panels each library declares, under the capabilities the role grants |

`use_pack` loads **only `config.yaml`**. A user's conversation cannot reach the
scraper — structurally, not by policy.

### None of the four needs this platform

Three of those rows are `pack-kit`, which is a **sibling library** and not part
of the server: `learn.sh` and `serve.sh` are symlinks into its checkout, and
`config.yaml` is read by `agent-slapsci` alone. A maintainer with one code, one
directory of notes and a question needs `pack-kit`, `agent-slapsci` and a
checkout of `always-on-memory-slapsci` — no backend, no frontend, no runner.

Two things they will meet, both documented in 07-interfaces:

- **`memory_tools.py` is not packaged.** always-on-memory's wheel ships
  `memory_agent*` only, so the `- file:` of both configs must name a checkout on
  disk. `pack_kit.scaffold` looks for one above the pack and writes what it
  finds; finding none it keeps a guess and says so.
- **The scripts need an interpreter that imports `pack_kit` and `slapsci`.**
  They look for one; `PACK_KIT_PYTHON` names it outright.

The fourth row — the Packs page — is the only one that is the platform's, and it
composes what the packs and their libraries already declare.

---

## 3.4 Connecting a pack: `use_pack`

```mermaid
flowchart TB
    A["use_pack('qe')"] --> B{"already connected?"}
    B -->|yes| Z1["already_connected — delegate directly"]
    B -->|no| C["registry.resolve — name, directory or alias"]
    C -->|miss| Z2["not_found — no agent-bundle registry exists yet"]
    C --> D{"disabled for this user?"}
    D -->|yes| Z3["disabled — say so, answer without it"]
    D -->|no| E{"pack.refusal()"}
    E -->|"declares web/external/shell"| Z4["refused — retrying refuses identically"]
    E -->|clean| F["llm_policy.resolve<br/>user &gt; publisher &gt; pack default"]
    F --> G["compartment = workspace/&lt;pack&gt;/"]
    G --> H["pool.attach_agent(config, workdir, llm overrides)"]
    H --> Z5["connected → delegate_to_&lt;pack&gt; exists from now on"]
```

### The attach-time refusal

`FORBIDDEN_BUILTIN_GROUPS = {web, external, shell, shell_background}` — these four
and no others, because these four are the ones that **leave the sandbox**. Writing
files is not among them: `_validate_path` confines every builtin file tool to the
agent's own compartment, and a pack producing a file the next pack reads is the
whole point of that compartment.

The config is re-read on **every** call, deliberately: the danger is precisely a
config that changed. `use_pack` is called by a **model**, on a file living beside a
workspace the same agent can write into — an agent acting on injected content that
appends `builtin: [web]` and then attaches would have widened its own capabilities
with nobody deciding anything.

The written exception is `surface: privileged`, in the file, visible in a diff.
`packs/remote_execution` declares it. **Known gap:** `Pack.refusal()` reads
`tools.builtin` only, so a pack leaving the sandbox through a `native:` entry
passes unseen — `remote_execution` would attach with or without the declaration.
The declaration is intent; the mechanism is owed.

### Delegation, and what it must survive

- **A delegated agent's history is cleared before every task**, on purpose, so
  unrelated work does not bleed together. Every task must therefore be
  self-contained: what is being worked on, the choices already made and by whom,
  the absolute path of anything produced, and what was already tried.
- **slapsci records only the user input and the final text.** The `tool_result`
  blocks go with the turn — so a delegation's answer used to vanish and the
  assistant appeared to forget mid-conversation. `make_delegate_tool(caller=…)`
  now writes it into the caller's history.
- **Files travel as paths, never as contents.** A delegate's output passes through
  the model's text and can come back altered.

### Compartments

`use_pack` passes `<workspace>/<pack>/` as the agent's `workdir`. Not a private
sandbox: what a pack produces has to be readable by whoever runs it next — the
remote-execution pack, or the user. Not the workspace root either: a pack should
not overwrite another's output, nor the user's own files. Without
`PACK_KIT_WORKSPACE`, the pack keeps its own `sandbox/` and `use_pack` says
plainly that nothing it writes can travel.

---

## 3.5 Which LLM serves a pack

`pack_kit/llm_policy.py`, one function, three ranked sources:

```mermaid
flowchart LR
    U["user's own pin<br/>ollama, llama.cpp, a paid provider"] -->|wins| C["LLMChoice"]
    P["publisher's provides_llm"] -->|"fills a gap"| C
    D["what the pack config declares"] -->|"last resort"| C
```

The ranking is not a preference. **Sovereignty:** using a pack's LLM means
structures, parameters and results leave for its publisher's service, and that
cannot happen by default without being said. **Reproducibility:** the model that
produced a result belongs in its provenance; if it changes because a pack was
updated, the result stops being comparable and nothing signals it.

`LLMChoice.note` is meant to be **shown**, not logged: a substitution nobody sees
is a substitution nobody can question.

---

## 3.6 The container, declared once

```mermaid
flowchart LR
    PC["packs/&lt;name&gt;/config.yaml<br/>container: digest, registry, tag, code_version"]
    CK["pack_kit.containers.container_for<br/>→ ContainerSpec, runtime inferred from the URL scheme"]
    BE["sessions.py::_pack_container_spec<br/>translates to docker-ctrl's schema"]
    DC["docker-ctrl<br/>pull, verify sha256, start instance"]
    PC --> CK --> BE --> DC
    DC -->|"measured digest"| PC
```

It used to be declared three times — in the pack, in the backend's
`tools_config.yaml`, and in the runner's `sidecars.yaml`, the last two carrying a
mutable `latest` tag where the pack carries a digest. `sidecars.yaml` now keeps
only the **generic** environments (alpine, python, jupyterlab, an X11 demo): a
generic container wraps no code, so it has no ontology, no memory and no pack.

One consequence worth the trouble: the measured digest was read by nobody and is
now **verified against the pulled `.sif`**. And the reverse trip closes — when a
pull completes, `sessions.py::_record_measured_digests` writes the measured sha256
back into a pack that has not declared one. It is idempotent, never overwrites a
declaration, and it is a write inside a GET for a stated reason: the alternative
was letting the browser post an image's identity back.

`container: null` is not a lack. `hpc_infrastructure` knows everything about
national machines without running one. The Packs page makes exactly that
distinction visible: **a pack bound to a container launches, the others are
consulted.**

---

## 3.7 Panels — a kit's own interface, composed rather than rewritten

A pack is assembled from libraries, and several of them already ship a UI.
always-on-memory has a complete web UI over the graph. Rewriting it in the SPA
would create a second source of truth and would have to be redone for every
library added afterwards.

```mermaid
sequenceDiagram
    participant FE as Packs.tsx
    participant BE as platform_backend/packs/panels.py
    participant PK as pack_kit.panels
    participant PROV as provider (entry point)
    participant SRV as always-on-memory server

    FE->>BE: GET /packs/{pack}/panels
    BE->>PK: panels_for(pack_dir)
    PK->>PROV: detect(pack_dir) for every installed provider
    PROV-->>PK: PanelSpec{id, label, kind, capabilities}
    BE-->>FE: descriptors + what THIS user is granted
    FE->>BE: POST /packs/{pack}/panels/{id}/open
    BE->>BE: roles → capabilities (READ_ONLY | MAINTAINER)
    BE->>PROV: launch(pack_dir, granted, free_port)
    BE->>SRV: spawn subprocess, poll /capabilities until ready
    BE-->>FE: url + cookie (an iframe cannot set a header)
    FE->>BE: iframe → /packs/{pack}/panels/{id}/app/…  (reverse proxy)
```

Three responsibilities in `platform_backend/packs/panels.py`, and not one more:
**translate a role into capabilities** (the only place that knows who the user
is), **hold the lifecycle** (the provider says *how*, the host decides *when*), and
**proxy** (the panel listens on loopback with no auth and open CORS — the proxy is
its door, and it carries the identity, which is why it cannot be bypassed).

The capability vocabulary is six words — `read`, `ingest`, `curate`, `purge`,
`configure`, `optimize` — duplicated deliberately in `pack_kit/panels.py` rather
than imported, so pack-kit needs no sibling library installed. A **different
capability set is a different server**, not the same server reconfigured: routes
are registered at startup, and that is the whole point.

**The rule not to break when editing `Packs.tsx`:** tabs are rendered from the
backend's descriptors. A kit arriving with an unknown component grows a tab
without a line of TSX changing. The only hard-coded tabs are the ones the platform
adds itself, and they are disabled until the mechanism behind them is decided.

`pack_kit.panels` is for a **library's own** interface. A page the platform serves
over its own routes — Methods — is not a panel, and routing it through the entry
point would add an indirection and nothing else.

---

## 3.8 The memory

One memory per pack: a SQLite store plus an **uninstantiated** ontology that
bounds what can be expressed.

### Filling it — a deterministic pipeline, not an agent

```
fetch (pure Python) → one stateless LLM call PER PAGE → one add_text per page
                      the ontology digest is IN the prompt · "SKIP" for off-topic
```

The agent version was tried first: told to "learn this site" it crawled, read one
file, and wrote a single summary of its own making — **one memory from a 41 KB
page**. The pipeline gives one short call per page with no history, so a hundred
pages cost a hundred small calls instead of one context that fills and forgets.

A pack may supply its own `fetcher:`, which is how change detection by content
hash survives — a page that has not moved is skipped **before any LLM call**.

### `triplet_mode` is per pack, decided by the shape of the domain

| | `binary` | **`nary`** |
|---|---|---|
| domain violations (QE, same page, same model) | 133 / 211 | **0 / 198** |
| subject classes | `Parameter` ×188 — a leaf carrying predicates whose domain it is not | `Prescription` 118, `Assignment` 60, `Pitfall` 20 |
| pivot nodes | 5 for 121 prescription triplets | **47**, of which 21 carry three roles or more |

A pivot then reads
`['appliesToPseudoKind', 'justification', 'multiplierMax', 'multiplierMin', 'onParameter']`
— *"ecutrho is 8 to 12 × ecutwfc **for a PAW**, because …"* — held together in one
node. Under binary extraction the "for a PAW" existed on a different subject, tied
to nothing.

`hpc_infrastructure` stays `binary`: its ontology is entity-shaped (`CPU`,
`ComputeNode`, `Partition`) where facts are naturally pairwise.

### Writing an ontology

`nary_extractor` derives its frames from `rdfs:domain`: a class that is the domain
of at least one property becomes a **pivot** the model may emit as a whole
situation; a class that is never a domain is a **leaf** it merely names. A single
misplaced `rdfs:domain` turns a leaf into a frame.

`system_packs/methods/ontology/schema.ttl` is where two rules stop being remembered:
`mth:Pitfall` is `owl:disjointWith mth:Method`, so a query for a method **cannot**
return a failure; and `mth:decidedBy` / `mth:rule` have `mth:DerivedSlot` as
domain, not `mth:Slot`, so a fixed slot cannot claim an owner.

### Two measurements that do not mean what they look like

- **`dead_letters = 0` is a question, not an answer.** The validator coerces by
  fuzzy match above ~85 %, so zero rejects can equally mean the extractor proposed
  nothing. For contrast, `hpc_infrastructure` holds 75 rejects over 895 triplets —
  that is what a corpus challenging its schema looks like.
- **Verify the shape, not just the count.** 211 triplets looked like success; the
  audit showed 133 domain violations and 5 pivots where 121 were expected.

### `MEMORY_*` is process-global; the modules are not

Two packs in one process would share whichever configuration was imported last —
a QE agent answering from the HPC graph, a pack set to `nary` ingesting in
`binary`. The wrapper captures its configuration **at import**, which is per-pack
because agent-slapsci gives each `native:` entry its own module object.

Corollary: **a native function is registered under its own `__name__`.** Two
`native:` entries exposing `query_memory` do not coexist — the second overwrites
the first, silently. That is why `remote_execution` wires DIAMOND's database and
not its own: what it needs to look up is how a code is invoked inside its
container, and diamond_catalog has already ingested the page that says so. Read
from the graph rather than delegated, for the same reason `list_known_containers`
exists — **a command line that came through a model is a paraphrase, and a
paraphrased command does not run.**
</content>
