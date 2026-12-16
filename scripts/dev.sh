#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [ ! -f platform-server/backend/server_config.yaml ]; then
  echo "cp platform-server/backend/server_config.example.yaml -> server_config.yaml"
  cp platform-server/backend/server_config.example.yaml platform-server/backend/server_config.yaml
fi

# The environment: the locked, published versions, then any l_sim checkout
# beside this repository on top of them (see dev-install.sh).
echo "scripts/dev-install.sh"
"$ROOT/scripts/dev-install.sh"
# Without this, every `uv run` below would compare the environment to uv.lock
# and put the published versions back over the checkouts just installed.
export UV_NO_SYNC=1

: "${AUTH_MODE:=mock}"
: "${SLAPSCI_SERVER_PORT:=8001}"
: "${SLAPSCI_API_KEY:=dev-slapsci-key}"
: "${SLAPSCI_MODELS:=anthropic/claude-sonnet-4-6}"
export SLAPSCI_API_KEY SLAPSCI_MODELS
: "${RUNNER_DATA_DIR:=$ROOT/.dev/data}"
: "${RUNNER_WORKSPACE_ROOT:=$ROOT/.dev/workspace}"
: "${RUNNER_PROVENANCE_ROOT:=$ROOT/.dev/provenance}"
: "${RUNNER_SSH_KEYS_ROOT:=$ROOT/.dev/ssh-keys}"
: "${RUNNER_APPTAINER_IMAGES_ROOT:=$ROOT/.dev/apptainer-images}"

mkdir -p "$RUNNER_DATA_DIR" "$RUNNER_WORKSPACE_ROOT" "$RUNNER_PROVENANCE_ROOT" "$RUNNER_SSH_KEYS_ROOT" "$RUNNER_APPTAINER_IMAGES_ROOT"

if ! command -v setfacl >/dev/null 2>&1; then
  echo "warning: 'setfacl' not found — sidecars running under a different UID"
  echo "         won't have write access to /workspace files produced by the shell."
  echo "         install with: sudo apt install acl"
fi

export AUTH_MODE RUNNER_DATA_DIR RUNNER_WORKSPACE_ROOT RUNNER_PROVENANCE_ROOT RUNNER_SSH_KEYS_ROOT RUNNER_APPTAINER_IMAGES_ROOT
export PLATFORM_AUTH_MODE="$AUTH_MODE"

# Absolute, because the backend starts from platform-server/backend/ — a relative
# default would resolve against that directory and find neither the packs nor the
# workspace. The workspace is the SAME directory the sidecars bind-mount: it is
# what lets a pack hand a file to another agent.
export PLATFORM_WORKSPACE_ROOT="$RUNNER_WORKSPACE_ROOT"
export PLATFORM_PACKS_ROOT="${PLATFORM_PACKS_ROOT:-$ROOT/packs}"
# The platform's own packs (the head agent, the method index), mounted into the
# packs root at startup — see platform_backend/packs/system_packs.py.
export PLATFORM_SYSTEM_PACKS_ROOT="${PLATFORM_SYSTEM_PACKS_ROOT:-$ROOT/system_packs}"
# Absolute, like the two above and for the same reason: the backend runs from
# platform-server/backend, the agents read these paths too, and a relative
# default makes the two look at different directories without saying so.
export PLATFORM_METHODS_ROOT="${PLATFORM_METHODS_ROOT:-$ROOT/method_library}"
export PLATFORM_CAPSULE_ROOT="${PLATFORM_CAPSULE_ROOT:-$ROOT/capsule_store}"
export PLATFORM_OBJECT_ROOT="${PLATFORM_OBJECT_ROOT:-$ROOT/object_store}"
export PLATFORM_PROVENANCE_ROOT="${PLATFORM_PROVENANCE_ROOT:-$ROOT/provenance_store}"

pids=()
cleanup() {
  echo; echo "stopping dev stack…"
  for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# EXANUM_THIN: 0 (default) the single-host platform; 1 the thin server, a
# daemon and its runner, all here; `server` the thin server and the page ALONE,
# for a daemon installed and run elsewhere (`exanum-daemon setup`, then `run`),
# which brings its own docker-ctrl and gateway — starting ours too would take
# their ports.
THIN="${EXANUM_THIN:-0}"
case "$THIN" in 0|1|server) ;; *) echo "EXANUM_THIN must be 0, 1 or server"; exit 2 ;; esac

# EXANUM_THIN=1: the browser's token stays on the server, so the daemon proves
# itself to its own gateway with a secret the two share, drawn afresh at each
# start (platform_backend/runner/gateway_proxy.py). Exported BEFORE the gateway
# starts, since it reads it once.
if [ "$THIN" = 1 ]; then
  GATEWAY_LOCAL_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  export GATEWAY_LOCAL_SECRET PLATFORM_GATEWAY_LOCAL_SECRET="$GATEWAY_LOCAL_SECRET"
  # And nothing else: no browser reaches the gateway behind the thin server.
  export GATEWAY_LOCAL_ONLY=1
fi

if [ "$THIN" != server ]; then
  echo "starting docker-ctrl on :9001"
  (cd agent-runner/docker-ctrl && uv run docker-ctrl) &
  pids+=($!)

  echo "starting gateway-node on :9000"
  (cd agent-runner/gateway-node && npm run dev) &
  pids+=($!)
fi

# EXANUM_THIN=1: the thin server and a daemon (documentation/design/thin-server.md).
# The browser talks to the server on :8000 exactly as before; the server keeps
# identity and the relay, and carries every other request to the daemon, which
# runs the platform's app for its one user. Same environment, same stores: what
# changes is which process holds them.
if [ "$THIN" != 0 ]; then
  echo "starting the thin server on :8000"
  (cd platform-server/backend && PLATFORM_ROLE=server uv run platform-backend) &
  pids+=($!)
fi
if [ "$THIN" = server ]; then
  echo "  no daemon here: start yours (exanum-daemon run http://127.0.0.1:8000)"
elif [ "$THIN" = 1 ]; then
  echo "starting the daemon (it dials out to the server)"
  (cd platform-server/backend && uv run exanum-daemon connect http://127.0.0.1:8000) &
  pids+=($!)
  if [ "$AUTH_MODE" = keycloak ]; then
    # The daemon signs in with a device code, once; until then it waits and
    # says so in its log, and connects by itself as soon as the sign-in exists.
    echo "  keycloak: sign the daemon in once, from another terminal:"
    echo "    $ROOT/.venv/bin/exanum-daemon login http://127.0.0.1:8000"
  fi
else
  echo "starting platform-backend on :8000"
  (cd platform-server/backend && uv run platform-backend) &
  pids+=($!)
fi

echo "starting frontend on :5173"
(cd platform-server/frontend && npm run dev) &
pids+=($!)

echo
echo "dev stack up:"
echo "  frontend       : http://localhost:5173"
echo "  backend        : http://localhost:8000/healthz$([ "$THIN" != 0 ] && echo "  (thin server; daemon: /api/daemon/status)")"
if [ "$THIN" != server ]; then
  echo "  runner         : http://localhost:9001/healthz"
  echo "  gateway        : ws://localhost:9000/pty/<session>$([ "$THIN" = 1 ] && echo "  (reached through the relay: /api/pty, /web)")"
fi
echo "  slapsci-server : http://localhost:$SLAPSCI_SERVER_PORT/v1 (models: $SLAPSCI_MODELS)"
echo "  auth mode      : $AUTH_MODE$([ "$AUTH_MODE" = keycloak ] && echo "  (Keycloak on :8080: docker compose -f infra/keycloak/docker-compose.yml up -d; open the page on localhost, not 127.0.0.1)")"
echo
wait
