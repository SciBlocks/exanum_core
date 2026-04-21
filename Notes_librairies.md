# Notes et TODOs sur les librairies de l'écosystème

*Document de travail — état au 2026-04-21. À mettre à jour à chaque évolution majeure.*

## Synthèse

| Brique | Statut réel | Bloquant Palier 1 ? | TODO principal |
|---|---|---|---|
| `slapsci` | Alpha solide, utilisable en prod | Non | Rien de bloquant |
| `remotemanager` | Mature (v0.14.3), externe | Non | À consommer tel quel |
| `remotemanager-mcp` | Jeune, fonctionnel | Non, mais à épingler | Pin commit hash, CR d'intégration |
| `always-on-memory-slapsci` | Fonctionne via slapsci (tout provider) | Non | Tests + doc HTTP API + retirer hard-pin mistralai côté deps |
| `agent-slapsci` | Fonctionne, 1 seul test | Non | **Écrire suite de tests** |
| `tools_for_agent` | Bibliothèque d'outils (pas un programme) | Non | Conventions d'écriture + 1 test par tool critique |
| `lara-hpc` (branche `slapsci-and-assistant_list`) | POC en cours de refonte complète | **Oui — refonte en cours** | Migration RAG → AOM ; nettoyage deps locales |
| `HPC_center_monitoring` | POC démo opérationnel | Non | Peut tourner isolé |
| Jumeau numérique HPC | **Construit, pas encore utilisable** | Non (reporté Palier 2) | Finaliser API + auth multi-tenant |
| Spec YAML provenance | **Absente** | **Oui — à écrire dès S0** | Rédiger schéma Pydantic + exemple |

---

## `slapsci`

**Statut** : alpha solide. Proxy OpenAI-compatible multi-provider, observability, MCPClientAdapter. CI GitLab, ~50% coverage.

**Points à surveiller** :
- Streaming et structured output pas uniformément implémentés sur tous les providers.
- Header `X-Model-Used` proposé dans Architecture_palier_1.md — à vérifier qu'il est bien présent (utile pour provenance).

**TODO** :
- [ ] Vérifier / ajouter header `X-Model-Used` sur le endpoint OpenAI-compatible.
- [ ] Documenter les limitations connues par provider (streaming, structured output, vision).

---

## `remotemanager`

**Statut** : mature. v0.14.3, 146 releases, docs en ligne, CI, nbval. MIT. API `URL` / `Dataset` / `Runner` / `BaseComputer`.

**TODO** : aucun côté nous — consommer tel quel. Les machines concrètes vivent dans `remotemanager-computers` (dépôt séparé).

---

## `remotemanager-mcp`

**Statut** : serveur MCP stdio exposant ~14 outils (list_functions, create_campaign, run_campaign, fetch_campaign_results…). Créé 2026-04-03, auteur Luigi Genovese, ~19 commits, pas de tag de release.

**Variables d'env requises** : `REMOTEMANAGER_MCP_FUNCTION_REGISTRY`, `REMOTECOMPUTER_DB`.
**Optionnelles** : `REMOTEMANAGER_MCP_RUNTIME_ROOT`, `REMOTEMANAGER_MCP_REMOTE_ROOT`, `REMOTEMANAGER_MCP_OVERRIDES`, `REMOTEMANAGER_SRC`.

**TODO** :
- [ ] **Sprint 0** : installer en conditions réelles + lancer un `echo` via MCP depuis un client slapsci, rédiger un compte-rendu (1 page).
- [ ] Épingler la dépendance sur un commit hash jusqu'à ce qu'une release taggée soit publiée.
- [ ] Ouvrir un canal direct avec Luigi pour remonter les bugs/besoins.
- [ ] Vérifier la présence (ou pas) d'un transport HTTP/SSE — actuellement documenté stdio-only.

---

## `always-on-memory-slapsci`

**Statut (corrigé)** : **fonctionne via `slapsci` — donc n'importe quel provider** (contrairement à ce que l'audit initial laissait penser à partir des noms de dépendances).

Pattern Ingest/Consolidate/Query. SQLite + RDF (GLiNER, sentence-transformers, pyvis). API HTTP aiohttp.

**TODO** :
- [ ] Nettoyer `pyproject.toml` pour éviter toute confusion : le hard-pin `mistralai 1.0–<2.0` laisse penser à un couplage direct, alors que le choix de provider passe par slapsci. Soit retirer la dep, soit la rendre optionnelle avec une note.
- [ ] Ajouter une suite de tests minimale (ingest → consolidate → query round-trip sur 3 documents).
- [ ] Documenter l'API HTTP avec OpenAPI/Swagger (aujourd'hui seulement dans le README).
- [ ] Ajouter un endpoint `/schema` qui renvoie l'ontologie active (utile pour agents de query).

---

## `agent-slapsci`

**Statut** : fonctionne (confirmé par l'auteur). 1 seul test (`pool_wiring.py`).

**TODO** :
- [ ] **Priorité haute** : écrire une suite de tests. Minimum :
  - test single-agent avec tool simple (mocké)
  - test single-agent avec MCP tool (mocké)
  - test chargement config YAML invalide → erreur explicite
  - test round-trip prompt → tool call → réponse
- [ ] Ajouter un CI GitLab minimal (lint + tests).
- [ ] Documenter le format `network.yaml` (multi-agents) avec un exemple commenté.

---

## `tools_for_agent`

**Statut (corrigé)** : **n'est pas un programme, c'est une bibliothèque de fonctions** consommables par les agents. La critique "pas de tests" est à relativiser : chaque outil est idéalement testé chez son consommateur.

**TODO** :
- [ ] Documenter les conventions d'écriture d'un tool (docstring LLM-readable, signature, format d'erreur) — 1 page dans un `CONTRIBUTING.md`.
- [ ] Pour les tools critiques (`hpc_tools/*`, `memory_tools/*`), ajouter au moins 1 test par tool.
- [ ] Finir ou marquer comme expérimental `atomization_mcp` (l'ajouter ou le retirer, pas entre les deux).
- [ ] Traduire `howtoaddtools.md` en anglais *ou* assumer qu'il reste en français — à trancher.

---

## `lara-hpc` — branche `slapsci-and-assistant_list`

**Statut (corrigé)** : va être **entièrement révisé**. En particulier : **migration RAG → AOM**.

**Implications** :
- Le remplacement de `rag-core` par AOM supprime une dépendance et aligne l'architecture sur le choix "mémoires persistantes" de Philosophie.md.
- Le `pyproject.toml` actuel (chemins locaux éditables vers `slapsci` et `rag-core`) deviendra obsolète dès la refonte.

**TODO** :
- [ ] Définir explicitement le plan de refonte (quoi garder, quoi jeter, quoi réécrire) avant de commencer.
- [ ] Migrer `rag-core` → `always-on-memory-slapsci` comme source de mémoire.
- [ ] Remplacer les chemins locaux éditables par `git+https://...@<tag>` *après* la refonte (éviter de faire le travail deux fois).
- [ ] Documenter le nouveau `network.yaml` (graphe d'agents) et `lara_config.yaml`.
- [ ] Conserver et consolider l'extension Jupyter `%%lara` — c'est un atout pour le Palier 1 web.

---

## `HPC_center_monitoring`

**Statut** : POC démo opérationnel. Scrape IDRIS/CEA-TGCC/CINES, alimente une instance always-on-memory avec ontologie `exaatow_hpc_ontology.ttl`.

**TODO** :
- [ ] Ajouter quelques tests (au moins le parser HTML principal).
- [ ] Finir le Dockerfile (actuellement `docker-entrypoint.sh` esquissé, build non terminé).
- [ ] Rate-limiting sur les scrapers (éviter de se faire blacklister par les sites HPC).
- [ ] Stocker le hash de détection de changement en base (actuellement fichier plat, risque de désync).

---

## Jumeau numérique HPC

**Statut (corrigé)** : **construit, pas encore utilisable**.

**TODO** (reporté Palier 2) :
- [ ] Stabiliser l'API exposée aux agents (`hpc.status`, `hpc.queue`, …).
- [ ] Auth multi-tenant (clés SSH par utilisateur, pas de clé partagée).
- [ ] Cache `sinfo`/`squeue` avec TTL court + invalidation sur changement détecté.
- [ ] Rate-limiting côté cluster pour éviter de saturer les nœuds de login.

---

## Spec YAML de provenance

**Statut** : **absente — à écrire dès Sprint 0**.

**Pourquoi c'est critique** : sans schéma unique, chaque brique (lara-hpc, remotemanager-mcp, agent-slapsci) va inventer son propre format et la fusion sera douloureuse.

**TODO** :
- [ ] Rédiger un schéma Pydantic couvrant a minima : `run_id`, `timestamp`, `user`, `llm_model`, `llm_version`, `prompt_hash`, `code_artifact_hash`, `tool_calls[]`, `remote_url`, `dataset_id`, `result_hash`, `validation_status`, `parent_run_id` (pour chaînage).
- [ ] Fournir un exemple YAML commenté.
- [ ] Définir où c'est stocké (filesystem dans un premier temps, base Postgres quand volume l'exige).
- [ ] Définir la règle d'arbitrage AOM Matériaux vs YAML provenance en cas de conflit (YAML = source de vérité canonique, AOM = index requêtable).
