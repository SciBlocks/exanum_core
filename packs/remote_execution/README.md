# Remote execution

Runs calculations and brings the results back — locally in an Apptainer container or on an HPC centre, through the same four verbs: submit, poll, fetch, cancel.

---

## What is particular about this pack

Every other pack reads and advises. This one **starts processes on another
machine**, which changes three things a maintainer should know before editing it.

### It is the one pack marked `surface: privileged`

`hpc_run` and `hpc_submit` are remote shell execution. That they arrive through
a `native:` block rather than the `shell` builtin group is an accident of
packaging, not a difference in kind — and it is why the line is written in
`config.yaml`. Note what it does *not* do yet: `Pack.refusal()` inspects the
**builtin** groups only, so this pack would attach silently even without it. The
declaration is intent; the mechanism is owed.

### The user chooses where work runs, and the agent may not

Eight of `hpc_remote`'s eighteen tools are wired, and the seven most important
are the ones that are **not**: `hpc_add_machine`, `hpc_remove_machine` and
`hpc_list_machines` would let the agent declare a target and make it the
default, which is exactly the authority the local/HPC control holds. Their
absence is what makes that control real rather than advisory — and because
`hpc_list_machines` is gone too, the agent has no name to guess. `config.yaml`
lists the full reasoning per tool, including the ones held back for later
(`hpc_wait`, `hpc_list_files`).

The mechanism the control drives is one field: `default:` in `machines.yaml`.
Two profiles are written under stable names, and flipping the default is safe
mid-flight because `jobs.json` records the machine **at submit time** — a job
started locally is still polled locally after the user switches to the centre.

### Its `query_memory` reads DIAMOND's graph, not its own

Pointed at `../diamond_catalog/memory/`, because what this agent has to look up
is how a code is invoked inside its container — and diamond_catalog has already
ingested the page that says so. Read from the graph rather than delegated to
diamond's expert, for the reason `list_known_containers` gives: a command line
that came through a model is a paraphrase, and a paraphrased command does not
run.

Consequence: **`memory/remote_execution.db` is not wired into the user-facing
agent**, only into `config_admin.yaml`. The loader registers a native function
under its own `__name__`, so a second `query_memory` would collide with the
first and lose silently. When this pack's own memory has something to say — a
centre's partitions, a container's quirks — that entry needs a *distinct name*,
not a second copy of this one.

### Known, and not fixed here

`HPC_REMOTE_HOME` is deliberately unset: a native block's `env:` lands in
`os.environ` at load time while `_state_dir()` re-reads it per call, so setting
it would give every user of a deployment one shared `machines.yaml` and
`jobs.json`. `hpc_remote` already carries the fix's ingredient — `_root`, bound
per agent by the loader — and needs `_state_dir()` to fall back to
`<_root>/.hpc_remote/`. Until then this pack is single-tenant.

---

The rest of this file is `pack_kit.scaffold`'s. What is here **runs**; what this
pack **knows** is still to be written — its own memory stays empty until an
ingestion has run.

---

## The maintainer's four gestures

    ./learn.sh --list                    what is declared, without running anything
    ./learn.sh                           ingest every source
    ./learn.sh --coreference             merge duplicates (put it on a cron)

    ./serve.sh                           OPEN THE MEMORY in a browser:
                                         see it, inject, arbitrate merges,
                                         read the dead letters

    uv run agent-slapsci -c config_admin.yaml --terminal
                                         the curator: explore a page, judge
                                         whether it is worth declaring, purge

    uv run agent-slapsci --validate -c config.yaml       must exit 0

`serve.sh` is the one that gets forgotten and the one that helps most: `learn.sh`
fills the memory, this shows **what actually went in**. Without it you ingest
blind.

## What is left to write

1. **`ontology/schema.ttl`** — rename the classes to the nouns of your domain.
   The template ships `Tool`, `Parameter`, `Context`, `Recipe`, `Prescription`,
   `Pitfall`: a shape, not a vocabulary. A generic schema yields a generic
   memory.
2. **`prompts/lead.md`** — its **first paragraph** is this pack's description
   everywhere, including the docstring a head agent reads to decide whether to
   delegate here. Write it as *when to call this*, not as *what this is*. Then
   replace the generic advice with the traps of your domain: name the mistake,
   the symptom, and what it silently corrupts.
3. **`sources.yaml`** — each source's `learn:` text goes into the reader's task
   **verbatim**. Vague there, vague in memory.

## Two measurements that do not mean what they look like

- **A `✅` means the tool returned.** Tools report failure as ordinary text
  (`[ERROR]`, `[DENIED]`) and exit 0 all the same. `learn.sh` therefore counts
  rows in the database — a first version announced "learned: 1, failed: 0" over
  a run where every write had failed.
- **`dead_letters = 0` is a question, not an answer.** The validator coerces by
  fuzzy match above ~85 %, so zero rejects can equally mean the extractor
  proposed nothing. Look at the triplet count first.

## Four surfaces, four audiences

|  | who | what |
|---|---|---|
| `config.yaml` | **user** | read-only on the memory, no network |
| `config_admin.yaml` | maintainer | web, ingestion, purge |
| `learn.sh` | maintainer | bulk ingestion, deterministic |
| `serve.sh` | maintainer | inspect the graph, arbitrate merges, inject |

`use_pack` loads **only `config.yaml`**. A user's conversation cannot reach the
scraper, whatever the model asks for — that is structural, not a policy.

`learn.sh` and `serve.sh` are **symlinks** into pack-kit, never copies: two
copies of one script diverge within a day, and this one already did.
