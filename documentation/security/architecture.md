# exanum — security architecture, for review

Diagram: `architecture.png` (source `architecture.mmd`, Mermaid). This note gives
what the diagram cannot: what each flow carries and how it is authenticated, the
controls in place, and the points we see as weak (⚠ R1–R14). What is left to do
is in `remaining-work.md`.

Everything below was read in the code (exanum_core and exanum_daemon, branch
`thin-server`), December 2026; the design is `documentation/design/thin-server.md`.

**Status: a working prototype, not a hardened deployment.** No production
deployment exists. TLS, the reverse proxy and Keycloak's production setup are
not part of the repositories.

**JupyterLab, the terminals and docker-ctrl are removed** on `thin-server`
(2026-12-16), with gateway-node and the containers they needed; that closed
R3 and R5–R8, which is why the numbering has gaps. `main` keeps them: it is
single-user and is not what this note reviews.

## The model in one paragraph

A **thin server** gives the web page and the identity (Keycloak). Everything that
belongs to a user — conversations, files, packs (specialist agents), API keys,
jobs — runs on **the user's own machine**, in a **daemon**. The daemon opens ONE
outbound WebSocket to the server; the server tunnels the browser's HTTP requests
down it. Nothing listens on the user's machine for the outside. Keys are typed
on the user's terminal, never in the web page, because the server can read
everything it relays.

## Trust zones

| zone | who runs it | trusted with |
|---|---|---|
| A — browser | the user | their session token |
| B — server host | the platform operator | identity; reading relayed traffic (stated, R1); **not** keys, **not** stored user data |
| C — user's machine | the user | everything of theirs |
| D — external services | third parties | the key each one is called with |
| E — HAPS administrator | the operator of the compute service | the jobs submitted to the applications it serves |

## Flows

| # | from → to | protocol | authentication | carries |
|---|---|---|---|---|
| 1 | browser → server | HTTPS (TLS at the reverse proxy) | `Authorization: Bearer` page token: Keycloak JWT, RS256, checked against JWKS (iss, aud); a daemon's token is refused | the page; every `/api/*` request |
| 1b | browser → server (pack panel iframes) | HTTPS | the cookie `bigdft_panel_token` (HttpOnly, SameSite=Lax, path=/, Secure when the request was https), set when a panel is opened; its value is the page token | the panels' pages and calls |
| 2 | browser → Keycloak | HTTPS | OIDC authorization code + PKCE S256, public client | login |
| 3 | server → Keycloak | HTTPS | — | JWKS (cached in process) |
| 4 | **daemon → server** | WSS `/daemon/connect`, **outbound** | a token issued to the client `exanum-daemon` (`azp`), and nothing else; renewed before it expires (`Renew` / `Renewed`), or the link is closed | everything of 1 and 1b, as frames, each naming its user |
| 5 | daemon CLI → Keycloak | HTTPS | OAuth device flow, once; then refresh grant | an offline refresh token (stored 0600) |
| 6 | daemon → pack panel servers | HTTP 127.0.0.1, random port | **none** (R13) | the panels' pages and API |
| 7 | user's terminal → secrets store | local file | Unix permissions | HAPS and tool API keys (`exanum-daemon key set`, getpass) |
| 8 | daemon → model API | HTTPS | `ANTHROPIC_API_KEY` from the daemon's environment | the conversation and tool results |
| 9 | daemon → HAPS | HTTPS | per-target key or password, from the secrets store | job inputs and outputs |
| 10 | daemon → GitHub | HTTPS | none (public) | pack catalogue; pack archives (code + knowledge base) |
| 11 | HAPS admin → HAPS | HTTPS, outbound | administrator's credentials (env file 0600) | publish applications; runtimes poll jobs and buffers |

## Who may hold a user's relay link

This was R11 of the first review, and the part changed since.

- **Only a daemon's token opens `/daemon/connect`**: one issued to the client
  `exanum-daemon` (`azp`). Every route of the page refuses such a token. Before,
  any valid token of the user would do — one lifted from a browser tab, or the
  panel cookie.
- **The link lasts as long as its token.** `Hello` says when it expires; the
  daemon sends a fresh token at three quarters of its life; the server closes the
  link 15 s after expiry if none came (close 4001), and the daemon reconnects
  with a new one. Before, a token was checked once, at the handshake, and a
  five-minute token held the link indefinitely.
- **A link is not taken by connecting last.** A daemon sends an installation id
  (random, drawn once, 0600 beside its credentials) and its host name. The same
  installation coming back (a restart) replaces its previous link at once.
  Another installation **waits**: it holds nothing and is served nothing until
  the user accepts it in the page (`POST /daemon/approve`, bearer only — never
  the cookie) or refuses it (`/daemon/refuse`: close 4003, and the daemon
  stops). The page always shows the connected daemon (host, address, since) and
  the last events of the link. Before, the newest connection won, and the real
  daemon, told it was replaced, stopped for good.

What it does not cover is in R11 below.

## Controls in place

- **No inbound port on the user's machine.** The daemon dials out; its app runs
  in-process (ASGI). Its panel servers listen on 127.0.0.1 only.
- **The server routes a request only to the daemon its user's link belongs to**,
  each frame names that user, and **the daemon refuses a frame for anybody else**.
- **The server strips** `Authorization`, `Cookie` and every `x-exanum-*` header
  before forwarding. It opens no WebSocket to the daemon on a browser's behalf,
  and accepts no token in a URL.
- **Keys never cross the server**: the daemon answers 403 to a key sent over
  HTTP; keys are set with `exanum-daemon key set` on the user's terminal.
- **The server holds no user data**: in `role=server` only identity and relay
  routes exist. And it **refuses to start in mock mode** unless
  `PLATFORM_ALLOW_MOCK=1` says this is a development machine.
- **The daemon's sign-in** (Keycloak realm in `infra/keycloak`): refresh tokens
  rotate and work once; an offline session ends after 14 days unused and 60 at
  most; a daemon's access token lives 5 minutes. `exanum-daemon logout` revokes
  the refresh token at Keycloak before forgetting it.
- **The Workspace page** reads the user's own directory only: a path is resolved
  (links and `..` included) before it is compared, hidden entries are not
  served, and a link leading out of the workspace is neither listed nor
  followed.
- **Files**: data directory 0700; secrets, refresh token, installation id and
  model key file 0600.
- **Browser**: page token in `sessionStorage` (per tab), PKCE. CORS allows one
  origin, hard-coded to the dev page (`http://localhost:5173`).

## Risks

| id | risk | status |
|---|---|---|
| R1 | the relay operator reads everything relayed (TLS ends at the server): conversations, files. Never keys | open — accepted so far; options in remaining-work |
| R2 | TLS and the reverse proxy are not in the repositories; the backend listens in plain HTTP on 127.0.0.1:8000; the cookie's `Secure` flag depends on the proxy forwarding `X-Forwarded-Proto`; the Keycloak compose file is a dev setup over HTTP | open |
| R4 | the panel cookie IS the page token, path `/`, and the server accepts it on every relayed route, not only the panels'; no CSRF token (SameSite=Lax covers cross-site, not same-site origins); panels are served on the platform's own origin | open |
| R9 | a pack is code running in the daemon's process, with the user's uid and the daemon's environment: it can read the model key and the secrets store. Archives are downloaded with no signature or checksum. Tool calls are chosen by a model reading untrusted text (prompt injection). The attach-time refusal of "privileged" tool groups covers built-in tools only | open |
| R10 | secrets at rest in plaintext (JSON, 0600): HAPS and tool keys, the model key file | open |
| R11 | the daemon's refresh token is the user's identity on the relay | **reduced** (section above, and the Keycloak settings under Controls). Residual: it is still an *offline* token of a public client, not bound to the machine (DPoP), usable for up to 60 days; with rotation, a thief who uses it first holds the sign-in until the real daemon's next refresh fails and shows; whoever steals the credentials file can steal the installation id beside it and is then taken for a restart; a thief connecting while the real daemon is offline gets the link (visible in the page; the real daemon then waits for the user) |
| R12 | mock auth mode (the dev scripts' default) serves public dev tokens — for the daemon's client too — signed with a default HS256 secret | **closed for a server**: `role=server` will not start in mock mode without `PLATFORM_ALLOW_MOCK=1`, which only `dev.sh` sets. A single-host platform (`role=single`) still can, by design: it is a development setup |
| R13 | pack panel servers (always-on-memory's graph UI…) listen on 127.0.0.1 with no authentication and `Access-Control-Allow-Origin: *`: any local process, and **any web page open in the user's browser on that machine** that finds the port, can read them. Capabilities are gated at route registration, so a user-surface panel is read-only | open |
| R14 | the HAPS administrator's machine executes the jobs of every user of the application, in Apptainer | open — not reviewed |

Not implemented: rate limiting and size limits on relay frames (the daemon
accepts frames of any size), a persistent audit log (the link's events are kept
in memory, eight per user), server-side revocation of a daemon other than
through Keycloak. The backend's entry point starts uvicorn with `reload=True`, a
development setting.

## Questions for the reviewer

1. Is R1 acceptable with the operator being our own organisation, or should the
   page be served by the daemon on the user's machine (see remaining-work)?
2. R4 and R13: should panels move to a separate origin, with a short-lived
   ticket in place of the page token?
3. Refresh-token policy for the device-flow client (R11): rotation and a 60-day
   maximum are set — offline token or not, and is DPoP binding worth its cost?
4. On the user's machine, is "local processes of the same user are trusted"
   (R9, R10, R13) an acceptable boundary? What changes on a shared machine?
5. Anything missing from the diagram that you would expect to see?
