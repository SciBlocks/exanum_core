const TOKEN_KEY = "bigdft.auth.token";

export async function getToken(): Promise<string> {
  let token = localStorage.getItem(TOKEN_KEY);
  if (token) return token;

  const resp = await fetch("/api/auth/dev-token");
  const body = await resp.json();
  if (!body.token) throw new Error("no dev token — auth mode is not mock");
  token = body.token;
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
