# Architecture

**The working document.** It supersedes everything in `brouillon/`, which is kept
only as the record of how we got here.

Two projects converged into this one: a BYOC web platform for materials
scientists, and an agent architecture built on ontological memory. This document
is what they agreed on, and it distinguishes throughout between **what is built
and measured**, **what is designed and owed**, and **what was tried and rejected**.

> **On the `thin-server` branch** the Terminal page, JupyterLab, docker-ctrl,
> gateway-node and the containers they started are **removed** (2026-12-16,
> `documentation/security/remaining-work.md`). Passages below describing them
> describe `main`, the single-user platform, which keeps them.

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

**Itself a pack** — `system_packs/conversation/`. Versioned, editable by a maintainer,
`--validate`-able. Not generated from code.

A session is composed in three layers:

```
system_packs/conversation/config.yaml     prompt, model, options, tools   ← the base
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

## 8. Methods and capsules

The loop is closed: a physical question, a code written by a specialist agent, a
container, a run, a result. What the loop does not do is **survive**. The next
person asking the same question for another molecule pays the whole search again,
and the platform has learnt nothing it can hand over.

This section is the missing corner. The graph says **what is true**; provenance
says **what happened**; neither says **how one goes about it**. And §9 already
promised this object without giving it a form: *"a researcher looks once at the
input template an agent proposes, corrects it, validates it; it becomes an
`asserted` method"*. That method has, to this day, no file.

**A word on the word.** §1 counts DIAMOND's *workflows* — AiiDA graphs, CWL,
executable pipelines. This section is not about those; we produce them, we do not
compete with them. What is described here is a **method**: a human-readable
procedure, generalised from one success, that a reader can correct. The word is
taken from §9, and from `mem:Method` in §5's table of warrants.

### Two objects, and confusing them is the mistake

| | **the method** | **the capsule** |
|---|---|---|
| nature | a *class* — how one does it | an *instance* — one run |
| mutability | editable, versioned, forkable | immutable, hashed, dated |
| audience | the colleague who wants N2 | the referee, the general memory |
| legibility | **human first** | machine manifest + a frozen copy of the method |
| answers | "how do I do this for my system?" | "what produced figure 3?" |

The capsule **names** the method and its version; the method **points at** its
reference capsule. Fuse them and you get one of two useless things: a method
frozen on H2, or a capsule with free parameters, which is not citable.

**The unit of deposit is the pair** — into the local memory today, into a
community library later. A method alone is a claim; with its reference capsule it
is a reproducible claim, and that capsule then does three jobs at once: **the
citation, the non-regression test, and the trust mechanism**. A recipient does not
have to believe the author. They re-run. That third job is what makes sharing
possible later; the first two already earn the capsule locally.

### A method is a procedure with named decision points

Not a parameterised script. The naive form fails on its first re-use, and fails
*quietly*, which is the mode this whole architecture exists to kill.

Take the obvious example — atomisation energy of H2, re-used for N2. "Change the
atoms" is physically wrong on four counts:

- `ecutwfc` follows **nitrogen's** pseudopotential, not hydrogen's — the very
  prescription the QE pack holds as an n-ary pivot (*"8 to 12× **for a PAW**,
  because…"*);
- the isolated N atom carries three unpaired 2p electrons: `nspin=2`,
  a `starting_magnetization`, and a degenerate shell whose occupations need care.
  Isolated H is a trivial doublet. §5's own normative example is this fact;
- the cell must hold the N≡N bond **and** its vacuum;
- GGA overbinds N2 by about an eV, so even the plausibility window moves.

Every one of those produces a number. None of them crashes.

So a method carries **three kinds of slot**:

| kind | who decides | when |
|---|---|---|
| **`given`** | the user | at instantiation — the system, the chemistry |
| **`derived`** | the owning pack, re-queried | at instantiation — cutoffs, cell, spin, k-points |
| **`fixed`** | verified once, frozen | never: changing one is a **new version** |

A `derived` slot records **the rule and its owner**, not the number. The value
from the originating run stays beside it as a **witness**, so a human reader sees
both *"`ecutwfc = 60 Ry` (H, ONCV)"* and *"8–12× the UPF's suggested cutoff — ask
the QE pack"*.

> **A script freezes the numbers. A method freezes the decisions and their
> owners.**

This is §6's fourth invariant given a body. *"The shape of a contract is itself a
method — the second molecule renegotiates nothing."* A contract is the **forward**
object, agreed before the work; a method is the **backward** object, distilled
after it. The method is what lets the contract be proposed rather than
negotiated.

### The format is Markdown with front-matter, and that is a decision

The executor is an agent, not a DAG engine. What is needed is not CWL, it is an
excellent procedure document — one that a physicist will actually correct,
because it reads like the rest of this repository. §1 drew the line already: we
*produce* what AiiDA and CWL run. A method may **emit** a remotemanager Dataset
or a CWL as its final step; it is not written in one.

The shape, illustrative and not a record — nothing here has been measured:

```yaml
---
id: yopla/atomisation-energy-qe        # namespaced from the first local file
version: 1.2.0
requires: [quantum_espresso, remote_execution]
uses: [yopla/converged-total-energy-qe@1.1]     # composition, not copy
container: qe/8.6@sha256:…                      # fixed, digest, never a tag
inputs:
  system:  {kind: given, type: structure}
  ecutwfc:
    kind: derived
    owner: quantum_espresso
    rule: "8-12x the UPF suggested cutoff; PAW and NC differ"
    witness: {value: 60, unit: Ry, for: "H, ONCV"}
  nspin:
    kind: derived
    owner: quantum_espresso
    rule: "an isolated atom is spin-polarised; the molecule usually is not"
    witness: {molecule: 1, atom: 2, for: H2}
checks:
  pre:  ["a UPF exists for every species", "the cell holds the bond + vacuum"]
  gate: ["SCF converged", "the atomic run is a spin-polarised minimum"]
  post: ["E > 0", "0.5 eV < E < 12 eV per bond"]
reference: {case: H2, capsule: capsule-7f3a…}
validated_by: …
validated_on: …
---
## Steps
## What did not work
```

`reference:` is not decoration: **the method ships its own test**. Re-running its
reference case is the cheapest honest answer to "will this still work", and the
only mechanical way to notice that a new container digest changed something —
which is exactly the moment §9 wants the human back in the circuit, and it is
better to bring them back holding a number than holding a question.

`## What did not work` is §11 at the scale of one method. A script cannot carry
it, which is most of why a script is not enough.

### A workflow is one method with several steps, each carrying its directory

**Designed, not built.** What follows is the target form; the current code holds
the first half of it and refuses the second, on purpose.

The problem is measured, on the first real method this repository produced. A
Simpson integration to a stated tolerance is *two* runs — a convergence sweep
that fixes the interval count, then the integration itself — and the platform
recorded both, with their real commands:

```
python-convergence_check-…  → ['convergence_check.py']   /usr/local/bin/python3 convergence_check.py
python-simpson-integration-… → ['params.txt','integrate.py']  python3 integrate.py
```

Three walls stand there at once. `run.files` is a **flat** map, so the method
cannot say which file belongs to which step. A capsule freezes **one** job, so
`reference.capsule` can never furnish both steps — whichever run is frozen, the
other step's file is "not among the frozen run's inputs". And `instantiate`
**refuses** two steps in two containers with a 501, because chaining them means
waiting for a job and submitting the next elsewhere, which is a background task
and not a request.

All three have the same root: steps share one run directory, so the link between
them is the filesystem and is written nowhere.

**The target form makes the step the unit.** Each step carries its own run
directory, its own files, and the edges it needs — and the edges are what the
shared directory used to hide:

```yaml
run:
  steps:
    - name: convergence
      container: python/3.11@sha256:…       # the method's, unless it says otherwise
      files: {convergence_check.py: sha256:…}
      command: "{interpreter} convergence_check.py"
      outputs: [n_intervals.txt]
    - name: integrate
      files: {params.txt: sha256:…, integrate.py: sha256:…}
      needs:                                 # the edge, declared
        - from: convergence
          take: [n_intervals.txt]
      command: "{interpreter} integrate.py"
      outputs: [result.txt]
```

Four rules fall out of it, and each is a decision rather than a detail.

**The container belongs to the step; the machine never does.** §7's rule stands
unchanged — the image fixes the code version, which is what the results depend
on, so it is written in the method; *where* it runs is chosen at every
instantiation. A workflow whose steps run on different machines therefore
resolves a target **per step** at instantiation, from a `given` slot or from the
mounted default. A method naming its machines works at one desk.

**An edge is a transfer, and a no-op when it does not have to be one.** Two
steps on the same machine and the same container may keep one directory, and
`needs` then costs nothing. Across machines it is a pull to the host and a push
onward — which is what remotemanager's transports already do, and why the
identity bind matters: rsync addresses a host path, never a container's.

**One capsule per step.** This is what dissolves the second wall rather than
patching it: each step is a run that was given files and produced results, which
is exactly what a capsule is. A workflow's reference is then the ordered set of
its steps' capsules, and replaying **one** step becomes possible for the first
time, because its inputs are named instead of inherited from whatever the
previous step left lying around.

**The orchestrator is a resumable sequencer, not a DAG engine.** It holds one
state machine per step, persisted, so a backend restart resumes instead of
losing the thread; the HTTP request never waits for a calculation. What stays
refused is the rest of a workflow language: no conditionals, no loops, no
fan-out. A method is a list of steps with declared edges — the thing a physicist
corrects. Running the same method over twenty values is **instantiating it
twenty times**, a separate feature with a separate name, and letting it into the
format would turn the document back into a pipeline nobody reads.

### Why the engine is ours, having looked

Checked, because "there must be a library for this" is usually right:

- **remotemanager already chains** — `dataset/dependency.py` holds a real
  parent/child network — but the whole chain is staged through `ds_list[0].url`
  as one master script, with the child's run line written **inside the parent's
  jobscript**. That is same-machine, self-submitting chaining: excellent on a
  cluster, and not what a cross-machine workflow needs. We keep it for what it
  is good at — submit, poll, transfer, per machine.
- **jobflow-remote** does exactly the cross-machine thing, with a runner daemon
  and a per-job worker. Its price is a **MongoDB**, a daemon, and *matching
  Python environments on runner and worker*, because it serialises a Python Job
  and re-executes it remotely. Our steps are not Python functions; they are
  commands **inside a container** whose digest is the thing we freeze. We would
  be adopting a Python-function engine to run shell lines, and standing a second
  provenance store beside our own. Its **state machine** is worth borrowing
  though — uploaded, submitted, run-finished, downloaded, completed — because
  that is what makes a restart resumable and a UI honest.
- **PSI/J** is a submission abstraction only. We have that layer.
- **Snakemake, Nextflow, Parsl, Airflow, Maestro** each *own the workflow
  definition*. Adopting one means the method's `run:` block stops being the
  source of truth or becomes a compilation target — which is §1's line exactly:
  we **produce** what those engines run, we are not written in one.
- **AiiDA** was not checked to the end. From what is known it is provenance-first
  with its own daemon, database and broker, and its own provenance graph, which
  would duplicate `provenance/` and the capsule rather than serve them.

So: a few hundred lines of sequencer over remotemanager's transports, with
jobflow-remote's states as the vocabulary. The reason is not "not invented here"
— it is that every candidate wants to own either the definition or the
provenance, and those two are the only things this repository actually has.

**Owed before any of it.** A guard at publication: a method may not enter the
library naming files it does not carry. Publishing without a capsule currently
skips the copy and keeps the digests, so the library can hold a method whose
first instantiation fails on a missing file — which is how this whole question
surfaced.

### The capsule, and the rule that governs it

> **The agent is never in the replay path.**

A capsule that needs an LLM to be replayed is not replayable: non-determinism,
deprecated models, cost. So a capsule has two watertight zones — `replay/`, which
contains no trace of a model and re-runs in ten years with `apptainer` and a
human; and `provenance/`, which holds the model's fingerprint **for audit, never
for execution**. The agent produced the capsule; the agent is not required to
read it back.

```
capsule-<hash>/
  manifest.yaml        the ProvenanceRecord, extended, + the method fingerprint
  method.md            a FROZEN copy of the method@version that was run
  replay/
    run.sh             the exact command
    container.txt      qe/8.6@sha256:…  AND the archive address
    inputs/            pw.in, the structure, …
    env/pseudo/        the .UPF files, in the flesh
  results/
    result.yaml        the extracted scalars
    outputs.index      hash + size + where the large files live
  CITATION.cff
```

**`env/pseudo/` is the whole point of doing this carefully.** §7 records the
measured fact: *the image ships no pseudopotentials* — the `.UPF` files visible
from inside come from the host's `$HOME`, auto-mounted by Apptainer. A capsule
carrying only a digest **is not replayable and does not say so**. It runs for the
author, runs for the colleague with the same `$HOME`, and fails — or worse,
returns something else — for the referee. Reproducibility is *digest **plus** the
closure of what came from the host*, and the acceptance test is therefore
`replay` **on a clean machine with an empty `$HOME`**. Nothing weaker finds this.

`container.txt` carries the archive address as well as the digest: a digest
proves the bytes *were* those, it does not promise you can still obtain them.
DIAMOND archives its `.sif`, which closes that question for our images and for no
one else's.

**Inputs are complete, outputs are referential.** The inputs determine the result,
they are small, they are mandatory. A 40 GB trajectory is not embedded — its hash
is. If you hold the inputs and the digest you regenerate the outputs; that is the
definition of the thing.

### The method fingerprint

The failure mode of a world-scale result store is not wrong entries. It is
**incomparable** ones: the same molecule at another functional, another cutoff,
another code version, all deposited as "the atomisation energy of N2". An average
over that is a rumour.

The `given`/`derived`/`fixed` structure pays for itself here:

> **fingerprint** = hash( `id@version`, the resolved values of every `derived`
> and `fixed` slot, the container digest )

Two results are comparable **iff** their fingerprints agree — and when they
disagree, the difference *is* the diff of the resolved slots, which is readable
and explicable. The key of the general memory is
`(system, quantity, fingerprint)`, never `(system, quantity)`.

A deposited result stays **`derived`** in §5's sense: warranted by the parser,
scoped to that run, carrying `run_id → capsule`. It never becomes normative on
its own. That traceability to bytes is what would make a world-scale memory
*correctable* rather than merely accumulated.

### Hybrid replay, and what a deviation is

- **`fixed`** — literal. Changing one is not a run variant, it is a new version.
- **`derived`** — re-resolved by the owning pack, and the agent presents **the
  diff against the witnesses, with justifications**. The human approves a bounded,
  readable diff. That is §9's intended frequency, not eighty relaxations.
- **steps** — replayed in order. The agent may **insert** a remedial step when a
  gate fails; it may never reorder or drop one in silence.

A run is therefore **conformant**, or **deviating with a recorded diff**. The
general memory can filter on it. And a deviation that recurs is the signal to
update the method — the learning loop, explicit instead of living in someone's
head.

### `system_packs/methods`

The library is a pack, like everything else: an ontological memory, a panel
through `pack_kit.panels`, the maintainer UI for free. Three conditions decide
whether it is any good.

**The graph indexes; the file is the truth.** Never store the body of a method as
triplets — human legibility is the first constraint and a graph does not have it,
and a second source of truth is the thing this project refuses everywhere else.
The graph holds *what is said about* a method: quantity, code, system class,
fingerprint, status, reference capsule, path. The graph is for **finding**; the
file is for **doing**. This is also the right answer to fine-grained re-use: what
decomposes is the **index**, while the capsule stays whole (one campaign, one
capsule). Reusable granularity comes from capture proposing **sub-methods as
separate files**, joined by `uses:`.

**Search by delegation, content by file.** `packs/remote_execution` already paid
for this, and its README states the rule: *a command line that came through a
model is a paraphrase, and a paraphrased command does not run* — which is why it
reads DIAMOND's graph rather than delegating to DIAMOND's expert agent. A
method recited by an LLM is a paraphrased method. So the pack returns
**identifiers and paths**; the file is read verbatim. Fuzzy semantic search is a
good job for a model; restitution is not.

**The write is not a tool.** This pack inverts the four-surface invariant: every
other memory is read-only on the user surface and learns from documentation
written by people who know the code. This one would learn from its own successes
— a self-referential loop whose only guard is the human validation gesture. If
that gesture is weak, the methods memory degrades into "what the agent did once",
which is precisely what authority 100 exists to prevent. There is therefore **no
`store_method` in the model's hands**: the agent proposes, the human validates,
and the *platform* ingests. `config.yaml` stays read-only, with no exception to
write anywhere.

Two mechanical notes.

*No `query_memory` collision.* The clash bites when **one agent** holds two
`native:` entries of the same name — `remote_execution`'s case, written out in
its `config.yaml`. A pack attached through `use_pack` is a separate agent in the
pool with namespaced internals, so `system_packs/methods` is free of it. What would be
blocked is wiring the methods memory **directly onto the head agent**, which is
not needed.

*`triplet_mode: nary`.* A method fact is the canonical n-ary case: *this* method
computes *this* quantity, with *this* code at *this* digest, for *this* class of
systems, at *this* functional, validated by *this* person. In binary mode the
"for PBE" would detach — and that is the very term that decides comparability.

### A failure is a class, not a flag

Negative knowledge is worth keeping — a store of successes only is publication
bias rebuilt at world scale. But the head agent must never see a failed thing
without knowing it failed, and a default filter is bypassed by accident.

So the same move as the four surfaces: **structurally, not by policy**. A failed
run does not become a `Method` with `outcome: failed`; it becomes a **`Pitfall`**
— a distinct class, distinct predicates, whose domain forbids it from being
returned where a method was asked for. The vocabulary already exists: the n-ary
extraction on QE produced `Prescription` 118, `Assignment` 60, **`Pitfall` 20**.

`query_methods` therefore *cannot* return a failure. Reaching one takes an
explicit `query_pitfalls`, called when something resists and never during nominal
planning. §5's rule, one level up: **the outcome is part of the class, never of
the prose around it.**

### Promoting a run into a method

The capture gesture is a **button in the conversation**, not a tool. It moves the
write out of the model without granting the model anything.

1. **click** → the head agent distils the session into a **draft**, written into
   its own workspace through ordinary `write_file` under `_validate_path`. No new
   capability, no access to the library;
2. **review screen** → the human sees the `given`/`derived`/`fixed` slots,
   corrects the justifications, and strikes out whatever the agent laundered into
   a rule that was in fact an accident;
3. **validation writes** — the backend moves the file and ingests it.

All the value is in step 2. An agent distilling its own trace will promote an
accident into a prescription with enthusiasm; the format is the defence, since it
must classify every slot and *justify* the `fixed` ones. What it cannot justify
goes to "done this way, unexplained" rather than into a rule.

**The button binds to a capsule, not to a session.** "Save this method" only means
anything if something ran and succeeded, so what is promoted is a successful run.
Three consequences: no method captured from a session that executed nothing; a
session with three attempts promotes the good one and offers *"two attempts
failed — keep what we learnt?"*, which is where `Pitfall` records are born, while
the human still holds the context; and a method is never created without its
reference capsule, i.e. never without its test.

**The risk the button introduces.** Making capture pleasant manufactures a pile —
forty near-identical methods in six months, one of them wrong, which is §11's
duplication trap at library scale. The defence belongs in the review screen:
show the **near neighbours from the graph first**, and order the outcomes

1. **add a reference case to an existing method** ← proposed by default
2. publish a new version (a `fixed` slot moved)
3. create a distinct variant

The most frequent correct outcome of "save this method" is **not creating a
method**. The library then grows in depth rather than in width, which is the only
way it stays usable at the scale being aimed at.

**Design the screen as a diff editor, not a creation form.** The fourth entry
point — *"this deviation has happened twice, fold it in?"* — will outweigh
creation within months, and it is the same screen only if it was a diff from the
start.

### Sharing is deferred; four of its costs are not

**Scope decision: everything lands in the local methods memory.** No submission
endpoint, no registry, no signature, no web. People capitalise on their own
machine, and pushing outward comes later — when there is something worth pushing,
which is not yet the case.

That deferral is safe for exactly four things, which are cheap today and
expensive once a library exists. They are not built *for* sharing; they are built
because retrofitting them is the part that hurts.

- **Namespaced names from the first local file** (`yopla/atomisation-energy-qe`).
  Renaming two hundred methods later is the expensive part.
- **A method has its own provenance**: who wrote it, from which capsule, who
  validated it, who forked it. This is `authorityRank` / `supersedes` from §5 —
  the shared library is the use case that makes them necessary rather than
  elegant.
- **A method is untrusted content that a model reads**, and this one is due
  *now*, not on the day of sharing. It says "attach these packs, run this
  command", and it is a file living beside a workspace the same agent can write
  into — §11's reasoning about `use_pack` verbatim, where the threat is not the
  user. The attach-time refusal must cover a method's `requires:` exactly as it
  covers `use_pack`, and a method must never widen the capabilities already
  granted.
- **Do not invent the publication format**, on the day it matters. RO-Crate
  (WorkflowHub), CITATION.cff, a DOI through Zenodo — that is the path journals
  recognise. The working format stays the Markdown above and RO-Crate is a
  **projection at submission time**, which is precisely why the projection can
  wait and the front-matter cannot.

### Status: the store and the run record are built, the rest designed

Build order, and it inverts the intuition — **the capsule before the method**:

1. ~~**the content-addressed store** behind the hashes that already exist~~ —
   **built**, `provenance/store.py`. See below;
2. ~~**the capsule format, `run.sh`, and the acceptance**~~ — **built**: the
   execution path reports what it ran (`platform_backend/execution/runs.py`), a run
   freezes into a capsule (`provenance/capsule.py`,
   `platform_backend/capitalisation/capsules.py`), and the capsule is replayed with an empty
   `$HOME` and a rebuilt environment (`provenance/replay.py`). See below;
3. ~~**the method format, `system_packs/methods` and the promotion gesture**~~ —
   **built**: the three kinds of slot, the validator, the library, the refusal,
   the pack's ontology and read-only tools, the head agent's obligatory lookup,
   and the button/route/review screen. What is **not** built is the ingestion of
   method files into the graph. See below;
4. **the fingerprint** and the diff review at instantiation;
5. **RO-Crate / CFF** on the day submission becomes real.

The inversion has a reason: the capsule is both the ground truth of a method and
its test. A method without a reference capsule is unverifiable, therefore
unshareable — so step 3 is meaningless before step 2.

#### The object store, and the one constraint that fixed its design

`ProvenanceRecord` named bytes — `prompt_hash`, `arguments_hash`, `result_hash`,
`script_hash` — that nothing kept. `provenance/store.py` keeps them:
`put`/`put_text`/`put_file` → digest, `get`/`open` → bytes, `verify`/`verify_all`
→ integrity. `platform_backend.conversation.chat` writes through it on both routes, so a
record's hashes now resolve, and two tests assert exactly that through the real
endpoints rather than through a helper.

**The digest format was not a choice.** `chat.py` had been writing
`"sha256:" + sha256(text.encode("utf-8"))` into records since the beginning. The
store had to speak that string, or every hash already on disk would have been
orphaned by the thing built to give it a referent. It is pinned by a test that
recomputes the old expression by hand.

Four decisions worth keeping in view:

- **the filesystem is the index** — `objects/<2 hex>/<62 hex>`, no manifest and no
  sidecar database. A second listing of what the directory already states is a
  second source of truth, and it is the one that drifts;
- **writes are atomic**, through a temporary under the same root and `os.replace`.
  A half-written file under a name that claims a digest is corruption that
  survives, which is worse than a missing object;
- **a digest is validated before it touches the filesystem.** It arrives from a
  record, therefore potentially from data; `sha256:../../etc/passwd` must fail as
  a bad digest rather than resolve to somewhere interesting. Same reasoning as
  `_validate_path`, and tested with the same cases;
- **objects are `0o444`.** Immutability is inherent — the name *is* the hash — so
  it costs one `chmod` to make it a filesystem fact rather than a convention.

`get` deliberately does **not** re-hash: the name was verified at install, and
paying a full re-read per access is how you teach callers to avoid the store.
Corruption after the fact is a filesystem event, and `verify_all` is how you go
looking for it on purpose. It returns the digests that no longer match — and an
empty list means something only next to `len(store)`, which is the
`dead_letters = 0` lesson one directory over.

A store write that fails **does not fail the turn**: the digest is still recorded
and the error logged. A record naming bytes it does not hold is a gap `has()` can
find; no record at all is a gap nothing can.

**Per user**, under `object_root`, like provenance itself. Content addressing
would happily deduplicate across users — which is precisely what a compartment
exists to prevent, and it would also turn `has()` into an oracle on someone
else's inputs.

#### The run record: provenance stopped at the conversation

`remote_executions` was in the schema from the first day and **written by
nobody**. A record could state that a turn had submitted a job without stating
which script went to which machine — provenance of the conversation, none of the
calculation. `platform_backend/execution/runs.py` fills it, and three decisions carry it.

**Read the registry, not the tool's answer.** `hpc_submit` returns prose for a
model: a handle, a run directory, a clipped message. Parsing that would be the
`fetch_url` mistake one layer down. `hpc_remote` writes its own `jobs.json` at
submit time, and that is what is read — through the module's own `_load_jobs`,
so there is no second reader of the same path. It also settles the machine
honestly: an unnamed call resolved to the default, and the registry holds which
one that was **at submit time**, not which one is default now.

**Which jobs belong to a turn is a set difference.** The handles known before the
turn, subtracted from the handles known after. No timestamps, no matching on
tool names, nothing to drift — a job enters the registry exactly when it is
submitted. The snapshot is taken in the route before the turn starts, and moving
it anywhere else silently records nothing; a test submits from inside the turn
and fails if the snapshot moves.

**The script is kept, not the command.** `command` is what the caller asked for;
the jobscript is what ran — header, scheduler directives, modules, the
redirections that make `hpc_output` uniform. It was written to `{rundir}/job.sh`
on the remote and nowhere on the host, so a record could not state what had been
executed once the run directory was gone. `hpc_submit` now records it in
`jobs.json`, and the backend puts it in the object store: `script_hash` resolves
to the bytes that ran. A job with no script gets **no hash** rather than a digest
over `command` — substituting one for the other would let a replay reconstruct
something that was never submitted, with nothing saying so.

`stdout_hash` and `stderr_hash` stay empty **on purpose**. The output is reachable
through `hpc_output`, which clips it for a model to read, and a hash over a
clipped stream is a wrong measurement where a missing one is an honest gap. They
belong to the fetch of the whole run directory, which is the capsule's job.

**Where the tools live changed with this.** `hpc_remote` used to sit untracked in
a sibling checkout of `remotemanager` and be installed as a distribution, purely
because the backend has to import it too. It now ships **inside the pack whose
machinery it is** — `packs/remote_execution/tools/hpc_remote/` — loaded by the
pack through `file:` and by the backend through a path. Two consequences worth
keeping: a `file:` at the module itself makes `SUPPORTS_EXPLICIT_ROOT` structural
rather than a rule to remember (§11 has the trap), and the two loaders get
separate module objects, which is harmless here because hpc_remote keeps nothing
in the module — `machines.yaml` and `jobs.json` are read from disk per call.

#### The capsule, and the check that finds the pseudopotentials

`provenance/capsule.py` writes the format and knows nothing else;
`platform_backend/capitalisation/capsules.py` knows where the pieces are — the job registry,
the pack that owns the container, the run directory `hpc_fetch` brought back.
Measured end to end: a job submitted on a localhost machine, fetched, frozen,
and **replayed in a directory that never existed when it was submitted**,
producing the same result.

**`job.sh` is evidence; `run.sh` is a reconstruction.** The jobscript that ran
carries an absolute `cd <rundir>` into a directory that exists nowhere else, so
replaying it verbatim fails on its first line. `job.sh` is therefore kept
untouched and `run.sh` rewrites that one path with a visible `sed` — the
transformation is auditable instead of being baked into a file that claims to be
the original. Confusing the two would be the whole problem: one is what a
referee checks, the other is a convenience.

**What counts as an input is declared, never inferred.** The run directory is
split by name — what the wrapper writes (`stdout.log`, `exit_code`, `pid`…) is a
result, and copying it into `inputs/` would let a replay start from its own
answer. Everything else a job read is passed in by the caller. Nothing guesses,
because a closure inferred wrongly is precisely the failure a capsule exists to
prevent: it would look complete.

**And the gap is not silent.** `external_references` lists names that appear in
the inputs, look like files, and are not in the capsule. On a QE deck it reports
the `.UPF` — the measured fact of §7, *the image ships no pseudopotentials, they
come from the host's `$HOME`* — **with nothing here having been taught what a
pseudopotential is**. `replayable` is then `false`, and it is a conclusion, never
an input: it flips only when the script, the run directory, the container and
every reference are all accounted for. A capsule is allowed to be incomplete; it
is not allowed to look complete.

The check over-reports on purpose — an executable satisfied by the container
lands in the list too, which is not a false positive but an external dependency
worth confirming. One measured calibration: the extension must start with a
letter, or a QE deck reports its atomic mass (`H 1.008 H.pbe-….UPF`) as a missing
file, and so does every version number in every input. A list that cries wolf is
read once and then ignored.

Two more things the capsule states rather than resolves: an **archive address**
beside the digest, because a digest proves the bytes were those and does not
promise you can still obtain them — `UNKNOWN` in writing when nobody says where;
and a **disagreement between the two jobscripts** it receives, ours from the
registry and the machine's from the fetch. If something rewrote the script
between submission and execution, that is the most important sentence a capsule
could contain, so both copies are kept and the difference is noted.

#### The acceptance: replayed where nothing of the author remains

`provenance/replay.py`, and `python -m provenance.replay <capsule>`. Three things
are taken away: **the environment**, rebuilt from an allowlist rather than
filtered — what leaks is by definition what nobody thought of, and only `PATH`
survives because a clean machine has one; **`$HOME`**, pointed at an empty
directory, which is the one that finds pseudopotentials since apptainer
auto-mounts it; and **the neighbourhood**, the capsule being copied somewhere
fresh so a relative path cannot walk back into the tree it came from.

**And it compares results rather than trusting the exit code.** Measured on two
real jobs, one reaching through `$HOME` for a file the capsule never carried:

| | at build | clean replay | reproduced |
|---|---|---|---|
| reaches into `$HOME` | flagged, `replayable: false` | **exit 0**, `differ: energy.out`, `differ: exit_code` | **no** |
| self-contained | — | exit 0, everything `match` | **yes** |

The trapped run **exits 0**. The wrapper runs the command in a subshell and
records its status in `exit_code`, so the script succeeds while the calculation
failed — §11's rule arriving exactly where it was predicted. Nothing but
re-hashing the recorded results tells the two rows apart.

Results that cannot match are named `volatile` rather than counted as failures:
a pid, a start time, an end time — and `job.sh`, which the replay rewrote itself,
since comparing the rewritten copy against the original would report the
transformation we asked for as a regression. And `reproduced` is false when
**nothing** was compared, the `dead_letters = 0` rule once more.

Two things this found, both real:

- **Carrying the file does not fix a script that reads `$HOME`.** `run.sh`
  rewrites the run directory, not the home directory. So the capsule now detects
  `$HOME`/`~` in the jobscript **at build time** and says the method has to name
  a path a capsule can carry — better found there than by whoever is trying to
  reproduce the result;
- **the input/output split was wrong.** It filed anything not on a fixed list of
  wrapper files as an input, so a code's own output (`pw.out`, an `.xml`) landed
  in `inputs/` — the replay copied the answer in before recomputing it, and the
  comparison proved nothing. `hpc_submit` now records what it **staged in**, and
  a fetched file is an input only if it was given to the run. No list of output
  names could have worked: nothing here knows what files a code invents.

What is still **not** done: **no capsule has been replayed inside a container.**
Everything above runs the jobscript directly, so the container reference is
recorded and never exercised — which is the half where a mutable tag or a missing
archive would show up. `code_artifact_hash` is also still written by nobody.

#### The promotion gesture

`platform_backend/capitalisation/promotion.py`, four routes under `/methods`, and
`MethodReview.tsx` behind a **Capitaliser** button beside the composer.

**The button adds a message, not a capability.** It fetches a server-held
distillation prompt and sends it into the ordinary conversation; the agent writes
`method_draft.md` into its own workspace with the `write_file` it already has.
No new tool, no access to the library, and the user sees in the transcript what
the agent was asked — which they should, since they are about to judge the
result. The prompt lives server-side because it is a prompt: it will be corrected
as we learn what a good draft looks like, and one living in TSX is one nobody
versions.

**All the value is in the review, and the screen is built as a diff editor.**
Updating a method — *this deviation happened twice, fold it in* — will outweigh
creating one within months, and the two are the same screen only if it was a diff
from the start. When the draft's id already exists, the previous version is
fetched and shown line by line against it (an LCS in thirty lines; a dependency
for this would be a dependency to keep).

**The neighbours are shown above the editor**, deliberately. Making capture
pleasant manufactures a pile, so what already covers the ground has to appear
before a blank file does: the most frequent correct outcome of *save this method*
is noticing that one exists and enriching it.

**Errors refuse, warnings do not.** A draft has no capsule and no validator by
definition, and failing on that would make the gesture impossible to complete. An
error is different — a `derived` slot naming a pack that will not be attached is
a number nobody will re-decide. A method naming a pack nobody installed is
refused too, because saying so now is cheaper than three steps into a run.

Two smaller decisions that are not details. **The validator is stamped from the
authenticated session**, never read from the draft — a file that named its own
validator would be signing for somebody. And **a version is never replaced
silently**: promoting over an existing one takes an explicit *Remplacer*, because
a method that changed under a version somebody cited is the failure versions
exist to prevent.

#### The capsule's trigger, and the binding

`platform_backend/capitalisation/capsules_api.py`: `POST /capsules` freezes a job, `GET
/capsules/jobs` lists what could be, `POST /capsules/{id}/replay` runs the
acceptance. Until it existed a capsule was built by calling a function, so
nobody built one and the promotion gesture had nothing to bind to.

**The server does the fetch.** It could have waited for the agent to have
fetched a run directory somewhere, but "somewhere" is not a closure anybody can
build on, and finding out where would mean parsing the tool's prose.
`hpc_fetch` takes an explicit `_root`, so the backend writes into the user's
workspace and nowhere else — the confinement the agent gets, applied to the
server.

**A handle is named, never guessed.** Freezing "the last job" picks the wrong
one the moment two ran, so the review screen lists what has been submitted and
somebody chooses. Freezing is idempotent per job rather than per click: two
capsules of one run are two citations of one thing, and the day someone compares
them the difference will be a timestamp.

**And the binding closes.** The review offers the frozen runs and chooses none —
attaching the wrong one would make the method's own test pass against something
it does not describe. `reference.capsule` is stamped by the platform at
promotion, like the validator and for the same reason: it is what turns a claim
into a reproducible one, and it must come from what this session knows was
frozen rather than from a line an agent wrote.

Verified end to end through the routes, on jobs submitted to a localhost
machine — including the one that matters: a job reaching into `$HOME` for a file
the capsule never carried is flagged at freeze time **and** replays with
**returncode 0**, caught only by `differ: energy.out`.

#### The Methods page, and why it is not a pack panel

`components/Methods.tsx`, in the sidebar after Packs. **It does not go through
`pack_kit.panels`**, and that was a wrong call corrected: the entry-point
contract exists to embed a *library's own* interface without rewriting it —
always-on-memory's graph UI, agent-slapsci's transcript. The method library ships
no interface; it is served by this platform's own routes. Routing it through a
provider would add an indirection and nothing else. §3's rule — *never
hand-write a tab in `Packs.tsx`* — is about a kit's panels, which this is not,
and `Packs.tsx` is untouched.

Two halves. **Bibliothèque** lists what exists with its slots colour-coded by
kind, and says in the row itself what decides whether a method can be trusted:
*sans capsule — une affirmation*, *non validée*. Opening one returns the file
**verbatim**. Files that are in the library and are not methods are shown rather
than dropped, as are dependencies nobody can satisfy.

**Runs gelés** is the half that earns the page. Each capsule states what it
admits to — incomplete, and what it is missing — and carries a **Rejouer**
button that runs the acceptance and prints the per-result comparison. It is
where *a reader verifies by re-running instead of trusting* stops being a
sentence in this document. The verdict shown is `reproduced`, never the exit
code, with the reason written on screen.

**Browsing is a consultation; capitalising is an action on a session.** The
first lives here, the second beside the composer. A *create a method* button on
this page would be a second path to the same object, and only one of them goes
through the review.

#### The method format, and what it refuses to call a method

`methods/`, its own package beside `provenance/`, because a method is a
first-class object of this architecture and not a detail of pack-kit.
`method_library/_template.md` is the reference — copy it, do not edit it. The library is a **separate directory from the package**: merged, the template and every `.md` under `src/` and `tests/` were indexed as methods, and a head agent looking for existing work planned from placeholders. A leading `_` means "not a method", as `packs/_template/` already does.

**The three kinds of slot are a discriminated union, not one model with optional
fields.** A `derived` slot with no `owner` and no `rule` is therefore a *parse*
error rather than a lint, which is the difference between a rule that holds and
a rule that is remembered — and a derived slot recording only a number is
precisely what a frozen value wearing the word "derived" looks like. Unknown keys
are refused on every model too: pydantic ignores them by default, so a `value:`
written on a `given` slot vanished and the author believed it took. In a format
humans hand-edit, a silently dropped key is the worst outcome available.

**Two levels, and the line between them is the point.** An **error** means the
file is not a method and would mislead — a `derived` slot naming a pack outside
`requires:` (nothing will ever re-decide it), an unpinned `uses:` (the method
means something else next month with nothing in the file to show for it), a
required pack given as a path. A **warning** means it is a method and a weak one:
no reference capsule, so it is a claim rather than a reproducible one; no
validator, so it has not been through §9's one structural step. Warnings do not
fail, because the capture gesture writes drafts and a method has to exist before
a human corrects it. `--strict` is what a shared library would gate on.

**Refusal is separate from validation and stronger.** Every `requires:` goes
through the same `Pack.refusal()` that `use_pack` performs — §11's reasoning,
where the threat is not the user — so a method cannot pull in a pack declaring
`web` and widen an agent's reach with nobody deciding anything. What it does not
yet do is bound a method to the packs a *session* already granted; that half is
owed.

**The library is the directory**, no index file and no database. A malformed file
is **reported, never skipped**: skipping answers "no such method" for a method
that exists and is broken, and sends someone to write it a second time. And
`neighbours()` exists for one moment — the review screen, right after someone
clicks *save this method*. Making capture pleasant manufactures a pile, so what
already covers the ground has to appear **before** a blank file is offered. It
ranks on what makes two methods the same job (the packs, the slots, the
container) and puts the title last, because two people naming one thing
differently is the normal case and is exactly what the human is there to judge.

#### `system_packs/methods`, and where the obligatory lookup lives

The pack owns the machinery — the ontology, the memory, the maintainer surface —
and its ontology is where two rules become structural rather than remembered.

**A failure is a class, not a flag.** `mth:Pitfall` is `owl:disjointWith
mth:Method` and carries its own predicates (`whileAttempting`, `symptom`,
`cause`, `avoidedBy`, `observedIn`). A query for a method **cannot** return a
pitfall — the way the four surfaces work, and not by a filter somebody remembers
to apply. Negative knowledge is kept, and it enters a context only when asked for
by name. That was the condition: the head agent must never see a failed thing
without knowing it failed.

**A slot's kind is its class.** `given`/`derived`/`fixed` are three classes, and
`mth:decidedBy` and `mth:rule` have `mth:DerivedSlot` as their domain — not
`mth:Slot`. A fixed slot therefore cannot claim an owner, which is what a frozen
number with a story attached would look like. It is the same move as the
discriminated union in the format, made again in the graph, because the extractor
derives its pivots from `rdfs:domain` and the schema is what decides what can be
said at all.

**The obligatory lookup belongs to the head agent, not to a delegation.**
`find_method`, `read_method` and `list_methods` are wired into
`system_packs/conversation` as well, and its prompt makes the check mandatory: *before
planning a calculation, call `find_method`*. Two reasons, both load-bearing. A
pack reachable only by delegation is reached only when the head agent already
suspects a method exists — and "compute the atomisation energy of N2" contains no
word that says "method", which no amount of semantic routing would fix.
And delegating the *lookup* is fine while delegating the *restitution* is not: a
delegate's answer is written by its own model, so the procedure would come back
reworded. `read_method` returns the file byte for byte, into the context of the
agent that will act on it. The pack's lead stays worth attaching for exploration
and curation, where a reworded answer is acceptable.

**Nothing has been ingested; the graph is empty**, and that is deliberate rather
than forgotten. The renderer that turns a method file into what the extractor
reads is not written, because there are no methods yet — the promotion gesture
does not exist, the library holds one template, and building an ingestion against
zero input means guessing at extraction quality with nothing to measure it
against. `find_method` reads the directory directly, so the tools work and
`query_memory` answers nothing, which is the honest state. When it is written,
one rule carries over: **one source id per method file, purged before it is
re-read** — a method is edited, and a re-ingest without `purge_source` leaves the
old and the new statement asserted side by side with nothing flagging the
contradiction.

---

## 9. The human in the loop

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

## 10. Status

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
| **the object store** | `provenance/store.py` — the bytes the provenance hashes had always named and nobody kept. Content-addressed on the digest format `chat.py` was already writing, so records that predate it resolve unchanged; atomic writes, digests validated before they reach the filesystem, objects read-only on disk, `verify_all` for integrity. Both chat routes write through it, and the tests resolve a prompt, a reply, a tool's arguments and its result **back to their bytes through the real endpoints** — §8 |
| **the run record** | `remote_executions` was in the schema and written by nobody: provenance covered the conversation and none of the calculation. `platform_backend/execution/runs.py` reads `hpc_remote`'s own `jobs.json` — never the tool's prose — and a set difference over job handles says which jobs a turn started. `hpc_submit` now keeps the **jobscript** it built, so `script_hash` resolves to what ran rather than to what was asked for. `stdout`/`stderr` stay absent on purpose: `hpc_output` clips. Verified end to end through `/chat/stream`, and the timing assertion is mutation-checked — §8 |
| **hpc_remote, repatriated** | the tools ship inside `packs/remote_execution/tools/hpc_remote/` instead of being installed from an untracked directory in a sibling `remotemanager` checkout. Loaded by the pack through `file:` and by the backend through a path; `tools-for-agent-hpc` is gone from both pyprojects. Naming the module file rather than the re-exporting package makes `SUPPORTS_EXPLICIT_ROOT` structural |
| **the capsule** | `provenance/capsule.py` writes the format, `platform_backend/capitalisation/capsules.py` assembles it from the registry, the pack's container and the fetched run directory. `job.sh` kept verbatim as evidence, `run.sh` generated with one visible `sed` over the absolute rundir. Measured: a job submitted, fetched, frozen and **replayed in a directory that never existed**, same result. `external_references` reports the `.UPF` a deck names and the capsule lacks — the pseudopotential trap caught with no QE knowledge anywhere — and `replayable` is a conclusion that stays `false` while anything is unaccounted for. **Not** yet replayed on a clean machine with an empty `$HOME`: that is the acceptance, and it is owed — §8 |
| **the acceptance** | `provenance/replay.py` — a capsule re-executed with an empty `$HOME`, an environment rebuilt from an allowlist, and the whole thing staged away from its own tree. Results are **re-hashed against the manifest**, not judged by the exit code: measured on two real jobs, the one reaching into `$HOME` for a file the capsule never carried **exits 0** and is caught only by `differ: energy.out`. `volatile` names what cannot match by construction. CLI: `python -m provenance.replay <capsule>`. **Not** yet run inside a container — §8 |
| **the method format** | `methods/` — the three kinds of slot as a discriminated union, so a `derived` slot without an owner and a rule fails to parse rather than to lint; unknown keys refused everywhere, because a `value:` silently dropped from a `given` slot is the worst outcome a hand-edited format has. Errors ("this is not a method") kept apart from warnings ("it is, and weak"), `refusal()` on `requires:` through the same `Pack.refusal()` as `use_pack`, a library that reports malformed files instead of skipping them, and `neighbours()` for the review screen. `python -m methods <file> --packs-root packs`. Consumed by nobody yet — §8 |
| **`system_packs/methods`** | the library's index: an ontology where `mth:Pitfall` is `owl:disjointWith mth:Method` — so a query for a method **cannot** return a failure, structurally — and where `mth:decidedBy` has `mth:DerivedSlot` as its domain, not `mth:Slot`. Read-only tools over the files, and `find_method`/`read_method`/`list_methods` wired into **`system_packs/conversation`** so the lookup is the head agent's obligation rather than a delegation it has to think of. Every pack and admin config validates. The graph itself is **empty**: no ingestion, deliberately, until there are methods — §8 |
| **the promotion gesture** | a **Capitaliser** button that adds a message and no capability: the agent distils a draft into its own workspace, the platform promotes it. The review screen is a **diff editor** — the previous version fetched and shown line by line when the id exists — with the neighbours *above* the editor, because the most frequent correct outcome is enriching a method rather than creating one. Errors refuse and warnings do not; the validator is stamped from the session, never read from the draft; a version is never replaced without an explicit act. **Not** bound to a capsule yet, since nothing builds one — §8 |
| **the capsule's trigger** | `POST /capsules` fetches a job's run directory **server-side** and freezes it; `/capsules/jobs` lists what could be; `/capsules/{id}/replay` runs the acceptance. Idempotent per job, and the handle is named rather than guessed. The review screen offers the frozen runs and chooses none, and `reference.capsule` is stamped by the platform at promotion — so a method stops being a claim. Verified through the routes on real localhost jobs, the trapped one included — §8 |
| **the Methods page** | the library and the frozen runs, in the sidebar after Packs. **Not** a `pack_kit.panels` panel — that contract embeds a library's own UI, and this one has none — so `Packs.tsx` is untouched. Rows say *sans capsule — une affirmation* and *non validée* where those hold; opening a method returns the file verbatim; each capsule carries a **Rejouer** button running the acceptance and showing the per-result comparison rather than the exit code — §8 |
| **instantiation** | `methods/instantiate.py` + `POST /methods/{id}/plan` and `/instantiate`. `run:` is a list of steps sharing one run directory; the files are `name → sha256` beside the method, taken from the capsule at promotion and verified to *cover* what ran. A witness is offered only while the givens have not moved, and how each value was resolved (`typed`/`carried`/`witness`/`pack:…`) travels into the capsule. **A method with no `derived` slot runs with no model anywhere** — measured end to end. Steps in different containers are refused rather than half-run — §8 |
| tests | **421** in agent-slapsci, **441** here, frontend typecheck clean |

### Designed, owed

- **`derived`/`asserted`, `authorityRank`, `supersedes`** — §5. The largest gap.
- **the contract** — §6. Nothing implemented.
- **methods and capsules** — §8. Steps 1, 2, the method format and
  `system_packs/methods` landed. What is owed, in order:
  **ingesting method files into the graph** — the renderer is not written, so
  `query_memory` on that pack answers nothing; deliberate until methods exist,
  and it needs one source id per file with `purge_source` before each re-read.
  **Replay inside a container** — every replay runs the jobscript directly, so
  the recorded image is never exercised and a mutable tag or a missing archive
  would not show. `REPLAY_TIMEOUT` also says where this stops: a real
  calculation exceeds it, and the acceptance then belongs in a job rather than
  in a request.
  **A session bound to what it granted** — `refusal()` says whether a method's
  packs are attachable at all, not whether *this* conversation may attach them.
  **`code_artifact_hash`**, still written by nobody. Then the **fingerprint**.
- **the workflow form** — §8, *a workflow is one method with several steps*. In
  order: the **publication guard** (a method may not name files it does not
  carry — today, publishing without a capsule keeps the digests and copies
  nothing, so the library can hold a method whose first instantiation fails);
  then `files` and `needs` moving onto the **step**, with one capsule per step;
  then the **sequencer** — a persisted state machine per step over
  remotemanager's transports, which is what turns `instantiate`'s 501 into an
  execution. No conditionals, no loops, no fan-out: a parametric sweep is one
  method instantiated N times and must stay a separate feature.
- **`ontologies/container.ttl`**, which `observations.ttl` already writes against
  under `cnt:` with no schema defining it. It was owed together with
  `packs/local_execution`; that pack landed as `packs/remote_execution` and the
  schema did not follow, because the pack reads DIAMOND's graph rather than
  filling one of its own. It still gives the `diamond-catalogue` source a home:
  registry paths belong there, not in a calculation ontology.
- **the local/HPC control itself** — §7. Half of it landed: mounting a container
  declares it as a machine and makes it the default, stopping it withdraws it
  (`platform_backend.execution.machines`, called from start/stop of a sidecar). What is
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
- **approvals on** — §9.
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

## 11. What we learned the hard way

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
