import http from "node:http";
import { URL } from "node:url";
import { WebSocketServer } from "ws";
import Docker from "dockerode";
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

const docker = new Docker();

type AuthedPayload = { sub: string; roles?: string[] };

type PtyTarget = {
  containerName: string;
  shellCmd: string[];
};

const jwks =
  AUTH_MODE === "keycloak"
    ? createRemoteJWKSet(
        new URL(`${KEYCLOAK_ISSUER}/protocol/openid-connect/certs`),
      )
    : null;

async function verifyToken(token: string): Promise<AuthedPayload> {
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

const server = http.createServer((req, res) => {
  if (req.url === "/healthz") {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ status: "ok", auth_mode: AUTH_MODE }));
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
const PTY_PATH_RE = /^\/pty\/([A-Za-z0-9_-]+)(?:\/([A-Za-z0-9_-]+))?$/;

server.on("upgrade", (req, socket, head) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  const match = url.pathname.match(PTY_PATH_RE);
  if (!match) {
    socket.destroy();
    return;
  }
  const sessionId = match[1];
  const targetName = match[2] ?? null; // null => main shell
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
  const containerName =
    targetName === null
      ? shellContainerName(userId, sessionId)
      : sidecarContainerName(userId, sessionId, targetName);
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
    // Container exists but belongs to somebody else — reject.
    return null;
  }
  // Main shell ships with bash; sidecar images may not, so fall back to sh.
  const shellCmd =
    targetName === null
      ? ["bash", "-l"]
      : [
          "sh",
          "-c",
          "command -v bash >/dev/null 2>&1 && exec bash -l || exec sh",
        ];
  return { containerName, shellCmd };
}

async function handlePty(
  ws: import("ws").WebSocket,
  sessionId: string,
  targetName: string | null,
  user: AuthedPayload,
) {
  const target = await resolveTarget(user.sub, sessionId, targetName);
  if (target === null) {
    ws.close(1011, `container not found or not owned`);
    return;
  }

  const pty = spawn(
    "docker",
    ["exec", "-it", target.containerName, ...target.shellCmd],
    {
      name: "xterm-256color",
      cols: 80,
      rows: 24,
      env: process.env as Record<string, string>,
    },
  );

  pty.onData((data) => {
    if (ws.readyState === ws.OPEN) ws.send(data);
  });
  pty.onExit(() => ws.close());

  ws.on("message", (raw) => {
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
  });
  ws.on("close", () => pty.kill());
}

server.listen(PORT, "127.0.0.1", () => {
  console.log(`gateway-node listening on http://127.0.0.1:${PORT} (auth=${AUTH_MODE})`);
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
