# 8 — What is built, what is owed, what was rejected

Three lists, kept apart on purpose. A roadmap that mixes them is a roadmap nobody
can plan against.

---

## 1. Built and verified

| | |
|---|---|
| **head agent on agent-slapsci** | pool of one, composed from its pack; ~800 lines of hand-rolled tool loop deleted |
| **`use_pack` / `attach_agent`** | a pack connects mid-conversation, one door, namespaced internals |
| **the attach-time invariant** | `use_pack` refuses a pack declaring `web`/`external`/`shell`/`shell_background`, with a written `surface: privileged` exception |
| **packs** | `quantum_espresso` (198 n-ary triplets from `INPUT_PW.html`), `hpc_infrastructure` (895 triplets, 767 embeddings), `diamond_catalog`, `paraview`, `methods`, `remote_execution`, `conversation` |
| **`remote_execution`** | the four verbs over `remotemanager`; 8 of 18 tools wired, the seven that would let an agent pick its own machine deliberately left out |
| **apptainer sidecars are running instances** | `apptainer instance start`, joined by `instance://` for terminals. Measured end to end against apptainer 1.5.2: a job reports `RUNNING` after the call that started it returned, then `DONE` — which a one-shot `exec` could not do |
| **the identity bind** | `--bind <dir>:<dir>` on both runtimes. Verified: the host reads what the container wrote, at the same path, and `hpc_fetch` retrieves it |
| **mounting a container declares a run target** | start → it becomes the default machine; stop → the machine goes with it. `hpc_check_machine` goes from "no default set" to a reachable container and back |
| **the learning pipeline** | deterministic, per page, with chunking and pack-supplied fetchers |
| **the maintainer UI** | always-on-memory's own — 25 routes, graph, dead letters, pending merges |
| **the transcript renderer** | agent-slapsci's, ported verbatim: 1 270 lines shared with the desktop GUI |
| **capabilities** | six words, gating at **route registration** and on background tasks; 41 routes full, 14 read-only, verified over HTTP |
| **the panel contract** | `pack_kit.panels` + entry points; two consumers of one launch definition |
| **the packs page** | tabs rendered from the backend's descriptors, never written in the TSX |
| **the container, deduplicated** | one declaration in the pack, spec carried to the runner, measured digest verified against the pulled `.sif` and written back |
| **Stop** | `POST /chat/cancel` → `controller.cancel()`; an interrupted turn is closed in the model's history |
| **the token counter** | `EventType.USAGE` per round trip, input and output kept apart, attributed to the model that produced it; absent, not zero, when a provider reports nothing |
| **the object store** | content-addressed on the digest format `chat.py` was already writing, so older records resolve unchanged; a prompt, a reply, a tool's arguments and its result resolve **back to their bytes through the real endpoints** |
| **the run record** | `remote_executions`, read from `hpc_remote`'s own `jobs.json` and never from the tool's prose; a set difference over handles says which jobs a turn started; the **jobscript** is kept so `script_hash` resolves to what ran |
| **the capsule** | written, assembled, and **replayed in a directory that never existed**, same result. `external_references` reports the `.UPF` a deck names and the capsule lacks, with no QE knowledge anywhere |
| **the acceptance** | `python -m provenance.replay <capsule>` — empty `$HOME`, environment from an allowlist, results **re-hashed against the manifest**. Measured: the job reaching into `$HOME` exits 0 and is caught only by `differ: energy.out` |
| **the method format** | slots as a discriminated union, unknown keys refused everywhere, errors kept apart from warnings, `refusal()` on `requires:` through the same check as `use_pack` |
| **`system_packs/methods`** | the library's index; `find_method`/`read_method`/`list_methods` wired into `system_packs/conversation` so the lookup is an obligation, not a delegation to think of |
| **the promotion gesture** | distiller with `output_schema:` and no tools, review screen as a form, capsule attached by the platform, validator stamped from the session |
| **instantiation** | `plan` + `instantiate`; a witness offered only while the givens have not moved; how each value was resolved travels into the capsule. **A method with no `derived` slot runs with no model anywhere** — measured |
| **the Methods page** | library and frozen runs, with a **Rejouer** button per capsule showing the per-result comparison |
| **tests** | **455 here, all passing**; ~421 in `agent-slapsci`; frontend typecheck clean |

---

## 2. The immediate queue

In order, from the working plan. Stages 0 and 1 have landed.

### 2.1 ✅ Stage 0 — a method may not name files it does not carry

Publishing without a capsule kept the draft's digests and copied no bytes, so the
library could hold a method whose **first instantiation fails on a missing file** —
far from here, in front of somebody trying to compute. `promote()` now refuses, and
`Selection` falls back to the draft's own staging when there is no capsule.

### 2.2 ✅ Stage 1 — the review screen is a form

The screen degraded to a raw YAML textarea exactly when it was needed, and showed
nothing of what the distiller **chose**. It now lists the selected runs first, one
card per slot, problems anchored to their field, and a non-parsing draft keeps the
editor instead of blanking.

### 2.3 Stage 2 — the step becomes the unit

The first real method this repository produced — a Simpson integration to a stated
tolerance — is **two runs**: a convergence sweep that fixes the interval count, then
the integration. The platform recorded both correctly and **cannot express them**.

Three walls, one root:

- `Run.files` is a **flat** map, so a method cannot say which file belongs to which
  step;
- a capsule freezes **one** job, so `reference.capsule` can never furnish two steps;
- `instantiate` **refuses** two steps in two containers with a 501.

The root is that steps share one run directory, so the link between them is the
filesystem and is written nowhere.

```yaml
steps:
  - name: scf
    outputs: [pw.out, "{prefix}.save/"]
  - name: nscf
    needs:
      - from: scf
        take: ["{prefix}.save/", "*.xml"]     # directories and globs, rendered like any template
        bind: {n_intervals: n_intervals.txt}  # a FILE'S CONTENT into a SLOT
```

Two decisions to keep:

- **An edge moves paths, not filenames, and may bind a value.** A QE run's coupling
  is a `.save` directory whose name follows a slot, and its size is gigabytes — so
  the sequencer streams it through rsync and never reads bytes into the backend
  process. `bind` is the case Simpson hides: a later step needs a **value** an
  earlier one computed, and it adds a fourth warrant beside
  `typed`/`carried`/`witness`/`pack:<name>` — **`step:<name>`**.
- **`outputs` is a declaration, not a closed list.** A code invents files nobody
  taught the platform about, so a `take` naming something no earlier step declared
  is a **warning**, never an error — the opposite would make every real method fail
  to publish.

`Run.files` is **removed, not deprecated**: unknown keys are forbidden everywhere in
this format on purpose, so an old file becomes a `broken` entry in the library
listing with its reason. A migration shim would be more code than the library is
worth today.

### 2.4 Stage 3 — the sequencer

A **resumable state machine per step**. Not a DAG engine: a list with declared
edges, no conditionals, no loops, no fan-out.

```mermaid
stateDiagram-v2
    [*] --> waiting
    waiting --> staged: edges resolved, files rendered
    staged --> submitted: hpc_submit
    submitted --> finished: hpc_status
    finished --> fetched: hpc_fetch
    fetched --> done: capsule per step
    waiting --> failed
    staged --> failed
    submitted --> failed
    done --> [*]
```

- persisted as one JSON per workflow run under a new `workflow_runs/` root, so a
  backend restart **resumes** instead of losing the thread;
- driven by one asyncio task in `main._lifespan` — the only background machinery
  this backend would own. docker-ctrl's `_launch_pull_thread` is the precedent for
  the failure rule: **a step whose staging fails is marked `failed`, never left
  looking pending**;
- transport per edge: `hpc_fetch` to the host, then the next step's upload. Same
  machine and container → the edge is a **no-op** and the directory is reused;
- **consecutive steps on the same machine and container are submitted as one job**.
  Not an optimisation to add later: three QE steps queued separately on a national
  centre wait three times;
- the machine is resolved **per step, as a request parameter** (`machines: {step: machine}`),
  never as a slot. Ten slots for a ten-step workflow would be a method that cannot
  be composed. **The container stays in the method; the machine never enters it.**

---

## 3. Designed and owed

### 3.1 The shared results memory

> *So the head agent knows a value need not be recomputed, because it already exists.*

**This is the single highest-leverage item left, and nothing implements it today.**

#### What is missing, precisely

The platform already knows how a thing was computed (`find_method`), and it holds
every run that computed one (`capsule_store/`, `provenance_store/`). What it has no
index for is the **question → value** direction. Ask twice for the atomisation
energy of N₂ with the same method, the same container and the same givens, and the
platform submits twice. Worse: a second *user*, on the same deployment, has no way
of knowing the first one already paid for it.

The pieces all exist. What is missing is the ledger that joins them and the
obligatory lookup that reads it.

#### The keying problem is the whole design

A result is reusable **only if the entire determination is identical**. Reusing a
number because the question sounded the same is the **witness trap one level up**,
and it is the exact failure this platform exists to prevent: a plausible number,
wrong, that does not crash.

So the key is a **fingerprint**, not a question:

```
result_key = sha256(
    method_id @ method_version
  + every resolved slot value, sorted, with its unit
  + container image + measured digest + code_version
  + the schema version of this ledger
)
```

Three notes on that list, each of which is a decision:

- **every** slot, `fixed` and `derived` included — a `fixed` slot moving is a new
  method version, but a `derived` one re-decided differently is the same version
  with a different determination, and the two must not collide;
- **the measured digest, never the tag.** Two runs six months apart under `latest`
  are not comparable, which is the rule the whole pack model is built on;
- **the unit is part of the value**, declared when the slot was opened. Checking
  afterwards means relying on someone noticing a plausible number, and the
  Ry/Hartree factor of two catches nobody.

#### The shape

```
results_store/                      SHARED, not per user — like method_library,
  <fingerprint>.yaml                and for the same reason: reuse is the point
```

```yaml
schema_version: "0.1.0"
fingerprint: "sha256:…"
method: devuser/atomisation_energy_qe@0.3.0
container: {image: "oras://…/quantum-espresso.sif", digest: "sha256:f523…", code_version: "7.5"}
inputs:                        # every slot, with HOW it was resolved
  system:   {value: N2,   how: typed}
  ecutwfc:  {value: 80,   unit: Ry, how: "pack:quantum_espresso",
             because: "8–12× for this NC pseudopotential"}
  nspin:    {value: 2,    how: carried}
outputs:
  atomisation_energy: {value: 9.79, unit: eV}
warrant: derived               # derived | observed | asserted — §5 of 01-philosophy
capsule: capsule-9f2a41c0b7de  # THE evidence: bytes, jobscript, replayable
run_id: 8ada0943-…             # the provenance record
user_id: devuser               # who paid for it
created_at: 2026-08-10T…
validated_by: null             # set only when a human signed for it
superseded_by: null            # a correction never deletes; it supersedes
```

#### The two gestures

```mermaid
flowchart LR
    subgraph WRITE["written by the PLATFORM, never by a tool"]
        C["capsule built"] --> I["instantiation record:<br/>slots + how + container"]
        I --> K["fingerprint"]
        K --> L["results_store/&lt;fingerprint&gt;.yaml"]
    end
    subgraph READ["read by the HEAD AGENT, obligatorily"]
        Q["a question that would compute something"] --> FM["find_method"]
        FM --> P["plan → resolve every slot"]
        P --> FR["find_result(fingerprint)"]
        FR -->|hit| SHOW["show the value, its warrant, its capsule,<br/>and OFFER to recompute"]
        FR -->|miss| RUN["submit"]
    end
```

**Write.** At capsule-build time and nowhere else — the capsule already holds the
container reference, the manifest and the run directory, and `find_instantiation`
already reads how each slot was resolved. The same rule as methods applies: **the
write is not a tool.** A `store_result` in a model's hands puts one call between an
accident and a number with authority.

**Read.** A `find_result` tool wired into `system_packs/conversation` alongside
`find_method` — same reasoning, twice over:

- **discovery**: the user's question contains no word that says "this may already
  exist", so nothing will remind the agent. It must be an obligation, like the
  method lookup;
- **no paraphrase**: the value comes back verbatim with its unit, its warrant and
  its capsule id. A number that travelled through a delegate's prose is a number
  nobody should cite.

The lookup happens **after `plan`**, not before — the fingerprint cannot be built
until every slot is resolved. That ordering is what makes the reuse safe: a hit
means *this exact determination has been carried out*, not *something like it*.

#### Four rules that keep it honest

1. **A hit is offered, never substituted silently.** The agent says: *"this was
   computed on 2026-06-12 by devuser, warrant `derived`, capsule
   `capsule-9f2a…` — reuse it, or recompute?"* A value that appears without the
   user knowing it is cached is a value they will read as fresh.
2. **A new container digest invalidates.** Same rule as method validation being tied
   to a pack version: unpleasant and correct, because the code changed.
3. **A miss must be cheap and silent.** An empty ledger is the normal state at
   first, exactly like the method library.
4. **Corrections supersede, they do not delete.** `superseded_by` is what lets a
   human correction survive — and it is the same mechanism `authorityRank` /
   `supersedes` owes at the ontology level (§3.2 below). Building the results
   ledger without it would create a second place where corrections are lost.

#### Why it is worth doing now

It is the first feature that makes the platform's cost **decrease with use**, and
it does so on evidence already being written. It also turns the capsule store from
an archive into an index — today a capsule is only ever read by whoever knows its
id.

#### What it is not

Not a cache keyed on a natural-language question. Not a memoisation of tool calls.
Not a way to skip validation: a reused value carries the warrant of the run that
produced it, no more.

### 3.2 `derived` / `asserted`, `authorityRank`, `supersedes`

**The largest gap in the memory layer.** The mechanisms that make a human
correction survive the next consolidation. The schemas exist in `ontologies/core/`;
nothing consumes them yet. `Philosophie.md` named the problem in April without the
mechanism: *"les mémoires vieillissent"*.

### 3.3 The contract

A YAML of **slots** negotiated with the user *before* anything runs, filled by the
agents, checked before insertion. Four invariants: the unit is declared when the
slot is opened; `unserved` is a legitimate outcome with its reason; the contract
lives in the graph from validation 1 with its slots empty; **the shape of a contract
is itself a method** — so the second molecule renegotiates nothing.

```
negotiate the slots ── VALIDATION 1 ── agents fill them ── VALIDATION 2 ── insert
   (conversation)        cost = 0                          cost = 0        (graph)
                    "is this what we want?"          "is it coherent?"
```

The human is present exactly where cost is nil and leverage is maximal, and absent
in between. Designed, **not built**.

### 3.4 Everything else, in rough order of leverage

| item | why it matters |
|---|---|
| **ingesting method files into the graph** | `query_memory` on `system_packs/methods` answers nothing today. Deliberate until methods exist; it needs one source id per file with `purge_source` before each re-read |
| **replay inside a container** | every replay runs the jobscript directly, so the recorded image is never exercised — a mutable tag or a missing archive would not show. `REPLAY_TIMEOUT` also says where this stops: a real calculation exceeds it, and the acceptance then belongs in a job |
| **`refusal()` blind to native modules** | `remote_execution` declares `surface: privileged` in writing and would attach identically without it. Until the check looks at sensitive native modules, "a conversation cannot reach the scraper" is structural for builtins and **declarative** for natives |
| **`hpc_remote` state is per deployment, not per user** | the fix is `_state_dir()` falling back to `<_root>/.hpc_remote/`, `_root` being already bound per agent; it needs `_root` added to the five tools that lack it |
| **the BYOC split for the HPC side** | the head agent runs server-side, so an `ssh` would want the user's key on the server. The honest home for `hpc_remote` is docker-ctrl — and the four verbs are the seam that lets it move |
| **the local/HPC control** | half landed: mounting declares a machine. What is missing is the *choice* — an HPC profile nobody writes, and a control to pick between targets |
| **approvals on** | implemented and off; it must land together with the frontend that answers it, or every write hangs |
| **a session bound to what it granted** | `refusal()` says whether a method's packs are attachable at all, not whether *this* conversation may attach them |
| **`code_artifact_hash`** | in the schema, written by nobody. Then the method fingerprint |
| **`ontologies/container.ttl`** | `observations.ttl` already writes against `cnt:` with no schema defining it. Registry paths belong there, not in a calculation ontology |
| **one memory wrapper, not two** | patched in both directions; the next feature added to one side re-opens the gap |
| **semantic routing** | each pack holds node embeddings; routing on similarity rather than aliases would let *"where do I run this"* find the HPC pack without the word |
| **`purge_source` for differential re-learning** | present, not yet used |
| **RO-Crate at submission** | `CITATION.cff` is written per capsule; the projection is not |

### 3.5 Interface items already noted

From the working to-do list, small and worth clearing:

- the pack-creation form should close on submit, and take the shape of the packs;
- a spinner in the chat while the agent works, and a **clear** button;
- connect a Python container automatically at startup;
- **distinguish system packs from user packs in the web UI** — system packs
  (`conversation`, `methods`, `remote_execution`, `diamond_catalog`) are the
  platform's own machinery and must not be editable from the browser;
- token-level streaming, if the provider path allows it;
- LaTeX rendering in the transcript — a derivation with `$$…$$` currently reads as
  source;
- *"shown: 4000 of 4031 characters — show all"* shows nothing more;
- closing the Capitaliser window must stop the distiller;
- an error remains on step 2 of the capitalisation dialog.

---

## 4. Tried and rejected, with the reason

| | why not |
|---|---|
| an agent that ingests documentation | one memory from a 41 KB page |
| a bespoke chat renderer | dropped thinking, approvals, choices, and the per-agent thread |
| a translation layer over the event names | would fork a shared asset in order to un-translate it |
| a second manifest per pack | three values already had a home |
| routing the head agent through slapsci-server by default | its OpenAI path routes to the Responses API, which rejects the `max_tokens` slapsci sends |
| generating the head agent's config from code | its prompt and options belong in a versioned, validatable file |
| `propose_method` as a typed tool | flat schemas: told a field was "an object", the model invented a different wrong shape each time |
| fan-out, conditionals and loops in the method format | running one method over twenty values is **instantiating it twenty times** — a separate feature with a separate name. Letting it in turns the document back into a pipeline nobody reads |
| a DAG engine for workflows | a list with declared edges covers what exists; jobflow-remote's states are borrowed as vocabulary, the engine is ours over remotemanager's transports |
| a "create a method" button on the Methods page | a second path to the same object, and only one of them goes through the review |

---

## 5. The one-slide version

```mermaid
flowchart LR
    B["BUILT<br/>packs · execution · provenance ·<br/>capsules · methods · instantiation"]
    Q["QUEUE<br/>steps as the unit ·<br/>the sequencer"]
    O["OWED<br/>SHARED RESULTS MEMORY ·<br/>authority &amp; supersedes ·<br/>the contract"]
    B --> Q --> O
    classDef done fill:#2da44e22,stroke:#2da44e
    classDef next fill:#bf871722,stroke:#bf8717
    classDef owed fill:#cf222e22,stroke:#cf222e
    class B done
    class Q next
    class O owed
```

**Built:** a conversation can connect a specialist, run a calculation in a
digest-identified container, and freeze that run into something a stranger can
replay and compare.

**Next:** a method made of several steps, and the machine that runs them in order.

**Owed:** the memory that stops the platform recomputing what it already knows —
and the authority mechanism that lets a human correction outlive the next
consolidation.
</content>
