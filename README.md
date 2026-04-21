# BigDFT agentic platform — monorepo

Plateforme web pour numériciens BigDFT. Architecture BYOC : un **serveur central** sert le frontend et coordonne, un **agent-runner** local orchestre un container Docker "shell" persistant par utilisateur (Claude Code CLI + PyBigDFT + `/workspace` + `/provenance`), plus des **sidecars** communautaires (BigDFT, QE, …) montés à la demande sur le même `/workspace`.

Les specs vivent en racine : [`Philosophie.md`](Philosophie.md), [`Architecture_palier_1.md`](Architecture_palier_1.md), [`Notes_librairies.md`](Notes_librairies.md).

## Layout

```
platform-server/      tourne côté serveur central
  backend/            FastAPI — auth, chat, provenance, workspace, sidecars
  frontend/           React + Vite — SPA Chat / Terminal / Workspace
agent-runner/         tourne côté machine utilisateur
  gateway-node/       Node + ws + node-pty — PTY multi-container
  docker-ctrl/        FastAPI + docker-py — sessions, sidecars, workspace API
container-image/      Dockerfile du container utilisateur "shell"
provenance/           schéma Pydantic YAML partagé
infra/                docker-compose Keycloak + dev-compose
```

Au MVP, "serveur central" et "machine utilisateur" sont la même machine.

## Prérequis système

| Outil | Version | Notes |
|---|---|---|
| Python | 3.12 | via [uv](https://docs.astral.sh/uv/) |
| Node.js | 20+ | avec `npm` |
| Docker Engine | récent | socket accessible sans sudo (`sudo usermod -aG docker $USER` puis relogger) |
| `acl` (`setfacl`) | — | **requis** pour que les sidecars communautaires écrivent dans `/workspace` avec leur UID interne |
| Keycloak | — | optionnel, un mock d'auth est fourni pour le dev |

Installation des paquets système (Debian/Ubuntu) :

```bash
sudo apt update
sudo apt install -y acl docker.io         # docker-ce si vous préférez le dépôt Docker officiel
sudo usermod -aG docker "$USER"           # relogger ensuite
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
```

Vérifier :

```bash
docker ps                # doit fonctionner sans sudo
setfacl --version        # doit exister
uv --version
node --version           # >= 20
```

## Démarrage rapide (dev local)

```bash
# 1. Cloner et aller dans le dossier
git clone <repo-url> && cd The_big_one

# 2. Workspace Python (backend + docker-ctrl + provenance)
uv sync --all-packages                    # IMPORTANT : --all-packages est requis pour un workspace uv

# 3. Dépendances Node
(cd platform-server/frontend && npm install)
(cd agent-runner/gateway-node && npm install)

# 4. Image du container shell utilisateur (UID/GID alignés sur l'hôte)
./container-image/build.sh

# 5. (optionnel) pré-pull des sidecars de démo
#    évite d'attendre au premier "lancer" dans l'UI
docker pull alpine:latest
docker pull python:3.11-slim

# 6. Lancer slapsci-server sur :8001 (dans un autre terminal, au sein de
#    l'environnement uv de slapsci — pas celui de ce repo)
SLAPSCI_API_KEY=dev-slapsci-key \
SLAPSCI_MODELS=anthropic/claude-sonnet-4-6 \
  uv run slapsci-server --host 127.0.0.1 --port 8001

# 7. Dans ce repo, lancer la stack en mode mock auth
./scripts/dev.sh
```

Ouvrir http://localhost:5173 :

- **Chat** — streaming SSE via `slapsci-server`.
- **Terminal** — onglet `shell` (container persistant) + un onglet par sidecar actif.
- **Workspace** — arbre `react-arborist` + *smart renderer* :
  - `.xyz` / `.cif` / `.pdb` → 3Dmol.js (3D interactif)
  - `.csv` / `.tsv` → TanStack Table (tri, pagination)
  - `.html` → iframe sandboxed (pour exports Plotly/Bokeh)
  - code / texte → Monaco lazy-loadé
  - images → blob URL
- **Sidecars** (pied de sidebar) — lancer/arrêter des containers additifs (alpine, python, bigdft*, qe*).
  Tous partagent `/workspace` via bind-mount + ACL par défaut, donc les fichiers créés par un sidecar (même sous un UID interne exotique) restent lisibles/modifiables depuis le shell.

\* Les entrées `bigdft` / `qe` du catalogue (`agent-runner/docker-ctrl/sidecars.yaml`) sont des placeholders — remplacer l'image par la référence OCI publiée quand elle est disponible.

## Variables d'environnement utiles

Lisibles par `docker-ctrl` (préfixe `RUNNER_`) et le backend (préfixe `PLATFORM_`) :

| Variable | Défaut | Effet |
|---|---|---|
| `AUTH_MODE` | `mock` | `mock` (JWT local) ou `keycloak` (OIDC) |
| `RUNNER_WORKSPACE_ROOT` | `./.dev/workspace` | racine des workspaces user sur l'hôte |
| `RUNNER_PROVENANCE_ROOT` | `./.dev/provenance` | racine des YAML de provenance |
| `RUNNER_HOST_UID` / `RUNNER_HOST_GID` | UID/GID courants | passés aux sidecars en mode `host` |
| `RUNNER_ACL_ENABLED` | `true` | pose les ACLs par défaut sur `/workspace/<user>/` |
| `RUNNER_SIDECARS_CATALOG` | `sidecars.yaml` packagé | chemin du catalogue YAML |
| `RUNNER_FILE_READ_MAX_BYTES` | `10485760` | cap du endpoint `/workspace/file` |
| `PLATFORM_AGENT_RUNNER_URL` | `http://127.0.0.1:9001` | où le backend trouve `docker-ctrl` |
| `PLATFORM_GATEWAY_NODE_PUBLIC_WS` | `ws://127.0.0.1:9000` | racine WS que le frontend utilise pour le PTY |

## Auth

Deux backends interchangeables via `AUTH_MODE`, la même variable pilote backend et gateway :

- `mock` (défaut) : user unique `devuser`, JWT signés avec `MOCK_SECRET`.
- `keycloak` : OIDC PKCE, vérification via JWKS, audience `bigdft-platform-spa`.

Démarrer Keycloak :

```bash
docker compose -f infra/keycloak/docker-compose.yml up -d
AUTH_MODE=keycloak ./scripts/dev.sh
```

## Config LLM

Le chat du serveur central consomme `slapsci-server` via un client `AsyncOpenAI` (pas de SDK LLM côté backend). La config n'est **pas** dans le code :

```bash
cp platform-server/backend/server_config.example.yaml \
   platform-server/backend/server_config.yaml
# éditer model / system_prompt
```

Surchargeable via `PLATFORM_SERVER_CONFIG_PATH=/chemin/absolu/server_config.yaml`.

Note BYOC : ce slapsci **vit côté serveur central**. Le container shell de l'utilisateur a son propre Claude Code connecté à l'API Anthropic officielle (pas au slapsci du serveur).

## Tests

```bash
uv run pytest                             # tout le monorepo
uv run pytest agent-runner/docker-ctrl/   # docker-ctrl seul
(cd platform-server/frontend && npm run build)     # typecheck + bundle
(cd agent-runner/gateway-node && npx tsc --noEmit) # typecheck gateway
```

## Dépannage

| Symptôme | Cause probable | Correctif |
|---|---|---|
| `docker: permission denied` | User pas dans le groupe `docker` | `sudo usermod -aG docker $USER` + relogger |
| `setfacl not found` au démarrage | Paquet `acl` absent | `sudo apt install acl` |
| Sidecar créé mais fichiers créés illisibles depuis le shell | ACLs pas appliquées (ancien workspace) | supprimer `.dev/workspace/<user>/` et relancer la session |
| Chip sidecar reste "lancer" après clic | Image absente en local | `docker pull <image>` d'abord, ou vérifier les logs de `docker-ctrl` |
| `claude` dans le container shell demande un token | Comportement attendu au premier run | fournir le token Anthropic officiel |
| 3Dmol n'affiche rien sur un `.cif` périodique | Limitation connue de 3Dmol.js sur les mailles | prévu : fallback weas-react |

## État

POC en cours. Chat central encore en mode texte (pas de tool-calling). `remotemanager-mcp` pas encore embarqué dans l'image container. Voir `Architecture_palier_1.md` pour la trajectoire et `Notes_librairies.md` pour le TODO par brique.
