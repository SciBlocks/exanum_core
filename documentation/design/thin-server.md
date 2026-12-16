# Design note — a thin server, and a daemon on the user's machine

Status: **accepted** (2026-12-13). The six open questions of §11 are
decided, each as recommended. Migration (§10): step 1 done — the frames
(`relay-protocol/`, package `exanum-relay`), the server side
(`platform_backend.relay`) and the daemon (`SciBlocks/exanum_daemon` 0.1.0),
verified with the real backend and the real daemon. Step 2 built — one setting,
`role` (`single`, the default and the platform as it was; `server`; `daemon`),
`EXANUM_THIN=1 ./scripts/dev.sh` to run it; accepted, the HCl run from a
browser going through. Step 3 done: `exanum-daemon key set|unset|list`.
Step 4 done: Keycloak sign-in in the page, `exanum-daemon login` (device code),
and two users with two daemons tested apart. Step 5 done: terminals and web
sidecars (JupyterLab) through the relay. Step 6 built: `exanum-daemon setup`,
`run` and `service install`. Then, on 2026-12-16, the terminals, JupyterLab
and docker-ctrl were **removed** from this branch for security
(`documentation/security/remaining-work.md`): step 5 is history, §9 says what
replaced it.
Work happens on a branch named `thin-server` in every repository it touches
(`exanum_core`, `exanum_daemon`); `main` keeps the single-host platform as it
stands, which works and stays deployable.

---

## 1. Why change

The platform as it stands runs everything in one backend process: the head
agent, every pack, the user's workspace, the model's API key, the HAPS
credentials, the provenance. That is right for one person on their own machine,
and it is how the first real calculation ran (HCl atomisation energy, BigDFT on
HAPS, from a clean clone).

It is wrong for a shared server, and four decisions make it wrong rather than
merely unfinished:

1. **Each user installs their own packs.** Packs are not a property of the
   deployment; what a materials chemist needs is not what a fluid dynamicist
   needs.
2. **Each user brings their own model.** The server provides none, and pays for
   none.
3. **The agents run on the user's machine** — the head agent and every pack.
4. **The runtimes that execute calculations will not stay on the
   administrator's machine** (they do for now; HAPS makes their location a
   detail, §7).

A pack is configuration, prompts, Python tools and a SQLite memory, and
agent-slapsci loads it **into the process of the agent that uses it**. So a pack
lives where its agent runs, and per-user packs on the server would be work to
throw away. The same goes for the model's key and the HAPS credentials: if the
agent runs at the user's, they belong there too, and then **the server holds no
secret at all**. That last property is the one worth the whole change.

## 2. What does not change

- **The pack model.** One `config.yaml`, four surfaces, `use_pack` loading only
  `config.yaml`, the attach-time refusal, panels discovered through the
  `pack_kit.panels` entry point. pack-kit and agent-slapsci are untouched by
  this note.
- **Execution on HAPS.** execution-kit, its four verbs and its tools; the
  administrator's `SciBlocks-packs/haps` gesture (publish, serve). Its
  `LocalResolver`, which reads `~/.config/execution-kit`, was written for
  exactly this case: agents on the user's machine.
- **Methods, capsules, provenance** and every honesty rule attached to them in
  `CLAUDE.md`. They move, they do not change.
- **The interface.** The same React pages, the same transcript fed with raw
  agent-slapsci events. Where a request is answered changes; what it answers
  does not.

## 3. The split

| piece | today (one process) | server | daemon (user's machine) |
|---|---|---|---|
| sign-in (Keycloak) | mock | **yes** | logs in once, holds a refresh token |
| the web interface (built React) | Vite dev server | **yes** | — |
| the relay to the user's daemon (§4) | — | **yes** | dials out to it |
| pack catalogue (what can be downloaded) | backend | **yes** — reads GitHub releases | — |
| installed packs | `packs/` | — | **yes** |
| head agent (`system_packs/conversation`) | backend | — | **yes**, shipped with the daemon |
| the model and its key | `server_config.yaml` | — | **yes** |
| workspace (the user's files) | `.dev/workspace/<user>` | — | **yes** |
| HAPS targets, keys, job records, collector | `execution_store`, `secrets_store` | — | **yes** |
| provenance, objects, capsules | `*_store/` | — | **yes** (§8) |
| method library and its index | `method_library/`, `system_packs/methods` | — | **yes** for now (§8) |
| panels (memory graph, pack transcript) | subprocesses of the backend | — | **yes** |
| containers and terminals (docker-ctrl, gateway-node) | `agent-runner/` | — | **yes** — it was always the BYOC side |

The server is left with four jobs: who you are, the pages, the list of packs to
download, and carrying traffic between your browser and your daemon. The rest of
today's backend becomes the daemon.

## 4. The channel

A user's machine is behind a NAT, a lab firewall, a laptop's sleep. Nothing can
dial *in* to it. So **the daemon dials out**: it opens one WebSocket to the
server (`wss://<server>/daemon/connect`), authenticated as its user, and keeps it
open, reconnecting with backoff.

Over that socket the server **tunnels HTTP**: each browser request under `/api/`
that belongs to the daemon (§5) is sent down as a frame, answered by the daemon,
and streamed back.

```
browser ──HTTPS──▶ server ──(the daemon's own WebSocket)──▶ daemon ──▶ FastAPI app
                      ▲                                            (today's backend)
                      └── /me, /packs/available, static pages: answered here
```

Frames are JSON, multiplexed by a request id:

| frame | direction | carries |
|---|---|---|
| `request` | server → daemon | id, method, path, query, selected headers, body |
| `response` | daemon → server | id, status, headers |
| `chunk` | daemon → server | id, bytes — SSE and large files stream, never buffered |
| `end` / `error` | daemon → server | id, and a reason for `error` |
| `cancel` | server → daemon | id — the browser went away |
| `ws-open` / `ws-data` / `ws-close` | both | a tunnelled WebSocket (terminal, §9) |

Why tunnel HTTP rather than design an RPC: **the daemon then serves today's
FastAPI routes unchanged.** Chat's SSE stream, the workspace tree, the Execution
page, capsules, the panels proxy — each is already an HTTP route with tests. A
tunnel moves them without rewriting them; an RPC would rewrite every one and
re-test it. The daemon runs the app in-process (ASGI), so a frame never touches
a TCP port on the user's machine.

**What a cancel must do.** CLAUDE.md records that aborting the SSE fetch does not
stop a turn; the Stop button calls `POST /chat/cancel` first. That stays true
through the tunnel: `cancel` frees the stream, `/chat/cancel` stops the agent.

**The alternative considered: the browser talks to the daemon directly**, on
`http://127.0.0.1:<port>`. No relay, nothing in transit on the server. Rejected
as the default for three reasons: the page is served by the server's origin, and
browsers restrict a public page calling a private address (mixed content, Private
Network Access); it breaks as soon as the browser is not on the machine running
the daemon (a laptop driving a workstation); and it needs a second sign-in
scheme on the daemon. It stays available as a fallback (§11, Q1).

## 5. Which routes go where

Answered by the **server**:

- `GET /me` — identity, roles.
- `GET /packs/available`, `POST /packs/available/refresh` — the catalogue, plus
  `installed_version` asked of the daemon.
- `GET /daemon/status` — is my daemon connected, which version, since when.
  The interface shows "your daemon is not running — start it with
  `exanum-daemon start`" instead of failing every page.

Tunnelled to the **user's daemon** (everything else under `/api/`):

- `/chat/*` — stream, cancel, approve, choose.
- `/sessions/*` — sessions, workspace tree and files, sidecars, terminal detach.
- `/packs`, `/packs/install`, `/packs/from-container`, `/packs/{p}/panels/*`.
- `/execution/*` — targets, applications, jobs.
- `/methods/*`, `/capsules/*`.
- `/tools/*`, `/me/tools`.

One rule decides a new route: **if it reads or writes anything of the user's —
a file, a key, a pack, a record — it is the daemon's.**

## 6. Identity

- The server signs users in with Keycloak; the browser holds the access token
  as today (`auth.ts`).
- `exanum-daemon login <server>` runs the OAuth **device flow**: it prints a
  code, the user approves it in the browser, the daemon stores a refresh token
  under `~/.config/exanum-daemon/` (mode 0600). It never sees the password.
- The daemon presents its token when it dials; the server binds that socket to
  the user it names. A browser request is forwarded **only to the daemon of the
  same user**, and each `request` frame carries that user id; the daemon refuses
  a frame for anyone else. It is a second check, not a second trust: the server
  routes, and a server that misroutes is a server bug the daemon then catches.
- **Who may hold the link** (hardened 2026-12-16, after a security review of
  the relay):
  - only a token issued to the daemon's client (`azp` = `exanum-daemon`) opens
    `/daemon/connect`, and such a token opens no route of the page. Before,
    any token of the user would do, one lifted from a browser tab included;
  - the link lasts as long as its token. `Hello` says how long; the daemon
    sends `Renew` with a fresh token at three quarters of that time, and the
    server closes the link (4001) if none comes. A token was checked once, at
    the handshake, and a five-minute token held the link for good;
  - a daemon names its installation (`x-exanum-daemon-id`, a random id kept
    0600 beside its credentials) and its host. The same installation replaces
    its previous link; another one gets `Waiting` and holds nothing until the
    user accepts it (`POST /daemon/approve`) or refuses it (`/daemon/refuse`,
    close 4003, and the daemon stops). The page shows the connected daemon and
    the last events of the link. Protocol version 3.
- Inside the daemon there is **one user**. That is today's `mock` mode, which
  already serves exactly one person; it becomes `auth_mode: daemon`, the user
  being the daemon's owner.

## 7. Secrets never cross the server

With the relay, everything the browser sends goes through the server, TLS being
terminated there. That is acceptable for questions and files — the operator of a
relay can read what it relays, which is a stated trust in the server — and it is
**not** acceptable for credentials, which are the one thing this design moves
off the server.

So keys are not typed into the web interface:

- `exanum-daemon key set llm` and `exanum-daemon key set haps:<target>` read
  the key on the user's terminal and store it in the daemon's secrets store.
- Or a page **the daemon serves on localhost** for the same purpose; it is the
  only page it serves directly.
- The web interface keeps showing `key set` / `no key`, read from the daemon,
  and the Execution page keeps declaring targets — URLs, publisher, instance,
  username are not secrets.

The model is declared the same way (`exanum-daemon model set anthropic
claude-sonnet-5`, or an OpenAI-compatible URL). With the agents on the user's
machine, `claude_code` works again: it uses the Claude Code session of whoever
runs the daemon.

## 8. Data

**Where.** Under XDG directories: `~/.local/share/exanum/` for packs,
provenance, objects, capsules, job records and the method library;
`~/.config/exanum-daemon/` for tokens and secrets. The workspace is a directory
the user chooses (`exanum-daemon start --workspace ~/calculations`), because it
is where their files are and where a pack's outputs must be readable.

**Provenance stays on the user's machine.** The server keeps nothing of a
conversation by default. A team view (who ran what, which methods were used) is
a later decision, and if it comes it will receive records the user chose to
publish, not a copy of everything.

**The method library stays local for now**, which is what `Architecture.md` §8
already decided ("everything lands in the local methods memory; sharing is
deferred"). The four costs that section says to pay now — namespaced names,
a method's own provenance, methods as untrusted content, no invented publication
format — are unchanged. A shared library will be a service of the server, and
the daemon will read it the way it reads the pack catalogue.

## 9. Containers and terminals — removed

They were built (step 5 below): docker-ctrl and gateway-node ran beside the
daemon, and the Terminal page's and JupyterLab's WebSockets were tunnelled as
`ws-*` frames. They were removed on 2026-12-16, because each was a risk the
platform did not need — an unauthenticated API driving the Docker engine,
JupyterLab with no token, tokens in URLs, GUI sidecars on the host's network
(`documentation/security/architecture.md`, R3, R5–R8) — and nothing in a
calculation on HAPS needs a local container.

What is left: the Workspace page reads the user's directory in the daemon
itself (`stores/workspace.py`), the relay protocol keeps the `ws-*` frames and
the daemon still answers them, but the server opens none and accepts no token
in a URL. `main` keeps all of it, single-user.

## 10. Migration

Each step ends with something that runs, on the `thin-server` branch.

1. **The relay, empty.** `/daemon/connect` on the server; `exanum-daemon
   connect` answers one route (`/api/daemon/ping`). A browser request reaches
   the daemon and comes back. Mock sign-in on both sides.
2. **Today's backend behind the relay.** The daemon runs the existing FastAPI
   app in `auth_mode: daemon`; the server forwards §5's routes. SSE streams
   through `chunk` frames. Acceptance: the HCl atomisation run, end to end, with
   the browser on the server's address and the agents on the daemon.

   *As built.* Not `auth_mode: daemon` but a `role` setting, because what
   changes is which routes a process HAS, not only how it checks a user. A
   `server` app is identity, `/daemon/*` and a catch-all registered last that
   forwards everything else — §5's routes are "whatever the server does not
   answer", which needs no list to keep in step. A `daemon` app is today's app
   with `require_user` answering the owner named in the server's Hello: the
   relay forwards no credentials, and the daemon refuses a frame naming anybody
   else. Two things moved to the server for that reason. The panel cookie: it
   was set by the app from the browser's token, which no longer reaches it, so
   the server sets it on the answer to `…/panels/{id}/open` and accepts it on
   the iframe's requests. And the first-frame timeout, 30 s → 600 s, since
   installing a pack or replaying a capsule works before answering at all. The
   daemon builds the app ONCE and runs its lifespan for its own lifetime, not a
   connection's: a dropped socket must not restart the collector or the panels;
   SIGTERM runs the shutdown like Ctrl-C. Terminals still go straight to the
   gateway (step 5). Both processes share one machine in development, so the
   stores are the same directories: nothing to migrate to try it.
3. **Secrets set locally** (§7); the forms that took keys show their state only.

   *As built.* Two routes took a key — a target's (`PUT /execution/targets/
   {name}/key`) and a catalogue tool's (`PUT /me/tools/{id}/api-key`). In a
   daemon both refuse with 403 and the command to type, through one dependency
   (`stores.local_keys.refuse_typed_keys`): the refusal must not depend on what
   the page shows, or an older page, or a `curl`, would carry a key through the
   server. The pages read `key_entry` from the same responses and show the
   command instead of a field; a single-host platform keeps its forms.
   `exanum-daemon key set haps:<target>` / `tool:<id>:<ENV>` writes the SAME
   store the forms wrote, so nothing downstream changes and a key already set
   is still set. The grammar lives in the platform (`local_keys`), the daemon
   only parses a command line. It finds the store through a state file the
   daemon writes when it starts — owner and absolute roots — because the user
   types the command in some other shell, without the daemon's environment or
   working directory. Deleting a key stays possible from the page: nothing
   secret travels. Not done here: `exanum-daemon model set`. The model is
   still read from `server_config.yaml`, which now sits with the daemon, so it
   is already local; a command for it is a convenience, not a fix.
4. **Sign-in:** Keycloak in the frontend, device flow in the daemon; two users,
   two daemons, and a test that neither reaches the other's files, packs, keys
   or jobs.

   *As built.* `GET /auth/config` (public) tells a client how to sign in: `mock`,
   or Keycloak's issuer and client ids. The page runs the authorization-code
   flow with PKCE itself — no library, a public client, tokens in
   sessionStorage, refreshed 30 s before expiry, a refused refresh sending back
   to sign-in — and gains a *Sign out* that ends the Keycloak session too.
   `exanum-daemon login <server>` runs the device flow on a second public
   client (`exanum-daemon`), asks for `offline_access` so a daemon reconnects
   after days without a person, and keeps the refresh token alone (0600, per
   server); an access token is fetched at each connection and never written.
   A daemon not yet signed in waits and says which command to type, rather than
   exit. The user id is the token's `sub`, so a Keycloak user's stores are
   named by a UUID, not by a login that an administrator may rename.

   Three things the realm lacked, each found against a real Keycloak 25, each
   silent until a token is actually checked: an **audience mapper** (the
   backend checks `aud`, and Keycloak puts the client's own id there only when
   told — so the `keycloak` mode had never accepted a token); **`offline_access`
   on the users** (an imported user holds only the roles listed for it, not the
   defaults a hand-made user gets: "Offline tokens not allowed"); and the
   daemon client's **default scopes**, listed explicitly, because a client
   imported with optional scopes only gets no default ones — and `basic` is
   what puts `sub` in the token: valid, signed, and naming nobody. The backend
   now refuses such a token by name instead of failing on a missing key.

   Isolation is structural — one process and one set of stores per user — and
   tested as such: `test_two_users.py` runs two real `exanum-daemon` processes
   and checks that a pack, a target, a key, a job of Alice's are invisible to
   Bob, that a request cannot name its way into another daemon, and that Bob's
   daemon stopping answers Bob with 503, never with Alice's. Terminals and the
   gateway are unchanged (step 5); the gateway already verifies Keycloak tokens.
5. **Terminals and sidecars** through the tunnel.

   *As built.* Four frames (`ws-open`, `ws-accept`, `ws-data`, `ws-close`;
   protocol 2), and the daemon serves a socket the way it serves a request: an
   ASGI `websocket` call on the app it already runs, so no port opens on the
   user's machine for this either. What the browser reaches is the server, on
   the page's own origin — a terminal at `/api/pty/…` (the address a daemon's
   app now hands out), a web sidecar at `/web/…` (Vite sends it to the server
   when `EXANUM_THIN=1`). The server authenticates the socket from the query
   (`token`, the only place a browser can put one on a WebSocket) or the panel
   cookie, and forwards neither. An iframe's first load still carries
   `?bigdft_token=`, as the gateway expected: the server checks it, sets the
   cookie and redirects to the same address without it — relatively, so the
   prefix the browser used survives.

   In the daemon, the platform's app gained `/pty/*` and `/web/*` (HTTP and
   WebSocket, `runner/gateway_proxy.py`), which open the real connection to
   gateway-node on the same machine. The gateway used to check the BROWSER's
   token, which no longer travels; the daemon vouches for its owner instead,
   with a secret it shares with its gateway (`GATEWAY_LOCAL_SECRET` /
   `PLATFORM_GATEWAY_LOCAL_SECRET`, drawn by `dev.sh` at each start). The
   gateway strips both headers before anything reaches a sidecar, which runs
   anybody's code, and its ownership checks — every container labelled with
   the user it belongs to — are unchanged. The server drops any `x-exanum-*`
   header a browser sends, and the daemon's app overwrites them regardless.

   Measured end to end, browser on the server's port only: a shell in the
   session container, JupyterLab's page and REST API, and a kernel's socket on
   the binary `v1.kernel.websocket.jupyter.org` subprotocol running
   `print(6*7)`. One gateway bug surfaced on the way, older than the relay:
   messages arriving before the pty existed were dropped — whatever xterm sent
   on open, its first resize included — so a terminal could stay 80×24. They
   are held now. docker-ctrl and the gateway still run beside the daemon, not
   under it: that is packaging (step 6).
6. **Packaging:** `uv tool install git+https://github.com/SciBlocks/exanum_daemon@vX`,
   a systemd user unit, and a page of documentation written for a user, not for
   us.

   *As built.* Not `uv tool install` of a self-contained package, because the
   daemon RUNS the platform, and the platform is not one: its app reads
   `system_packs/` and `agent-runner/` by path, and four l_sim packages go in
   `--no-deps` (the "conflicting URLs" of CLAUDE.md). Wheels for all of that
   would be a second way of installing the platform, kept in step with the
   first by nobody. So the daemon installs the platform the way a developer
   does, in a place the user never looks at: `uvx --from
   git+…/exanum_daemon@<ref> exanum-daemon setup --server <url>` fetches
   exanum_core at `--ref` into `$XDG_DATA_HOME/exanum-daemon/platform`, runs its
   own `dev-install.sh` on the published versions — which installs the daemon
   too, at `--daemon-ref` (`EXANUM_DAEMON_REF`) — runs `npm ci` for the
   gateway, builds the terminal image when Docker is there and the image is
   not, and links `~/.local/bin/exanum-daemon` to the daemon in that
   environment. Running it again is the upgrade: the platform is replaced,
   `data/` is not. `uvx` is only the bootstrap; no second copy of the daemon
   stays installed to drift from the one that runs.

   `exanum-daemon run` is the installed form of `connect`. It names every root
   the platform reads, under `$XDG_DATA_HOME/exanum-daemon/data` (mode 700) —
   a root left to its default would resolve against whatever directory systemd
   started it in — and starts docker-ctrl (uvicorn directly: the package's
   entry point runs with `reload=True`) and gateway-node, restarted with
   backoff and stopped with the daemon. The gateway runs with
   `GATEWAY_LOCAL_ONLY=1`: it refuses every browser token, since only its daemon
   ever calls it, and on a shared machine anybody reaches 127.0.0.1 with the
   public mock secret. `dev.sh` sets it too in thin mode.

   `exanum-daemon service install` writes a systemd user unit running `run`. Two
   things it must carry that a shell has and systemd does not: the PATH `setup`
   found Node.js and uv with (nvm installs under `$HOME`), and the model's key,
   from an `EnvironmentFile` the user writes (0600, created empty with a
   comment). The daemon writes no key there: the key is the user's
   configuration, as `export` was. `Restart=on-failure`, and a daemon replaced
   by a newer one of the same user exits 0, so it is not brought back to fight.

   Measured on a clean `$HOME`, no clone anywhere: `setup` from the branch
   (platform, daemon, gateway; image present), then `run` under systemd —
   ping, the Packs page, a target declared and its key refused over HTTP (403)
   then set with the installed `key set`, a Docker terminal through the relay,
   the gateway refusing a token presented to it directly (401), reconnection
   four seconds after the server came back, and `systemctl stop` stopping the
   app, the gateway and docker-ctrl in order. A second `setup` upgraded in
   place and kept the server, the ports, the key and the configuration. The
   platform's environment is several gigabytes; with `/tmp` on a small root
   partition, the first attempt filled it.
7. **The server loses what moved:** the stores, the agent code, the
   `server_config.yaml` model.

## 11. Open questions, and what was decided

All six were decided on 2026-12-13, each as recommended below.

**Q1 — Relay, or browser straight to the daemon?** Recommended: the relay, with
the stated consequence that the server's operator can read conversations and
files in transit (never keys, §7). If that is not acceptable, the direct path
(§4) is the alternative, with its constraints.
*Decided: the relay.*

**Q2 — Keys only on the user's machine, never typed into the web interface?**
Recommended: yes. It changes two forms (Execution key, Tools API keys) into
"set it with `exanum-daemon key set …`".
*Decided: yes.*

**Q3 — Several daemons per user** (a laptop and a workstation)? Recommended:
one active daemon per user at first; a second connection replaces the first and
says so. Choosing among several is a later feature with its own interface.
*Decided: one active daemon per user; a second connection replaces the first.*
*Amended 2026-12-16 (documentation/security/architecture.md, R11): still one
active daemon per user, but "the newest replaces" let anyone holding a token of
the user take the link silently, and the real daemon then stopped. A restart of
the SAME installation still replaces its link at once; another installation
waits until the user accepts it in the page, which shows the connected daemon's
host and address. See §6.*

**Q4 — Where the code goes.** Recommended: the agent side of today's backend
(`conversation`, `packs`, `execution`, `capitalisation`, `stores`, `runner`, and
`agent-runner/`) moves to `exanum_daemon`, with its tests; `exanum_core` keeps
the server (identity, relay, catalogue), the frontend, and the frame protocol as
a small package both sides depend on — it must not pull agent-slapsci into the
server.
*Decided: the agent side moves to `exanum_daemon`; `exanum_core` keeps the server, the frontend and the protocol package.*

**Q5 — A job that outlives a sleeping laptop.** The collector runs in the
daemon, and a HAPS output buffer lives one hour (execution-kit README). A job
whose user closes their laptop for longer loses its outputs. Recommended: accept
it as a stated limit now; the cure — the server parking outputs, or longer-lived
buffers — is a decision about where data may live, and belongs with Q1.
*Decided: a stated limit for now.*

**Q6 — Nothing of a conversation on the server**, not even an index?
Recommended: nothing, until a team view is designed (§8).
*Decided: nothing on the server.*
