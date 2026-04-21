# Architecture mise à jour — intégrée sur vos briques existantes

## Cartographie des composants réels

Avant de dessiner l'architecture, alignons chaque brique existante avec son rôle :

| Brique existante | Rôle dans la plateforme |
|---|---|
| **slapsci** | **Couche LLM unifiée** — proxy OpenAI-compatible, permet à tout client (Claude Code, OpenHands, agents custom) de consommer n'importe quel provider LLM |
| **always-on-memory-slapsci** | **Brique AOM de base** — mécanisme d'ingestion, consolidation et requêtage de mémoire persistante (pattern Ingest/Consolidate/Query) |
| **hpc_center_monitoring** | **AOM Infra** — instance spécialisée d'AOM qui scrape les pages HPC et construit un graphe de connaissances sur les centres de calcul |
| **tools_for_agent** | **Catalogue d'outils** — bibliothèque de tools appelables par les agents (fonctions, API) |
| **agent-slapsci** | **Orchestrateur agentique** — plateforme qui instancie et coordonne les agents, basée sur slapsci |
| **remotemanager** | **Pont HPC** — package dédié à l'exécution de fonctions Python sur des systèmes distants, avec le pattern URL/Dataset |
| **PyBigDFT** | **Interface scientifique** — collection de modules Python pour le pré- et post-traitement des fichiers BigDFT, conçue pour une approche haut niveau |
| **BigDFT** | **Moteur DFT** — programme pour réaliser des calculs de Density Functional Theory sur une large classe de systèmes |

---

## Diagramme d'architecture actualisé

```
┌──────────────────────────────────────────────────────────────────────┐
│  COUCHE 5 — INTERFACE UNIFIÉE (panneaux activables)                  │
│  ┌──────────┐ ┌──────────────┐ ┌──────────┐ ┌──────────────────┐    │
│  │   Chat   │ │  Canvas/DAG  │ │ Code/    │ │  Viz/Données     │    │
│  │  (LN)   │ │  Workflow    │ │ Notebook │ │  (filtres, plots)│    │
│  └──────────┘ └──────────────┘ └──────────┘ └──────────────────┘    │
└──────────────────────────────────────────────────────────────────────┘
                               ▲
                               │ WebSocket + events
┌──────────────────────────────────────────────────────────────────────┐
│  COUCHE 4 — ORCHESTRATION AGENTIQUE                                  │
│  ┌─────────────────────────────────────────────────────────────┐     │
│  │              agent-slapsci (orchestrateur)                   │     │
│  │  ┌──────────────┐ ┌──────────────┐ ┌──────────────────┐    │     │
│  │  │ Agent Conv.  │ │ Agent Codage │ │ Agent Multimodal │    │     │
│  │  │ (chat, Q&A)  │ │ (Claude Code │ │ (XRD, Raman,     │    │     │
│  │  │              │ │  via slapsci)│ │  spectres)       │    │     │
│  │  └──────────────┘ └──────────────┘ └──────────────────┘    │     │
│  │  ┌──────────────┐ ┌──────────────┐                          │     │
│  │  │ Agent        │ │ Agent        │                          │     │
│  │  │ AOM-Query    │ │ lara_hpc     │                          │     │
│  │  │ (interroge   │ │ (génère code │                          │     │
│  │  │  mémoires)   │ │  + YAML)     │                          │     │
│  │  └──────────────┘ └──────────────┘                          │     │
│  └─────────────────────────────────────────────────────────────┘     │
│                          │                                           │
│           ┌──────────────┴──────────────┐                            │
│           │        slapsci              │                            │
│           │  (proxy LLM unifié)         │                            │
│           │  OpenAI│Anthropic│Ollama│...│                            │
│           └─────────────────────────────┘                            │
└──────────────────────────────────────────────────────────────────────┘
                               ▲
                               │ tool calls (tools_for_agent)
┌──────────────────────────────────────────────────────────────────────┐
│  COUCHE 3 — BUS D'OUTILS (tools_for_agent + extensions)             │
│                                                                      │
│  ┌─────────┐ ┌───────────┐ ┌──────────┐ ┌─────────┐ ┌──────────┐  │
│  │aom.query│ │hpc.submit │ │data.fetch│ │viz.render│ │code.search│  │
│  │         │ │(remote-   │ │(PyBigDFT │ │(plotting)│ │(AOM Code)│  │
│  │         │ │ manager)  │ │+ BDD ext)│ │          │ │          │  │
│  └─────────┘ └───────────┘ └──────────┘ └─────────┘ └──────────┘  │
└──────────────────────────────────────────────────────────────────────┘
                               ▲
                               │
┌──────────────────────────────────────────────────────────────────────┐
│  COUCHE 2 — MÉMOIRES PERSISTANTES & JUMEAU                          │
│                                                                      │
│  ┌────────────────────┐  Instances d'always-on-memory-slapsci       │
│  │  AOM Infra          │  (hpc_center_monitoring)                    │
│  │  scraping statique  │  ontologie: noeuds, queues, modules,       │
│  │  centres HPC       │  partitions, compilateurs...                │
│  └────────────────────┘                                              │
│  ┌────────────────────┐                                              │
│  │  AOM Matériaux      │  ontologie: éléments, structures,           │
│  │  (BDD internes +   │  propriétés calculées/mesurées,              │
│  │   OPTIMADE/MP/ICSD)│  lacunes identifiées                        │
│  └────────────────────┘                                              │
│  ┌────────────────────┐                                              │
│  │  AOM Code           │  ontologie: dépôt Git, méthode physique,    │
│  │  (catalogue scripts │  type d'input, code de simulation cible,    │
│  │   lara_hpc + human) │  statut validation, hash, provenance       │
│  └────────────────────┘                                              │
│  ┌────────────────────┐                                              │
│  │  Jumeau numérique   │  état live HPC via SSH (sinfo, squeue)      │
│  │  HPC               │  → outil interrogé à la demande             │
│  └────────────────────┘                                              │
│  ┌────────────────────┐                                              │
│  │  Store de           │  YAML lara_hpc + logs agents + hash         │
│  │  provenance        │  artefacts → citable & reproductible        │
│  └────────────────────┘                                              │
└──────────────────────────────────────────────────────────────────────┘
                               ▲
                               │
┌──────────────────────────────────────────────────────────────────────┐
│  COUCHE 1 — RESSOURCES PHYSIQUES & COMPUTATIONNELLES                 │
│                                                                      │
│  ┌──────────┐ ┌──────────────┐ ┌───────────┐ ┌──────────────────┐  │
│  │ Clusters │ │  BigDFT +     │ │ BDD       │ │  Instruments     │  │
│  │ HPC      │ │  autres codes │ │ matériaux │ │  (XRD, Raman...) │  │
│  │ (SLURM)  │ │  (VASP,QE...)│ │           │ │                  │  │
│  └──────────┘ └──────────────┘ └───────────┘ └──────────────────┘  │
└──────────────────────────────────────────────────────────────────────┘
```

---

## Flux de données : deux scénarios concrets

### Scénario A — Numéricien : "Quels calculs manquent sur BaTiO₃ ? Lance-les."

```
Utilisateur (chat)
    │
    ▼
agent-slapsci (router) ──via slapsci──▶ LLM (raisonnement)
    │
    ├─▶ Agent AOM-Query
    │     └─▶ aom.query(AOM Matériaux)
    │           → "BaTiO₃ : énergie totale ✓, bandgap ✗, phonons ✗"
    │
    ├─▶ Agent lara_hpc
    │     └─▶ Génère script bandgap (remplit YAML case par case)
    │     └─▶ Génère script phonons
    │
    ├─▶ Affichage dans panneau Code (utilisateur édite/valide)
    │
    ├─▶ Agent AOM-Query
    │     └─▶ aom.query(AOM Infra) → "cluster X, partition gpu,
    │           module bigdft/1.9.2 disponible"
    │
    ├─▶ Jumeau numérique HPC
    │     └─▶ hpc.status() → "partition gpu : 12 nœuds libres"
    │
    └─▶ remotemanager
          └─▶ URL(cluster_X) + Dataset(function=bandgap_calc)
          └─▶ ds.run() → soumission SLURM
          └─▶ Provenance YAML archivée
```

### Scénario B — Expérimentateur : "Compare mes spectres Raman avec les calculs DFT récents"

```
Utilisateur (chat + upload fichier .xy)
    │
    ▼
agent-slapsci (router) ──via slapsci──▶ LLM
    │
    ├─▶ Agent Multimodal
    │     └─▶ Analyse spectre Raman uploadé
    │     └─▶ Identifie pics, phases, anomalies
    │
    ├─▶ Agent AOM-Query
    │     └─▶ aom.query(AOM Matériaux) → résultats DFT récents
    │     └─▶ aom.query(AOM Code) → "script plot_raman_comparison.py
    │           validé par [numéricien], Git hash abc123"
    │
    ├─▶ code.search(AOM Code) → récupère le script
    │
    ├─▶ viz.render(script + données expé + données DFT)
    │     └─▶ Graphique interactif dans panneau Viz
    │
    └─▶ Utilisateur : "Lisse le bruit de fond"
          └─▶ Agent Codage modifie le script → nouveau rendu
          └─▶ Script mis à jour dans AOM Code (nouvelle version)
```

---

## Points d'intégration critiques

### 1. slapsci comme socle universel

Votre abstraction LLM est le bon choix structurant. Tout passe par là :

- `agent-slapsci` l'utilise nativement
- Claude Code peut s'y connecter via son endpoint OpenAI-compatible
- OpenHands de même
- Les modèles locaux (Ollama, llama.cpp) sont accessibles sans changer le code des agents

**Implication architecturale** : slapsci doit exposer un **endpoint stable et versionné**. Ajoutez un health check et un header `X-Model-Used` pour la provenance.

---

### 2. always-on-memory-slapsci × 3 instances

Votre brique AOM de base, inspirée du pattern Google AOM (Ingest → Consolidate → Query), est instanciée trois fois avec trois ontologies distinctes :

| Instance AOM | Sources d'ingestion | Cycle de consolidation |
|---|---|---|
| AOM Infra | Scraping pages HPC | Hebdomadaire (les infos changent peu) |
| AOM Matériaux | BDD internes + OPTIMADE + résultats de calculs | À chaque nouveau résultat |
| AOM Code | Commits Git lara_hpc + scripts validés manuellement | À chaque merge validé |

**Point critique** : l'agent de consolidation de chaque AOM doit tourner via slapsci (il consomme du LLM). Assurez-vous que le coût en tokens est budgété — le pattern AOM est gourmand si le cycle est trop fréquent.

---

### 3. tools_for_agent comme registre central

Ce dépôt doit devenir le **contrat unique** entre les agents et les ressources. Chaque tool est une fonction avec :

- Un schéma d'entrée/sortie (JSON Schema)
- Un lien vers la brique sous-jacente (remotemanager, AOM, PyBigDFT...)
- Une documentation auto-générée

**Recommandation** : structurez `tools_for_agent` pour être **compatible MCP** (Model Context Protocol). Cela vous rendra interopérable avec l'écosystème émergent sans lock-in.

---

### 4. remotemanager comme exécuteur HPC

Le framework remotemanager permet de lancer automatiquement des jobs en wrappant des fonctions Python arbitraires qui sont ensuite envoyées et exécutées sur la machine distante. C'est votre avantage compétitif : le pattern `URL` + `Dataset` est déjà mature.

L'intégration avec `lara_hpc` serait :

```
lara_hpc génère une fonction Python →
  remotemanager.Dataset(function=...) →
    soumission sur URL(cluster) →
      résultats rapatriés →
        stockés dans AOM Matériaux
```

---

## Stack technique révisée (basée sur vos briques)

| Couche | Composant | Statut |
|---|---|---|
| Provider LLM | **slapsci** | ✅ Existe |
| Orchestration agents | **agent-slapsci** | ✅ Existe |
| Outils agents | **tools_for_agent** | ✅ Existe (à étendre) |
| AOM base | **always-on-memory-slapsci** | ✅ Existe |
| AOM Infra | **hpc_center_monitoring** | ✅ Existe |
| AOM Matériaux | **à instancier** depuis always-on-memory-slapsci | 🔨 À construire |
| AOM Code | **à instancier** depuis always-on-memory-slapsci | 🔨 À construire |
| Exécution HPC | **remotemanager** | ✅ Existe |
| Interface scientifique | **PyBigDFT** | ✅ Existe |
| Jumeau numérique HPC | **à construire** (SSH live → sinfo/squeue) | 🔨 À construire |
| Store provenance | **YAML lara_hpc** (à centraliser) | 🔧 À structurer |
| Bus événements | **Redis Streams** ou **NATS** | 🔨 À ajouter |
| Backend API | **FastAPI** | 🔨 À construire |
| Frontend | **Next.js** + panneaux | 🔨 À construire |
| Notebook embarqué | **Marimo** ou **JupyterLite** | 🔨 À choisir |

---

## Palier 1 révisé — Walking Skeleton (avec vos briques)

**Objectif** : un numéricien tape "Calcule l'énergie d'atomisation de H₂O sur [cluster X]", le système génère le code via lara_hpc, l'utilisateur valide, remotemanager soumet, le YAML de provenance est archivé.

**Briques mobilisées** :

1. `slapsci` (provider) → déjà prêt
2. `agent-slapsci` (orchestrateur) → déjà prêt
3. `tools_for_agent` → ajouter le tool `hpc.submit` wrappant remotemanager
4. `remotemanager` → déjà prêt
5. `lara_hpc` → déjà prêt
6. Interface minimale : un chat + un panneau code (FastAPI + page web simple)

**Ce qui n'est PAS dans le Palier 1** :

- Pas d'AOM (on hardcode les infos cluster)
- Pas de jumeau numérique
- Pas d'agent multimodal
- Pas de panneau viz élaboré

**Livrable** : une démo fonctionnelle bout-en-bout avec provenance YAML complète.

