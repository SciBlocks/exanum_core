# Notes et TODOs sur les librairies de l'écosystème

*Document de travail — mis à jour au 2026-04-22. À maintenir à chaque évolution majeure.*

## Synthèse

| Brique | Statut réel | Bloquant Palier 1 ? | TODO principal |
|---|---|---|---|
| `slapsci` (core) | Alpha solide, utilisé en prod POC | Non | Vérifier header `X-Model-Used`, doc limites par provider |
| `slapsci-server` | ✅ **Intégré Palier 1** — expose `/v1/chat/completions` port 8001 | Non | Au propre : env file / systemd unit |
| `slapsci.providers.anthropic_provider` | **Fix streaming appliqué localement** (AsyncAnthropic) | Non | **Pusher upstream** — fix bloquant pour tout consommateur streaming |
| `remotemanager` | Mature (v0.14.3), externe | Non | À consommer tel quel |
| `remotemanager-mcp` | Jeune, fonctionnel, **pas encore branché** | Non | **Embarquer dans l'image container user** (pas dans le chat central — voir Architecture_palier_1.md) |
| `always-on-memory-slapsci` | Fonctionne via slapsci | Non | Retirer hard-pin mistralai ; tests ; doc OpenAPI |
| `agent-slapsci` | Fonctionne, 1 seul test | Non | **Écrire suite de tests** |
| `tools_for_agent` | Bibliothèque d'outils (pas un programme) | Non | Conventions d'écriture + 1 test par tool critique |
| `lara-hpc` (branche `slapsci-and-assistant_list`) | POC en cours de refonte complète | Non (découplé du Palier 1 web) | Migration RAG → AOM ; nettoyage deps locales |
| `HPC_center_monitoring` | POC démo opérationnel | Non | Peut tourner isolé |
| Jumeau numérique HPC | Construit, pas encore utilisable | Non (reporté Palier 2) | Finaliser API + auth multi-tenant |
| **Spec YAML provenance** | ✅ **Écrite** — `The_big_one/provenance/` (Pydantic + exemple + tests) | — | Documenter la règle d'arbitrage AOM vs YAML |
| **Monorepo plateforme** | ✅ **MVP web fonctionnel** — `The_big_one/platform-server`, `agent-runner`, `container-image`, `infra` | — | Brancher HPC via remotemanager-mcp, ajouter panneaux Provenance / HPC |
| **Sidecars multi-container** | ✅ **Pattern en place** — catalogue YAML, ACL par défaut, PTY multi-onglet, API workspace | — | Remplacer les images placeholder `bigdft` / `qe` par les refs OCI réelles |
| **Panneau Workspace (Visionneuse)** | ✅ **En place** — arbre `react-arborist` + smart renderer (3Dmol.js, Monaco lazy, TanStack Table, iframe sandboxed) | — | Watcher FS → WS push ; weas-react pour cristallo périodique au besoin |

---

## État du Palier 1 web (monorepo `The_big_one/`)

**Briques réalisées** (2026-04-22) :

- `provenance/` — schéma Pydantic `ProvenanceRecord` (run_id, user_id, llm_calls, tool_calls, remote_executions, validation_status, …), writer/reader YAML, 2 tests.
- `platform-server/backend/` — FastAPI : `/healthz`, `/me`, `/auth/dev-token`, `/chat`, `/chat/stream` (SSE), `/sessions`, `/sessions/{sid}/sidecars`, `/sessions/{sid}/jobs`, `/sessions/{sid}/workspace/{tree,file}`, `/sidecars/catalog`. Auth mock JWT ou Keycloak.
- `platform-server/frontend/` — React + Vite + DM Sans/DM Mono. Onglets **Chat** (Markdown `marked` + streaming), **Terminal** (xterm.js **multi-onglets** — un par PTY vivant dans la session), **Workspace** (`react-arborist` + smart renderer). Pied de sidebar **SidecarBar** pour lancer/arrêter les sidecars.
- `agent-runner/gateway-node/` — Node + ws + node-pty + dockerode. JWT mock ou JWKS Keycloak. Routes `/pty/:sessionId` (shell) et `/pty/:sessionId/:sidecarName`, avec vérif des labels Docker `bigdft.user_id` / `bigdft.session_id` avant `exec`. Fallback shell `bash || sh` pour images sans bash.
- `agent-runner/docker-ctrl/` — FastAPI + docker-py. Sessions + **sidecars** + **jobs éphémères** + **API workspace** (tree / file, resolution stricte anti-escape, cap 10 Mio). Applique **ACLs POSIX par défaut** (`setfacl -R`) sur `/workspace/<user>/` et `/provenance/<user>/` au create, pour que les sidecars écrivant sous un UID interne différent restent lisibles depuis le shell container.
- `agent-runner/docker-ctrl/sidecars.yaml` — catalogue YAML whitelist : `alpine`, `python`, `bigdft` (placeholder), `qe` (placeholder). Chaque entrée porte `user_mode` (`host` passe `-u`, `image` respecte le user baked).
- `container-image/Dockerfile` — Ubuntu 24.04 + Python 3 + Node 20 + `@anthropic-ai/claude-code` + ASE / numpy / scipy. UID/GID alignés hôte via `--build-arg`.
- `infra/keycloak/` — docker-compose + realm export (devuser/devuser).
- `scripts/dev.sh` — lance docker-ctrl + gateway + backend + frontend en parallèle. Preflight warning si `setfacl` absent.

**Nouvelles dépendances frontend** (2026-04-22) : `react-arborist` (file tree), `@monaco-editor/react` (lazy editor), `@tanstack/react-table` (CSV), `3dmol` (viewer 3D), `@types/three` (deps transitive).

**Chaîne LLM** :

- **Pas de SDK LLM côté backend** : `AsyncOpenAI(base_url="http://localhost:8001/v1")` parle à slapsci-server qui route vers le provider réel. Permet le hot-swap provider sans redémarrer le backend.
- Streaming SSE bout-en-bout : Anthropic → slapsci-server (OpenAI-style chunks) → backend (re-émet en events maison `meta`/`chunk`/`done`/`error`) → frontend (parse manuel, append live à la bulle assistant).
- Provenance YAML écrite **à la fin** de chaque appel chat (prompt_hash, response_hash, input_tokens, output_tokens), dans `/provenance_store/<user>/<run_id>.yaml`.

**Ce qui n'est PAS encore branché au Palier 1 web** :

- **Chat = agent à outils** : pas encore — le chat répond en texte simple, sans tools `workspace.*` / `aom.query` / `materials.fetch`. Prochaine étape prioritaire.
- `remotemanager-mcp` — **à embarquer dans le container user**, pas dans le chat central. Le container devient l'endroit qui soumet les calculs HPC (via Claude Code + MCP local stdio).
- `always-on-memory-slapsci` — ni AOM Matériaux, ni AOM Code, ni AOM Infra dans la boucle chat. À brancher comme backend des tools `aom.query` / `code.search`.
- `lara-hpc` — non intégré (refonte en cours, voir plus bas).
- Panneaux frontend Workspace / Provenance / HPC / Data Viewer — stubs "Bientôt" dans la sidebar.

**Rappel de découpage** (voir `Architecture_palier_1.md` section "État réalisé") :
- **Chat central** = agent à outils qui *rapatrie* des données dans `/workspace`, ne fait pas de calcul.
- **Container user** = environnement de calcul, reçoit `remotemanager-mcp` embarqué, soumet les jobs HPC.
- **`/workspace/<user>/`** = pont rw entre les deux mondes.

---

## `slapsci` (core)

**Statut** : alpha solide. Proxy OpenAI-compatible multi-provider, observability, MCPClientAdapter. CI GitLab, ~50% coverage.

**TODO** :
- [ ] Vérifier / ajouter header `X-Model-Used` sur le endpoint OpenAI-compatible (utile pour provenance).
- [ ] Documenter les limitations connues par provider (streaming, structured output, vision).

---

## `slapsci.providers.anthropic_provider` — fix streaming

**Problème identifié et corrigé localement le 2026-04-21** :

Le chemin streaming utilisait le client Anthropic **synchrone** + un `for chunk in stream:` dans une coroutine async. Conséquence : l'event loop uvicorn restait bloqué entre les chunks, les bytes s'accumulaient côté Python, et tous les tokens étaient flushés d'un bloc (2-3 gros chunks au lieu d'un vrai token-by-token).

**Fix appliqué** :
- Import `AsyncAnthropic` en plus de `Anthropic`.
- `self.async_text_client = AsyncAnthropic(api_key=api_key)` ajouté dans `__init__`.
- `_generate_streaming_response` utilise `await self.async_text_client.messages.create(**params)` + `async for chunk in stream:` au lieu du client sync via executor.

**TODO** :
- [ ] **Pusher le fix upstream dans slapsci** — bloque tous les consommateurs en streaming Anthropic.
- [ ] Vérifier si les autres providers (OpenAI, Ollama, Google) ont le même pattern et le fixer de manière homogène.

---

## `slapsci-server`

**Statut** : intégré au Palier 1 comme **source unique de LLM** côté backend.

**Config actuelle** (lancé à la main par yopla pour le dev) :
```
SLAPSCI_API_KEY=dev-slapsci-key SLAPSCI_MODELS=anthropic/claude-sonnet-4-6 \
  slapsci-server --host 127.0.0.1 --port 8001
```

**TODO** :
- [ ] Rebrancher le lancement dans `scripts/dev.sh` quand yopla n'a plus besoin de logs verbose à la main.
- [ ] En prod : unité systemd ou service docker-compose, isolation process, logs structurés.
- [ ] Penser au partage multi-backend (un slapsci-server, N backends) quand la plateforme scalera.

---

## `remotemanager`

Mature (v0.14.3). À consommer tel quel. Les machines vivent dans `remotemanager-computers`.

---

## `remotemanager-mcp`

**Statut** : pas encore branché. **Lieu d'emploi confirmé = container user, pas chat central**.

**Pourquoi côté container** : le chat central est un agent de rapatriement de données (voir découpage dans `Architecture_palier_1.md`). Les soumissions HPC sont pilotées depuis le container, où l'utilisateur travaille avec Claude Code et voit les fichiers de `/workspace`. Le MCP tourne en stdio local au container — pas de surface réseau supplémentaire à exposer.

**TODO** (sous-palier 1b) :
- [ ] Ajouter `pip install remotemanager-mcp` (ou `git+https://...@<commit>`) dans le `container-image/Dockerfile`.
- [ ] Fournir dans l'image une config MCP (`~/.config/claude/mcp.json` ou équivalent) qui déclare `remotemanager-generic-mcp` avec les bons env vars (`REMOTEMANAGER_MCP_FUNCTION_REGISTRY`, `REMOTECOMPUTER_DB`).
- [ ] Monter dans le container, en ro, un registry YAML de fonctions autorisées + une DB de machines accessibles.
- [ ] Installer + lancer un `echo` via MCP depuis un Claude Code dans le container (CR 1 page).
- [ ] Épingler sur commit hash en attendant une release.
- [ ] Canal direct avec Luigi Genovese pour bugs/besoins.

---

## `always-on-memory-slapsci`

Fonctionne via slapsci (tout provider). Pas dans la boucle chat au Palier 1 actuel.

**TODO** :
- [ ] Retirer / commenter le hard-pin `mistralai 1.0–<2.0` dans `pyproject.toml` (trompeur).
- [ ] Suite de tests minimale (ingest → consolidate → query round-trip).
- [ ] Doc OpenAPI de l'API HTTP.
- [ ] Endpoint `/schema` renvoyant l'ontologie active.

---

## `agent-slapsci`

Fonctionne. 1 seul test.

**TODO** :
- [ ] **Suite de tests** (prio haute) : single-agent avec tool mocké, MCP tool mocké, YAML invalide, round-trip prompt→tool→réponse.
- [ ] CI GitLab minimal.
- [ ] Documenter `network.yaml` (multi-agents).

---

## `tools_for_agent`

Bibliothèque d'outils (pas un programme). Tests chez les consommateurs.

**TODO** :
- [ ] `CONTRIBUTING.md` — conventions d'écriture (docstring LLM-readable, signature, format d'erreur).
- [ ] Tests sur les tools critiques (`hpc_tools/*`, `memory_tools/*`).
- [ ] Finir ou retirer `atomization_mcp`.

---

## `lara-hpc` — branche `slapsci-and-assistant_list`

En refonte. Migration `rag-core` → `always-on-memory-slapsci`. Dépendances locales éditables à remplacer par `git+https://...@<tag>` après refonte.

**TODO** : plan de refonte explicite (quoi garder / jeter / réécrire) avant de coder.

---

## `HPC_center_monitoring`

POC démo opérationnel. Scrape IDRIS/CEA-TGCC/CINES.

**TODO** : tests, Dockerfile fini, rate-limiting scrapers, hash de détection stocké proprement.

---

## Jumeau numérique HPC

Construit, pas encore utilisable. Reporté Palier 2.

**TODO** : stabiliser API (`hpc.status`, `hpc.queue`), auth multi-tenant (clés SSH par user), cache `sinfo`/`squeue`, rate-limiting.

---

## Spec YAML de provenance

**Statut** : ✅ **Écrite** — `The_big_one/provenance/src/provenance/schema.py`.

Couverture : `run_id`, `parent_run_id`, `timestamp`, `user_id`, `session_id`, `intent`, `llm_calls[]`, `tool_calls[]`, `remote_executions[]`, `code_artifact_hash`, `result_hash`, `result_path`, `validation_status`, `validator_user_id`, `extra`. Stockage : filesystem par user (`/provenance_store/<user_id>/<run_id>.yaml`). Writer/reader YAML + 2 tests round-trip.

**Écrite automatiquement par** :
- `platform_backend.chat.send_message` (non-stream) et `send_message_stream` (SSE) à la fin de chaque call.

**TODO** :
- [ ] Documenter la règle d'arbitrage AOM Matériaux vs YAML de provenance en cas de conflit — choix courant : YAML = source de vérité canonique, AOM = index requêtable, reconstituable depuis les YAML.
- [ ] Quand `remotemanager-mcp` sera branché : remplir `remote_executions[]` à partir des `Dataset` remotemanager.

---

## Sidecars web (JupyterLab & co.) — points de sécurité à ne pas oublier en prod

### `--ServerApp.allow_origin=*` — à resserrer en prod

**Contexte** : JupyterLab vérifie que l'`Origin` HTTP de chaque requête correspond au `Host` qu'il voit. Le gateway (`http-proxy`) forwarde `Host: 127.0.0.1:9000` (son adresse), mais le navigateur envoie `Origin: http://localhost:5173` (le frontend Vite). Mismatch → Jupyter bloque avec un HTTP 404 silencieux → kernels et terminal "not found".

**Fix appliqué** : `--ServerApp.allow_origin=*` dans `sidecars.yaml / web_command_template` du JupyterLab.

**Pourquoi ce n'est pas une faille en dev local** : le gateway authentifie chaque requête avec un JWT (`bigdft_web_token` cookie) avant même de forwarder à Jupyter. Jupyter n'est pas exposé sur le réseau (IP bridge Docker interne uniquement). Le `allow_origin=*` est redondant avec ces protections.

**En prod** : remplacer `*` par l'URL réelle de la plateforme (ex : `https://bigdft-platform.cea.fr`). Ou faire en sorte que le gateway transmette un `Host` cohérent avec l'`Origin` du navigateur (ce qui éviterait le problème à la source).

**Généralisation** : tout futur sidecar web (TensorBoard, Streamlit, Grafana…) qui vérifie son Origin devra recevoir la même configuration. Documenter dans le catalogue `sidecars.yaml` pour chaque entrée.
