# ExaNum — an agentic platform for computational materials science

ExaNum is a web platform where a **head agent** talks to the scientist and
connects **packs** as the conversation needs them. A pack is a specialist agent
that knows one code, one infrastructure or one job — Quantum ESPRESSO, a
cluster, a visualisation tool — shipped as machinery: prompts, an ontology, a
memory, tools. It never ships a model: the host decides which LLM serves it,
the user's own choice first.

What the work produces is kept, not just displayed:

- **provenance** — every turn, tool call and remote execution is recorded, with
  the bytes it names in a content-addressed object store;
- **capsules** — a run frozen with its exact inputs, its container digest and
  its results, replayable with an empty `$HOME`;
- **methods** — the procedure behind a run, generalised into typed slots
  (`given` / `derived` / `fixed`) and validated by a human before it enters the
  library the head agent plans from.

> **Status: research prototype.** It runs and is used daily by its author, but
> interfaces still move. See [`documentation/08-roadmap.md`](documentation/08-roadmap.md)
> for what is built, what is owed and what was rejected.

## Documentation

| | |
|---|---|
| [`documentation/`](documentation/README.md) | The readable description of what is built — philosophy, architecture, packs, methods and capsules, execution and provenance, UI, interfaces, roadmap. Start here. A French translation lives in `documentation/fr/`. |
| [`Architecture.md`](Architecture.md) | The single working design document: longer, argumentative, records decisions with their reasons. |
| [`CLAUDE.md`](CLAUDE.md) | How to work on the repository — and the traps that each cost real time. Read it before changing anything. |
| `packs/_template/README.md` | How to write a pack. The template ships with `pack-kit`; `dev-install.sh` links it here. |

## Layout

```
platform-server/
  backend/          FastAPI — sessions, agent turns (SSE), packs, methods,
                    capsules, provenance, workspace
  frontend/         React + Vite SPA — Chat, Packs, Methods, Workspace, Terminal
agent-runner/       runs on the user's machine (bring your own compute)
  docker-ctrl/      FastAPI — sessions, sidecar containers (Docker or Apptainer)
  gateway-node/     Node + node-pty — terminals and web panes into containers
system_packs/       the packs the platform is made of: conversation (the head
                    agent) and methods (the method library's index)
packs/              installed packs — data; remote_execution is still shipped
                    here, until execution moves to HAPS
methods/            the method format (a package): parsing, validation, library
method_library/     the method files themselves (data written by the platform)
provenance/         provenance records, object store, capsules, replay
ontologies/         core schemas (design spec, not yet wired)
container-image/    the user's persistent "shell" container
infra/              Keycloak and dev compose files
scripts/            dev-install.sh, dev.sh
```

## Requirements

| tool | version | notes |
|---|---|---|
| Python | 3.11+ | managed with [uv](https://docs.astral.sh/uv/) |
| Node.js | 20+ | with `npm` |
| Docker Engine | recent | socket usable without sudo |
| `acl` (`setfacl`) | — | lets Docker sidecars write to the shared workspace with their own UID |
| Apptainer | 1.3+ | only for `runtime: apptainer` sidecars (pack containers such as Quantum ESPRESSO) |
| Keycloak | — | optional; a mock authentication is provided for development |

The platform builds on the [l_sim](https://gitlab.com/l_sim) libraries —
`slapsci`, `agent-slapsci`, `pack-kit`, `always-on-memory-slapsci`,
`tools_for_agent`, `remotemanager`, the triplet/n-ary extractors and the `AOM_*`
packages. **For now they are expected as sibling checkouts** of this repository
(`../slapsci`, `../pack-kit`, …), installed editable. Installing from a bare
clone is the next piece of work.

## Quick start (local development)

```bash
# Python environment — ALWAYS through this script, never a bare `uv sync`:
# four l_sim packages are installed with --no-deps and a plain sync removes them.
./scripts/dev-install.sh

# Node dependencies
(cd platform-server/frontend && npm install)
(cd agent-runner/gateway-node && npm install)

# The user's shell container (UID/GID aligned with the host)
./container-image/build.sh

# LLM configuration: platform-server/backend/server_config.yaml (gitignored;
# dev.sh creates it from server_config.example.yaml on first run). Set `model:`
# as provider/model (e.g. anthropic/<model>) and export the provider's key
# (ANTHROPIC_API_KEY, OPENAI_API_KEY, …) — or give a bare model name to go
# through a slapsci-server / OpenAI-compatible endpoint.

# The whole stack: :5173 frontend, :8000 backend, :9000/:9001 runner
./scripts/dev.sh
```

Then open http://localhost:5173.

Authentication defaults to `mock` (a single local user). For OIDC:

```bash
docker compose -f infra/keycloak/docker-compose.yml up -d
AUTH_MODE=keycloak ./scripts/dev.sh
```

## Tests

```bash
uv run python -m pytest -q                                     # this repository
(cd platform-server/frontend && npx tsc --noEmit)              # frontend types
uv run agent-slapsci --validate -c packs/<name>/config.yaml    # a pack; must exit 0
uv run python -m methods method_library/                       # method files
uv run python -m provenance.replay <capsule>                   # replay a capsule
```

The tests are offline: they mock the session controller, not the LLM, and call
no provider.

## Licence

[MIT](LICENSE).
