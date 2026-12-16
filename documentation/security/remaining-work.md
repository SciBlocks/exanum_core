# Security: what remains to be done

The risks are described in `architecture.md` (R1–R14). This is the list of work,
in the order we would do it. Each item names what it closes and what it costs.

## Before anybody outside the team uses a server

1. **A deployment recipe** (R2): reverse proxy with TLS, `X-Forwarded-Proto`
   forwarded and trusted, Keycloak over HTTPS with a production database, CORS
   origin and Keycloak URLs from configuration rather than hard-coded, uvicorn
   without `reload`. Documentation plus a few settings. It should also decide
   whether the daemon needs `offline_access` at all: a regular session's
   refresh token ends with the SSO session, which is shorter and visible.

## Next

2. **Pack integrity** (R9, first step): the catalogue accepts listed
   organisations only; each release archive is checked against a SHA-256
   published with the catalogue, then against a signature (GitHub artifact
   attestations or sigstore); the installed version is pinned and an update is
   an explicit gesture. Closes the substituted-archive case, not a malicious
   pack published as such.
3. **Panels on their own terms** (R4, R13):
   - the server accepts the panel cookie on panel routes only, not on every
     relayed route;
   - the cookie carries a short-lived ticket scoped to one panel, not the page
     token;
   - the panel servers require a per-process secret the daemon passes on each
     proxied request, and stop answering `Access-Control-Allow-Origin: *` — a
     web page in the user's browser can otherwise read them on 127.0.0.1;
   - in time, panels on a separate origin.
4. **Bind the daemon's token to its machine** with DPoP (R11): a key pair drawn
   at installation, ideally in the OS keyring or a TPM; a refresh token stolen
   without the key is useless. Keycloak supports DPoP for public clients.
5. **Relay limits**: maximum frame size, request rate and concurrent requests
   per user; a persistent audit log of link events (connected, waiting,
   accepted, refused, expired), today eight per user in memory.

## Larger pieces

6. **Run pack tools out of the daemon's process** (R9, the real fix): each
    pack's native tools in a confined subprocess (Apptainer or bubblewrap) with
    no access to `~/.config/exanum-daemon` or the secrets store, no model key,
    and no network unless the pack declares it; a key a tool needs is passed
    for that call only. Needs agent-slapsci to load `native:` tools across a
    process boundary, minding the per-pack `MEMORY_*` capture (CLAUDE.md). Until
    then, taking the model key out of `os.environ` alone would hide it from a
    one-line read and from nothing else — not worth doing on its own.
7. **Secrets at rest** (R10): the OS keyring (Secret Service / Keychain) for the
    model key, the HAPS and tool keys and the refresh token, with the file as a
    fallback on headless machines.
8. **The relay's operator** (R1), if reading in transit is not acceptable:
    - the daemon serves the page itself on `localhost`, and the browser on the
      daemon's machine talks to it directly — no relay, nothing for the server
      to read, and no page token crossing it (this also shrinks R4 and R11).
      The relay stays for access from another machine, under the stated trust;
    - end-to-end encryption between browser and daemon through the relay
      protects against a passively compromised server only: a malicious
      operator serves the page and can change it. Costly for that.
9. **The HAPS administrator's side** (R14): review the isolation of the
    runtimes (Apptainer options, network, what of the administrator's home is
    mounted) and the per-application accounts.

## Done

- 2026-12-16 — **JupyterLab, the terminals and docker-ctrl removed** on
  `thin-server` (closes R3, R5, R6, R7, R8): gateway-node, the session and
  sidecar containers, the `/web` and `/pty` routes, the relay's WebSocket
  forwarding and its query-token trade, `Terminal.tsx`, `WebPane.tsx`,
  `DockedContainer.tsx`, the shell image. The Workspace page reads the user's
  directory itself (`stores/workspace.py`: resolved before compared, nothing
  hidden, links leading out not followed). The daemon needs neither Node.js nor
  Docker. `main` keeps them, single-user. Consequence: nothing declares a
  machine for `packs/remote_execution` any more; it answers "no default set"
  until HAPS execution replaces it.
- 2026-12-16 — **a server refuses mock mode** (R12): `role=server` with
  `auth_mode=mock` does not start unless `PLATFORM_ALLOW_MOCK=1`, which only
  `scripts/dev.sh` sets, and only in mock mode.
- 2026-12-16 — **Keycloak settings for the daemon** (R11, `infra/keycloak`):
  refresh tokens rotate and work once (`revokeRefreshToken`, reuse 0), so a
  stolen token used once kills the real one, which then fails and shows; an
  offline session ends after 14 days unused and 60 at most; a daemon's access
  token lives 5 minutes. Applied when the realm is imported, i.e. when the
  container is created. The daemon runs one refresh at a time and lets it finish
  even if its caller is cancelled, and the page does the same: with rotation,
  two concurrent refreshes would sign the second one out.
- 2026-12-16 — **`exanum-daemon logout` revokes** the refresh token at
  Keycloak (RFC 7009) before forgetting it; if Keycloak cannot be reached it
  says so, and forgets the local copy anyway.
- 2026-12-16 — **who may hold a user's relay link** (R11, first part): daemon
  tokens only on `/daemon/connect` and never on the page's routes; the link
  lasts as long as its token, renewed by the daemon; another installation waits
  for the user's acceptance in the page, which shows the connected daemon and
  the link's events. Relay protocol 3. See `architecture.md`.
