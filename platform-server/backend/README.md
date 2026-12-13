# platform-backend

The platform's FastAPI server. `main.py` assembles the application; everything
else lives in one sub-package per domain. Start from the domain you are working
on: each one has a docstring in its `__init__.py`.

```
src/platform_backend/
  main.py           assembles the app: routers, system packs, exported roots
  core/             what every other part stands on
    config.py         Settings: every root, every URL, read from PLATFORM_*
    auth.py           the authenticated user (Keycloak, or a mock in dev)
    server_config.py  the deployment's LLM configuration (server_config.yaml)
    llm.py            the chat client built from it
    audit.py          append-only log of sensitive actions
  stores/           per-user state the backend alone reads and writes
    prefs.py          which tools a user has enabled
    secrets.py        a user's API keys, mode 0600
  conversation/     the head agent's conversation
    agent_session.py  composes a session: head pack + user's catalogue + deployment
    chat.py           the /chat routes: streaming a turn, cancelling, provenance
  packs/            packs as the platform sees them
    tools.py          the tool catalogue (tools_config.yaml)
    catalog.py        its routes, filtered by role
    pack_catalog.py   installed packs as catalogue entries
    pack_install.py   installing a pack
    pack_catalogue.py the packs to download: releases of github:<owner>, read at startup
    panels.py         the panels each library publishes (pack_kit.panels)
    system_packs.py   mounting system_packs/ into the packs root at startup
  runner/           the user's interactive environments, through agent-runner
    sessions.py       sessions and sidecars on docker-ctrl
    workspace.py      the workspace tree, read through docker-ctrl
    apptainers.py     whether an image is present
  execution/        running calculations, and the record of what ran
    targets.py        a user's execution targets (HAPS) and their routes; key in secrets
    jobs.py           a user's job registry, the resolver execution-kit's run_*
                      tools use, the collector, its routes
    machines.py       declaring a mounted container as a run target (hpc_remote)
    runs.py           what a turn executed, read from the job registries
  capitalisation/   turning runs into knowledge
    distiller.py      a session distilled into a method draft
    promotion.py      a draft reviewed and promoted into the library
    methods_api.py    the /methods routes
    instantiate_api.py  a method instantiated for new values, and submitted
    capsules.py       a run frozen into a capsule
    capsules_api.py   the /capsules routes
```

**Which domain imports which**, as measured when the sub-packages were made.
`core` imports nothing from this package, and nothing imports `main`.
`capitalisation` reads `conversation` (to build the distiller's agent),
`execution` and `core`. Two pairs still point both ways, and are the debts to
pay next:

- `conversation` ⇄ `packs`. `chat` uses the catalogue and the pack installer;
  `pack_catalog` and `panels` import `agent_session` only for the constant
  `HEAD_PACK`, the head pack's name. That name belongs with `system_packs`.
- `stores` ⇄ `packs`. `prefs` stores a `UserSelection`, a type defined in
  `packs/tools.py`. The type belongs with the store, or in `core`.

A new import that adds a third pair is a sign that something sits in the wrong
domain.

`execution/` holds two transports side by side while one replaces the other:
HAPS through `execution-kit` (targets, jobs; the tools are the kit's), and `hpc_remote`
(machines) until `packs/remote_execution` is retired. See
`documentation/design/execution-on-haps.md`.

## Running and testing

From the repository root: `./scripts/dev.sh` starts the stack, and
`uv run python -m pytest -q` runs every test, these included
(`platform-server/backend/tests/`).
