const TOKEN_KEY = "bigdft.auth.token";

export async function getToken(): Promise<string> {
  const cached = localStorage.getItem(TOKEN_KEY);
  if (cached) return cached;

  const resp = await fetch("/api/auth/dev-token");
  const body = await resp.json();
  const token = body.token;
  if (typeof token !== "string" || !token) {
    throw new Error("no dev token — auth mode is not mock");
  }
  localStorage.setItem(TOKEN_KEY, token);
  return token;
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const token = await getToken();
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  return fetch(`/api${path}`, { ...init, headers });
}
