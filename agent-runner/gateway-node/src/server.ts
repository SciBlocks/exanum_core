import http from "node:http";
import net from "node:net";
import { timingSafeEqual } from "node:crypto";
import { URL } from "node:url";
import { WebSocketServer } from "ws";
import Docker from "dockerode";
import httpProxy from "http-proxy";
import { spawn } from "node-pty";
import { createRemoteJWKSet, jwtVerify, SignJWT } from "jose";

const PORT = Number(process.env.GATEWAY_PORT ?? 9000);
const AUTH_MODE = process.env.AUTH_MODE ?? "mock";
const MOCK_SECRET = new TextEncoder().encode(
  process.env.MOCK_SECRET ?? "dev-only-do-not-use-in-prod",
);
const KEYCLOAK_ISSUER =
  process.env.KEYCLOAK_ISSUER ?? "http://localhost:8080/realms/bigdft-platform";
const KEYCLOAK_AUDIENCE = process.env.KEYCLOAK_AUDIENCE ?? "bigdft-platform-spa";
const DOCKER_CTRL_URL = process.env.DOCKER_CTRL_URL ?? "http://127.0.0.1:9001";
// Behind the thin server the browser's token stays on the server, and what
// reaches this gateway is the user's DAEMON, on this machine
// (platform_backend/runner/gateway_proxy.py). It proves itself with a secret it
// shares with this process and names its owner; the ownership checks below are
// unchanged. Unset (single host), only tokens are accepted.
const LOCAL_SECRET = process.env.GATEWAY_LOCAL_SECRET ?? "";
// GATEWAY_LOCAL_ONLY=1: the daemon is the only caller, and no browser token is
// accepted at all — behind the thin server no browser can reach this port, and
// a token check that is never needed is one more way in (the mock secret is
// public, and on a shared machine anybody can reach 127.0.0.1).
const LOCAL_ONLY = process.env.GATEWAY_LOCAL_ONLY === "1";
const SECRET_HEADER = "x-exanum-local-secret";
const USER_HEADER = "x-exanum-user";

const docker = new Docker();

type AuthedPayload = { sub: string; roles?: string[] };

// The runtime is no longer encoded in the target — the caller just spawns
// argv[0] with argv[1..]. docker-ctrl is the source of truth for sidecars
// (lets us support apptainer and future runtimes without touching gateway).
type PtyTarget = {
  argv: string[];
  label: string;
};

const jwks =
  AUTH_MODE === "keycloak"
    ? createRemoteJWKSet(
        new URL(`${KEYCLOAK_ISSUER}/protocol/openid-connect/certs`),
      )
    : null;

async function verifyToken(token: string): Promise<AuthedPayload> {
  if (LOCAL_ONLY) {
    throw new Error("this gateway serves its local daemon only (GATEWAY_LOCAL_ONLY=1)");
  }
  if (AUTH_MODE === "keycloak") {
    const { payload } = await jwtVerify(token, jwks!, {
      issuer: KEYCLOAK_ISSUER,
      audience: KEYCLOAK_AUDIENCE,
    });
    return payload as AuthedPayload;
  }
  const { payload } = await jwtVerify(token, MOCK_SECRET, {
    audience: "bigdft-platform-dev",
  });
  return payload as AuthedPayload;
}

/** The user a local daemon vouches for, or null. Always strips both headers:
 *  the secret must never reach a sidecar, which runs code of anybody's. */
function localUser(req: http.IncomingMessage): string | null {
  const given = req.headers[SECRET_HEADER];
  const user = req.headers[USER_HEADER];
  delete req.headers[SECRET_HEADER];
  delete req.headers[USER_HEADER];
  if (!LOCAL_SECRET || typeof given !== "string" || typeof user !== "string" || !user) {
    return null;
  }
  const a = Buffer.from(given);
  const b = Buffer.from(LOCAL_SECRET);
  return a.length === b.length && timingSafeEqual(a, b) ? user : null;
}

const proxy = httpProxy.createProxyServer({
  ws: true,
  changeOrigin: false,
  xfwd: true,
});
proxy.on("error", (err, req, res) => {
  const code = (err as NodeJS.ErrnoException).code ?? "?";
  const url = req?.url ?? "?";
  const method = (req as http.IncomingMessage)?.method ?? "?";
  console.error(
    `proxy error [${code}] ${method} ${url}: ${err.message} ${err.stack?.split("\n")[1] ?? ""}`,
  );
  if (res && "writeHead" in res && !res.headersSent) {
    res.writeHead(502, { "Content-Type": "text/plain" });
    res.end(`gateway proxy error: ${code} ${err.message}`);
  } else if (res && "destroy" in res) {
    res.destroy();
  }
});

const WEB_COOKIE = "bigdft_web_token";

function parseCookies(header: string | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  if (!header) return out;
  for (const part of header.split(";")) {
    const eq = part.indexOf("=");
    if (eq > 0) {
      const k = part.slice(0, eq).trim();
      const v = part.slice(eq + 1).trim();
      try {
        out[k] = decodeURIComponent(v);
      } catch {
        out[k] = v;
      }
    }
  }
  return out;
}

const server = http.createServer((req, res) => {
  if (req.url === "/healthz") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ status: "ok", auth_mode: AUTH_MODE }));
    return;
  }
  const url = new URL(req.url ?? "/", "http://localhost");
  const webMatch = url.pathname.match(WEB_PATH_RE);
  if (webMatch) {
    void handleWebHttp(req, res, url, webMatch[1], webMatch[2]);
    return;
  }
  res.writeHead(404);
  res.end();
});

const wss = new WebSocketServer({ noServer: true });

// Routes:
//   /pty/{sessionId}               -> main shell container (bash -l)
//   /pty/{sessionId}/{targetName}  -> sidecar container (sh -l), targetName
//                                     must match the sidecar name declared in
//                                     the catalog.
//   /web/{sessionId}/{sidecarName}/*  -> HTTP reverse-proxy to the sidecar's
//                                        web server (port comes from the
//                                        bigdft.web_port label).
const PTY_PATH_RE = /^\/pty\/([A-Za-z0-9_-]+)(?:\/([A-Za-z0-9_-]+))?$/;
const WEB_PATH_RE = /^\/web\/([A-Za-z0-9_-]+)\/([A-Za-z0-9_-]+)(?:\/.*)?$/;

server.on("upgrade", (req, socket, head) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  const ptyMatch = url.pathname.match(PTY_PATH_RE);
  if (ptyMatch) {
    const sessionId = ptyMatch[1];
    const targetName = ptyMatch[2] ?? null;
    const local = localUser(req);
    if (local) {
      wss.handleUpgrade(req, socket, head, (ws) => {
        void handlePty(ws, sessionId, targetName, { sub: local });
      });
      return;
    }
    const token = url.searchParams.get("token") ?? "";
    verifyToken(token)
      .then((payload) => {
        wss.handleUpgrade(req, socket, head, (ws) => {
          void handlePty(ws, sessionId, targetName, payload);
        });
      })
      .catch((err) => {
        console.error("auth failed:", err.message);
        socket.write("HTTP/1.1 401 Unauthorized\r\n\r\n");
        socket.destroy();
      });
    return;
  }

  const webMatch = url.pathname.match(WEB_PATH_RE);
  if (webMatch) {
    void handleWebUpgrade(req, socket, head, url, webMatch[1], webMatch[2]);
    return;
  }

  socket.destroy();
});

function shellContainerName(userId: string, sessionId: string): string {
  return `bigdft-user-${userId}-${sessionId}`;
}

function sidecarContainerName(
  userId: string,
  sessionId: string,
  name: string,
): string {
  return `bigdft-sidecar-${userId}-${sessionId}-${name}`;
}

async function resolveTarget(
  userId: string,
  sessionId: string,
  targetName: string | null,
): Promise<PtyTarget | null> {
  if (targetName === null) {
    // Main shell container is always Docker and not registered as a sidecar
    // handle — resolve it directly via dockerode to keep the label-based
    // ownership check close to the spawn site.
    const containerName = shellContainerName(userId, sessionId);
    let info: Docker.ContainerInspectInfo;
    try {
      info = await docker.getContainer(containerName).inspect();
    } catch {
      return null;
    }
    const labels = info.Config?.Labels ?? {};
    if (
      labels["bigdft.user_id"] !== userId ||
      labels["bigdft.session_id"] !== sessionId
    ) {
      return null;
    }
    return {
      argv: ["docker", "exec", "-it", containerName, "bash", "-l"],
      label: `shell:${containerName}`,
    };
  }
  // Sidecars go through docker-ctrl so the gateway doesn't need to know
  // whether it's a Docker container or an Apptainer .sif (or any future
  // runtime). docker-ctrl enforces ownership itself: its pty-spec endpoint
  // 404s if the (userId, sessionId, name) triple doesn't match a registered
  // handle.
  return fetchSidecarPtySpec(userId, sessionId, targetName);
}

type PtySpecResponse = { runtime: string; argv: string[] };

async function fetchSidecarPtySpec(
  userId: string,
  sessionId: string,
  sidecarName: string,
): Promise<PtyTarget | null> {
  const url = new URL(
    `${DOCKER_CTRL_URL}/sessions/${encodeURIComponent(sessionId)}/sidecars/${encodeURIComponent(sidecarName)}/pty-spec`,
  );
  url.searchParams.set("user_id", userId);
  let res: Response;
  try {
    res = await fetch(url);
  } catch (err) {
    console.error(
      `docker-ctrl unreachable at ${DOCKER_CTRL_URL}: ${(err as Error).message}`,
    );
    return null;
  }
  if (!res.ok) {
    if (res.status !== 404) {
      console.warn(
        `pty-spec lookup failed for ${sidecarName}: HTTP ${res.status}`,
      );
    }
    return null;
  }
  const body = (await res.json()) as PtySpecResponse;
  if (!Array.isArray(body.argv) || body.argv.length === 0) {
    console.error(`malformed pty-spec for ${sidecarName}:`, body);
    return null;
  }
  return {
    argv: body.argv,
    label: `${body.runtime}:${sidecarName}`,
  };
}

async function handlePty(
  ws: import("ws").WebSocket,
  sessionId: string,
  targetName: string | null,
  user: AuthedPayload,
) {
  // Held until the pty exists: resolving the container takes a round trip to
  // Docker or docker-ctrl, and what arrives meanwhile — xterm's first resize,
  // whatever was typed — used to be dropped, leaving the terminal at 80x24.
  const early: import("ws").RawData[] = [];
  const hold = (raw: import("ws").RawData) => early.push(raw);
  ws.on("message", hold);
  const target = await resolveTarget(user.sub, sessionId, targetName);
  ws.off("message", hold);
  if (target === null) {
    ws.close(1011, `container not found or not owned`);
    return;
  }

  const [cmd, ...args] = target.argv;
  const pty = spawn(cmd, args, {
    name: "xterm-256color",
    cols: 80,
    rows: 24,
    env: process.env as Record<string, string>,
  });

  pty.onData((data) => {
    if (ws.readyState === ws.OPEN) ws.send(data);
  });
  pty.onExit(() => ws.close());

  const onMessage = (raw: import("ws").RawData) => {
    const data = raw.toString();
    if (data.startsWith("{")) {
      try {
        const msg = JSON.parse(data);
        if (msg.type === "resize") {
          pty.resize(msg.cols, msg.rows);
          return;
        }
      } catch {
        // fall through to treat as input
      }
    }
    pty.write(data);
  };
  for (const raw of early) onMessage(raw);
  ws.on("message", onMessage);
  ws.on("close", () => pty.kill());
}

// ---- web sidecar reverse proxy ---------------------------------------

type WebTarget = { ip: string; port: number };

async function resolveWebTarget(
  userId: string,
  sessionId: string,
  sidecarName: string,
): Promise<WebTarget | null> {
  const containerName = sidecarContainerName(userId, sessionId, sidecarName);
  let info: Docker.ContainerInspectInfo;
  try {
    info = await docker.getContainer(containerName).inspect();
  } catch {
    return null;
  }
  const labels = info.Config?.Labels ?? {};
  const capList = (labels["bigdft.capabilities"] ?? "").split(",").filter(Boolean);
  if (
    labels["bigdft.user_id"] !== userId ||
    labels["bigdft.session_id"] !== sessionId ||
    labels["bigdft.sidecar_name"] !== sidecarName ||
    !capList.includes("web")
  ) {
    return null;
  }
  const portStr = labels["bigdft.web_port"];
  const port = portStr ? parseInt(portStr, 10) : NaN;
  if (!Number.isFinite(port)) return null;

  const networks = info.NetworkSettings?.Networks ?? {};
  const net = networks["bridge"] ?? Object.values(networks)[0];
  const ip = net?.IPAddress;
  if (!ip) return null;

  return { ip, port };
}

function writeRedirect(res: http.ServerResponse, location: string, cookie?: string): void {
  const headers: Record<string, string | string[]> = { Location: location };
  if (cookie) headers["Set-Cookie"] = cookie;
  res.writeHead(302, headers);
  res.end();
}

async function authenticateWebRequest(
  req: http.IncomingMessage,
  url: URL,
  sessionId: string,
  sidecarName: string,
): Promise<
  | { kind: "ok"; userId: string }
  | { kind: "redirect"; cookie: string; location: string }
  | { kind: "unauthorized"; reason: string }
> {
  const local = localUser(req);
  if (local) return { kind: "ok", userId: local };
  const cookies = parseCookies(req.headers.cookie);
  const cookieToken = cookies[WEB_COOKIE];

  if (cookieToken) {
    try {
      const payload = await verifyToken(cookieToken);
      return { kind: "ok", userId: payload.sub };
    } catch (err) {
      // fallthrough to try query param if cookie is stale
      console.warn("web cookie invalid:", (err as Error).message);
    }
  }

  const queryToken = url.searchParams.get("bigdft_token");
  if (queryToken) {
    // Verify before setting the cookie so we don't cache a bad token.
    await verifyToken(queryToken);
    const cookiePath = `/web/${sessionId}/${sidecarName}/`;
    const cookieValue = encodeURIComponent(queryToken);
    const cookie = `${WEB_COOKIE}=${cookieValue}; Path=${cookiePath}; HttpOnly; SameSite=Lax`;
    const cleanUrl = new URL(url.toString());
    cleanUrl.searchParams.delete("bigdft_token");
    const location = cleanUrl.pathname + cleanUrl.search + cleanUrl.hash;
    return { kind: "redirect", cookie, location };
  }

  return { kind: "unauthorized", reason: "no token" };
}

async function handleWebHttp(
  req: http.IncomingMessage,
  res: http.ServerResponse,
  url: URL,
  sessionId: string,
  sidecarName: string,
): Promise<void> {
  let auth;
  try {
    auth = await authenticateWebRequest(req, url, sessionId, sidecarName);
  } catch (err) {
    console.error("web auth error:", (err as Error).message);
    res.writeHead(401, { "Content-Type": "text/plain" });
    res.end("unauthorized");
    return;
  }

  if (auth.kind === "redirect") {
    writeRedirect(res, auth.location, auth.cookie);
    return;
  }
  if (auth.kind !== "ok") {
    res.writeHead(401, { "Content-Type": "text/plain" });
    res.end(`unauthorized: ${auth.reason}`);
    return;
  }

  const target = await resolveWebTarget(auth.userId, sessionId, sidecarName);
  if (!target) {
    res.writeHead(404, { "Content-Type": "text/plain" });
    res.end("web sidecar not found or not owned");
    return;
  }

  await proxyWebWithRetry(req, res, target);
}

// A freshly-started sidecar reports running long before its HTTP server is
// actually bound (Jupyter takes ~1–2 s after container start). Do a short TCP
// probe with a few retries before proxying, so the user doesn't see a 502 if
// they click the tab too quickly.
const WEB_PROBE_DELAYS_MS = [0, 300, 600, 1200];

function tcpProbe(host: string, port: number, timeoutMs: number): Promise<boolean> {
  return new Promise((resolve) => {
    const sock = new net.Socket();
    const done = (ok: boolean) => {
      sock.destroy();
      resolve(ok);
    };
    sock.setTimeout(timeoutMs, () => done(false));
    sock.once("error", () => done(false));
    sock.once("connect", () => done(true));
    sock.connect(port, host);
  });
}

async function proxyWebWithRetry(
  req: http.IncomingMessage,
  res: http.ServerResponse,
  target: WebTarget,
): Promise<void> {
  for (let i = 0; i < WEB_PROBE_DELAYS_MS.length; i++) {
    if (WEB_PROBE_DELAYS_MS[i] > 0) {
      await new Promise((r) => setTimeout(r, WEB_PROBE_DELAYS_MS[i]));
    }
    if (await tcpProbe(target.ip, target.port, 800)) {
      proxy.web(req, res, { target: `http://${target.ip}:${target.port}` });
      return;
    }
  }
  if (!res.headersSent) {
    res.writeHead(502, { "Content-Type": "text/plain" });
    res.end(
      `gateway proxy error: ECONNREFUSED ${target.ip}:${target.port} ` +
        `(sidecar port not open after ${WEB_PROBE_DELAYS_MS.reduce((a, b) => a + b, 0)} ms — is it still starting?)`,
    );
  }
}

async function handleWebUpgrade(
  req: http.IncomingMessage,
  socket: import("node:stream").Duplex,
  head: Buffer,
  url: URL,
  sessionId: string,
  sidecarName: string,
): Promise<void> {
  // WebSocket upgrades don't carry a query redirect, so accept either the
  // cookie (normal case — set by the initial HTTP request) or a token query
  // for first-time WS-only clients.
  let userId: string;
  const local = localUser(req);
  const cookies = parseCookies(req.headers.cookie);
  const cookieToken = cookies[WEB_COOKIE];
  try {
    if (local) {
      userId = local;
    } else if (cookieToken) {
      const payload = await verifyToken(cookieToken);
      userId = payload.sub;
    } else {
      const queryToken = url.searchParams.get("bigdft_token") ?? "";
      const payload = await verifyToken(queryToken);
      userId = payload.sub;
    }
  } catch (err) {
    console.error("web ws auth failed:", (err as Error).message);
    socket.write("HTTP/1.1 401 Unauthorized\r\n\r\n");
    socket.destroy();
    return;
  }

  const target = await resolveWebTarget(userId, sessionId, sidecarName);
  if (!target) {
    socket.write("HTTP/1.1 404 Not Found\r\n\r\n");
    socket.destroy();
    return;
  }

  proxy.ws(req, socket, head, { target: `ws://${target.ip}:${target.port}` });
}

server.listen(PORT, "127.0.0.1", () => {
  console.log(
    `gateway-node listening on http://127.0.0.1:${PORT} (auth=${LOCAL_ONLY ? "local daemon only" : AUTH_MODE})`,
  );
});

if (process.env.DEV_PRINT_TOKEN === "1" && AUTH_MODE === "mock") {
  void (async () => {
    const token = await new SignJWT({ sub: "devuser", roles: ["numerician"] })
      .setProtectedHeader({ alg: "HS256" })
      .setIssuedAt()
      .setExpirationTime("12h")
      .setAudience("bigdft-platform-dev")
      .sign(MOCK_SECRET);
    console.log("dev token:", token);
  })();
}
