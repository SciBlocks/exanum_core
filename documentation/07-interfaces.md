# 7 — Interfaces: HTTP surface, event stream, configuration

A developer's reference. Everything here is read from the routers.

---

## 7.1 Backend — `platform_backend`, `:8000`

The SPA reaches it through `/api/*` (Vite proxy in dev, reverse proxy in prod);
`apiFetch` adds that prefix itself.

### Identity

| method | path | note |
|---|---|---|
| GET | `/healthz` | status + `auth_mode` |
| GET | `/auth/dev-token` | mock mode only |
| GET | `/me` | the authenticated user, with roles |

Two interchangeable backends via `AUTH_MODE`, the same variable driving backend and
gateway: `mock` (single user `devuser`, JWT signed with `MOCK_SECRET`) and
`keycloak` (OIDC PKCE, JWKS verification, audience `bigdft-platform-spa`).

### Chat and agents

| method | path | note |
|---|---|---|
| POST | `/chat` | non-streaming, no tools — a fallback path |
| POST | `/chat/stream` | **the real one**: one turn of the head agent, SSE |
| POST | `/chat/cancel` | interrupt the running turn; also releases a pending approval or menu |
| POST | `/chat/approve` | answer an `APPROVAL_REQUESTED` — implemented, gate currently off |
| POST | `/chat/choose` | answer a `CHOICE_REQUESTED` |

### Tools catalogue and preferences

| method | path |
|---|---|
| GET | `/tools/catalog` |
| GET / PUT | `/me/tools` |
| PUT | `/me/tools/{tool_id}/api-key` |
| DELETE | `/me/tools/{tool_id}/api-key/{env_name}` |
| GET | `/tools/apptainers/{tool_id}/status` |
| POST | `/tools/apptainers/{tool_id}/install` |

### Sessions, sidecars, workspace

| method | path | note |
|---|---|---|
| POST / DELETE | `/sessions`, `/sessions/{id}` | deleting also **unregisters every machine** the session declared |
| GET / POST | `/sessions/{id}/sidecars` | POST accepts `{name}` or `{name, pack}` — the pack form carries the measured digest |
| DELETE | `/sessions/{id}/sidecars/{name}` | unregisters the machine **after** the stop succeeds |
| POST | `/sessions/{id}/detach-terminal` | and the per-sidecar variant |
| POST | `/sessions/{id}/sidecars/{name}/launch-native` | X11 window on the host desktop |
| POST | `/sessions/{id}/jobs` | one-shot command in a sidecar |
| GET | `/sessions/{id}/workspace/tree`, `/workspace/file` | |
| GET | `/sidecars/catalog` | the **generic** environments only |

### Packs and panels

| method | path | note |
|---|---|---|
| GET | `/packs` | installed packs; the head pack is filtered out on the constant the backend already uses to load it |
| GET | `/packs/available-containers` | merged across every catalogue pack — declared **before** `/{pack_name}/…` so the literal path wins |
| GET | `/packs/{pack}/known-containers` | read structurally from that pack's graph |
| GET | `/packs/{pack}/panels` | descriptors + what this user is granted |
| POST | `/packs/{pack}/panels/{id}/open` | starts the process, sets the panel cookie |
| DELETE | `/packs/{pack}/panels/{id}` | |
| ANY | `/packs/{pack}/panels/{id}/app/{path}` | the reverse proxy — identity checked per request |
| POST | `/packs/from-container`, `/packs/install` | build or install a pack; role-gated |

### Methods and capsules

| method | path | note |
|---|---|---|
| GET | `/methods` | the library listing; malformed files are **reported, not skipped** |
| GET | `/methods/{owner}/{slug}` | the file **verbatim** |
| GET | `/methods/promotion/prompt` | |
| POST | `/methods/promotion/distil` | runs the distiller on its own controller key |
| GET | `/methods/promotion/draft` | review payload: slots, steps, problems, neighbours, candidate capsules |
| POST | `/methods/promotion/draft/slot` | one corrected slot, applied through the pydantic model |
| POST | `/methods/promotion/promote` | writes into the library + a directory of bytes beside it |
| POST | `/methods/{owner}/{slug}/plan` | resolve slots; report what is unsettled and what moved |
| POST | `/methods/{owner}/{slug}/instantiate` | render and submit |
| GET / POST | `/capsules` | list / freeze a job (idempotent per handle) |
| GET | `/capsules/jobs` | what could be frozen, with `this_session` per entry |
| GET | `/capsules/{id}`, `/capsules/{id}/inputs` | |
| POST | `/capsules/{id}/replay` | the acceptance; compares **results**, not exit codes |

---

## 7.2 The SSE stream

`POST /chat/stream` answers `text/event-stream`. Frames are
`data: {json}\n\n`.

```mermaid
sequenceDiagram
    participant C as client
    participant S as server
    S-->>C: {"type":"meta", session_id, model, tools_enabled, tools_skipped}
    loop the turn
        S-->>C: agent-slapsci events, PASS-THROUGH, native names
        Note over S,C: assistant_text · thinking · tool_call · tool_result ·<br/>usage · notice · approval_requested · choice_requested
    end
    S-->>C: {"type":"turn_ended", ...}
    S-->>C: {"type":"done", "run_id": "..."}
```

Only two frame types belong to this platform:

- **`meta`**, first — the renderer ignores what it does not know, and the client
  needs to know which model and which tools it got;
- **`done`**, last — the renderer closes the turn on `turn_ended`, but the client
  needs the **provenance id** to link the exchange to its record.

Everything between is agent-slapsci's own protocol, unmodified. There used to be a
translation layer renaming `assistant_text` → `chunk` and `tool_call` →
`tool_call_start`; it lost `thinking`, `approval_requested`, `choice_requested`, and
the `agent` field that lets a delegation render as its own thread.

---

## 7.3 docker-ctrl — `:9001`

| method | path |
|---|---|
| GET | `/healthz` |
| POST / DELETE | `/sessions`, `/sessions/{id}` |
| GET | `/sidecars/catalog` |
| GET / POST | `/sessions/{id}/sidecars` |
| DELETE | `/sessions/{id}/sidecars/{name}` |
| POST | `/sessions/{id}/detach-terminal`, `/sessions/{id}/sidecars/{name}/detach-terminal` |
| POST | `/sessions/{id}/sidecars/{name}/launch-native` |
| GET / POST | `/sessions/{id}/jobs` |
| GET | `/sessions/{id}/workspace/tree`, `/workspace/file` |

`POST /sessions/{id}/sidecars` accepts a **`spec:`** field — the pack's own
container declaration, carried by the backend — so a specialist container never has
to be repeated in `sidecars.yaml`. For an apptainer image the call returns
immediately with `status: "pulling"`; the pull and the `instance start` happen in
one background thread, and a failure of either marks the handle `failed`.

## 7.4 gateway-node — `:9000`

- `ws://…/pty/{session_id}` — the shell container's PTY;
- `ws://…/pty/{session_id}/{sidecar_name}` — a sidecar's;
- `http://…/web/{session_id}/{sidecar_name}/…` — reverse proxy to a containerised
  web UI, with a `SameSite=Lax` cookie so the iframe is treated as same-site.

The runtime is **not encoded in the target**: the gateway asks docker-ctrl for the
argv to spawn, so a new runtime is added without touching this process.

---

## 7.5 Configuration

### Backend — prefix `PLATFORM_`

| variable | default | effect |
|---|---|---|
| `AUTH_MODE` | `mock` | `mock` or `keycloak`; drives backend **and** gateway |
| `PLATFORM_PACKS_ROOT` | `./packs` | where installed packs are found |
| `PLATFORM_METHODS_ROOT` | *derived from packs_root* | the library — see the note below |
| `PLATFORM_WORKSPACE_ROOT` | `./.dev/workspace` | must match `RUNNER_WORKSPACE_ROOT` |
| `PLATFORM_PROVENANCE_ROOT` / `OBJECT_ROOT` / `CAPSULE_ROOT` | `./provenance_store` … | the stores |
| `PLATFORM_PREFERENCES_ROOT` / `SECRETS_ROOT` / `AUDIT_ROOT` | `./preferences_store` … | per user |
| `PLATFORM_AGENT_RUNNER_URL` | `http://127.0.0.1:9001` | where docker-ctrl is |
| `PLATFORM_GATEWAY_NODE_PUBLIC_WS` | `ws://127.0.0.1:9000` | what the frontend uses for PTY |
| `PLATFORM_SERVER_CONFIG_PATH` | `./server_config.yaml` | which LLM serves the head agent |

> **`methods_root` derives from `packs_root`** — `<packs_root>/../method_library`,
> literally the expression the packs use through
> `METHODS_ROOT: "{here}/../../method_library"`. Every other root is written and
> read by the backend alone, so a cwd-relative default merely puts it wherever the
> backend was launched. This one is read by the packs too: left independent, the
> backend published into `platform-server/backend/method_library/` while every agent
> read the repository root's. An explicit `PLATFORM_METHODS_ROOT` still wins.
>
> Consequence for tests: deriving one root from another means pinning one no longer
> isolates the other. A fixture pointing `packs_root` at the real repository
> published into the real library until it pinned both.

> **A relative root becomes cwd-dependent the moment you stop importing.**
> `packs_root` defaults to `./packs`, which was harmless while `hpc_remote` was an
> installed distribution. Loading it *by path* made the loader silently return
> `None` after any `chdir` — no machine declared, no run recorded, one `log.info`.
> It is resolved absolutely and cached on first success, and the miss now logs a
> **warning** naming the resolved path and the cwd, because the symptom ("no
> default set") points nowhere near the cause.

### Runner — prefix `RUNNER_`

| variable | default | effect |
|---|---|---|
| `RUNNER_WORKSPACE_ROOT` | `./.dev/workspace` | host root of user workspaces |
| `RUNNER_PROVENANCE_ROOT` | `./.dev/provenance` | |
| `RUNNER_HOST_UID` / `GID` | current | passed to sidecars in `user_mode: host` |
| `RUNNER_ACL_ENABLED` | `true` | default ACLs on `/workspace/<user>/` — Docker only |
| `RUNNER_SIDECARS_CATALOG` | packaged `sidecars.yaml` | generic environments only |
| `RUNNER_APPTAINER_IMAGES_ROOT` | `/srv/bigdft/apptainer-images` | `<root>/<user>/<sidecar>.sif` |
| `RUNNER_FILE_READ_MAX_BYTES` | `10485760` | cap on the workspace file endpoint |
| `DOCKER_CTRL_URL` | `http://127.0.0.1:9001` | used by gateway-node to resolve a PTY target |

### Pack-kit — read by the library itself, not injected

| variable | read by | effect |
|---|---|---|
| `PACK_KIT_PACKS_ROOT` | `registry.packs_root()` | where packs live, when nobody passes it |
| `PACK_KIT_PYTHON` | `learn.sh`, `serve.sh` | the interpreter to run them with |

> **A root derived from `__file__` is a bet on where the code lives.**
> `packs_root()` used to fall back on `Path(__file__).parents[3] / "packs"` — the
> monorepo pack-kit sat in. As a sibling library that is whatever directory
> happens to sit above the checkout, or above `site-packages`: `list_installed()`
> returns an empty list, no pack is found, and **nothing raises**. "There are no
> packs" is the same shape of failure as "no default set" — a true sentence
> pointing nowhere near its cause. The order is now: the explicit argument,
> `PACK_KIT_PACKS_ROOT`, `./packs`, then the cwd with a warning naming it.
>
> The pack TEMPLATES moved inside the package for the same reason: data reached
> through `parents[n]` does not survive being installed, and `create_pack`
> refuses to run rather than fall back on strings baked into Python.

> **`PACK_KIT_PYTHON` exists because a pack may live nowhere near a project.**
> `learn.sh` and `serve.sh` used to run `uv run --project <three levels up>`,
> which was the platform monorepo and is now the directory holding the pack-kit
> checkout — whose project declares `pyyaml` and nothing else. `_runner.sh` tries
> `$PACK_KIT_PYTHON`, the active virtualenv, `python3`, `<pack>/.venv`, then a
> project found by walking up **from the pack**, and TESTS each candidate: it
> must import both `pack_kit` and `slapsci`. A `pyproject.toml` above a pack
> proves somebody has a project there, not that its environment can run the
> pipeline. Nothing qualifying, the scripts say so and run nothing.

### Pack-kit — injected per session by the backend

| variable | set from |
|---|---|
| `PACK_KIT_PACKS_ROOT` | `settings.packs_root` |
| `PACK_KIT_WORKSPACE` | `workspace_root/<user>` — enables cross-pack compartments |
| `PACK_KIT_DISABLED_PACKS` | the packs this user switched off under Tools |
| `PACK_KIT_MAY_BUILD_PACKS` | `pack_install._may_install(user, settings)` |
| `PACK_KIT_USER_PROVIDER` / `MODEL` / `API_URL` / `API_KEY` | the user's pinned LLM |
| `PACK_KIT_ACCEPT_PACK_LLM` | whether a publisher-supplied endpoint may be used at all |

### Which LLM serves the head agent

`server_config.yaml`, read by `provider_and_model()` — **the one function that
reads `provider/model`**, and every agent this backend generates goes through it:

```yaml
slapsci_server:
  model: "anthropic/claude-sonnet-5"   # provider/model → talk to the provider DIRECTLY
  # model: "gpt-4o"                    # a bare name → the OpenAI-compatible proxy route
  base_url: "http://127.0.0.1:8001/v1" # only used on the proxy route
  api_key: "…"
```

A slash means the agent talks to the provider directly, exactly as every other
agent-slapsci config in this ecosystem does, and slapsci finds the credentials
itself. Going through slapsci-server is still possible but is no longer the
default: its OpenAI-compatible path routes to the Responses API, which rejects the
`max_tokens` slapsci sends.

> The distiller once hardcoded `provider="anthropic"` and passed the configured
> name **whole**, so the API was asked for a model called
> `anthropic/claude-sonnet-5`. The turn died at the provider, the reply came back
> empty, nothing parsed, and the review screen showed no draft and no reason.
> **Which provider serves an agent is a deployment question, answered once.**

---

## 7.6 The tool schema, and one trap that touched every tool

A tool schema is built from the Python signature — so `from __future__ import
annotations` used to make **every parameter a string**. Under PEP 563 the
annotation is the *text* `"int"`, `create_tool_from_function` compared it to `int`,
missed, and fell through to its `{"type": "string"}` default. The model then sent
`"40"` for a timeout and the failure surfaced far away:
`'<=' not supported between instances of 'str' and 'int'`, raised inside
remotemanager. Fixed in slapsci with `get_type_hints`, plus unwrapping
`Optional[X]`.

> If a tool ever misbehaves on a value's **type** rather than its content, print its
> schema before reading its code.

**"The signature is the schema" holds for scalars and nothing else.** It still emits
**flat** types: a `dict` parameter reaches the model as `{"type": "object"}` with no
`properties`, a `list` as an array with no `items`. That is why the method draft is
a **structured answer** with an `output_schema:` rather than a tool call.

**`SUPPORTS_EXPLICIT_ROOT` is read off the module you named, so name the
submodule.** `module: hpc_remote` imports a package that re-exports every function
and the tools work — but the flag lives on `hpc_remote.hpc_remote`, so the loader
sees `False`, binds no `_root`, and drops the agent out of concurrent execution.
Nothing fails; `--validate` prints one warning line, and that is the entire signal.
`packs/remote_execution` now loads `file: {here}/tools/hpc_remote/hpc_remote.py`,
which names the module file and cannot name the re-exporting package by accident.

---

## 7.7 Changes carried in sibling repositories

Not visible in a diff of this repository. Listed because a fresh clone without them
behaves differently.

| repo | change |
|---|---|
| `agent-slapsci` | `schema_to_pydantic` keeps nesting (arrays of objects, `enum` → `Literal`, `anyOf` → `Optional`, `$ref` against `$defs`); `AgentPool.attach_agent()`; retained wiring; LLM overrides on pools; delegation memory; `alias` on delegate tools; `.tool-out` no longer a capped scroller; `EventType.USAGE`; an interrupted turn closed in the history (`_mark_interrupted`); **`output_schema:` binds `Agent.run()`** and not only `run_as_tool` |
| `always-on-memory-slapsci` | import-time config capture; `purge_source`; triplet dedup; `MEMORY_COREFERENCE`; `run_coreference`; **capabilities** (`memory_agent/capabilities.py`, `--capabilities`, `/capabilities`, gated background tasks); `MEMORY_`-prefixed env names accepted by the server; SPA derives its API base from its own URL |
| `tools_for_agent` | `triplet_mode` passed through — it was silently dropped |
| `slapsci` | `create_tool_from_function` resolves annotations through `get_type_hints` and unwraps `Optional` |
</content>
