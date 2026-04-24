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
| Notebook embarqué | **JupyterLab** comme sidecar web (iframe reverse-proxy) | ✅ en place |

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

---

## État réalisé au 2026-04-22

> Cette section est maintenue à jour. Si elle diverge du plan initial ci-dessus, **c'est elle qui fait foi**.

### Bascule multi-container (sidecars) — 2026-04-22

Le Palier 1 initial prévoyait **un** container user par session. Après discussion sur les contraintes d'intégration de communautés (images communautaires BigDFT / QE / VASP figées, impossibles à reformater), on est passé à un pattern **additif** : un container "shell" persistant (notre image, stable) + des **sidecars** communautaires lancés à la demande et partageant le même `/workspace`.

Conséquences :

- **Pas de hot-swap** — l'idée de `docker stop` + `docker run` en cours de session a été écartée : elle tuait Claude Code, les sessions SSH, les MCP. Le shell container reste vivant en permanence.
- **Partage du workspace** — tous les containers (shell + N sidecars) bind-mount le même `/workspace/<user>/` de l'hôte.
- **ACLs POSIX par défaut** — appliquées par `docker-ctrl` au create de la session (`setfacl -R -m u:<host_uid>:rwx,g:<host_gid>:rwx,d:u:…,d:g:…`). Garantit que les fichiers créés par un sidecar sous un UID interne exotique (ex: `bigdft`, `jovyan`, root) restent rwx pour le shell container qui tourne sous `host_uid`. Paquet `acl` requis sur l'hôte ; log de warning si absent.
- **Deux régimes d'usage** :
  - **Sidecar interactif** : long-lived, ouvre un onglet Terminal additionnel (ex: "je veux un shell dans BigDFT pour bidouiller").
  - **Job éphémère** : `docker run --rm image cmd`, exécute une commande, retourne stdout/stderr/exit_code (ex: "juste `bigdft input.yaml` sur ces données").
- **Catalogue YAML** : `agent-runner/docker-ctrl/sidecars.yaml` liste les images autorisées. Le user ne peut pas lancer une image arbitraire — gouvernance côté plateforme. Chaque entrée porte `name`, `image`, `user_mode` (`host` = passe `-u host_uid:host_gid`, `image` = respecte le user baked), `command` (override du CMD).
- **Mode `user_mode`** : en mode `host` on essaie d'aligner les UIDs ; si l'image refuse, on peut passer le spec en mode `image` et les ACLs assurent quand même la cohérence des permissions sur le workspace.

### Panneau Workspace (Visionneuse) — 2026-04-22

Nouveau panneau frontend qui rend le `/workspace/<user>/` exploitable depuis le navigateur sans ouvrir le terminal :

- **Arbre gauche** : `react-arborist` alimenté par `docker-ctrl` via `GET /sessions/{sid}/workspace/tree` (résolution de path stricte anti-escape, cap `tree_max_depth=6` / `tree_max_entries=2000`). Bouton `↻` pour rafraîchir.
- **Smart renderer droit** : dispatch sur extension (client-side) :
  - `.xyz` / `.cif` / `.pdb` / `.sdf` / `.mol2` → **3Dmol.js** (stick + sphere, rendu WebGL léger)
  - `.csv` / `.tsv` → **TanStack Table** (tri, pagination 50/page)
  - `.html` → **iframe sandboxed** `allow-scripts` sans `allow-same-origin` (null origin, pas d'accès aux cookies de la plateforme)
  - code / texte (`.py`, `.yaml`, `.json`, `.md`, `.log`, `.sh`, …) → **Monaco Editor** lazy-loadé (`@monaco-editor/react`)
  - images (`.png`, `.jpg`, `.svg`, …) → `<img>` via `Blob URL`
  - fallback → tuile "aucun aperçu"
- **Cap de lecture** : `docker-ctrl` tronque à `file_read_max_bytes=10 Mio` et renvoie `X-File-Truncated: 1` que le frontend affiche.

**Limite connue** : 3Dmol.js ne gère pas proprement les cristaux périodiques complexes. Pour les utilisateurs matériaux (supercellules, surfaces, interfaces), `weas-react` sera ajouté en second moteur au besoin — pas prioritaire MVP.

### Terminal multi-onglets polymorphe (PTY + web) — 2026-04-22

Le panneau Terminal rend un onglet par **session vivante** dans la session utilisateur — PTY ou web, indifféremment :

- **`shell`** — PTY vers le shell container (`bash -l`).
- **Sidecar terminal** (`alpine`, `python`, `bigdft`, `qe`, …) — PTY vers le sidecar (`bash || sh` avec fallback auto).
- **Sidecar web** (`jupyterlab`, …) — `<iframe>` pointant sur le reverse-proxy `/web/{sid}/{name}/` (voir section suivante).

Côté frontend, `Terminal.tsx` utilise une union discriminée `TabTarget` (`kind: "pty" | "web"`) et dispatch vers `<PtyPane>` (xterm.js) ou `<WebPane>` (iframe sandboxée). Chaque pane est monté en permanence (`display: none` quand caché) pour préserver l'état (buffer xterm + WS d'un côté, contexte Jupyter + kernels de l'autre) ; re-fit xterm au switch.

`gateway-node` route :
- `/pty/:sessionId` (shell) ou `/pty/:sessionId/:sidecarName` (sidecar PTY) — WebSocket → `docker exec`.
- `/web/:sessionId/:sidecarName/*` (sidecar web) — HTTP + WS reverse-proxy.

Vérif systématique des labels Docker `bigdft.user_id` / `bigdft.session_id` avant tout accès, pour bloquer le cross-user même si un nom de container était devinable.

### Sidecars "web" (iframe) — 2026-04-22

Extension des sidecars à un deuxième **type**, `web`, pour les images qui servent une UI HTTP (Jupyter, TensorBoard, Streamlit, Dash, Grafana…). Premier exemple shippé : **`jupyter/scipy-notebook:latest`** avec `numpy`/`scipy`/`matplotlib`/`pandas` pré-installés.

Modèle catalogue (`sidecars.yaml`) :

```yaml
- name: jupyterlab
  display_name: "JupyterLab (scipy)"
  image: jupyter/scipy-notebook:latest
  type: web
  user_mode: image          # jovyan:1000 baked in — ACLs /workspace s'en occupent
  web_port: 8888
  web_command_template:
    - start-notebook.py
    - --ServerApp.ip=0.0.0.0
    - --ServerApp.port=8888
    - --ServerApp.token=
    - --ServerApp.password=
    - --ServerApp.base_url=/web/{session_id}/{sidecar_name}/
    - --ServerApp.disable_check_xsrf=True
    - '--ServerApp.tornado_settings={"headers":{"Content-Security-Policy":"frame-ancestors *"}}'
```

Chaîne complète :

- **docker-ctrl** capture l'IP bridge au `start()` via `container.reload()` + `NetworkSettings.Networks.bridge.IPAddress`, substitue les placeholders (`{session_id}`/`{sidecar_name}`/`{user_id}`) dans `web_command_template` (replace littéral, sans toucher aux accolades JSON), pose deux labels additionnels : `bigdft.type=web` et `bigdft.web_port=8888`. **Aucun port publié sur l'hôte** — le gateway parle au container sur son IP interne.
- **JupyterLab colle au chemin du proxy** : `base_url=/web/{sid}/{name}/` pour que toutes ses URLs générées (kernels, API, assets) tombent juste quand elles repassent par le proxy, sans stripping.
- **gateway-node** : route HTTP + WS `/web/:sid/:name/*` via `http-proxy`. Même label check que pour les PTY, plus `bigdft.type=web` requis. WebSocket upgrade géré nativement (Jupyter utilise WS pour les kernels) par `proxy.ws(...)`.
- **Pré-vérif TCP avec retry** : une image fraîchement `running` ne bind pas immédiatement son port (Jupyter met ~1–2 s). Avant chaque forward, le gateway teste le port (backoff 0/300/600/1200 ms, ~2.1 s total). Plus de 502 si l'utilisateur clique l'onglet pile au démarrage.
- **Auth iframe = bootstrap query + cookie** : le premier hit passe `?bigdft_token=<JWT>` en query ; le gateway vérifie, pose un cookie `bigdft_web_token` (`HttpOnly; SameSite=Lax; Path=/web/{sid}/{name}/`), redirige vers l'URL sans query. Les requêtes suivantes (y compris celles émises par Jupyter lui-même) portent le cookie automatiquement.
- **Passage par l'origin du frontend** : `web_proxy_url` est **relatif** (`/web/{sid}/{name}/`). Vite en dev (et le reverse-proxy unique en prod) forward `/web/*` vers le gateway. C'est indispensable : sans ça, l'iframe servie par le gateway serait cross-site avec le parent, et les navigateurs bloqueraient les cookies `SameSite=Lax` sur les requêtes subsidiaires (chrome applique strictement : cross-site iframe = pas de Lax).

Côté frontend, le composant `WebPane.tsx` est une simple iframe :

```tsx
<iframe
  src={`${webUrl}?bigdft_token=${encodeURIComponent(token)}`}
  sandbox="allow-scripts allow-forms allow-popups allow-same-origin allow-downloads"
/>
```

Le flag `allow-same-origin` est requis pour que Jupyter accède à ses propres cookies/storage/WebSocket — c'est la différence avec `HtmlFrame.tsx` (qui rend du HTML user-provided depuis le workspace, sans `allow-same-origin`).

**Note sécurité dev** : `frame-ancestors *` permet d'embarquer depuis n'importe quelle origin — OK en dev local, à resserrer en prod sur l'origin de la plateforme.

### Runtime Apptainer pour les images communautaires `.sif` — 2026-04-22

Jusqu'ici le catalogue sidecars supposait **uniquement du Docker**. Les entrées `bigdft` / `qe` étaient des placeholders Docker (images OCI imaginaires). En pratique, une partie importante des communautés matériaux (Diamond-Diadem en premier — Quantum ESPRESSO, LAMMPS, ABINIT, …) **ne publie pas de Docker images** : elles publient des `.sif` Apptainer pullables en ORAS, signés, "relocalisables et renommables", conçus pour l'HPC (pas de daemon, tourne comme l'user hôte).

Deux routes possibles :
- **A.** Tout convertir en Docker (`apptainer build --oci` ou rebake). Rejeté : on perdait la signature Diamond et il fallait re-packager à chaque release upstream — contraire au principe "respecter les briques communautaires figées".
- **B.** Ajouter Apptainer en **second runtime** à côté de Docker. Retenu.

Schéma retenu :

| Champ | Docker | Apptainer |
|---|---|---|
| `runtime` | `docker` (défaut) | `apptainer` |
| `image` | ref OCI (`alpine:latest`) | URL pullable (`oras://…`, `library://…`, `docker://…`) |
| Source de l'image | Docker registry | Cache par-user `<apptainer_images_root>/<user>/<name>.sif`, pullé paresseusement via `apptainer pull` |
| Lifecycle | container long-lived (`docker run -d`) + `docker exec` par PTY | **stateless** — chaque PTY = un `apptainer exec` neuf. Pas de process à daemoniser, pas d'`instance start` (Diamond documente l'exec direct). |
| `/workspace` partagé | bind-mount + ACL (car UIDs internes exotiques) | `--bind <ws>:/workspace` et Apptainer tourne déjà comme l'user hôte → pas d'ACL |
| `cap_drop`, quotas | appliqués au container | n/a (Apptainer n'expose pas la même surface ; isolement plus léger — cohérent avec le modèle HPC où l'user est déjà de confiance) |
| `status` dans l'UI | reflète le `docker inspect` | `"running"` tant que le handle est dans le registry (pas de process à monitorer) |
| Web (iframe reverse-proxy) | supporté | **pas** supporté pour l'instant (les images Diamond sont CLI) |

Chaîne complète :
- **`SidecarSpec`** gagne `runtime: "docker" | "apptainer"` (défaut `docker`) + `sif_sha256` optionnel (vérif best-effort).
- **`apptainer.py`** (nouveau module) : `ensure_image()` pulle via `apptainer pull --force <tmp> <url>` puis `os.replace(tmp, target)` (rename atomique, un lecteur concurrent ne voit jamais de `.sif` partiel). `run_job_apptainer()` appelle `apptainer exec --cleanenv --bind <ws>:/workspace --pwd /workspace <sif> <cmd>` et rend la même forme de résultat que le path Docker.
- **`SidecarManager.start()`** dispatch : pour apptainer, pose un handle virtuel avec `container_name = "bigdft-apptainer-<user>-<session>-<name>"` (symbolique, pas de container Docker) et `sif_path` résolu. `stop()` enlève juste le handle du registry ; les PTY en cours survivent comme processus indépendants (un Ctrl-C du user les tue, c'est OK).
- **Nouveau endpoint `GET /sessions/{sid}/sidecars/{name}/pty-spec?user_id=…`** : renvoie `{runtime, argv}`. **Docker-ctrl devient la source unique de vérité** sur "comment spawner un PTY dans ce sidecar", pour les deux runtimes.
- **`gateway-node`** : `resolveTarget` pour un sidecar fait un `fetch` vers `DOCKER_CTRL_URL` et spawn l'`argv` reçu directement avec `node-pty`. Le gateway n'a plus à connaître les runtimes. Le shell principal (`targetName === null`) garde son path dockerode direct pour rester découplé du registry sidecars.
- **Auth** : le endpoint `pty-spec` 404 si `(user_id, session_id, name)` ne correspond pas à un handle possédé — ownership enforcée dans le registry, pas besoin de JWT supplémentaire entre gateway-node et docker-ctrl (tous deux sur la machine user, localhost uniquement).

Première entrée apptainer shippée : **`qe`** → `oras://gricad-registry.univ-grenoble-alpes.fr/diamond/apptainer/apptainer-singularity-projects/quantum-espresso.sif:latest` (~plusieurs centaines de Mo, pull plusieurs minutes la première fois puis caché). Prérequis `apptainer` 1.3+ documenté dans `README.md`.

Divergence à noter pour l'UI : un sidecar apptainer est `status=running` tant qu'on ne l'arrête pas, même si aucune invocation `apptainer exec` n'est en cours — c'est la sémantique "un handle logique, des invocations éphémères". Le concept d'"onglet Terminal" côté frontend reste identique ; chaque ouverture d'onglet = un nouveau `apptainer exec` (contre un `docker exec` dans le même container de longue durée pour Docker).

### Pivot de périmètre — séparation stricte "chat central" ↔ "container user"

Le Palier 1 initial plaçait la chaîne HPC (lara_hpc → remotemanager → YAML provenance) au centre et au même niveau que le chat. Après discussion, on a découplé **proprement** les deux mondes :

| Monde | Rôle | Qui parle aux LLM | Qui soumet les calculs | Qui lit/écrit `/workspace` |
|---|---|---|---|---|
| **Chat central** (serveur) | Agent à outils — rapatrie des **données** dans le workspace de l'utilisateur (AOM, bases externes, conversions). N'exécute aucun calcul HPC. | via `slapsci-server` (`AsyncOpenAI` côté backend) | Non — il **pose** les fichiers | Écriture via tools `workspace.*` |
| **Container user** | Environnement de calcul. Claude Code + PyBigDFT + **remotemanager-mcp embarqué**. C'est ici qu'on tape "calcule H₂O atomization" et qu'on soumet sur le cluster. | Claude Code officiel (API Anthropic) — peut basculer sur slapsci plus tard | Oui — via `remotemanager-mcp` en MCP stdio local au container | Lecture/écriture complète |

**Le workspace est le pont.** Il est monté dans les deux mondes (rw pour le container, rw via tools pour le chat) et sert de médiateur persistant. Un utilisateur demande à un monde (fetch une donnée), puis travaille dans l'autre (calcule dessus). Aucun des deux n'enjambe l'autre.

### Exemple type de scénario (à viser, sous-palier 1b)

```
Utilisateur, onglet Chat : "Récupère la molécule d'eau au format xyz."
  ↓
Agent chat (backend, via slapsci-server) :
  → tool aom.query("matériaux", "où trouver H2O format xyz ?")
  → tool materials.fetch("H2O", format="xyz")
  → tool workspace.write("/workspace/<user>/structures/h2o.xyz", content)
  ↓
Réponse streaming : "J'ai déposé h2o.xyz dans structures/. 12 atomes,
  géométrie optimisée depuis Materials Project mp-XXXX."
  → YAML provenance écrit avec tool_calls[] et result_path

Utilisateur, onglet Terminal (dans le container) : "claude, calcule
  l'énergie d'atomisation de la molécule dans structures/h2o.xyz sur
  jean-zay-cpu."
  ↓
Claude Code (dans le container) :
  → lit /workspace/structures/h2o.xyz
  → génère un script PyBigDFT
  → utilise remotemanager-mcp (MCP local) pour créer la campagne
  → soumet sur jean-zay-cpu, wait, fetch results
  → écrit /workspace/runs/h2o-atom/result.yaml + YAML provenance
```

### Architecture BYOC réalisée

```
┌────────────────────────────┐
│   Serveur central           │
│  ┌──────────────────────┐  │
│  │ Frontend React (SPA)  │  │
│  │ + FastAPI             │  │
│  │   - /chat/stream SSE  │  │
│  │   - tools vers AOM,   │  │
│  │     BDD matériaux,    │  │
│  │     workspace.*       │  │
│  │ + Keycloak (mock/OIDC)│  │
│  │ + slapsci-server :8001│  │
│  └──────────────────────┘  │
└──────┬──────────────┬──────┘
       │ HTTPS        │ HTTPS (auth JWT Keycloak)
       ▼              ▼
┌─────────────┐  ┌───────────────────────────────────────────┐
│ Browser     │  │ Machine de l'utilisateur                   │
│ (xterm.js)  │  │  ┌─────────────────────────────────────┐  │
└──────┬──────┘  │  │ agent-runner (daemon local)          │  │
       │         │  │  ├── Node gateway (pty ws)           │  │
       │   ws    │  │  └── FastAPI (docker ctrl)           │  │
       └─────────┤  │                                      │  │
                 │  │ Docker Engine (local)                 │  │
                 │  │  └── container user                    │  │
                 │  │      ├── Claude Code CLI              │  │
                 │  │      ├── remotemanager-mcp (MCP stdio)│  │
                 │  │      ├── PyBigDFT / python           │  │
                 │  │      ├── /data (ro)                   │  │
                 │  │      ├── /workspace (rw) ◀──┐         │  │
                 │  │      └── /provenance (rw)   │         │  │
                 │  │                              │         │  │
                 │  │ SSH sortant → clusters HPC  │         │  │
                 │  └──────────────────────────────┼─────────┘  │
                 │                                 │            │
                 │   même répertoire ─────────────┘            │
                 │   /workspace/<user>/ (rw côté chat via      │
                 │   tools, rw direct côté container)          │
                 └────────────────────────────────────────────┘
```

Au MVP, "serveur central" et "machine utilisateur" tournent sur la même machine physique.

### Monorepo `The_big_one/`

| Composant | Rôle | Statut |
|---|---|---|
| `provenance/` | Schéma Pydantic + YAML writer partagé | ✅ en place (2 tests) |
| `platform-server/backend/` | FastAPI : auth mock/Keycloak, `/chat`, `/chat/stream` SSE, `/sessions`, `/me`, sidecars (type PTY + web) | ✅ en place (8 tests) |
| `platform-server/frontend/` | React + Vite (DM Sans/DM Mono, thème clair). Chat Markdown streaming, Terminal mixte PTY + iframe | ✅ en place |
| `agent-runner/gateway-node/` | Node + ws + node-pty + dockerode + http-proxy. PTY WS (`/pty/*` — shell : dockerode direct, sidecars : fetch `pty-spec` de docker-ctrl pour supporter plusieurs runtimes) + HTTP/WS reverse-proxy (`/web/*`) avec cookie auth + TCP probe retry | ✅ en place |
| `agent-runner/docker-ctrl/` | FastAPI + docker-py + apptainer subprocess : cycle de vie containers Docker + handles Apptainer, quotas, volumes, sidecars terminal/web, endpoint `pty-spec` | ✅ en place (39 tests) |
| `container-image/` | Dockerfile user (Ubuntu 24 + Node 20 + Python + Claude Code CLI + ASE/numpy/scipy), UID/GID alignés host | ✅ en place — **TODO : ajouter `remotemanager-mcp`** |
| `agent-runner/docker-ctrl/sidecars.yaml` | Catalogue YAML : `alpine` / `python` (Docker terminal, prod-ready), `bigdft` (Docker, placeholder), `qe` (**Apptainer** terminal, Diamond ORAS), `jupyterlab` (Docker web, `jupyter/scipy-notebook`) | ✅ en place |
| `platform-server/backend/workspace.py` | Proxy `/sessions/{sid}/workspace/{tree,file}` + `/sidecars/catalog` vers docker-ctrl, scope auth par user | ✅ en place |
| `platform-server/backend/sessions.py` | Routes `/sessions/**` + construction des URLs (`pty_ws_url`, `web_proxy_url` relatif) | ✅ en place |
| `platform-server/frontend/src/session.tsx` | SessionContext partagé (session + sidecars avec `type` et `web_proxy_url` + catalogue + workspace refresh bump) | ✅ en place |
| `platform-server/frontend/src/components/Workspace.tsx` + `renderers/` | Arbre `react-arborist` + smart renderer (3Dmol.js, Monaco lazy, TanStack Table, iframe, image) | ✅ en place |
| `platform-server/frontend/src/components/Terminal.tsx` | Onglets polymorphes : `<PtyPane>` (xterm) ou `<WebPane>` (iframe) selon `sidecar.type` | ✅ en place |
| `platform-server/frontend/src/components/WebPane.tsx` | Iframe sandbox (allow-same-origin + scripts/forms/popups/downloads), bootstrap token en query | ✅ en place |
| `platform-server/frontend/src/components/SidecarBar.tsx` | Pied de sidebar — lancer/arrêter chaque sidecar du catalogue (générique terminal/web) | ✅ en place |
| `infra/keycloak/` | docker-compose + realm export (devuser/devuser) | ✅ en place |
| `scripts/dev.sh` | Lance toute la stack en parallèle | ✅ en place |

### Chaîne LLM chat central (opérationnelle)

- **Backend sans SDK LLM** : `AsyncOpenAI(base_url="http://localhost:8001/v1")` parle à `slapsci-server` qui route vers le provider réel (actuellement `anthropic/claude-sonnet-4-6`). Hot-swap provider en éditant `server_config.yaml` + redémarrage de slapsci-server.
- **Streaming SSE** bout-en-bout : Anthropic (tokens) → slapsci-server (chunks OpenAI-style) → backend (re-émet en events `meta`/`chunk`/`done`/`error`) → frontend (parse manuel, append live à la bulle assistant, curseur clignotant).
- **Fix amont appliqué localement** : `slapsci/providers/anthropic_provider.py` utilisait un client sync dans une coroutine async, bloquant l'event loop. Passage à `AsyncAnthropic` + `async for chunk in stream:`. À pusher upstream.
- **Provenance** : chaque appel chat écrit un `ProvenanceRecord` YAML à la fin du stream (`prompt_hash`, `response_hash`, tokens in/out).

### Sécurité Docker user container

- `cap_drop=ALL`, `security_opt=["no-new-privileges"]`, `mem_limit`, `nano_cpus`.
- Pas de `docker.sock` exposé au container.
- Volumes : `/data` ro, `/workspace/<user>` rw, `/provenance/<user>` rw, `.ssh` ro optionnel.
- UIDs alignés hôte ↔ container via `--build-arg USER_UID=$(id -u)` pour le shell ; via `-u` au `docker run` ou via ACLs pour les sidecars.
- Catalogue de sidecars **explicite et whitelisté** (`sidecars.yaml`) : l'utilisateur ne peut pas lancer une image arbitraire, seulement les entrées pré-approuvées.
- Gateway-node vérifie les labels Docker `bigdft.user_id` / `bigdft.session_id` avant tout `exec` — isolation cross-user garantie même si un nom de container est devinable.

### Sous-palier 1b — prochaines étapes

**1. Chat devient un agent à outils.** Brancher un registre d'outils côté backend, passé via le champ `tools` d'OpenAI à slapsci-server (qui supporte déjà `generate_tool_call_response`). Outils à prévoir par ordre d'utilité :

| Tool | Rôle | Source sous-jacente |
|---|---|---|
| `workspace.write(path, content)` | Écrire un fichier dans `/workspace/<user>/<path>` | Filesystem local (chemin configurable côté backend) |
| `workspace.list(path)` | Lister les fichiers visibles (utile pour que l'assistant sache ce qu'il y a) | Filesystem |
| `workspace.read(path)` | Lire un fichier (attention taille — limiter) | Filesystem |
| `aom.query(ontology, question)` | Interroger AOM Matériaux / Code / Infra | `always-on-memory-slapsci` (HTTP ou MCP) |
| `materials.fetch(query, format)` | Télécharger structure depuis OPTIMADE / Materials Project / ICSD | `tools_for_agent/materials_tools/*` (ASE, pymatgen, requêtes REST) |
| `code.search(query)` | Retrouver un script validé (AOM Code) | AOM Code |

**2. `remotemanager-mcp` embarqué dans l'image container.** Ajout dans le `Dockerfile` + config MCP pour Claude Code pointant dessus. Depuis le container, l'user tape `claude` puis demande "soumets le script `/workspace/runs/h2o-atom/calc.py` sur jean-zay-cpu", et Claude Code appelle les tools MCP `create_campaign` / `run_campaign` / `fetch_campaign_results`.

**3. Panneau frontend "Workspace"** (optionnel avant provenance) : arborescence des fichiers du user, prévisualisation des `.xyz` / `.json` / `.yaml`, actions rapides.

**4. Panneau frontend "Provenance"** : liste des `*.yaml` du user, filtre par intent/status, rendu structuré.

**5. AOM en lecture dans le chat.** Brancher `always-on-memory-slapsci` comme backend des outils `aom.query` et `code.search`.

**6. Canal « serveur distant → docker-ctrl chez le user » (débloque le vrai BYOC multi-machine).**

État actuel : le backend suppose `agent_runner_url = http://127.0.0.1:9001` (`platform-server/backend/src/platform_backend/config.py:28`) et `sessions.py:143` fait un `httpx.post` local vers docker-ctrl. Tant que serveur et user tournent sur la même machine, OK. Dès que le serveur est hébergé ailleurs (cloud Paris, user à Marseille), le serveur ne peut plus déclencher un `apptainer pull` / `exec` chez le user — il tape sur son propre localhost.

À faire pour que le clic « lancer QE » depuis l'UI hébergée fasse bien tourner l'apptainer sur la machine du user :

- **Transport sortant depuis le user** — docker-ctrl (ou un wrapper mince autour) ouvre une connexion persistante **sortante** vers le serveur (WebSocket TLS / gRPC sur 443). Aucun port entrant exposé chez le user (passe pare-feu/NAT CEA sans config IT).
- **Pairing + auth mutuelle** — token OIDC Keycloak court-lived côté user, certificat serveur épinglé côté client. Session liée à un user identifié, révocable.
- **Surface d'API bornée côté user** — le composant local n'exécute pas de shell libre. Il accepte uniquement : `pull(name)`, `exec(name, pty)`, `status(name)`, `stop(name)`, `list()`, où `name` est une clé du catalogue `sidecars.yaml`. Le serveur n'envoie jamais d'argv.
- **Catalogue signé + images signées** — `sidecars.yaml` servi/signé par le serveur, images pinnées par digest (`oras://…@sha256:…`), vérification `apptainer sif verify` avant exec. Pas de `:latest`.
- **Consentement utilisateur** — prompt UI locale au premier pull d'une image inconnue (« le serveur demande le téléchargement de quantum-espresso.sif, 2.3 Go, signé par … — autoriser ? »). Kill-switch : l'user peut couper le canal à tout moment.
- **Journal local + audit** — toutes les actions reçues sont loggées localement (qui/quand/image/hash/résultat). Sert à la fois au user (transparence) et à la provenance.
- **Mode transport alternatif** (optionnel, selon contraintes IT) : si une DSI préfère, le canal peut passer au-dessus d'un mesh WireGuard/Tailscale au lieu d'un WebSocket public. Même surface d'API, même auth applicative ; la seule différence est la couche réseau.

Impact code attendu : (a) extraire un petit « local-agent » à côté de docker-ctrl (ou muter docker-ctrl lui-même en client sortant), (b) ajouter côté backend un *relais* (store de connexions + routage user→tunnel), (c) remplacer les appels `httpx.post(127.0.0.1:9001, …)` de `sessions.py` / `workspace.py` par des sends dans le tunnel du user concerné, (d) côté frontend, rien ne change (l'UI parle toujours au backend en HTTPS).

Prérequis pour que ce TODO devienne pertinent : déploiement réel multi-machine. Tant que MVP = une seule machine, repousser.

### Différences vs le plan initial

| Plan initial | Réalisé / Décidé |
|---|---|
| LLM via slapsci factory in-process dans le backend | **slapsci-server OpenAI-compatible** séparé, backend = thin client `AsyncOpenAI` |
| Interface Jupyter `%%lara` | SPA React + onglets Chat / Terminal (+ JupyterLab rendu en iframe dans un onglet Terminal) |
| Notebook embarqué (Marimo ou JupyterLite) | **JupyterLab classique** comme sidecar web (iframe reverse-proxy, même infra de sidecars, même `/workspace` partagé) |
| Chat = orchestrateur qui *soumet* les calculs via remotemanager-mcp | **Chat = agent à outils qui rapatrie des données dans `/workspace`**. C'est le container (via Claude Code + remotemanager-mcp local) qui soumet. |
| Demo H₂O atomization au Palier 1 | Reportée à sous-palier 1b (chat fetch H₂O.xyz → container calcule) |
| Auth optionnelle | Auth dès le MVP (mock JWT ↔ Keycloak, multi-user-ready) |
| Streaming "à voir plus tard" | Streaming SSE de bout en bout, avec fix amont slapsci |
| Sidecars = shell interactifs uniquement | Deux types : `terminal` (PTY) et `web` (iframe reverse-proxy). Permet d'ajouter TensorBoard, Streamlit, Dash, etc. sans changement d'infra. |
| Sidecars = exclusivement Docker | Deux **runtimes** : `docker` (registre OCI, long-lived + `docker exec`) et `apptainer` (`.sif` pullés en ORAS, stateless `apptainer exec`). Permet d'intégrer Diamond-Diadem (QE, …) sans reformater les images communautaires. |

### Vision agent BYOC + apptainers comme outils + triplet-store — 2026-04-23

Réflexion structurante sur la **suite du Palier 1** une fois la boucle chat + sidecars (Docker + Apptainer) stabilisée. Le constat de départ : le chat central actuel consomme du LLM **côté serveur** (via `slapsci-server`). Ce modèle ne passera pas à l'échelle — coût unitaire trop élevé, ressources serveur insuffisantes pour N utilisateurs concurrents. Il faut repousser une partie du raisonnement côté user, **sans sacrifier le rôle d'orienteur écosystème** que seul un chat central peut tenir (le user ne sait pas ce qui existe).

#### Architecture cible à trois couches

Chaque couche a un rôle distinct, et surtout un **coût/contexte LLM calibré** à son rôle :

| Couche | Rôle | LLM | Contexte typique | Coût |
|---|---|---|---|---|
| **1. Chat serveur = conseiller écosystème** | Orienter : "il te manque telle BDD", "regarde cet apptainer sur Diamond, voici le tuto, télécharge-le, lance-le via ton agent local". Ne calcule pas, ne soumet pas. | **Petit** (Haiku-class) | **Court** — requêtes structurées sur triplet-store | **Serveur**, bas |
| **2. Gateway / MCP registry + distribution** | Distribue les `.sif` + memory-packs selon droits Keycloak. Expose un registry MCP par user (quels tools disponibles selon ses sidecars installés). | — | — | Serveur, plumbing |
| **3. Agent user BYOC = exécuteur** | Claude Code / OpenHands dans un docker chez le user, orchestre les apptainers via MCP, soumet les calculs. | **Gros** (Sonnet/Opus), payé par le user | **Plus long** — code, debug, schémas | **User** |

Le chat serveur reste indispensable : c'est le seul point où l'on a la vue globale "qu'est-ce qui existe, qui a quoi, où aller chercher". Le faire disparaître reviendrait à demander à chaque agent user de re-découvrir l'écosystème à chaque session.

#### Rendre le chat serveur **économe en contexte** : le triplet-store

C'est la pièce centrale. Au lieu que le chat serveur charge des docs scrapées en RAG (contexte lourd, LLM gros, coûteux), on précalcule un **graphe de triplets** (apps, apptainers, capacités, URLs de téléchargement, tutos, datasets, relations d'appartenance) et on l'interroge avec un **petit LLM + NER + embeddings**.

Le pattern est **déjà éprouvé** dans `HPC_center_monitoring` (ontologie HPC Exa-AToW) :

- **Schéma TTL** (classes + relations) : `exaatow_hpc_ontology.ttl`
- **Instances en SQLite** : `memory.db`
- **Double LLM** : gros LLM (Sonnet + Ollama/gpt-oss) pour **construire** (scraping, ingestion, consolidation) ; petit LLM (Haiku) pour **consommer** (navigation web, requêtes interactives)
- **NER (`gliner_base`) + embeddings (`all-MiniLM-L6-v2`)** pour recherche sémantique dans le graphe
- Composant `always-on-memory` (depuis `tools_for_agent/`) avec double config : `config.yaml` (session de scraping) + `memory/config_tools.yaml` (navigation web)
- Le serveur web `serve_memory.py` monte le tout comme UI toujours-allumée sur un répertoire mémoire

Transposé au catalogue d'apps/apptainers : **une instance `always-on-memory`** côté serveur avec ontologie adaptée (App, Apptainer, Capability, Tutorial, Dataset, DownloadURL, …). Charge de scraping = admin périodique, pas user. Les users ne paient jamais ce coût d'ingestion.

#### Memory-pack **par apptainer** côté user

Mêmes briques, mais localisées. Chaque `.sif` est livré (ou téléchargé) avec un **memory-pack** : triplets spécifiques à l'outil (paramètres QE valides, pseudo-potentiels disponibles, erreurs connues et correctifs, recettes standards, schémas d'input). Le petit LLM **côté user** peut alors assister l'agent exécuteur avec précision, sans charger la doc complète de QE/LAMMPS/ABINIT en contexte.

Cela règle au passage les trois points de casse identifiés d'un agent sur codes scientifiques :

1. Génération d'inputs invalides → schémas triplets + few-shots curés du memory-pack
2. Interprétation d'erreurs cryptiques → table `ErrorPattern → Fix` dans le memory-pack
3. Boucles de validation (SCF non convergé…) → recettes standards indexées

#### Pattern d'intégration apptainer → agent

Les apptainers Diamond sont **CLI-first**, deux profils d'usage :

- **Calcul** (QE, LAMMPS, ABINIT, …) : `apptainer exec <sif> mpirun -np N pw.x -in input.qe` — stateless, one-shot, parseurs de sortie standardisés (ase/pymatgen disponibles).
- **Visualisation** (Ovito, VMD, …) : `apptainer run <sif> file1 file2 ...` — ouvre une UI locale ; l'agent orchestre, il ne "voit" pas.

Dans les deux cas, **wrapper MCP par apptainer** : tools typés (`qe.run_scf`, `qe.generate_input`, `qe.parse_output`, `ovito.render`, …) + schémas JSON stricts + validateurs. L'agent user parle MCP, pas shell.

#### Questions ouvertes à trancher avant implémentation

1. **Memory-pack embarqué dans le `.sif`** (immutable, versionné avec le binaire, mais chaque correctif = rebuild image) **vs téléchargé à part** par le gateway (enrichissable sans rebuild, mais désync possible memory/binary) ? Préférence initiale : **à part**, avec pin sur le SHA du `.sif`.
2. **BDD triplets centrale = union des memory-packs + ajouts écosystème** (liens Diamond, BDDs externes, tutos) **ou deux stores distincts** (écosystème vs tools) ? Préférence initiale : **une seule BDD**, avec une classe `EcosystemLink` à côté des classes `Apptainer`/`Capability`.
3. **Feedback loop** : quand un user rencontre une erreur non référencée, l'agent remonte le cas (via le gateway) pour enrichir la base centrale. Opt-in, anonymisé. À prévoir dès la conception ou reporter ?
4. Le gateway (Node+FastAPI) devient-il aussi **MCP registry** (listing des tools disponibles par user) ? Probablement oui — c'est l'endroit qui connaît déjà droits + sidecars installés.

#### Priorités d'implémentation

Pour éviter le piège "on construit tout en parallèle" :

1. **D'abord faire tourner un MCP wrapper minimal sur un apptainer existant** (`qe` déjà shippé) — prouver la boucle input → `apptainer exec` → parsing → résultat dans `/workspace`. Sans memory-pack, sans triplet-store.
2. **Ensuite** construire un memory-pack `qe` minimal (10-20 triplets à la main : pseudos, paramètres critiques, 3-4 erreurs connues) et mesurer l'impact sur la qualité des inputs générés par le petit LLM user.
3. **Ensuite seulement** instancier `always-on-memory` côté serveur pour le catalogue écosystème. À ce moment, on saura ce qui marche et ce qui ne marche pas dans un triplet-store de ce type appliqué aux apptainers.
4. **En dernier** : feedback loop + industrialisation du registry MCP.

#### Cohérence avec les décisions déjà actées

- Cohérent avec **BYOC** (décision #5) — on étend la logique du docker user au LLM user.
- Cohérent avec la **séparation "chat central = fetch, container user = compute"** (décision #7) — on ajoute une troisième face au triangle (chat central = **conseille** aussi, pas seulement fetch).
- Cohérent avec le **double runtime Docker + Apptainer** (section 2026-04-22) — le registry MCP doit savoir traiter les deux.
- Réutilise `always-on-memory-slapsci` déjà instancié ailleurs (décision architecturale : pas une nouvelle brique, une nouvelle instance).

### Perspective — type `vnc` pour les GUIs X11 (palier ultérieur)

Troisième classe d'UI pas encore supportée : les applications graphiques X11/PyQt/OpenGL (VMD, Paraview, Ovito, fenêtres matplotlib interactives). Même pattern architectural prévu — `type: vnc` dans `sidecars.yaml`, nouveau renderer `<VncPane>` (canvas noVNC sur WebSocket) — mais nécessite des **images containers cooperantes** : Xvfb + x11vnc + éventuellement un mini WM type fluxbox, baked in. Très peu d'images communautaires scientifiques embarquent ce stack aujourd'hui — donc ce n'est pas un sujet de plumbing (noVNC est mature) mais un sujet de **quelles images GUI on maintient/co-publie** avec les communautés upstream. À ré-évaluer quand un cas d'usage GUI concret apparaîtra.

