# BigDFT agentic platform — monorepo

Plateforme web pour numériciens BigDFT. Architecture BYOC : un **serveur central** sert le frontend et coordonne, un **agent-runner** local orchestre un container Docker par utilisateur (Claude Code CLI + PyBigDFT + `/workspace` + `/provenance`).

Les specs vivent en racine : [`Philosophie.md`](Philosophie.md), [`Architecture_palier_1.md`](Architecture_palier_1.md), [`Notes_librairies.md`](Notes_librairies.md).

## Layout

```
platform-server/      tourne côté serveur central
  backend/            FastAPI — auth, chat, provenance, coord.
  frontend/           React + Vite — SPA avec onglets Chat / Terminal
agent-runner/         tourne côté machine utilisateur
  gateway-node/       Node + ws + node-pty — terminal browser
  docker-ctrl/        FastAPI + docker-py — cycle de vie des containers
container-image/      Dockerfile du container utilisateur (Claude Code + Python)
provenance/           schéma Pydantic YAML partagé
infra/                docker-compose Keycloak + dev-compose
```

Au MVP, "serveur central" et "machine utilisateur" sont la même machine.

## Prérequis

- Python 3.12, [uv](https://docs.astral.sh/uv/)
- Node.js 20+, npm
- Docker Engine avec socket accessible à l'utilisateur courant
- (optionnel) Keycloak — un mock d'auth est fourni pour le dev

## Démarrage rapide (dev local)

```bash
uv sync
(cd platform-server/frontend && npm install)
(cd agent-runner/gateway-node && npm install)
(cd container-image && docker build -t bigdft-platform-user:0.1 .)

./scripts/dev.sh        # lance tout en mode mock auth
```

## Auth

Deux backends interchangeables via `AUTH_MODE` :

- `mock` (défaut en dev) : un user unique `devuser`, JWT signés localement.
- `keycloak` : flow OIDC PKCE, vérification via JWKS.

## État

POC en cours — pas encore d'intégration HPC. Voir `Architecture_palier_1.md` pour la cible.
