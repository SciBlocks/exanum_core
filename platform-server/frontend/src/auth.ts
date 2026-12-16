const TOKEN_KEY = "bigdft.auth.token";

/* ── How this deployment signs in ────────────────────────────────────────
 *
 * `GET /auth/config` says `mock` (the development token, as always) or
 * `keycloak` with an issuer and a client id. In Keycloak mode the page runs the
 * authorization-code flow with PKCE itself — a public client, no secret, the
 * flow a browser application is meant to use — and keeps the tokens in
 * sessionStorage: a tab, not the machine, holds a signed-in session.
 */
type AuthConfig =
  | { mode: "mock" }
  | { mode: "keycloak"; issuer: string; client_id: string };

let config: Promise<AuthConfig> | null = null;

export function authConfig(): Promise<AuthConfig> {
  if (!config) {
    config = (async () => {
      await backendReady();
      const r = await fetch("/api/auth/config");
      return r.ok ? ((await r.json()) as AuthConfig) : { mode: "mock" };
    })();
  }
  return config;
}

const OIDC_KEY = "exanum.oidc.tokens";
const OIDC_PENDING = "exanum.oidc.pending";

type Tokens = { access: string; refresh?: string; id?: string; expiresAt: number };

const endpoint = (issuer: string, what: string) =>
  `${issuer}/protocol/openid-connect/${what}`;
const redirectUri = () => `${window.location.origin}/`;

function b64url(bytes: ArrayBuffer | Uint8Array): string {
  const arr = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  return btoa(String.fromCharCode(...arr)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function randomString(): string {
  return b64url(crypto.getRandomValues(new Uint8Array(32)));
}

function storeTokens(body: Record<string, unknown>): Tokens {
  const tokens: Tokens = {
    access: String(body.access_token),
    refresh: body.refresh_token ? String(body.refresh_token) : undefined,
    id: body.id_token ? String(body.id_token) : undefined,
    expiresAt: Date.now() + Number(body.expires_in ?? 60) * 1000,
  };
  sessionStorage.setItem(OIDC_KEY, JSON.stringify(tokens));
  return tokens;
}

/** Leave for the sign-in page; the promise never resolves, the page unloads. */
async function signIn(cfg: { issuer: string; client_id: string }): Promise<never> {
  const verifier = randomString();
  const state = randomString();
  const challenge = b64url(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier)));
  sessionStorage.setItem(OIDC_PENDING, JSON.stringify({ verifier, state, back: window.location.pathname }));
  const q = new URLSearchParams({
    client_id: cfg.client_id, redirect_uri: redirectUri(), response_type: "code",
    scope: "openid", state, code_challenge: challenge, code_challenge_method: "S256",
  });
  window.location.assign(`${endpoint(cfg.issuer, "auth")}?${q}`);
  return new Promise<never>(() => {});
}

/** On the way back from the sign-in page: trade the code for tokens. Call it
 *  once, before the application renders. */
export async function completeSignIn(): Promise<void> {
  const params = new URLSearchParams(window.location.search);
  const code = params.get("code");
  const pending = sessionStorage.getItem(OIDC_PENDING);
  if (!code || !pending) return;
  sessionStorage.removeItem(OIDC_PENDING);
  const { verifier, state, back } = JSON.parse(pending);
  window.history.replaceState(null, "", back || "/");
  const cfg = await authConfig();
  if (cfg.mode !== "keycloak" || params.get("state") !== state) return;
  const r = await fetch(endpoint(cfg.issuer, "token"), {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code", client_id: cfg.client_id, code,
      redirect_uri: redirectUri(), code_verifier: verifier,
    }),
  });
  if (r.ok) storeTokens(await r.json());
}

/** The refresh in flight, shared by every caller (see keycloakToken). */
let refreshing: Promise<string | null> | null = null;

async function keycloakToken(
  cfg: { issuer: string; client_id: string },
  forceRefresh: boolean,
): Promise<string> {
  const raw = sessionStorage.getItem(OIDC_KEY);
  const tokens: Tokens | null = raw ? JSON.parse(raw) : null;
  if (tokens && !forceRefresh && tokens.expiresAt - Date.now() > 30_000) return tokens.access;
  if (tokens?.refresh) {
    // One refresh at a time: Keycloak rotates refresh tokens and a used one is
    // revoked (infra/keycloak, documentation/security R11), so two components
    // refreshing together would sign the second one out.
    if (!refreshing) {
      const refresh = tokens.refresh;
      refreshing = (async () => {
        const r = await fetch(endpoint(cfg.issuer, "token"), {
          method: "POST",
          headers: { "Content-Type": "application/x-www-form-urlencoded" },
          body: new URLSearchParams({
            grant_type: "refresh_token", client_id: cfg.client_id, refresh_token: refresh,
          }),
        });
        return r.ok ? storeTokens(await r.json()).access : null;
      })().finally(() => {
        refreshing = null;
      });
    }
    const fresh = await refreshing;
    if (fresh) return fresh;
  }
  sessionStorage.removeItem(OIDC_KEY);
  return signIn(cfg);
}

/** Sign out of Keycloak too, not only of this tab; no-op in mock mode. */
export async function signOut(): Promise<void> {
  const cfg = await authConfig();
  if (cfg.mode !== "keycloak") return;
  const raw = sessionStorage.getItem(OIDC_KEY);
  sessionStorage.removeItem(OIDC_KEY);
  const q = new URLSearchParams({ client_id: cfg.client_id, post_logout_redirect_uri: redirectUri() });
  if (raw) {
    const id = (JSON.parse(raw) as Tokens).id;
    if (id) q.set("id_token_hint", id);
  }
  window.location.assign(`${endpoint(cfg.issuer, "logout")}?${q}`);
}

async function fetchFreshDevToken(): Promise<string> {
  const resp = await fetch("/api/auth/dev-token");
  const body = await resp.json();
  const token = body.token;
  if (typeof token !== "string" || !token) {
    throw new Error("no dev token — auth mode is not mock");
  }
  localStorage.setItem(TOKEN_KEY, token);
  return token;
}

export async function getToken(forceRefresh = false): Promise<string> {
  // Le point de passage obligé : `apiFetch` en dépend, et les appelants directs
  // — le jeton du transcript, celui du websocket du terminal — aussi. Sans
  // cette attente, une première visite (localStorage vide) pendant le démarrage
  // du backend échouait à obtenir un jeton et laissait le panneau vide.
  await backendReady();
  const cfg = await authConfig();
  if (cfg.mode === "keycloak") return keycloakToken(cfg, forceRefresh);
  if (!forceRefresh) {
    const cached = localStorage.getItem(TOKEN_KEY);
    if (cached) return cached;
  }
  return fetchFreshDevToken();
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
  // A Keycloak access token is not dropped here: a 401 then asks for a
  // refresh (getToken(true)), and only a failed refresh sends to sign-in.
}

/* ── L'attente du backend ────────────────────────────────────────────────
 *
 * `dev.sh` démarre les quatre processus en parallèle : vite sert la page en
 * quelques centaines de millisecondes, le backend importe agent-slapsci et met
 * plusieurs secondes à écouter. Les composants montés dans cet intervalle —
 * Packs l'est dès le départ, son onglet est caché et non démonté — voyaient leur
 * premier appel échouer, et un échec de démarrage ne se rejouait jamais : d'où
 * le rafraîchissement manuel.
 *
 * On attend donc que le backend réponde avant le premier appel. La promesse est
 * partagée : une fois tenue, `await` dessus ne coûte rien, et le sondage n'a
 * lieu qu'une fois pour toute l'application.
 *
 * Attendre plutôt que réessayer, parce que tous les appels ne sont pas
 * rejouables : `POST /sessions` crée un conteneur, le rejouer en créerait deux.
 * Et proxifié par vite, un backend absent ne se traduit pas par une connexion
 * refusée mais par un 500 émis par le proxy — indiscernable d'une vraie erreur
 * serveur côté client, donc impossible à réessayer sans risque.
 */
const READY_DEADLINE_MS = 30_000;
const READY_INTERVAL_MS = 400;

let ready: Promise<void> | null = null;

export function backendReady(): Promise<void> {
  if (!ready) {
    ready = (async () => {
      const until = Date.now() + READY_DEADLINE_MS;
      for (;;) {
        try {
          if ((await fetch("/api/healthz")).ok) return;
        } catch {
          /* pas encore d'écoute sur le port */
        }
        // Au-delà du délai on rend la main sans rien promettre : l'appelant
        // partira, échouera, et affichera sa vraie erreur plutôt qu'un
        // « chargement… » perpétuel.
        if (Date.now() >= until) return;
        await new Promise((r) => setTimeout(r, READY_INTERVAL_MS));
      }
    })();
  }
  return ready;
}

/** Oublie l'attente déjà faite — pour un « réessayer » après un backend
 *  démarré trop tard. */
export function forgetBackendReady(): void {
  ready = null;
}

async function buildRequest(
  path: string,
  init: RequestInit,
  token: string,
): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  return fetch(`/api${path}`, { ...init, headers });
}

export async function apiFetch(
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const token = await getToken();  // attend le backend, voir getToken
  const resp = await buildRequest(path, init, token);
  // Auto-refresh on 401: the cached dev token may have expired (mock JWTs have
  // a 12h TTL). Clear, fetch a new one, retry once.
  if (resp.status === 401) {
    clearToken();
    const fresh = await getToken(true);
    return buildRequest(path, init, fresh);
  }
  return resp;
}
