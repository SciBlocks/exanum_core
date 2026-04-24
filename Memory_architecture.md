# Architecture mémoire — triplet-stores, DBs et boucle agentique

> Document daté 2026-04-23. Complémente `Architecture_palier_1.md` (section "Vision agent BYOC + apptainers comme outils + triplet-store" du 2026-04-23) en détaillant le **plan d'exécution** pour passer d'un chat streaming bout-en-bout à un **chat agentique** avec mémoire persistante, sans réinventer les briques existantes (`always-on-memory`, `agent-slapsci`, `tools_for_agent`).

---

## 1. Ce qui existe déjà et sert de socle

| Brique | Rôle | Réutilisation prévue |
|---|---|---|
| `tools_for_agent/memory_tools/always-on-memory.py` | Expose `add_text`, `add_file`, `query_memory`, `consolidate_memories`, `set_ontology`, `purge_source`. Singleton **multi-DB** natif (keyé par `db_path`). | Importé tel quel côté backend serveur **et** côté container user. Zéro modification prévue. |
| `tools_for_agent/materials_tools/optimade_tools.py` | Fonctions pures `List[Dict]` tool-call-compatible (search, get_structure, …). Pas d'état. | Premier tool à brancher au chat (étape 1, sans mémoire). |
| `HPC_center_monitoring/` | Instance complète `agent-slapsci` + `always-on-memory` + `exaatow_hpc_ontology.ttl` déjà peuplée. Pattern éprouvé. | Deuxième DB branchée au chat serveur via `query_memory` sur sa `memory.db`. |
| `agent-slapsci` | Orchestrateur qui lit un `config.yaml` format `tools: native: [{file, functions, env}]`, introspecte les fonctions Python, produit des schémas OpenAI et gère la boucle tool-call. | Loader réutilisé côté backend du Palier 1 (import direct ou extraction mini-lib, à trancher). |
| `slapsci-server` (port 8001) | Proxy OpenAI-compatible. Supporte `generate_tool_call_response` côté provider Anthropic. | Point de passage unique pour les appels LLM chat. Déjà en place. |
| `HPC_center_monitoring/config.yaml` | Exemple canonique de config multi-tool : tools de scraping HPC + tools mémoire, chacun avec ses env vars (`MEMORY_DB`, `MEMORY_ONTOLOGY`, …). | Modèle du futur `platform-server/backend/tools_config.yaml`. |

**Conséquence pratique** : tout le plumbing "scrape → ingest → consolidate → query" existe. Le travail restant est **organisationnel** (où posent les DBs, quelles ontologies, quelle config) et **d'intégration** (faire dialoguer le chat backend du Palier 1 avec ce stack).

---

## 2. Répartition des DBs mémoire

### 2.1. Côté serveur — chat conseiller écosystème

**Principe** : une DB par *source* ou *domaine*, pas une DB monolithique. Permet des scrapes indépendants, des reloads partiels, des ontologies focalisées. Ontologie par DB au départ, extraction d'une core ontology partagée plus tard seulement si la duplication devient coûteuse.

```
platform-server/backend/memory_store/
├── diamond/
│   ├── diamond.db              ← SQLite instances (apptainers, URLs, capabilities, tutos)
│   ├── diamond_ontology.ttl    ← schéma TTL dédié
│   └── diamond_sources.yaml    ← URLs scrapées + dates/hash (traçabilité)
├── hpc_centers/                ← réutilise HPC_center_monitoring existant
│   ├── hpc.db
│   └── exaatow_hpc_ontology.ttl
├── nomad/                      ← futur
│   ├── nomad.db
│   └── nomad_ontology.ttl
└── materials_project/          ← futur
    └── …
```

### 2.2. Côté container user — memory-packs par apptainer

Même format, un pack par apptainer, **servi par le gateway** (pas embarqué dans le `.sif` — enrichissable sans rebuild image) :

```
(côté gateway ou docker-ctrl)
memory-packs/
├── qe/
│   ├── qe_usage.db             ← params valides, pseudos, recettes, erreurs → fixes
│   ├── qe_ontology.ttl
│   └── pack.yaml               ← version, sha256, apptainer cible
├── lammps/
│   └── …
└── abinit/
    └── …
```

Téléchargé au lancement du sidecar, monté dans `/memory-packs/<tool>/` à l'intérieur du container. Claude Code (container user) y accède via la même fonction `query_memory` d'`always-on-memory`, avec `MEMORY_DB=/memory-packs/qe/qe_usage.db`.

### 2.3. Ontologies

- Un répertoire `The_big_one/ontologies/` versionné en git (reviewable, source of truth).
- Copie/symlink vers chaque dossier `memory_store/<source>/` et chaque memory-pack.
- Une ontologie par DB au départ. Si un schéma commun émerge (classes récurrentes `App`, `Capability`, `DownloadURL`, `Tutorial`), extraction future en `ontologies/core.ttl` + imports par les ontologies spécifiques. **Ne pas anticiper cette unification avant d'avoir 3+ DBs réelles**.

---

## 3. Pont backend Palier 1 ↔ stack agentique

Le backend actuel parle OpenAI-compatible à `slapsci-server`. Il ne passe **pas** de `tools=[...]` dans ses appels, donc pas de tool-call pour l'instant. Quatre briques à ajouter.

### 3.1. Brique A — Loader de tools

**Objectif** : lire un `tools_config.yaml` format `agent-slapsci`, produire deux sorties :
- `tool_schemas: list[dict]` — liste au format OpenAI (`{"type": "function", "function": {"name", "description", "parameters": {...}}}`) à passer à `AsyncOpenAI(...).chat.completions.create(..., tools=tool_schemas)`.
- `callable_map: dict[str, Callable]` — résolution `tool_name → fonction Python async ou sync`.

**Option A1 (préférable)** : importer le loader d'`agent-slapsci` comme dépendance du backend.

**Option A2 (fallback)** : extraire le loader en mini-lib `tools-for-agent[loader]` si agent-slapsci tire trop de deps lourdes (orchestrateur complet, UI, etc.).

Décision : à prendre après 30 min d'investigation du code agent-slapsci (étape 1 de l'implémentation).

### 3.2. Brique B — Config YAML côté backend

`platform-server/backend/tools_config.yaml`, modèle exact `HPC_center_monitoring/config.yaml` mais avec **N instances mémoire + tools externes** :

```yaml
tools:
  options:
    show_tool_calls: true
    max_tool_iterations: 30

  native:
    # ── OPTIMADE (pas de DB, fonctions pures) ────────────────────
    - file: "{tools_for_agent}/materials_tools/optimade_tools.py"
      functions:
        - optimade_search_structures
        - optimade_get_structure
        # (liste exacte à confirmer après inventaire fichier)

    # ── Mémoire Diamond (catalogue apptainers) ───────────────────
    - file: "{tools_for_agent}/memory_tools/always-on-memory.py"
      functions: [query_memory]
      alias: query_diamond
      env:
        MEMORY_DB: "{here}/memory_store/diamond/diamond.db"
        MEMORY_ONTOLOGY: "{here}/memory_store/diamond/diamond_ontology.ttl"
        MEMORY_PROVIDER: ollama      # ou anthropic si pas d'Ollama serveur
        MEMORY_MODEL: qwen3:14b

    # ── Mémoire HPC centers (réutilise HPC_center_monitoring) ────
    - file: "{tools_for_agent}/memory_tools/always-on-memory.py"
      functions: [query_memory]
      alias: query_hpc_centers
      env:
        MEMORY_DB: "{hpc_center_monitoring}/memory/hpc.db"
        MEMORY_ONTOLOGY: "{hpc_center_monitoring}/exaatow_hpc_ontology.ttl"
        MEMORY_PROVIDER: ollama
        MEMORY_MODEL: qwen3:14b

    # ── Workspace tools (sous-palier 1b) ─────────────────────────
    - file: "{here}/tools/workspace_tools.py"
      functions:
        - workspace_write
        - workspace_list
        - workspace_read
```

**Points subtils** :

- **Singleton multi-DB** : `always-on-memory.py` cache `_agents[db_path]`. Plusieurs entrées avec des `MEMORY_DB` différents cohabitent sans conflit dans le même process backend. ✅
- **`os.environ` global** : les env vars déclarées par entrée YAML doivent être **scopées au tool-call**, pas appliquées au process. À confirmer : ce que fait `agent-slapsci` nativement. Sinon, wrapper : `with env_scope(entry.env): result = await fn(**args)`.
- **Alias** : permet d'exposer la même fonction `query_memory` sous plusieurs noms (`query_diamond`, `query_nomad`, `query_hpc_centers`). Docstring dédié par alias = décision LLM plus claire. Si non supporté nativement, factory qui retourne une fonction renommée + `__doc__` custom.

### 3.3. Brique C — Boucle tool-call dans `/chat/stream`

Flow cible :

```
user msg → AsyncOpenAI.chat.completions.create(stream=True, tools=SCHEMAS)
  ↓ accumule tool_call deltas
  ↓ si tool_call complet :
     ↓ forward SSE event 'tool_call_start' au frontend
     ↓ with env_scope(entry.env): result = await callable(**args)
     ↓ forward SSE event 'tool_call_end' avec résumé
     ↓ append messages [assistant(tool_calls=...), tool(result=...)]
     ↓ relance create(stream=True, tools=SCHEMAS)
  ↓ sinon : stream normal (chunks text) → done
  (cap max_tool_iterations pour éviter boucle infinie)
```

Points d'implémentation :

- **Accumulation des deltas OpenAI** : les `tool_calls[]` arrivent fragmentés dans les `delta.tool_calls`. Pattern standard, bien documenté — assembler par `index` et `id`.
- **Exécution async** : toutes les fonctions doivent être `await`-able. Si sync, wrapper via `asyncio.to_thread(fn, **args)`.
- **Timeout + error** : chaque tool-call borné en temps (ex: 60 s). Erreur → message `role="tool", content='{"error": "..."}'`, le LLM peut récupérer.
- **Cap d'itérations** : ex. 30 tool-calls max par tour utilisateur (configurable via `tools.options.max_tool_iterations`).
- **Provenance** : les `tool_calls[]` doivent être écrits dans le YAML de provenance (schéma Pydantic existant, vérifier qu'il a bien un champ `tool_calls: list[ToolCall]` ; sinon, l'ajouter).

### 3.4. Brique D — Events SSE étendus côté frontend

Ajouter aux events existants (`meta`/`chunk`/`done`/`error`) deux nouveaux types :

- `tool_call_start` : `{id, name, args}` → frontend insère une carte dans le fil.
- `tool_call_end` : `{id, result_summary, success, duration_ms}` → frontend complète la carte.

Le frontend rend chaque carte en bloc collapsable :

```
🔧 query_diamond
   question : "apptainer QE stable 7.x ?"
   ↳ 3 résultats (2026-04-23, 142 ms) ▸
```

Cliquer → déplie le résultat brut (JSON ou markdown). Sert aussi de **trust surface** (l'expé voit que l'agent tape dans une BDD réelle, pas qu'il invente).

---

## 4. Séquence d'implémentation

### Étape 1 — Prouver la boucle tool-call sans mémoire (**en cours**)

1. Investiguer le loader d'`agent-slapsci` (réutilisable ou à extraire ?).
2. Lister les fonctions `optimade_tools.py` à exposer.
3. Lire le backend `/chat/stream` pour repérer où injecter la boucle.
4. Implémenter la boucle tool-call + config YAML minimal (1 seul tool file : OPTIMADE).
5. Ajouter le rendu frontend des tool-calls.
6. Test : "cherche BaTiO₃ dans OPTIMADE" → résultat visible.

**Livrable** : chat agentique opérationnel bout-en-bout sur un outil externe réel.

### Étape 2 — Première DB mémoire : Diamond

1. Définir `ontologies/diamond.ttl` (classes : `Apptainer`, `DownloadURL`, `Capability`, `ScientificCode`, `Tutorial`, `Version`, `Tag`, `Signature`).
2. Config `agent-slapsci` dédiée au scrape Diamond (`scrape_diamond.yaml`), exécution manuelle unique.
3. `memory_store/diamond/diamond.db` peuplée.
4. Ajouter entrée `query_diamond` au `tools_config.yaml` backend.
5. Test : "quelle image QE Diamond pour ma station ?" → réponse triplet-précise.

**Livrable** : couche 1 de la vision 3-couches fonctionnelle sur une source réelle.

### Étape 3 — Brancher HPC centers (réutilise l'existant)

Pas de scrape, juste charger la DB existante via une entrée `query_hpc_centers`. Valide le pattern multi-DB dans le même backend.

### Étape 4 — Workspace tools + materials tools

Ajouter `workspace.write/list/read` (sous-palier 1b roadmap) et quelques tools matériaux directs (Materials Project API, pymatgen quick-query). Le chat commence à **rapatrier des données**, pas seulement conseiller.

### Étape 5 — Memory-pack côté container user

Premier apptainer avec memory-pack : **`qe`** (déjà shippé Apptainer). Scraper la doc QE une fois → `memory-packs/qe/qe_usage.db`. Gateway sert le pack au lancement du sidecar. Claude Code dans le container charge `always-on-memory` localement et l'interroge.

**Livrable** : couche 3 de la vision (agent user BYOC avec contexte structuré local) validée sur un cas.

---

## 5. Choix à trancher

| # | Choix | Options | Décision provisoire |
|---|---|---|---|
| 1 | Loader tools | (A) import `agent-slapsci` / (B) extraction mini-lib | À trancher après inspection code agent-slapsci |
| 2 | Aliases tools | (A) natif agent-slapsci / (B) wrapper factory | À confirmer en lisant agent-slapsci |
| 3 | LLM de consolidation | (A) Ollama local `qwen3:14b` / (B) Anthropic API | À trancher selon machine serveur (Ollama installé ?) |
| 4 | Env vars tool-scopées | (A) déjà géré par agent-slapsci / (B) wrapper `env_scope` | À confirmer |
| 5 | Scraping | (A) manuel admin / (B) cron hebdo | **A** au MVP |
| 6 | Memory-pack livraison | (A) embarqué `.sif` / (B) téléchargé par gateway | **B** (enrichissable) |
| 7 | Ontologies | (A) une par DB / (B) core partagée + extensions | **A** au départ, **B** si 3+ DBs dupliquent |
| 8 | Emplacement ontologies | `The_big_one/ontologies/` / dans chaque dossier DB | `The_big_one/ontologies/` (versionné) + copie/symlink |

---

## 6. Cohérence avec les décisions déjà actées

- **Décision #7 architecture (séparation chat central = fetch, container = compute)** : cohérent. Le chat serveur consulte les mémoires et rapatrie des données — pas de soumission HPC.
- **Décision #5 BYOC** : cohérent. Les memory-packs côté container tournent chez le user, pas sur le serveur.
- **Décision #2 chat via slapsci-server** : cohérent. Le passage à un chat agentique se fait en ajoutant `tools=[...]` aux appels OpenAI, slapsci-server gère déjà les tool-call responses.
- **Vision 3 couches (2026-04-23)** : ce document est le plan d'exécution de cette vision, couches 1 (chat conseiller) et 3 (agent user) incluses.
- **Pattern HPC_center_monitoring** : réutilisé tel quel, pas dupliqué. La DB `hpc.db` existante devient le 2e tool mémoire exposé au chat serveur.

---

## 7. Ce qu'on ne fait PAS à ce stade

Pour éviter le scope creep :

- **Pas d'ontologie commune prématurée** — une par DB.
- **Pas de scrape automatisé** — déclenché à la main par admin.
- **Pas de consolidation continue** — `MEMORY_AUTO_CONSOLIDATE=false` au départ.
- **Pas de feedback loop (erreurs user → enrichissement central)** — reporté après validation de la couche 3.
- **Pas de registry MCP par user** — reporté à palier 2.
- **Pas de memory-pack sur tous les apptainers d'un coup** — un seul (`qe`) pour prouver le pattern avant industrialisation.
