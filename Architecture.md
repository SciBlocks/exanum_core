# Architecture

**The working document.** It supersedes everything in `brouillon/`, which is kept
only as the record of how we got here.

Two projects converged into this one: a BYOC web platform for materials
scientists, and an agent architecture built on ontological memory. This document
is what they agreed on, and it distinguishes throughout between **what is built
and measured**, **what is designed and owed**, and **what was tried and rejected**.

---

## 1. The thesis

DIAMOND publishes **~24 containerised simulation codes** and **3 workflows**. Two
of those three are AiiDA workflows.

That ratio is the whole problem. Containerisation solved deployment: installing
Quantum ESPRESSO no longer takes three days. It solved nothing about expertise:
knowing what to feed it still takes three years.

| what blocked yesterday | what blocks today |
|---|---|
| compiling, linking, finding libraries | choosing the code that answers the question |
| porting between machines | writing a physically correct input |
| reproducing an environment | knowing a result is wrong when nothing crashed |

**Our answer: one expert agent per containerised code**, carrying that code's
documentation as an ontological memory, plus a graph that capitalises what those
agents and their human maintainers learn — durably, and correctably.

The precedent exists: a BigDFT expert agent, taught from its tutorials, writes a
complete atomisation-energy function from an `.xyz` file. This architecture
generalises that result and makes it traceable, correctable and transferable.

### What it is not

- **Not a replacement for SLURM, AiiDA or CWL.** It *produces* what they run.
- **Not an in-situ analyser.** An LLM has no place in a billion-atom loop. It
  configures the detector and reads the events the detector emits.
- **Not a physics checker.** A positive-definite elastic matrix is
  `numpy.linalg.eigvals`, not a language model.
- **Not a guarantee that a result is right.** It guarantees you know **where it
  came from**, **who validated it**, and **what was believed before**.

---

## 2. The three layers, and the one coupling rule

```
   INTENTION
   "Is this electrolyte stable up to 800 K, and where do I run it?"
            │
┌───────────▼──────────────────────────────────────────────────────────┐
│  AGENTS                                        agent-slapsci         │
│  head agent ──▶ specialist packs, connected as the talk needs them   │
│  EPHEMERAL: the turn, the delegation, the reasoning                  │
└───────────┬─────────────────────────────────┬────────────────────────┘
            │ a campaign                      │ writes / reads back
┌───────────▼─────────────────┐   ┌───────────▼────────────────────────┐
│  EXECUTION                  │   │  MEMORY & PROOF                    │
│  Apptainer locally          │   │  one memory per pack, ontological  │
│  remotemanager → SLURM      │──▶│  provenance, n-ary situations      │
│  (AiiDA where a plugin      │   │  derived / asserted, authority     │
│   already exists)           │   │  DURABLE AND CORRECTABLE           │
│  BORING AND ROBUST          │   │                                    │
└─────────────────────────────┘   └────────────────────────────────────┘
```

**The coupling rule, fixed now because the transport will change.** The agent
layer never talks to SLURM. It talks to **four verbs**:

```
submit(campaign, machine) → handle
poll(handle)              → state
fetch(handle)             → results + addresses of what stayed remote
cancel(handle)            → ø
```

`remotemanager` implements them today; the credential-free suite will implement
them tomorrow. Nothing above moves. This is the only abstraction we have
committed to in advance, because it is the only one we already know will be
replaced.

### What goes through the graph, and what does not

A triplestore is not a message bus: no useful transactionality, no notification,
no backpressure. Agents coordinating by SPARQL polling is an N² storm.

| through the graph | direct call |
|---|---|
| what outlives the session: requests, methods, results, provenance, justified decisions, human corrections | the control flow of a turn: who calls whom, with what prompt |
| **because** it is the memory and the proof | **because** it is ephemeral, and putting it in RDF serves nobody |

The graph is the **durable shared state and the audit ledger**, not the
coordination channel. Handovers between agents are the exception: those *are*
graph writes.

---

## 3. The pack

The central object. **One container = one pack = one expert agent**, identified
by the image's **digest** — never its tag, because `latest` is mutable and two
runs six months apart under it are not comparable.

A pack ships **machinery**: prompts, an ontology, a memory, tools, a test set.
It never ships a model.

### Four surfaces, four audiences

| | who | what |
|---|---|---|
| `config.yaml` | **user** | read-only on the memory, no network |
| `config_admin.yaml` | maintainer | web, ingestion, purge — exploration and curation |
| `learn.sh` | maintainer | bulk ingestion of declared sources, deterministic |
| `pack_kit.serve` | maintainer | inspect the graph, arbitrate merges, inject by hand |

`use_pack` loads **only `config.yaml`**. A user's conversation cannot reach the
scraper — structurally, by absence of the tool, not by policy. Verified by
listing the wired tools: the user-facing agent has no network tool and no memory
write at all.

### One file

The `pack:` block sits at the top of `config.yaml`; agent-slapsci ignores keys it
does not know. There is **no second manifest**, because a manifest would have to
repeat three things that already exist:

| would be duplicated | already lives in |
|---|---|
| the ontology path | `MEMORY_ONTOLOGY`, in the memory tool's env |
| the database path | `MEMORY_DB`, same place |
| the description | the first paragraph of the lead's prompt, which agent-slapsci already turns into the delegation docstring |

What only the pack block carries: version, aliases, container digest, and the
publisher's LLM offer if any.

### The container, declared once

The container was declared **three times**: in the pack's `container:` block, in
the backend's `tools_config.yaml` (`apptainer.qe`), and in the runner's
`sidecars.yaml` — the last two carrying `latest` where the pack carries a
measured digest. Two of the three were copies of a fact, and neither was the
identity.

The pack won. `pack_kit.containers.container_for()` reads the block; the backend
translates it and **carries the spec** to `POST /sessions/{id}/sidecars`, whose
`spec:` field docker-ctrl accepts in place of a catalogue lookup. `sidecars.yaml`
keeps only what belongs to nobody in particular — a shell, a Python, a
JupyterLab. The runner still knows how to run a specialist; it no longer
*declares* one.

The line is worth stating, because "convert every sidecar into a pack" fails on
it: a **specialist** container (QE, BigDFT) belongs to the pack that wraps it; a
**generic environment** (alpine, python, jupyterlab) has no ontology, no memory
and no prompt, and a pack around it would be an empty directory.

One gain beyond tidiness: the measured digest was written, commented, and read by
nobody. As `sif_sha256` it is now verified against the pulled `.sif`.

`container: null` is an answer, not a gap — `hpc_infrastructure` reports on
machines it does not run. That distinction is what the packs page renders: a pack
with a container launches, the others are consulted.

### A fifth surface: the panels

Several libraries a pack is built from already ship a user interface.
always-on-memory has a complete web UI over the graph — the database *and* the
ontology, dead letters, merge arbitration. agent-slapsci renders its transcript
from three files the desktop GUI and this platform both embed verbatim.

So the platform **composes rather than authors**. Each library declares what it
can show through the `pack_kit.panels` entry-point group; the host enumerates
what is installed, asks each provider whether it recognises a pack, and builds
the page from the answers. A kit arriving with a component nobody here has heard
of brings its panel with it.

**The pack declares nothing extra.** There is no `panels:` block: the provider
infers what it needs from what `config.yaml` already says — always-on-memory's
finds the database because a `native:` tool points at `memory_tools.py` with a
`MEMORY_DB`, the same single declaration `learn.py` and `serve.py` read.

Two transports, one descriptor: `kind: "process"` must be started and proxied,
`kind: "assets"` is a directory the host serves. Forcing one abstraction over
both would mean rewriting always-on-memory as an ASGI app for no gain. What is
uniform is the descriptor; the host reads `kind` to know what to do with it.

`Launch` carries an `argv` and an `env`, never a process — the provider says
*how*, the host decides *when*, *whether*, and *for how long*. That split is what
lets the same descriptor be executed by `subprocess.Popen` today and by
docker-ctrl the day packs are installed on the user's own machine.

### Capabilities: what a panel may do

One vocabulary, six words — `read`, `ingest`, `curate`, `purge`, `configure`,
`optimize` — declared in `pack_kit.panels` and implemented by
`memory_agent.capabilities`. The host maps roles to capabilities **once**, and
every panel of every kit obeys the same words. Without that, each library would
invent its own dialect and no single place could say "this role sees this".

> **A capability is not a display flag.** A route whose capability was not
> granted is never registered.

Anything weaker would be decoration: always-on-memory answers on
`Access-Control-Allow-Origin: *` with no authentication, so a route that exists
is a route anyone reaching the port can call, whatever the page chose to render.
Measured on the HPC pack: 41 routes at full grant, **14** read-only, 23 under
`ingest,curate`.

Identity stays out of the library. It knows what a *server* may do, never who is
asking; the platform starts one process per (user, pack, panel) with the matching
grant. A different capability set is a different server, not the same one
reconfigured — the routes were decided at startup.

**Capabilities must gate more than routes.** The watch folder ingests anything
dropped into it without passing through `/ingest`, and the consolidation loop
rewrites memories without passing through `/consolidate`. A read-only server
still doing either would be read-only in name only. Both background tasks are now
gated on the same words.

### Which LLM serves a pack

Three sources, ranked, and the ranking is not a preference:

1. **the user's own** — their ollama, their llama.cpp, their commercial account;
2. **what the pack's publisher offers**, when it offers one;
3. **what the pack's config happens to say** — a default, not an intent.

The user comes first because using a publisher's LLM means the prompts — the
structures, the parameters, the results — **leave for their service**; and
because the model that produced a result belongs in its provenance, so a silent
substitution makes results incomparable. A publisher's LLM fills a gap; it never
overrides a choice.

The mechanism is `AgentPool.from_config(provider=…, model=…, api_url=…)`.
`api_url` is the gentle lever: it moves the endpoint without flattening a pack's
own tiering (a small scholar, a larger lead).

---

## 4. The head agent

**Itself a pack** — `packs/conversation/`. Versioned, editable by a maintainer,
`--validate`-able. Not generated from code.

A session is composed in three layers:

```
packs/conversation/config.yaml     prompt, model, options, tools   ← the base
  + the native entries this user ticked in the catalogue           ← per-user
  + the LLM the deployment names                                   ← the host decides
```

The third line is the same rule every pack follows.

**A pool of one**, deliberately: `use_pack` calls `AgentPool.attach_agent()`, and
an `Agent` has neither that nor `list_agents()`. The head starts alone and gains
company as the conversation needs it.

### Connecting a pack at runtime

`use_pack(name)` finds the pack, resolves the LLM, and attaches it. From then on
a `delegate_to_<name>` tool exists, and the specialist answers through it.

**A pack presents one door.** Its config may describe a whole pool — a scholar,
a lead, a parser — but only its entry agent is exposed, under the pack's alias.
The others are reachable for inspection and closed with it, and invisible to the
model: what a pack does internally is its business.

### Two things a delegation must survive

**The specialist remembers nothing between tasks.** Its buffer is cleared before
each one, deliberately, so unrelated work does not bleed together. Every task
must therefore be self-contained — the head agent is the only one holding the
thread.

**The head must remember what the specialist said.** slapsci records only the
user input and the final assistant text at the end of a tool-calling turn; the
`tool_result` blocks go with it. Without a fix, the assistant genuinely loses the
exchange and appears to forget mid-conversation. A delegation's answer is now
written into the caller's history — whole by default, `pool.delegation_memory_chars`
bounds it if a domain ever needs that.

---

## 5. The memory

One memory per pack: a SQLite store plus an **uninstantiated ontology** that
bounds what can be expressed.

### What an ontology actually buys

Not truth. Three things, and only the third approaches it:

1. **Vocabulary closure** — the model cannot invent a predicate. Kills a class of
   hallucination. But a schema-valid triple can still be false: conformity ≠ truth.
2. **Attribution** — who asserted it, when, with what authority, in what scope.
   Makes a claim auditable, not true.
3. **The ability to refuse.** A `mean()` function is not valuable because it is
   always right; it is valuable because given a string it *raises*. That is what
   we want of a specialist: not that it is right inside its boundary, but that it
   knows where the boundary is and says so.

So: a **memory of the bounded and the attributed**. Less flattering, far more
solid.

### Three warrants, never mixed

| kind | example | warrant | layer | scope |
|---|---|---|---|---|
| **derivable** | "this run gave −15.83 Ry" | the parser, replayable | `derived` | that file |
| **observed** | "this image's XML is in Hartree" | one measurement, dated, on one digest | `asserted` | that digest |
| **normative** | "an isolated atom requires nspin=2" | an expert, validated | `asserted` + `mem:Method` | a class of problems |

The middle row is the dangerous one: not derivable, and not general. **Scope is
part of the fact, never of the prose around it.**

### n-ary or binary, decided by the domain

Measured on the same page, same model, Quantum ESPRESSO:

| | binary | **n-ary** |
|---|---|---|
| domain violations | 133 / 211 | **0 / 198** |
| subject classes | `Parameter` ×188 — a leaf carrying predicates whose domain it is not | **`Prescription` 118, `Assignment` 60, `Pitfall` 20** |
| pivot nodes | 5 for 121 prescription triplets | **47**, of which 21 carry three roles or more |

A pivot then looks like
`['appliesToPseudoKind', 'justification', 'multiplierMax', 'multiplierMin', 'onParameter']`
— *"ecutrho is 8 to 12 × ecutwfc **for a PAW**, because …"* held together in one
node. Under binary extraction the "for a PAW" existed on a different subject,
tied to nothing.

**But `triplet_mode` is per pack.** The HPC pack stays `binary`: its ontology is
entity-shaped — `CPU`, `ComputeNode`, `Partition` — where facts are naturally
pairwise. n-ary is for facts that tie several entities together in one context,
which a prescription is and a hardware specification is not.

### Filling a memory

A **deterministic pipeline, not an agent**:

```
fetch (pure Python) → one stateless LLM call PER PAGE → one add_text per page
                      the ontology digest is IN the prompt · "SKIP" for off-topic
```

The agent version was tried first: told to "learn this site" it crawled, read one
file, and wrote a single summary of its own making — **one memory from a 41 KB
page**. The pipeline gives one short call per page with no history, so a hundred
pages cost a hundred small calls instead of one context that fills and forgets.

The ontology digest is **derived from the TTL**, so an extraction guide cannot
drift from the schema. Sources are **declared** in `sources.yaml`, with a
`learn:` instruction that goes into the filter prompt verbatim — the difference
between "ingest this page" and "ingest what will be asked about later". A pack
may supply its own `fetcher:`, which is how change detection by content hash
survives: a page that has not moved is skipped **before any LLM call**.

### `dead_letters = 0` is a question

The validator coerces by fuzzy match above ~85 %, so zero rejects can equally
mean the extractor proposed nothing. Rejects are the signal that an ontology is
too narrow, and their absence is not evidence of fit. For contrast, the HPC pack
holds 75 over 895 triplets — that is what a corpus challenging its schema looks
like.

### What is designed and not yet built

`derived`/`asserted` layers, `authorityRank`, `supersedes` — the mechanisms that
make a human correction survive the next consolidation. The schemas exist in
`ontologies/core/`; nothing consumes them yet. **This is the largest gap**, and
`Philosophie.md` named the problem in April without the mechanism: *"les mémoires
vieillissent"*.

---

## 6. The contract

The object that turns a conversation into work, and the piece that makes the
human-in-the-loop bearable.

A YAML of **slots**, negotiated with the user before anything runs, filled by the
agents, checked before insertion:

```yaml
slots:
  - name: atomization_energy      # ← a TERM FROM THE SHARED CORE, not free text
    unit: eV                      # ← DECLARED AT OPENING, not checked at the end
    format: float
    expected_range: [0, 50]
    filled_by: null
    value: null
    status: empty                 # empty | filled | unserved
```

Four invariants:

1. **The unit is declared when the slot is opened.** A filler that produces
   Hartree converts or fails. Checking afterwards means relying on someone
   noticing a plausible number — and the Ry/Hartree factor of two catches nobody.
2. **`unserved` is a legitimate outcome**, with its reason. A half-filled
   contract states exactly what is missing.
3. **The contract lives in the graph from validation 1**, slots empty. It becomes
   the object agents read to know what to do, so a handover is free, and an
   abandoned contract remains evidence.
4. **The shape of a contract is itself a method.** The second molecule
   renegotiates nothing: the bot proposes the known contract and the user changes
   two values. **Negotiation happens once per problem shape, not once per problem** —
   without which the system needs a conversation every time and does not scale.

### Two validation moments, both at zero cost

```
negotiate the slots ── VALIDATION 1 ── agents fill them ── VALIDATION 2 ── insert
   (conversation)        cost = 0                          cost = 0        (graph)
                    "is this what we want?"          "is it coherent?"
```

The human is present exactly where cost is nil and leverage is maximal, and
absent in between. This is better than approving 80 submissions, and better than
validating a method, because it *precedes* the method.

**Status: designed, not built.** The slot vocabulary must come from the shared
core; genuinely new terms go through the nursery, visible and promoted on
recurrence.

### Files travel as addresses

A slot whose value is a file carries an **address plus a hash**, never contents —
a delegated agent's output passes through the model's text and can come back
altered.

```yaml
value: "file:///workspace/devuser/quantum_espresso/atomization.py"   # today
#      "exaatow://buffer/7f3a…"                                     # tomorrow
sha256: "sha256:…"
```

The scheme is what changes when ExaAToW replaces the storage; the contract, the
agents and the head agent do not. *The graph addresses, it does not store.*

The neutral ground already exists: **`/workspace/<user>/`**, bind-mounted into
the shell container and every sidecar. A pack writes into its own compartment of
it — `use_pack` passes that as the agent's workdir — so no agent needs rights
outside its own sandbox to receive a file.

---

## 7. Execution

### The BYOC split

**Central server = advise and fetch. User container = compute.** Credentials and
computation stay with the user; advice stays on the server. This also answers
where a specialist lives: *both*. Its memory is queryable server-side, and the
same memory-pack is mounted in the container for the local agent. One pack, two
consumers.

### Three places a calculation can run

| | who owns the knowledge |
|---|---|
| locally, through an Apptainer image | `packs/remote_execution` |
| on a national centre | `packs/hpc_infrastructure` knows the machines, `packs/remote_execution` drives them |
| what to compute, with which parameters | the code's own pack |

The first row was owed as `packs/local_execution`, one pack per place. It came
back as **one pack for both**, and the reason is `remotemanager`: a job submitted
with `sbatch` and a command started in the background of a container are the same
object once each gets its own run directory with `stdout.log` and `exit_code` in
it. `hpc_remote` builds that directory itself instead of letting the scheduler
choose `slurm-%j.out`, so `status`/`output`/`fetch`/`cancel` are one
implementation, not two. Splitting the pack would have split nothing real —
only the *knowledge* differs by place, and that already had two homes.

What stayed separate is the **choice** of place. The user makes it, through a
control the agents cannot reach; `packs/remote_execution` reads it and never
writes it. The mechanism is one field — `default:` in `machines.yaml` — and the
tools that would let an agent declare a machine or change that default are the
ones deliberately not wired (see the pack's README). A control an agent can
overrule is decoration, which is the same lesson as `memory_agent/capabilities.py`
gating at route registration rather than hiding a button.

`jobs.json` records the machine **at submit time**, so flipping the control while
a job runs does not strand it: it is still polled where it was started.

### Facts measured on the QE image, and why they are in the repository

Pulled and hashed on 2026-08-05 — `sha256:f523a1bb…`, PWSCF 7.5:

- **the XML is entirely in Hartree**, energies *and* cutoffs, while the input is
  in Ry. Verified: stdout `−15.83064709 Ry` / XML `−7.915323547`, ratio exactly 2;
  `ecutwfc` given as 18 Ry appears as 9. A unit error on an energy corrupts one
  result; **on a cutoff it corrupts the reuse key, and therefore the memory**;
- **`convergence_achieved` is the only judge** — `exit_status` 0 means the program
  terminated, not that the result is usable, and it is a child of the root, not
  of `output`;
- **the image ships no pseudopotentials**; the `.UPF` files visible from inside
  it come from the host's `$HOME`, auto-mounted by Apptainer;
- **`apptainer` is refused by `run_command`**'s danger scoring, so any invocation
  must go through a native tool calling `subprocess` itself.

These live in `verified_information_apptainer/` as **test fixtures with their
scope attached** — not as memory, and not as prose in a document that would
quietly generalise them to the next image.

---

## 8. The human in the loop

Not a confirmation button. Three points, one of which matters:

| point | nature | intended frequency |
|---|---|---|
| **validating a method** | **structural** | once per method |
| approving a cost above a threshold | budgetary comfort | rare |
| arbitrating an entity merge | safety | rare |

> **The human validates a method, not an execution.**

Nobody will approve 80 relaxations, and someone clicking "yes" 80 times has
stopped validating. A researcher looks **once** at the input template an agent
proposes, corrects it, validates it; it becomes an `asserted` method with
authority 100, and subsequent runs are autonomous.

Consequences: the loop **decreases** with use instead of accumulating; what was
validated survives consolidation; a validated method is transmissible expertise
rather than a log. A validation is tied to a **pack version**, so a new container
digest returns the human to the circuit — unpleasant and correct, since the input
format may have changed.

**Approvals are implemented and currently off.** agent-slapsci publishes
`APPROVAL_REQUESTED` and waits; the renderer draws the dialog; `/chat/approve`
answers it. Nothing has exercised the path end to end, and turning the gate on
before the frontend answers it would hang every write.

---

## 9. Status

### Built and verified

| | |
|---|---|
| head agent on agent-slapsci | pool of one, composed from its pack; ~800 lines of hand-rolled tool loop deleted |
| `use_pack` / `attach_agent` | a pack connects mid-conversation, one door, namespaced internals |
| two packs | `quantum_espresso` (198 n-ary triplets from `INPUT_PW.html`), `hpc_infrastructure` (895 triplets, 767 embeddings, inherited) |
| `remote_execution` | the four verbs on `remotemanager`, 8 of 18 tools wired; the seven that would let an agent pick its own machine deliberately left out |
| an apptainer sidecar is a running **instance** | `apptainer instance start`, joined by `instance://` for terminals and stopped on `stop`. Measured end to end against apptainer 1.5.2: a job submitted through `hpc_submit` reports `RUNNING` after the call that started it returned, then `DONE` — which the one-shot `exec` could not do |
| the **identity bind** | `--bind <dir>:<dir>`, so the workspace is one path on both sides. Verified: the host reads what the container wrote, at the same path, and `hpc_fetch` retrieves it |
| mounting a container declares a **run target** | start a sidecar → it becomes a machine and the default; stop it → the machine goes with it. Verified end to end: `hpc_check_machine` goes from "no default set" to a reachable container and back |
| the learning pipeline | deterministic, per-page, with chunking and pack-supplied fetchers |
| the maintainer UI | always-on-memory's own — 25 routes, graph, dead letters, pending merges |
| the transcript renderer | agent-slapsci's, ported verbatim: 1 270 lines shared with the desktop GUI |
| capabilities | six words, gate at route registration **and** on background tasks; 41 routes full, 14 read-only, verified over HTTP |
| the panel contract | `pack_kit.panels` + entry points; two consumers of one launch definition — `pack_kit.serve` and the platform |
| the packs page | tabs rendered from the backend's descriptors, never written in the TSX; the head pack is filtered out |
| the container, deduplicated | one declaration in the pack, spec carried to the runner, measured digest verified against the pulled `.sif` |
| the attach-time invariant | `use_pack` refuses a pack declaring `web`/`external`/`shell`/`shell_background`, with a written `surface: privileged` exception |
| **Stop** | `POST /chat/cancel` → `controller.cancel()`, the button taking Send's place while a turn runs. It is the server call that stops the turn — aborting the stream only stops watching it. An interrupted turn is closed in the model's history, so the roles keep alternating and the agent knows tools already ran |
| **the token counter** | `EventType.USAGE` per model round trip, input and output kept apart, attributed to the model that produced it; session totals ride on the event, and every call lands in provenance as its own `LLMCall` — the granularity an energy figure needs. Absent, not zero, when a provider reports nothing |
| tests | 411 in agent-slapsci, **227** here, frontend typecheck clean |

### Designed, owed

- **`derived`/`asserted`, `authorityRank`, `supersedes`** — §5. The largest gap.
- **the contract** — §6. Nothing implemented.
- **`ontologies/container.ttl`**, which `observations.ttl` already writes against
  under `cnt:` with no schema defining it. It was owed together with
  `packs/local_execution`; that pack landed as `packs/remote_execution` and the
  schema did not follow, because the pack reads DIAMOND's graph rather than
  filling one of its own. It still gives the `diamond-catalogue` source a home:
  registry paths belong there, not in a calculation ontology.
- **the local/HPC control itself** — §7. Half of it landed: mounting a container
  declares it as a machine and makes it the default, stopping it withdraws it
  (`platform_backend.execution`, called from start/stop of a sidecar). What is
  missing is the *choice* — an HPC profile nobody writes, and a control to pick
  between targets. Until then the rule is "the last container mounted", which is
  what the gesture already means.
- **`refusal()` blind to native modules.** `packs/remote_execution` declares
  `surface: privileged` in writing and would attach identically without it:
  `Pack.refusal()` reads the **builtin** groups, and `hpc_run`/`hpc_submit`
  arrive through `native:`. Until the check looks at sensitive native modules,
  "a conversation cannot reach the scraper" is structural for builtins and
  declarative for natives — which is precisely the difference that made
  capabilities worth doing at route registration.
- **`hpc_remote`'s state is per deployment, not per user.** `HPC_REMOTE_HOME` is
  read at call time while a `native:` block's `env:` is written at load time, so
  setting it would give every user one `machines.yaml` and one `jobs.json` — the
  `MEMORY_*` trap, one repo over. The fix is `_state_dir()` falling back to
  `<_root>/.hpc_remote/`, `_root` being already bound per agent by the loader;
  it needs `_root` added to the five tools that do not take it yet.
- **the BYOC split, for the HPC side.** The head agent runs server-side, so an
  `ssh` from these tools would want the user's key on the server — against §7.
  Local mode works today only because docker-ctrl sits on the same host. The
  honest home for `hpc_remote` is docker-ctrl, which already has both the user's
  `~/.ssh` and their containers; the four verbs are the seam that lets it move
  without anything above it changing.
- **`purge_source` for differential re-learning** — present, not yet used.
- **approvals on** — §8.
- **one memory wrapper, not two.** Patched in both directions; the next feature
  added to one side re-opens the gap.
- **semantic routing.** Each pack holds node embeddings; routing on similarity
  rather than aliases would let "where do I run this" find the HPC pack without
  the word.

### Tried and rejected, with the reason

| | why not |
|---|---|
| an agent that ingests documentation | one memory from a 41 KB page |
| a bespoke chat renderer | dropped thinking, approvals, choices, and the per-agent thread |
| a translation layer over the event names | would fork a shared asset in order to un-translate it |
| a second manifest per pack | three values already had a home |
| going through slapsci-server | its OpenAI path routes to the Responses API, which rejects the `max_tokens` slapsci sends |
| generating the head agent's config from code | its prompt and options belong in a versioned, validatable file |

---

## 10. What we learned the hard way

Each of these cost real time, and each is a rule now.

**Agent-facing tools are not pipeline APIs.** `fetch_url` spills past ~30 000
characters and returns a preview. A pipeline consuming it summarised the spill
notice: 336 characters from a 455 KB page, one triplet, no error anywhere.

**A `✅` means the tool returned.** Tools report failure as ordinary text and
agents exit 0 regardless. **Measure the effect, not the exit code** — `learn.sh`
counts rows, because a first version announced "learned: 1, failed: 0" over a run
where every write had failed.

**Environment variables are process-global; modules are not.** Two packs shared
whichever configuration was imported last: a QE agent answering from the HPC
graph, and a pack set to `nary` silently ingesting in `binary`. Configuration is
now captured at import, which is per-pack.

**A duplicated file diverges within a day.** `learn.sh` was copied into a second
pack hours after we documented that duplication is what makes things drift. It is
a symlink now. The two memory wrappers had drifted **in both directions**, each
holding something the other lacked.

**A source pointed at the wrong ontology yields nothing, quietly.** A page about
containers, against a calculation schema: 3 triplets from 41 KB, and no rejects
to signal it.

**Verify the shape, not just the count.** 211 triplets looked like success. The
audit showed 133 domain violations and 5 pivots where 121 were expected.

**A restriction has to be enforced where it is relied upon, not where it is
written.** The rule "a user's conversation cannot reach the scraper" was true
because the files happened to say so, and nothing checked. It is now checked at
the moment it is relied upon — `use_pack`, between `resolve()` and
`attach_agent()`. The threat that makes this worth fifteen lines is not the user:
`use_pack` is called by a **model**, on a config file living beside a workspace
the same agent can write into. An agent acting on injected content that appends
`builtin: [web]` and then attaches has widened its own capabilities with nobody
deciding anything.

**A user setting belongs to the session layer, not to a file.** Wanting one's own
model on a pack looks like an argument for editing its `config.yaml`. It is the
opposite: `llm_policy.resolve()` already takes the user's provider, model,
endpoint and key from the environment and puts them **before** the pack's. The
file only moves when the kit itself changes — prompts, ontology, declared tools —
which is an authoring gesture, rarer, and deserving its own path.

**Confinement is real, and it stops at the tools that use it.**
`tools/_sandbox.py:_validate_path` resolves before comparing, so `..` and
absolute paths both fail, and `_root` is bound per agent rather than read from
the environment — which is what makes a pack's compartment a boundary and not a
filing convention. Three deliberate ways out: `external` reads anywhere
(read-only), `_validate_read_path` widens reads to this project's spill
directory, and `run_command` sets `cwd` — which is not a jail. Native tools from
the catalogue pass through none of it: they are ordinary Python in the process.

**Removing an element from the DOM makes every read of it optional.** Gating the
maintainer UI by deleting controls broke the graph: `graphUrl()` read the
ontology-override input unconditionally, got `null`, threw, and `loadGraph()`
died before assigning `src` — the iframe stayed on `about:blank` and the graph
simply never appeared. Removal is still right; a greyed-out control invites a
support question whose answer is "the route does not exist". But it makes every
`getElementById` on a gated element a possible `null`.

**A generated page can depend on the network without saying so.** pyvis defaults
to `cdn_resources="local"`, which emits a relative `<script src="lib/bindings/
utils.js">` beside a file we read and delete — a reference that could never
resolve — plus vis-network from cdnjs. `in_line` embeds it. On a closed network
the failure is not a clean error: each request hangs to its timeout, and a graph
that takes twenty seconds reads as broken.

**`position: absolute` needs a positioned ancestor, and the viewport is one.**
`.terminal-host` and `.web-pane-iframe` are `inset: 0`. In the Terminal tab their
ancestor is positioned; in a new dock it was not, so they anchored to the initial
containing block and covered the whole screen. The symptom looked like a layout
bug in the new component; the cause was a missing `position: relative` in it.
