const TOKEN_KEY = "bigdft.auth.token";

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
  if (!forceRefresh) {
    const cached = localStorage.getItem(TOKEN_KEY);
    if (cached) return cached;
  }
  return fetchFreshDevToken();
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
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
