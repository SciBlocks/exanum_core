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
  if (!forceRefresh) {
    const cached = localStorage.getItem(TOKEN_KEY);
    if (cached) return cached;
  }
  return fetchFreshDevToken();
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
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
  const token = await getToken();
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
