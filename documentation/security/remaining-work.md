# Security: what remains to be done

The risks are described in `architecture.md` (R1–R14). This is the list of work,
in the order we would do it. Each item names what it closes and what it costs.

## Before anybody outside the team uses a server

1. **Remove JupyterLab, the terminals and docker-ctrl** (decided 2026-12-16).
   gateway-node, the session and sidecar containers, the `/web` and `/pty`
   routes, the query-token trade in the relay, and `Terminal.tsx`/`WebPane.tsx`
   go with them. Closes R3, R5, R6, R7, R8. Check what still calls
   `agent_runner_url` (`packs/remote_execution` declares machines from sidecars).
2. **Refuse to start a server in mock mode** (R12): `role=server` with
   `auth_mode=mock` exits unless an explicit `PLATFORM_ALLOW_MOCK=1` is set,
   which only `dev.sh` sets. A few lines.
3. **A deployment recipe** (R2): reverse proxy with TLS, `X-Forwarded-Proto`
   forwarded and trusted, Keycloak over HTTPS with a production database, CORS
   origin and Keycloak URLs from configuration rather than hard-coded, uvicorn
   without `reload`. Documentation plus a few settings.
4. **Keycloak settings for the daemon's client** (R11): refresh-token rotation
   (`revokeRefreshToken`, reuse 0) so a stolen token used once invalidates the
   real one, which is then detected; a maximum lifespan for offline sessions;
   decide whether `offline_access` is needed at all. Realm configuration only.
5. **`exanum-daemon logout` revokes** the refresh token at Keycloak (`/revoke`)
   before forgetting it (R11). Today it only deletes the local copy, so the page
   banner's advice depends on the account page to actually revoke. A few lines.

## Next

6. **Pack integrity** (R9, first step): the catalogue accepts listed
   organisations only; each release archive is checked against a SHA-256
   published with the catalogue, then against a signature (GitHub artifact
   attestations or sigstore); the installed version is pinned and an update is
   an explicit gesture. Closes the substituted-archive case, not a malicious
   pack published as such.
7. **Panels on their own terms** (R4, R13):
   - the server accepts the panel cookie on panel routes only, not on every
     relayed route;
   - the cookie carries a short-lived ticket scoped to one panel, not the page
     token;
   - the panel servers require a per-process secret the daemon passes on each
     proxied request, and stop answering `Access-Control-Allow-Origin: *` — a
     web page in the user's browser can otherwise read them on 127.0.0.1;
   - in time, panels on a separate origin.
8. **Bind the daemon's token to its machine** with DPoP (R11): a key pair drawn
   at installation, ideally in the OS keyring or a TPM; a refresh token stolen
   without the key is useless. Keycloak supports DPoP for public clients.
9. **Relay limits**: maximum frame size, request rate and concurrent requests
   per user; a persistent audit log of link events (connected, waiting,
   accepted, refused, expired), today eight per user in memory.

## Larger pieces

10. **Run pack tools out of the daemon's process** (R9, the real fix): each
    pack's native tools in a confined subprocess (Apptainer or bubblewrap) with
    no access to `~/.config/exanum-daemon` or the secrets store, no model key,
    and no network unless the pack declares it; a key a tool needs is passed
    for that call only. Needs agent-slapsci to load `native:` tools across a
    process boundary, minding the per-pack `MEMORY_*` capture (CLAUDE.md). Until
    then, taking the model key out of `os.environ` alone would hide it from a
    one-line read and from nothing else — not worth doing on its own.
11. **Secrets at rest** (R10): the OS keyring (Secret Service / Keychain) for the
    model key, the HAPS and tool keys and the refresh token, with the file as a
    fallback on headless machines.
12. **The relay's operator** (R1), if reading in transit is not acceptable:
    - the daemon serves the page itself on `localhost`, and the browser on the
      daemon's machine talks to it directly — no relay, nothing for the server
      to read, and no page token crossing it (this also shrinks R4 and R11).
      The relay stays for access from another machine, under the stated trust;
    - end-to-end encryption between browser and daemon through the relay
      protects against a passively compromised server only: a malicious
      operator serves the page and can change it. Costly for that.
13. **The HAPS administrator's side** (R14): review the isolation of the
    runtimes (Apptainer options, network, what of the administrator's home is
    mounted) and the per-application accounts.

## Done

- 2026-12-16 — **who may hold a user's relay link** (R11, first part): daemon
  tokens only on `/daemon/connect` and never on the page's routes; the link
  lasts as long as its token, renewed by the daemon; another installation waits
  for the user's acceptance in the page, which shows the connected daemon and
  the link's events. Relay protocol 3. See `architecture.md`.
