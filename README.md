# ExaNum — plateforme agentique, monorepo

Plateforme web pour numériciens en science des matériaux. Architecture BYOC : un **serveur central** sert le frontend et coordonne, un **agent-runner** local orchestre un container Docker "shell" persistant par utilisateur (Claude Code CLI + PyBigDFT + `/workspace` + `/provenance`), plus des **sidecars** communautaires (BigDFT, QE, …) montés à la demande sur le même `/workspace`. Les sidecars peuvent utiliser deux runtimes : **Docker** (images OCI pullées depuis un registre) ou **Apptainer** (images `.sif` de type Diamond-Diadem, pullées en ORAS, exécutées comme l'utilisateur hôte sans daemon).

L'architecture vit dans [`Architecture.md`](Architecture.md) — document de travail unique.
Les specs antérieures aux deux projets sont dans [`brouillon/`](brouillon/), conservées mais périmées.
Pour travailler sur le dépôt : [`CLAUDE.md`](CLAUDE.md).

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
| `acl` (`setfacl`) | — | **requis** pour que les sidecars Docker écrivent dans `/workspace` avec leur UID interne |
| Apptainer | 1.3+ | requis **uniquement si** on utilise des sidecars `runtime: apptainer` (ex: QE via Diamond). Tourne sans daemon, comme l'utilisateur hôte. |
| Keycloak | — | optionnel, un mock d'auth est fourni pour le dev |

Installation des paquets système (Debian/Ubuntu) :

```bash
sudo apt update
sudo apt install -y acl docker.io         # docker-ce si vous préférez le dépôt Docker officiel
sudo usermod -aG docker "$USER"           # relogger ensuite
sudo apt install -y apptainer             # ou : voir https://apptainer.org/docs/admin/main/installation.html
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash -
sudo apt install -y nodejs
```

Vérifier :

```bash
docker ps                # doit fonctionner sans sudo
setfacl --version        # doit exister
apptainer --version      # si sidecars apptainer activés — sinon non requis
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
- **Sidecars** (pied de sidebar) — lancer/arrêter des containers additifs (alpine, python, bigdft*, qe, jupyterlab).
  Tous partagent `/workspace`, soit par bind-mount Docker + ACL (runtime docker), soit par `apptainer exec --bind` (runtime apptainer, tourne déjà comme l'user hôte — pas d'ACL nécessaire).

\* L'entrée `bigdft` reste un placeholder Docker — remplacer par la ref OCI publiée quand elle est disponible.
L'entrée `qe` utilise **runtime: apptainer** et pointe sur le registre Diamond (`oras://gricad-registry.univ-grenoble-alpes.fr/diamond/…/quantum-espresso.sif:latest`). Le `.sif` est pullé automatiquement au premier lancement dans un cache par-user (`$RUNNER_APPTAINER_IMAGES_ROOT/<user>/qe.sif`), quelques centaines de Mo à plusieurs Go selon l'image.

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
| `RUNNER_APPTAINER_IMAGES_ROOT` | `/srv/bigdft/apptainer-images` | racine du cache `.sif` par-user (`<root>/<user>/<sidecar>.sif`) |
| `RUNNER_FILE_READ_MAX_BYTES` | `10485760` | cap du endpoint `/workspace/file` |
| `DOCKER_CTRL_URL` | `http://127.0.0.1:9001` | utilisé par `gateway-node` pour résoudre le PTY d'un sidecar (source unique de vérité sur le runtime) |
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
| `apptainer binary not found on host` en lançant `qe` | Apptainer pas installé | `sudo apt install apptainer` (ou désactiver l'entrée `qe` du catalogue) |
| Premier lancement de `qe` lent / bloqué | Pull ORAS du `.sif` en cours (plusieurs Go) | suivre les logs de `docker-ctrl` ; le pull est idempotent, pas besoin de relancer si ça coupe |
| `apptainer pull failed` | Réseau / registre inaccessible / sha256 mismatch | re-tenter ; un `sif_sha256` fixé dans le catalogue force la vérif |
| `claude` dans le container shell demande un token | Comportement attendu au premier run | fournir le token Anthropic officiel |
| 3Dmol n'affiche rien sur un `.cif` périodique | Limitation connue de 3Dmol.js sur les mailles | prévu : fallback weas-react |

## État

POC en cours. Chat central encore en mode texte (pas de tool-calling). `remotemanager-mcp` pas encore embarqué dans l'image container. Voir `Architecture.md` §9 pour ce qui est construit, dû, et rejeté.
