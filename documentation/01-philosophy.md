# 1 — Philosophy: what ExaNum is for

## 1.1 The problem has moved, and the tooling has not

DIAMOND publishes roughly **24 containerised simulation codes** and **3
workflows**. Two of those three are AiiDA workflows.

That ratio is the entire diagnosis. Containerisation solved deployment — installing
Quantum ESPRESSO no longer costs three days. It solved nothing about expertise:
knowing what to feed it still costs three years.

| what blocked yesterday | what blocks today |
|---|---|
| compiling, linking, finding libraries | choosing the code that answers the question |
| porting between machines | writing a physically correct input |
| reproducing an environment | **knowing a result is wrong when nothing crashed** |

The third row is the one that matters. A wrong cutoff, a cell too small for the
bond, an unpolarised atomic reference for a species with unpaired electrons —
each produces a number, none of them crashes, and none of them is caught by a
schema, a linter or a return code.

## 1.2 The answer: one expert agent per containerised code

**One container = one pack = one expert agent**, identified by the image's
**digest** — never its tag, because `latest` is mutable and two runs six months
apart under it are not comparable.

A pack carries that code's documentation as an **ontological memory**, plus the
prompts, tools and container declaration that let it act. It never ships a model:
the host decides which LLM serves it, and the user's own choice comes first.

The precedent exists: a BigDFT expert agent, taught from its tutorials, writes a
complete atomisation-energy function from an `.xyz` file. ExaNum generalises that
result and makes it **traceable, correctable and transferable**.

## 1.3 What ExaNum is not

Stated as refusals, because each one is a boundary someone will try to cross:

- **Not a replacement for SLURM, AiiDA or CWL.** It *produces* what they run.
- **Not an in-situ analyser.** An LLM has no place in a billion-atom loop. It
  configures the detector and reads the events the detector emits.
- **Not a physics checker.** A positive-definite elastic matrix is
  `numpy.linalg.eigvals`, not a language model.
- **Not a guarantee that a result is right.** It guarantees you know **where it
  came from**, **who validated it**, and **what was believed before**.

## 1.4 Five commitments that shape every file in the repository

### The coupling rule — four verbs, fixed in advance

The agent layer never speaks to a scheduler. It speaks to:

```
submit(campaign, machine) → handle
poll(handle)              → state
fetch(handle)             → results + addresses of what stayed remote
cancel(handle)            → ø
```

`remotemanager` implements them today (via `packs/remote_execution/tools/hpc_remote/`).
A credential-free suite will implement them tomorrow. **Nothing above moves.**
This is the only abstraction committed to in advance, precisely because it is the
only one already known to be replaceable.

### Machinery travels; models do not

A pack is prompts, an ontology, a memory, tools, a container reference and a test
set. Which LLM serves it is a **deployment** decision, resolved by
`pack_kit/llm_policy.py` with a ranking that is not a preference:

1. the **user's own choice** — sovereignty (prompts must not leave for a
   publisher's service by default) and reproducibility (the model that produced a
   result belongs in its provenance);
2. what the pack's publisher offers, if anything;
3. what the pack's config happens to declare — a default, not an intent.

### An ontology does not buy truth — it buys the ability to refuse

Three things, and only the third approaches truth:

1. **Vocabulary closure** — a model cannot invent a predicate. This kills a class
   of hallucination, but a schema-valid triple can still be false.
2. **Attribution** — who asserted it, when, with what authority, in what scope.
   That makes a claim auditable, not true.
3. **The ability to refuse.** A `mean()` function is valuable not because it is
   always right, but because given a string it *raises*. The same is asked of a
   specialist: not that it is right inside its boundary, but that it knows where
   the boundary is and says so.

So: a memory **of the bounded and the attributed**. Less flattering, far more
solid. And three warrants that are never mixed:

| kind | example | warrant | scope |
|---|---|---|---|
| **derivable** | "this run gave −15.83 Ry" | the parser, replayable | that file |
| **observed** | "this image's XML is in Hartree" | one dated measurement on one digest | that digest |
| **normative** | "an isolated atom requires nspin=2" | an expert, validated | a class of problems |

The middle row is the dangerous one: not derivable, and not general. **Scope is
part of the fact, never of the prose around it.**

### A method freezes the decisions; a script freezes the numbers

The naive form of capitalisation is a parameterised script, and it fails on its
first re-use, quietly. An atomisation energy that worked for H₂, replayed for N₂
"by changing the atoms", keeps hydrogen's cutoff, keeps a cell that does not hold
the N≡N bond, and keeps an unpolarised atomic reference. Every one of those
produces a number and none of them crashes.

So a method's inputs are **slots that say who decides them and when**:

- `given` — the user supplies it at instantiation;
- `derived` — the owning **pack is asked again**, from a recorded rule. The value
  the originating run used stays beside it as a *witness*, never as a default;
- `fixed` — verified once and frozen. Changing one is a new version of the method.

> A witness is never a default. Reusing one system's value for another is the
> exact failure this platform exists to prevent.

### The human validates a method, not an execution

Nobody will approve 80 relaxations, and someone clicking "yes" 80 times has
stopped validating. A researcher looks **once** at what an agent proposes,
corrects it, validates it; subsequent runs are autonomous.

| point | nature | intended frequency |
|---|---|---|
| **validating a method** | **structural** | once per method |
| approving a cost above a threshold | budgetary comfort | rare |
| arbitrating an entity merge | safety | rare |

The consequence is the interesting part: the loop **decreases** with use instead
of accumulating. A validation is tied to a **pack version**, so a new container
digest returns the human to the circuit — unpleasant and correct, since the input
format may have changed.

## 1.5 What this makes possible

```mermaid
flowchart LR
    A["A question in the user's own words"] --> B["Method lookup<br/>find_method — before planning"]
    B -->|found| C["Slots to fill<br/>given / derived / fixed"]
    B -->|nothing| D["Specialist packs<br/>plan it from documented knowledge"]
    C --> E["Run — deterministic when no derived slot"]
    D --> E
    E --> F["Capsule: bytes, container digest, jobscript"]
    F --> G["Capitalise → new method, human-validated"]
    G -.-> B
```

Concretely, and in the order the value arrives:

1. **An answer that cites its source.** The head agent is required to say whether
   a number came from a pack's memory, from the user, or from its own reasoning.
   The third is the one that must never be mistaken for the first two.
2. **A calculation that names its target.** Nothing runs until a container is
   mounted; the head agent reads the target, its working directory and whether it
   schedules, before saying a word about how the work will run.
3. **A run that can be handed to someone else.** A capsule holds the jobscript
   verbatim, the inputs it was given, the container reference and digest, and a
   `run.sh` that rebuilds a work directory — with one visible `sed` over the
   absolute run directory, because `job.sh` is *evidence* and `run.sh` is a
   *reconstruction*.
4. **A second calculation that costs a fraction of the first.** The method is
   re-instantiated for a different system; only the `derived` slots are re-decided,
   by the packs that own them, with the differences shown to the user before
   anything runs.
5. **A library that grows in depth, not in width.** Methods `use:` other methods,
   pinned to a version. Composition is what turns a pile of scripts into a corpus.

## 1.6 The honest limits, stated up front

- **`derived` / `asserted` layering, `authorityRank`, `supersedes`** — the
  mechanisms that make a human correction survive the next consolidation — are
  designed and **not built**. This is the largest gap.
- **The contract** (a negotiated slot sheet validated *before* work starts) is
  designed and not built.
- **Multi-step workflows** exist in the format (a `run:` is a list of steps) but
  steps in different containers are **refused rather than half-run**, and one
  capsule freezes one job.
- **Approvals** are implemented in the agent layer and deliberately **off**:
  turning the gate on before the frontend answers it would hang every write.
- **A shared results memory** — so the head agent knows a value has already been
  computed and need not be recomputed — is **not built**. It is specified in
  [`08-roadmap.md`](08-roadmap.md#31-the-shared-results-memory), and it is the
  single highest-leverage item left.
</content>
