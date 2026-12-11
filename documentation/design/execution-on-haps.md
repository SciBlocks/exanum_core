# Design note — execution on HAPS

Status: **accepted** (2026-12-11); migration steps 1 to 3 done (targets,
collector, `run_*` tools, the Execution page); step 4 under way — the pybigdft
pack, in `SciBlocks-packs/pybigdft`, names `execution_kit.tools`. See §10 for
what building it measured. The decisions on the open
questions are in §9. The outcome moves into `Architecture.md` §7 once built;
this note stays as the record of why.

---

## 1. Why change

The platform runs calculations today through `packs/remote_execution`. It uses
`hpc_remote`, built on `remotemanager`, which submits a **shell script the
agent wrote** to a machine: a local container or a cluster through SSH. That
works. Its cost is that the platform executes arbitrary code on behalf of a
model. Every guard is a policy placed in front of a shell: no `machine=` the
agent may invent, `surface: privileged`, danger scoring. And no guard can be
more than a policy when the payload is a script.

HAPS removes the payload. A maintainer **publishes an application**. Its XGTD
fixes the command, an argv that never passes through a shell. The submitter
sends only **data**: named arguments, checked against a pattern, and an input
archive whose content is whitelisted. The runtime that executes the job belongs
to whoever runs it. If that runtime runs on my machine, the calculation is
local; if it runs elsewhere, the calculation is remote. Nothing else changes.
The demo in `Demo_ExaAtow/Demo_3_machines` shows the whole chain working with
BigDFT: a dry run, then the calculation, with the outputs written back beside
the inputs.

What this buys, concretely:

| today (hpc_remote) | with HAPS |
|---|---|
| the agent writes a jobscript, the machine runs it | the agent fills arguments; the command was fixed when the application was published |
| "where" is a machine in `machines.yaml`, and SSH keys sit with the platform | "where" is which runtime serves the application; no keys, only a HAPS account |
| inputs and outputs of a run are told apart by guessing from names (`uploads` in `jobs.json`, `_WRAPPER_FILES`) | the input archive and the output archive are two separate buffers: the split is structural |
| `$HOME` leaks into the container and breaks replays | the runtime runs with `--containall --cleanenv`: nothing of the host comes in |
| the image used is whatever the jobscript names | the image digest is part of the published application |

The last three rows matter as much as the first. Three traps recorded in
`CLAUDE.md` disappear by construction rather than by care:
- *an input is what the run was given*;
- *a replay that keeps the author's `$HOME`*;
- *a hash is not a record*.

## 2. What does not change

- **The four verbs** of `Architecture.md` §2: `submit`, `poll`, `fetch`,
  `cancel`. They were committed to precisely so that the transport could be
  replaced. HAPS is the replacement, and this note is where that promise is
  either honoured or broken.
- **Agents never choose where a calculation runs.** The user does, through a
  control no agent can reach. Today that control is `default:` in
  `machines.yaml`; tomorrow it is the chosen *execution target* (§4).
- **The capsule rule:** the agent is never in the replay path.
- **Methods, capsules and provenance stay platform objects.** HAPS supplies
  better facts to fill them with; it does not replace them.

## 3. The execution library

The four verbs exist today only as a sentence in `Architecture.md`. In the
code there is no interface, only `hpc_remote`'s files. At least six places read
`jobs.json` or `machines.yaml` directly:
- `execution.py`, `runs.py`, `capsules.py` and `distiller.py` in the backend;
- `agent_session.py`, through `hpc_check_machine`;
- the pack itself.

Plugging HAPS in at those six places would tie capsules and provenance to a
second backend's files, exactly as they are tied to the first's today.

So the first deliverable is a **library**, separate from the platform, that
owns the verbs and the record of a job. Working name: `execution-kit`, on the
model of `pack-kit`.

```python
class Application:          # what can run — discovered, never declared by an agent
    name: str               # "bigdft"
    mime_type: str          # "application/x-bigdft" (or "...-<instance>")
    publisher: str          # who published it
    code: str               # the command as published, image digest included
    arguments: list[str]    # in XGTD order
    inputs: list[str]       # ebin names
    outputs: list[str]      # ebout names
    results: list[str]      # scalar results
    accepts: str            # what an input archive may hold, in words
    state: str              # published, no runtime bound, error…

class JobRecord:            # the ONE record of a job — what provenance and capsules read
    handle: str
    backend: str            # "haps"
    target: str             # the execution target it went to (§4)
    application: Application  # a snapshot, taken at submission
    arguments: dict[str, str]
    inputs: dict[str, str]  # file -> sha256, the exact content of the input archive
    input_archive: str      # sha256 of the archive as sent
    status: str
    results: dict[str, str]
    outputs: dict[str, str] # file -> sha256, filled by fetch
    output_archive: str | None
    submitted_at, finished_at, runtime_info: dict

class Backend(Protocol):
    def applications(self) -> list[Application]: ...
    def submit(self, app: Application, arguments: dict[str, str], inputs: Path) -> JobRecord: ...
    def poll(self, handle: str) -> JobRecord: ...
    def fetch(self, handle: str, into: Path) -> JobRecord: ...
    def cancel(self, handle: str) -> None: ...
```

It holds:
- `HapsBackend`, built on `haps-client`;
- a `FakeBackend` for tests, in the spirit of `tests/_fake_agent.py`: what is
  worth testing on the platform side is the bridge, not HAPS;
- a `JobStore`: one JSON file per job and per user. It replaces `jobs.json`,
  and it is the only thing provenance and capsules read.

Two decisions inside it:

- **Arguments by name, mapped to positions by the library.** The XGTD signature
  is positional, and the server checks only the number of arguments. A method
  that lists `[timeout, name]` instead of `[name, timeout]` would run with the
  wrong values and no error. The library holds the order, once.
- **Collection does not wait for the agent.** A buffer has a lifespan, at most
  one hour on the servers we know. An output nobody fetches within that hour is
  lost. The backend therefore runs a poller that fetches every finished job
  into its run directory and into the object store, whether or not the agent
  asks. This is the same lesson as `capsules.fetch_run`: *"the agent may have
  fetched it somewhere" is not a closure anybody can build on.*

It is a separate library and not a backend module because it has other users:
- the demo's `haps_bridge`, which a pack used outside the platform needs;
- the publishing side, which today duplicates `archive.py` and `inputs.py`
  between the bridge and the service.

That is the criterion for a new repository: code with users outside this one.

## 4. Where it runs: execution targets

An **execution target** is a HAPS server plus an account, plus optionally an
*instance* suffix that selects a particular runtime. Examples:
- `local`: my own runtime, serving `application/x-bigdft-<me>`;
- `cluster`: a centre's runtime;
- the shared demo server.

The user declares targets and picks the default, in the interface. Agents read
the targets and never write them. This is today's `machines.yaml` rule, carried
over.

**"Local" does not mean the platform reaches my laptop.** A HAPS runtime is a
*client* of ebservice: it connects to the server and executes the jobs bound
to its MIME type. The backend therefore only ever talks to ebservice and
ebuffer, wherever they are. My laptop runs a runtime; the platform never opens
a connection to it. (To verify with the HAPS maintainers: that a runtime needs
no inbound connection at all.)

Credentials are the user's HAPS **API key**. It lives in the backend's per-user
secrets (`secrets.py`), and is bound into the tools by the host, the way
`_root` is bound today. An agent never holds it, and neither does any code
the agent writes. This is the demo bridge's rule, kept.

## 5. What packs declare

A pack declares **which applications** it uses, never which server:

```yaml
pack:
  name: pybigdft
  applications:
    - name: bigdft
      mime_type: application/x-bigdft
      role: compute
    - name: bigdft-dryrun
      mime_type: application/x-bigdft-dryrun
      role: check          # validates inputs without computing
```

The declaration says what the pack runs; the pack reaches the applications
through `execution_kit.tools`, which it names like any native tool. If the
application is not published on the user's target, or no runtime serves it,
`run_applications` says so before anything is sent.

The `container:` block keeps one use: interactive environments, which stay
local and are not computations (decided 2026-12-11). For computation, the image
is part of the published application.

**The tools the agent sees are generic**, and they are execution-kit's. The
demo has one tool per application: `haps_bigdft`, `haps_dryrun`. Here:

```
run_applications()                              what this pack can run, and where
run_submit(application, arguments, directory)   -> handle
run_result(handle)                              status, results, files written back
run_cancel(handle)
```

A pack names them (`module: execution_kit.tools`). The first version of this
note had the HOST inject them into packs that declare `applications:`; that
needed agent-slapsci to accept extra tools at attach time, while a library the
pack names needed one line in pack-kit's allowlist. The host keeps what is
its own: a **resolver** (`execution_kit.set_resolver`) from the agent's
working directory to a target, a key and a registry. The platform's reads its
stores; without one, the tools serve a single user from local files — which
is the deployment where agents run on the user's machine.

The application's own XGTD `<description>` and `<help>` tell the model how to
use it. That text is written once, by the maintainer who publishes it. The head
agent receives `run_applications` as a read, replacing `hpc_check_machine`: it
knows whether anything can run before it plans.

**The whitelist of inputs should be data, not code.** `inputs.py` exists twice
today, once in the bridge and once in the runtime, so that "a file the bridge
sends is a file the runtime accepts". With one application that is tolerable;
with ten it is ten pairs that must not drift. The proposal is to declare the
rule in the XGTD itself, as filename patterns per ebin. The client then
pre-checks for a readable error, and the runtime enforces the same declaration.
Decided, to be proposed to the HAPS maintainers (§9, point 2).

## 6. What a method step becomes

Today a step is a free command line:

```yaml
run:
  steps:
    - command: "pw.x -in {prefix}.in > {prefix}.out"
```

With HAPS, a step names an application and fills its arguments:

```yaml
run:
  steps:
    - name: scf
      application: {name: bigdft, mime_type: application/x-bigdft}
      arguments: {name: "{run_name}", timeout: "600"}
      inputs: ["{run_name}.yaml", "posinp.xyz"]
      outputs: ["log-{run_name}.yaml"]
```

- `{slot}` substitution reaches argument **values** and file **contents**, and
  nothing else, which is the format's existing rule.
- The validator requires exactly one of `command:` or `application:`.
  `command:` remains only for as long as `hpc_remote` does.
- The method's fingerprint includes the application's identity and its `code`,
  so a method states which published code it was established on.
- **Steps on different applications become possible.** Step 1's outputs come
  back into the run directory and are step 2's inputs. Today
  `instantiate_api.py` refuses this with a 501, because chaining is
  orchestration and an HTTP request must not hold a worker for a whole
  calculation. With the poller of §3 that orchestration has a home. This
  follows HAPS; it is not part of the first step.

## 7. Provenance and capsules

`RemoteExecution` gains what a HAPS job actually is. The schema version is
bumped, and old records keep reading.

| field | from |
|---|---|
| `backend` = `haps`, `url` = the ebservice | the target |
| `job_id` | the HAPS job uuid |
| `application` (name, MIME type, publisher, application uuid) | the snapshot taken at submission |
| `code` | the command **as published at that moment**; replaces `script_hash` |
| `arguments` | the exact list sent |
| `input_archive`, `inputs` | sha256 of the archive and of each file in it |
| `output_archive`, `outputs` | the same, after collection |
| `results` | the scalar results (`exit_code`, …) |

The capsule gets simpler, and more honest:

- `replay/inputs/` is the input archive, **exactly**. There is no split to
  guess, because the job was given that buffer and nothing else.
- `replay/run.sh` is the published `code` with the arguments substituted. It is
  the command the runtime ran, not a reconstruction with a `sed` in it.
- `results/` holds the outputs themselves, collected whole to the user's disk
  (§9, point 4). They are not references to something left on the server.
- **Two ways to replay**, which the capsule states:
  - locally, with `apptainer` and the digest, as today;
  - by resubmitting the same arguments and archive to the same application. A
    reader without Apptainer can then still check a result.

## 8. Migration

1. **`execution-kit`**: the interface, `HapsBackend`, `FakeBackend` and
   `JobStore`. Its tests run against the fake, and against a local HAPS stack
   when one is up.
2. **Backend reorganisation** into sub-packages (`conversation/`,
   `capitalisation/`, `packs/`, `execution/`, `stores/`). It is mechanical,
   covered by the existing tests, and done *before* the HAPS code lands so that
   the code arrives in the right place.
3. **Wiring:**
   - execution targets in the interface, credentials in secrets;
   - the poller;
   - the generic `run_*` tools bound by the host;
   - `run_applications` for the head agent.
4. **A first pack on HAPS: pybigdft**, from the demo. Then a method with an
   `application:` step, instantiated and frozen into a capsule, then replayed.
   This is the acceptance test: the chain from conversation to capsule, on
   HAPS, with no shell anywhere.
5. **Retire `remote_execution`:**
   - `hpc_remote`;
   - the `jobs.json` and `machines.yaml` readers;
   - the machine registration done when a sidecar is mounted;
   - `command:` steps.
   
   Methods with a `command:` step become documentation until someone
   republishes them on an application. The library currently holds one such
   method, the Simpson integration.

The local development stack (ebservice, ebuffer, a runtime) must be one
command, as `./scripts/dev.sh` is today. The demo's `local_stack.py` is the
starting point. Its generic part belongs in `execution-kit`; the BigDFT part
stays with the BigDFT application.

## 9. Decisions (2026-12-11)

The six questions this note left open, answered:

1. **Credentials: one HAPS API key per user.** It is stored in the backend's
   per-user secrets and bound into the tools by the host. No password travels,
   and an agent never sees the key.
2. **The input whitelist becomes data in the XGTD** (§5), as filename patterns
   per ebin. The client pre-checks against it, and the runtime enforces the same
   declaration. To be proposed to the HAPS maintainers.
3. **One MIME-type instance per user's local runtime**, named
   `<mime_type>-<instance>`, as the demo already does.
4. **Outputs come back whole to the user's disk**: the run directory in the
   user's workspace, collected by the backend's poller (§3). Nothing stays
   referenced on the HAPS side, which a one-hour buffer could not honour anyway.
   Later the destination becomes a **mount point** instead of the workspace. The
   collection code must therefore take the destination as a parameter and never
   assume it is the workspace.
5. **`execution-kit` lives in SciBlocks, on GitHub.**
6. **Check before compute is a pack's rule, not the platform's.** A pack that
   has a check application declares it with `role: check` and says in its
   prompt when to use it. The platform imposes no general check step, because
   what a check means depends on the code.

## 10. What building it measured

- **A buffer's lifespan bounds queue time too.** Input buffers are created at
  submission and destroyed at most 3600 s later, read or not. On the devstack,
  with a 3 s lifespan, the runtime could not read its inputs and the job
  failed. A runtime that starts jobs at once is unaffected; a cluster queue
  longer than an hour is. To settle with the HAPS maintainers before step 4
  reaches a national centre: longer-lived input buffers, or inputs uploaded
  when the job starts.
- **A deleted buffer still answers for about two seconds** (ebuffer 0.3.0),
  in state -1, with its former bytes; then 404. execution-kit treats a
  negative state as lost, so a record never says "collected" or "lost"
  depending on a race.
- **Who is asking comes from `_root`.** agent-slapsci binds the agent's
  working directory into every native tool, and a model cannot override it.
  The platform's resolver reads the user from its first component under the
  workspace root, then that user's target and key from the backend's stores. The key
  reaches neither the agent nor `os.environ`, which every user of the process
  shares.
- **The outputs' destination is fixed at submission**, by the host, as the
  directory the inputs came from, and checked again against the user's
  workspace before the collector writes there.
