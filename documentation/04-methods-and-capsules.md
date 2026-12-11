# 4 — Methods and capsules: how knowledge is capitalised

Two objects, and confusing them is the mistake.

| | **method** | **capsule** |
|---|---|---|
| what it is | the *class* — how one goes about it | the *instance* — what actually ran |
| mutable | yes: correctable, versioned, human-validated | no: frozen bytes |
| holds | slots, rules, owners, prose, commands | jobscript, inputs, results, container digest |
| package | `methods/` | `provenance/capsule.py` |
| lives in | `method_library/` (shared, not per user) | `capsule_store/<user>/` |

A method without a capsule is **a claim**. A capsule without a method is **a run
nobody can repeat for another case**.

---

## 4.1 The method format

Markdown with YAML front matter — and that is a decision. The executor is an
agent, not a DAG engine; what is needed is a procedure document a physicist will
actually correct. The body is preserved **byte for byte** through a load/dump
cycle, because a format that reflows someone's prose is a format they stop
editing.

```yaml
---
id: devuser/simpson_integration_bash_python     # owner/name — namespaced from day one
version: 0.1.0
title: Simpson integration to a stated tolerance
requires: [remote_execution]                    # packs this method needs attached
uses: [someone/total_energy@1.2.0]              # other methods, each PINNED
container: oras://…/quantum-espresso.sif
inputs:
  integrand:      {kind: given,   type: expression}
  n_intervals:    {kind: derived, owner: remote_execution,
                   rule: "double until |I_n − I_2n| < tol",
                   witness: {value: 200, for: "e^{-x²} on [0,3]"}}
  interpreter:    {kind: fixed,   value: /usr/bin/python3, why: "measured in the image"}
run:
  files:   {integrate.py: "sha256:…", params.txt: "sha256:…"}   # bytes live BESIDE
  docs:    {README.md: "sha256:…"}                              # for a READER only
  upload:  []
  steps:
    - name: integrate
      command: "python3 integrate.py {n_intervals}"
      outputs: [result.txt]
checks:
  pre:  ["the interval is finite"]
  gate: []
  post: ["the error bound is below the requested tolerance"]     # THE one that matters
reference:
  case: "e^{-x²} on [0,3]"
  capsule: capsule-9f2a41c0b7de
  given:  {integrand: "math.exp(-x*x)"}        # a RECORD, never a default
validated_by: devuser
validated_on: 2026-08-10
---
Prose. Preserved verbatim. This is what a physicist reads and corrects.
```

### The three kinds of slot, as a discriminated union

```mermaid
flowchart TB
    S["Slot"] --> G["given<br/>the user supplies it at instantiation"]
    S --> D["derived<br/>the OWNING PACK is asked again<br/>owner + rule REQUIRED"]
    S --> F["fixed<br/>verified once and frozen<br/>changing one = a new version"]
    D -.->|"beside it, never as a default"| W["witness: the value the<br/>originating run used, and for what"]
```

A union rather than one model with optional fields: a `derived` slot with no
`owner` and no `rule` is then a **parse error**, not a lint — which is the
difference between a rule that holds and a rule that is remembered. It is also
exactly what a frozen number pretending to be a decision would look like.

`extra="forbid"` on every model. Pydantic ignores unknown keys by default, which
means a `value:` written on a `given` slot vanishes and the author believes it
took — a default nobody agreed to, under the word "given". In a format humans
hand-edit, a silently dropped key is the worst outcome available.

### Two rules about what belongs to a method

- **The container belongs to a method; the machine does not.** The image fixes the
  code version, which is what the results depend on. *Where* it runs is chosen each
  time — the same container on a laptop, a cluster, a national centre — so a slot
  naming a machine is `given`, never `fixed`, and the validator warns when one is
  frozen. A method that fixed its target would be unusable everywhere except the
  desk it was written at.
- **`run:` is a LIST of steps, and its files live beside it.** An atomisation
  energy is a total energy run three times; a calculation followed by a rendering
  is two images. Steps share one run directory so a later one reads what an earlier
  wrote. Fifty lines of script inside the front matter would cost the format its
  one property — that a person reads and corrects it — so the bytes live in a
  directory beside the method and the front matter carries `name → sha256`.
  `docs` are **separate from `files`**: a README in `files` lands in the run
  directory, becomes an input of the next capsule, and muddies the input/output
  split.

Check one with:

```bash
uv run python -m methods method_library/ --packs-root packs
```

`refusal()` runs `requires:` through the same `Pack.refusal()` as `use_pack`.
A leading `_` means "not a method" (`_template.md`) — the convention
`packs/_template/` already uses, added after `template.md` and every `.md` under
`src/`/`tests/` were indexed as methods and a head agent planned from placeholders.

---

## 4.2 Capitalisation: turning a session that worked into a method

The gesture is a button — **Capitaliser**, beside the chat composer — that adds a
*message* and no capability.

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant FE as MethodReview.tsx
    participant BE as methods_api.py
    participant DI as distiller (own controller key)
    participant PR as provenance + object store
    participant HR as hpc_remote jobs.json
    participant LIB as method_library/

    U->>FE: Capitaliser
    FE->>BE: POST /methods/promotion/distil {session_id}
    BE->>PR: session_digest — rebuild the session from records + bytes
    BE->>HR: the session's SubmittedRuns: command, uploads, machine, image
    BE->>DI: one agent, NO TOOLS, output_schema = draft_schema.yaml
    DI-->>BE: one structured JSON draft
    BE->>BE: write_draft — stage run files, template them, round-trip check
    BE-->>FE: method_draft.md + adjusted / errors / warnings
    U->>FE: review — slots, chosen runs, problems, neighbours
    U->>BE: POST /capsules {handle} — freeze the run(s)
    U->>BE: POST /methods/promotion/promote {capsule, run_files, docs}
    BE->>LIB: owner__name-version.md + a directory of bytes beside it
```

### Why the write is not a tool

Every other pack's memory is taught from documentation written by people who know
the code. This one would learn **from its own successes**, and its only guard is a
human validating each method once. A `store_method` in a model's hands would put
one tool call between an accident and a prescription with authority 100.

So: the agent writes a draft into its compartment, and the **platform** promotes
it. A draft with **errors** is refused; **warnings** are not — a draft is by
definition unvalidated and has no capsule yet.

### The split that runs the distiller

> **What the runs were is a fact. Which of them the method is made of is a judgement.**

The distiller was once asked for the whole method, and every field that was a
*fact* came back paraphrased: `hpc_submit(command=…)` as a step's command, fetched
`result.txt` files listed as inputs, and an id with no namespace — where inventing
one would have signed for somebody. All three were in `jobs.json` and the session,
exact, the whole time.

| the model answers | the platform reads from its own record |
|---|---|
| `run_handles` — which runs are the method | the command, the uploads, the image, the owner |
| the slots and their kinds | the digests |
| the rules, checks, substitutions, prose | the container, when the chosen runs agree |

A model cannot introduce a difference in what it is never asked to repeat.

### Four guards, each bought by a measured failure

1. **`propose_method` is gone; the draft is a structured answer.**
   `create_tool_from_function` emits **flat** types — a `dict` parameter reaches
   the model as `{"type": "object"}` with no `properties`. Told a field was "an
   object", it invented: `witness` as a plain sentence on a `given` slot, refused,
   retried, a different wrong shape each time. It had never been shown one, so
   refusing again could not teach it. Now `methods/draft_schema.yaml` describes the
   draft **as data**, `schema_from_yaml` turns it into a pydantic model, and its
   JSON Schema is the distiller's `output_schema:`.
2. **Never retype a file.** `run_files` names paths; the platform reads the bytes.
   To template one, `substitutions` quotes the literal that should become a slot —
   and a literal that is not in the file is **refused rather than applied**,
   because a substitution that silently missed leaves this run's own value frozen
   inside a file claiming to be parameterised.
3. **A file with no `{slot}` is the one mechanical proof that a draft describes a
   CASE.** Measured: a distiller handed 24 000 characters — a derivation, an error
   bound, a convergence check — answered with **one** slot and left `params.txt`
   holding `0.0 3.0 200` verbatim. Nothing refused it: the file is valid, the
   digests match, the method publishes, and instantiating it for another integral
   would silently recompute this one. `promotion.frozen_on_its_own_case` warns per
   file. It cannot live in `methods.validate`, which judges a `Method` — digests,
   not bytes.
4. **A workspace is a desk, not a run.** `run_inputs` takes the list `hpc_submit`
   staged, never the workspace's contents: an early version shipped two empty
   notebooks and an unrelated Mandelbrot script into the context of a Simpson
   integration. Empty means empty — a list to guess from is worse than no list.

### The reference case, and why witnesses were unobservable

`resolve()` drops every witness unless it can compare the givens against the
reference run's. Those were read from `<capsule>/instantiation.json`, **a file
nothing has ever written** — so the comparison always answered "unknown", every
witness was always dropped, and the rule *looked* like it worked because its
conservative branch is indistinguishable from its correct one.

The reference case's values now live under `reference.given` — never on the slot,
where a value on a `given` slot would be the default nobody agreed to. The capsule
still outranks it: **a manifest is a measurement, `reference.given` is a model's
reading of a transcript.**

---

## 4.3 Instantiation: one method → one concrete run

```mermaid
flowchart LR
    R["resolve<br/>every slot gets a value AND a record of who decided"]
    V["review<br/>the person sees the diff against the run that established it"]
    N["render<br/>files and commands, {slot} substituted, digests verified"]
    R --> V --> N --> RUN["submit"]
```

### How a value was resolved travels with it

`typed` · `carried` · `witness` · `pack:<name>` — into the capsule. A run whose
`derived` values came from a model is not the same evidence as one where a person
typed them, and six months later nothing else distinguishes a truth run from a
suggested one.

A person may decide a `derived` slot themselves — that is the **deterministic
mode**, no model in the loop — and it is recorded as `typed`. Attributing it to the
pack would be the flattering lie, the one that makes it impossible to tell later
which values a specialist actually decided.

> **A method with no `derived` slot runs with no model anywhere.** Measured end to
> end.

### The staleness rule

A witness is offered **only while the givens have not moved**. The moment a
`given` changes, every witness is dropped and the slot is reported as needing a
decision. That is the physics, not a policy: a cutoff that followed hydrogen's
pseudopotential is wrong for nitrogen.

### Rendering, and the two grammars that collided

`integrate.py` writes its result with `f"{result:.8f}"`. The old `fill` checked for
missing slots with a bare-identifier regex — so `{result:.8f}` was not one — and
then substituted with `string.Formatter().vformat`, which parses **every** field it
finds: it looked `result` up among the slots, missed, and killed the rendering of a
well-formed method one line after reporting nothing missing. One grammar now:
`{bare_name}` is substituted, every other brace passes through. A Python f-string,
a LaTeX macro and a JSON body all survive being run files.

Every run file is **re-hashed against its digest before substitution**. A method
whose script has been edited since it was validated is not the method that was
validated, and the difference would otherwise surface as a wrong number rather than
an error.

**Current limit:** steps in different containers are **refused** rather than
half-run (HTTP 501). Chaining them means waiting for a job and submitting the next
elsewhere — a background task, not a request. See
[`08-roadmap.md`](08-roadmap.md#33-workflows-the-step-becomes-the-unit).

---

## 4.4 The capsule

```
capsule-<id>/
  manifest.yaml     what ran, where, from which provenance record
  replay/
    run.sh          GENERATED: rebuild a work directory and re-execute
    job.sh          THE ORIGINAL, verbatim — evidence, not convenience
    container.txt   image, digest, runtime, and where to obtain it again
    inputs/         the files the run was GIVEN
  results/          what came back
  CITATION.cff
```

**The agent is never in the replay path.** A capsule that needs an LLM to be
replayed is not replayable — non-determinism, deprecated models, cost. Two
watertight zones: `replay/`, which contains no trace of a model, and the manifest's
`llm_calls`, which is the model's fingerprint for audit and never for execution.

### The honesty rules, each a decision and not a detail

- **`job.sh` is evidence and `run.sh` is a reconstruction.** The jobscript carries
  an absolute `cd <rundir>` into a directory that exists nowhere else, so exactly
  one `sed` stands between them — and it is written in the open rather than baked
  into a file claiming to be the original.
- **What counts as an input is declared, never inferred.** The run directory is
  split on the names `hpc_submit` recorded as `uploads`. Splitting the other way
  round — "an output is one of these known names" — files a code's own answer
  (`pw.out`, an `.xml`) under `inputs/`, and the replay then copies the answer in
  before recomputing it, so the comparison proves nothing. **No list of output
  names could work: nothing on the host knows what files a code invents.**
- **`replayable` is a conclusion**, false while anything is unaccounted for. A
  capsule may be incomplete; it may not *look* complete.
- **`external_references` over-reports on purpose.** It is what surfaces the `.UPF`
  a QE deck names and the capsule lacks — with nothing having been taught what a
  pseudopotential is. One measured calibration: the extension must start with a
  letter, or `H 1.008 H.pbe-….UPF` reports the atomic mass as a missing file and
  the list stops being read.
- **A jobscript reaching through `$HOME` is flagged at build time.** Apptainer
  auto-mounts `$HOME`, which is how QE pseudopotentials reach a container that
  ships none — and **carrying the file does not fix it**, because `run.sh` rewrites
  the run directory, not `$HOME`. The method has to name a path a capsule can carry.

### Replay — the acceptance

```bash
uv run python -m provenance.replay <capsule>
```

`provenance/replay.py` rebuilds the environment from an allowlist (only `PATH`
survives), empties `$HOME`, and stages the capsule away from its own tree.

> **Compare the results, never the exit code.** Measured: a job reaching into
> `$HOME` for a file the capsule never carried replays with **returncode 0** —
> the wrapper runs the command in a subshell and records its status in `exit_code`.
> Only re-hashing `energy.out` against the manifest catches it.

`volatile` names what cannot match by construction. **Not yet run inside a
container**, so the recorded image is never exercised — a mutable tag or a missing
archive would not show. That is owed.

---

## 4.5 The chain, end to end

```mermaid
flowchart LR
    T["a turn"] --> PR["ProvenanceRecord<br/>run_id, intent, llm_calls, tool_calls,<br/>remote_executions"]
    PR --> OS["ObjectStore<br/>the bytes every digest names"]
    PR -->|"dataset_id = job handle"| CAP["Capsule<br/>manifest + replay/ + results/"]
    CAP -->|"reference.capsule"| M["Method<br/>method_library/"]
    M -->|"instantiate"| T2["a new turn, another system"]
    T2 --> PR
```

Two links that carry the whole chain and are easy to lose:

- `runs.py` writes the job handle into `RemoteExecution.dataset_id`, and the record
  carries the session — so `handles_of_session` can answer *which runs established
  this method* from provenance, rather than leaving it to whoever is clicking.
- **A capsule is attached at capitalisation and never afterwards.** A run frozen
  later may come from another session, after something changed, and the method
  would then point at a run that did not produce it.
</content>
