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

server.on("upgrade", (req, socket, head) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  const match = url.pathname.match(/^\/pty\/([A-Za-z0-9_-]+)$/);
  if (!match) {
    socket.destroy();
    return;
  }
  const sessionId = match[1];
  const token = url.searchParams.get("token") ?? "";

  verifyToken(token)
    .then((payload) => {
      wss.handleUpgrade(req, socket, head, (ws) => {
        handlePty(ws, sessionId, payload);
      });
    })
    .catch((err) => {
      console.error("auth failed:", err.message);
      socket.write("HTTP/1.1 401 Unauthorized\r\n\r\n");
      socket.destroy();
    });
});

function containerNameFor(userId: string, sessionId: string): string {
  return `bigdft-user-${userId}-${sessionId}`;
}

async function handlePty(
  ws: import("ws").WebSocket,
  sessionId: string,
  user: AuthedPayload,
) {
  const name = containerNameFor(user.sub, sessionId);
  try {
    await docker.getContainer(name).inspect();
  } catch {
    ws.close(1011, `container ${name} not found`);
    return;
  }

  const pty = spawn(
    "docker",
    ["exec", "-it", name, "bash", "-l"],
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
