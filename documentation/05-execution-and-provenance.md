# 5 — Execution and provenance

Where a calculation runs, how it gets there, and what is recorded about it.

---

## 5.1 The BYOC split

**Central server = advise and fetch. User container = compute.** Credentials and
computation stay with the user; advice stays on the server.

This also answers where a specialist lives: *both*. Its memory is queryable
server-side, and the same memory pack is mounted in the container for the local
agent. One pack, two consumers.

At the MVP both halves sit on one host. The split exists in the code — the backend
never touches Docker or Apptainer directly, it calls docker-ctrl over HTTP — so
moving the runner is a URL change, not a refactor.

**Known asymmetry, and it is honest to state it:** the head agent runs
server-side, so an `ssh` from `hpc_remote` would want the user's private key on
the server, which is against the split. Local mode works today only because
docker-ctrl sits on the same host. The honest home for `hpc_remote` is
docker-ctrl, which already has both the user's `~/.ssh` and their containers — and
**the four verbs are the seam that lets it move without anything above it
changing.**

---

## 5.2 Three places a calculation can run

```mermaid
flowchart TB
    subgraph LOCAL["The user's machine"]
        SH["shell container<br/>persistent, Claude Code CLI + PyBigDFT"]
        GEN["generic environments<br/>alpine · python · jupyterlab"]
        PKC["pack containers<br/>QE · ParaView · …<br/>declared by the pack, digest verified"]
    end
    subgraph REMOTE["An HPC centre"]
        SLURM["SLURM / PBS<br/>through remotemanager"]
    end
    WS[("/workspace/&lt;user&gt;<br/>identity bind — one path, both sides")]
    SH --- WS
    GEN --- WS
    PKC --- WS
    WS -->|"rsync on the host"| SLURM
```

Two runtimes, one API. `docker-ctrl` drives both:

| | Docker | Apptainer |
|---|---|---|
| image | OCI reference, pulled from a registry | `.sif`, pulled lazily over ORAS into a per-user cache |
| identity | tag or digest | **sha256 of the received bytes, always measured** |
| user | `-u host_uid:host_gid` (`user_mode: host`) or the image's | runs as the host user; no daemon, no ACL needed |
| workspace | `-v <dir>:<dir>` identity bind + ACL | `--bind <dir>:<dir>` |
| lifetime | container | **`apptainer instance start`** |

### A sidecar must be an instance, not a series of `exec`s

A detached process started inside a one-shot `apptainer exec` dies with that exec,
so "submit and poll" had nothing left to poll. `_pull_and_start` starts the
instance in the same background thread as the pull, and its failure marks the
handle `failed` — **a pulled `.sif` is not yet a sidecar.**

Two flags that cannot share a helper: **`apptainer instance start` rejects
`--pwd`; `exec` requires it.** Hence `bind_args` and `pwd_args` as two functions
in `docker_ctrl/apptainer.py`. And an `exec` inherits the *caller's* directory, not
the instance's, so dropping `--pwd` there opens terminals in whatever directory the
server was started from.

### The identity bind

```
--bind /home/alice/.dev/workspace/alice : /home/alice/.dev/workspace/alice
```

**Never bind a directory under a different name.** A renaming bind gives one
directory two names, and anything crossing the container boundary then has to know
which one it holds. remotemanager is exactly that case: it `mkdir -p`s *through*
the container and then rsyncs to **the same string** on the host, because rsync
cannot address a container. Under `--bind <dir>:/workspace`, the second half writes
to a host `/workspace` that does not exist — and `execution.register()` declares
the machine's workdir knowing only the HOST path, so a job did `mkdir /home/<user>/…`
*inside* the container and got "Permission denied", which reads as a rights problem
and is a naming one. Docker now uses the identity bind too.

---

## 5.3 The four verbs

`packs/remote_execution/tools/hpc_remote/hpc_remote.py` — 1 552 lines, 18 tools, of
which **8 are wired** into the user-facing pack:

| tool | verb | note |
|---|---|---|
| `hpc_check_machine` | — | the only read; **also wired into the head agent** |
| `hpc_submit` | submit | returns a handle; records command, uploads, machine, jobscript in `jobs.json` |
| `hpc_status` | poll | one ssh round trip per job |
| `hpc_output` | poll | the job's live stdout/stderr, **clipped for a model** |
| `hpc_fetch` | fetch | brings the run directory back, confined to `_root` |
| `hpc_cancel` | cancel | `scancel` / `qdel` / `kill` |
| `hpc_run` | — | short, blocking: `which pw.x`, `ls` |
| `hpc_upload` | — | stage data no single job owns (pseudopotentials…) |

**The seven most important ones are the ones that are not wired.**
`hpc_add_machine`, `hpc_remove_machine` and `hpc_list_machines` would let the agent
declare a target and make it the default — which is exactly the authority the
local/HPC control holds. Their absence is what makes that control real rather than
advisory, and because `hpc_list_machines` is gone too the agent has **no name to
guess**: an invented `machine=` comes back as
`Unknown machine 'x'. Declared machines: …`, an error a model corrects on its own.

Flipping the default is safe mid-flight because `jobs.json` records the machine
**at submit time** — a job started locally is still polled locally after the user
switches to a centre.

`raise_errors=False` covers what a transport *reports*, not what it hits on the
way: an `OSError` from inside `transport.transfer()` reached the agent as a
traceback, which it cannot act on. `_push` and `_pull` return the message instead.

---

## 5.4 Declaring a machine

```mermaid
stateDiagram-v2
    [*] --> NoMachine: fresh session
    NoMachine --> Declared: a container is mounted — register, make_default
    Declared --> Declared: another container mounted — it becomes the default
    Declared --> NoMachine: sidecar or session stopped — unregister
    NoMachine --> [*]
```

`platform_backend/execution/machines.py` is the host's half of the bargain: a container is
started → it becomes a machine and the default; a container is stopped → the
machine goes with it. Nothing else. A machine here always corresponds to something
actually mounted.

The `exec_prefix` is how the container is addressed:

```
apptainer:  apptainer exec instance://<name> bash -c
docker:     docker exec <container_name> bash -c
```

`None` rather than a guess when the runtime is unknown: a machine that cannot be
addressed is worse than no machine — the agent would try, fail obscurely, and have
no way to tell a misconfiguration from a container still starting.

**Which container, when several run:** the most recently started, by
`make_default=True`. It is what the gesture already implies — mounting a container
is saying "this is what I am working with".

**The head agent can see it.** `hpc_check_machine` is wired into
`system_packs/conversation` as a `native:` read. Before that, the head agent had to attach
`remote_execution` and delegate just to find out whether anything could run — so it
planned against a target it could not name, and could not tell the user to mount
one because it did not know none was there. Its prompt now requires the call before
planning anything that computes, and names **which of two places** to go: a generic
environment from the **Terminal** tab, a code's container from the **Packs** tab.

**Known limit:** `hpc_remote` reads `$HPC_REMOTE_HOME`, else `~/.config/hpc_remote/`.
State is therefore **per deployment, not per user**. Setting the variable per user
would not help — a `native:` block's `env:` lands in `os.environ` at load time
while `_state_dir()` re-reads it per call, so the last session opened would win for
everybody (the `MEMORY_*` trap). The fix is `_state_dir()` falling back to
`<_root>/.hpc_remote/`, `_root` being already bound per agent by the loader.

---

## 5.5 Provenance

One YAML per turn, under `provenance_store/<user>/<run_id>.yaml`.

```yaml
schema_version: "0.1.0"
run_id: 8ada0943-…
timestamp: 2026-08-10T09:14:22Z
user_id: devuser
session_id: sess-devuser-0001
intent: "compute the atomisation energy of N2"
llm_calls:                      # ONE PER MODEL ROUND TRIP, not one per turn
  - provider: anthropic
    model: claude-sonnet-5
    prompt_hash: "sha256:…"
    response_hash: "sha256:…"   # only on the last one — it produced the answer
    input_tokens: 12043
    output_tokens: 388
tool_calls:
  - name: hpc_submit
    arguments_hash: "sha256:…"
    result_hash: "sha256:…"
    duration_ms: 812
remote_executions:
  - backend: hpc_remote
    url: pack-quantum_espresso     # the machine, as resolved AT SUBMIT TIME
    dataset_id: qe-scf-1a2b-0001   # the job handle — the link to the capsule
    scheduler: null                # null = detached on the login node, a real distinction
    job_id: null
    script_hash: "sha256:…"        # the JOBSCRIPT, not the command
```

### A hash is not a record

`ProvenanceRecord` named bytes — `prompt_hash`, `arguments_hash`, `script_hash` —
that **nothing kept**. `provenance/store.py` now holds them, content-addressed on
the exact digest format `chat.py` was already writing (`"sha256:" + sha256(text)`),
so records written before the store still index it. Atomic writes, digests
validated before they reach the filesystem, objects read-only on disk, `verify_all`
for integrity.

A store failure loses the bytes and **not the record**: a gap you can find beats a
record you never wrote.

### The run record

`remote_executions` was in the schema and written by nobody: provenance covered the
conversation and none of the calculation. `platform_backend/execution/runs.py` fixes that,
with three rules:

- **Read from the registry, never from the tool's answer.** `hpc_submit` returns
  prose for a model — a handle, a run directory, a clipped message. Parsing that
  would be the `fetch_url` mistake one layer down.
- **Which jobs belong to a turn is a set difference over handles taken before it.**
  Moving the snapshot into the completion callback records nothing and looks
  identical.
- **`stdout_hash` stays absent** rather than hashing what `hpc_output` clipped. A
  missing measurement is honest; a wrong one is not. It is filled when the run
  directory is fetched whole — the capsule's job.

### Tokens

Every provider attaches counts to its `LLM_END` step, and `from_step` used to drop
`LLM_END` whole — so no client could ever see what a conversation cost. There is
now an `EventType.USAGE` per model round trip, carrying the split (input and output
**never summed away** — different prices, different energy) and the model that
produced it, because a delegate may run on another one.

Two rules that look like details and are not:

- a step whose `tokens` is `None` emits **nothing** rather than a row of zeroes. A
  counter reading 0 is a wrong measurement where a missing one is an honest gap;
- the input counts of one turn **overlap heavily**, because a tool-using turn
  re-sends the whole conversation at each iteration. That is not double counting —
  it is what is billed, and what was actually computed.

---

## 5.6 From a turn to a citable result

```mermaid
sequenceDiagram
    participant BE as backend
    participant HR as hpc_remote
    participant CAP as capsules.py
    participant CST as capsule_store

    BE->>HR: hpc_fetch(handle, local_dir=.capsules/<handle>, _root=workspace)
    Note over BE,HR: the BACKEND fetches — "the agent may have fetched it<br/>somewhere" is not a closure anybody can build on
    BE->>CAP: build_from_job(handle)
    CAP->>HR: _load_jobs()[handle] — uploads, rundir, script, machine, scheduler
    CAP->>CAP: split the fetched directory on the RECORDED uploads
    CAP->>CAP: container_for_machine → the PACK's declaration, digest, code version
    CAP->>CAP: external_references, $HOME scan, replayable = conclusion
    CAP->>CST: capsule-<id>/ manifest + replay/ + results/ + CITATION.cff
```

Two copies of the jobscript reach a capsule: the registry's, written at submission,
and the one `hpc_fetch` retrieved from the machine. They should agree. **When they
do not, that is the single most important thing a capsule could tell a reader** —
so it is stated in `notes`, not resolved.

`CITATION.cff` is written for every capsule. RO-Crate is the projection at
submission time, and it is not built yet.
</content>
