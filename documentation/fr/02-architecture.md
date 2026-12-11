# 2 — L'architecture réelle

Tout ce qui suit est lu dans l'arbre des sources. Les chemins sont relatifs à la
racine du dépôt.

---

## 2.1 Les trois couches, et l'unique règle de couplage

```mermaid
flowchart TB
    I["INTENTION<br/>« cet électrolyte est-il stable jusqu'à 800 K, et où je le fais tourner ? »"]

    subgraph AG["AGENTS — éphémère : le tour, la délégation, le raisonnement"]
        HEAD["agent de tête<br/>system_packs/conversation"]
        SPEC["packs spécialistes<br/>connectés au fil de la conversation"]
        HEAD <-->|"delegate_to_*"| SPEC
    end

    subgraph EX["EXÉCUTION — ennuyeux et robuste"]
        AP["Apptainer / Docker en local"]
        RM["remotemanager → SLURM/PBS"]
    end

    subgraph MP["MÉMOIRE &amp; PREUVE — durable et corrigeable"]
        MEM["une mémoire ontologique par pack"]
        PROV["provenance + magasin d'objets"]
        CAPS["capsules, méthodes"]
    end

    I --> AG
    AG -->|"les quatre verbes"| EX
    AG -->|"écrit / relit"| MP
    EX --> MP
```

**La règle de couplage.** La couche agent ne parle jamais à SLURM. Elle parle à
quatre verbes — `submit`, `poll`, `fetch`, `cancel` — implémentés aujourd'hui par
`packs/remote_execution/tools/hpc_remote/hpc_remote.py` au-dessus de
`remotemanager`.

**Ce qui passe par le graphe, et ce qui n'y passe pas.** Un triplestore n'est pas
un bus de messages : pas de transactionnalité utile, pas de notification, pas de
contre-pression. Des agents qui se coordonnent par polling SPARQL, c'est une
tempête en N².

| par le graphe | appel direct |
|---|---|
| ce qui survit à la session : méthodes, résultats, provenance, décisions justifiées, corrections humaines | le flot de contrôle d'un tour : qui appelle qui, avec quel prompt |

---

## 2.2 Carte des processus

```mermaid
flowchart LR
    subgraph BROWSER["Navigateur"]
        SPA["SPA React + Vite<br/>:5173"]
    end

    subgraph CENTRAL["Serveur central — conseiller, composer, enregistrer"]
        BE["platform_backend<br/>FastAPI :8000"]
        PAN["processus panneaux<br/>always-on-memory, loopback, port éphémère"]
        BE -->|"lance + reverse proxy"| PAN
    end

    subgraph USERSIDE["Machine utilisateur — BYOC : calcul et credentials"]
        GW["gateway-node<br/>Node + ws + node-pty :9000"]
        DC["docker-ctrl<br/>FastAPI + docker-py :9001"]
        SH["conteneur shell"]
        SC["sidecars : alpine, python, jupyterlab,<br/>conteneurs de packs — QE, ParaView…"]
        WS[("/workspace/&lt;user&gt;<br/>bind identitaire, partagé par tous")]
        DC --> SH
        DC --> SC
        SH --- WS
        SC --- WS
    end

    LLM["Fournisseurs LLM<br/>anthropic / openai / ollama / cea_mistral<br/>ou slapsci-server :8001"]

    SPA -->|"HTTPS /api/*"| BE
    SPA -->|"WebSocket PTY /pty/*"| GW
    SPA -->|"iframe /web/*"| GW
    BE -->|"REST"| DC
    GW -->|"résout la cible PTY"| DC
    BE -->|"tours d'agent"| LLM
    BE -.->|"lit jobs.json, machines.yaml"| DC
```

Au MVP, « serveur central » et « machine utilisateur » sont le même hôte. La
séparation est dans le code, pas encore dans le déploiement.

| processus | source | port | rôle |
|---|---|---|---|
| frontend | `platform-server/frontend/` | 5173 (dev) | la SPA : Chat, Packs, Méthodes, Terminal, Workspace |
| backend | `platform-server/backend/src/platform_backend/` | 8000 | auth, chat/agents, packs, méthodes, capsules, provenance, proxy des panneaux |
| gateway-node | `agent-runner/gateway-node/src/server.ts` | 9000 | PTY sur WebSocket, reverse proxy `/web/*` pour les UI conteneurisées |
| docker-ctrl | `agent-runner/docker-ctrl/src/docker_ctrl/` | 9001 | sessions, sidecars, images, API workspace — Docker **et** Apptainer |
| panneaux | lancés par `platform_backend/packs/panels.py` | éphémère, loopback | un serveur always-on-memory par (utilisateur, pack, panneau), borné par capacités |
| slapsci-server | dépôt frère, optionnel | 8001 | proxy LLM compatible OpenAI, seulement pour les déploiements qui le veulent |

Tout se lance avec `./scripts/dev.sh` — jamais un `uv sync` nu ; voir §2.8.

---

## 2.3 Carte du dépôt

```
platform-server/
  backend/src/platform_backend/    le serveur central
  frontend/src/                    la SPA
agent-runner/
  docker-ctrl/                     cycle de vie des conteneurs, deux runtimes
  gateway-node/                    PTY + proxy web
packs/                             les packs eux-mêmes (voir 03-packs.md).
                                   `_template/` est un LIEN vers pack-kit
tests/                             ce que CE dépôt livre : le contenu des packs
methods/src/methods/               le FORMAT de méthode — son propre paquet
method_library/                    la BIBLIOTHÈQUE — les fichiers de méthode
provenance/src/provenance/         schéma d'enregistrement, magasin d'objets,
                                   capsule, replay
ontologies/                        schémas centraux, non instanciés
container-image/                   le conteneur « shell » de l'utilisateur
infra/                             compose Keycloak, compose de dev
verified_information_apptainer/    faits mesurés, utilisés comme fixtures de test
```

Dépôts frères, tous en installation éditable, tous requis :

| dépôt | ce qu'ExaNum en utilise |
|---|---|
| `agent-slapsci` | couche agent/pool/session : `SessionController`, `AgentPool.attach_agent`, protocole d'événements, rendu du transcript, `--validate` |
| `slapsci` | abstraction des fournisseurs, `ConversationHistory`, `create_tool_from_function` |
| `always-on-memory-slapsci` | la mémoire ontologique : ingest / consolidate / query, l'UI graphe, les capacités |
| `tools_for_agent` | suites d'outils de domaine (matériaux, scrapers HPC) |
| `remotemanager` | transports, `URL`, génération de scripts HPC |
| `Triplet_extractor_slapsci`, `Nary_extractor_slapsci` | les deux modes d'extraction derrière `triplet_mode` |
| `pack-kit` | **toute la machinerie des packs** — registre, scaffold, pipeline d'apprentissage, UI mainteneur, contrat de panneaux, politique LLM, `use_pack` |

`pack-kit` était un répertoire de ce dépôt avant de devenir un frère à part
entière. La raison est celle sur laquelle le modèle des packs est bâti : la
machinerie voyage, et exiger un backend FastAPI installé pour remplir un graphe
de connaissances rendait un pack immaintenable ailleurs. Rien n'a changé côté
plateforme — le backend importe `pack_kit` dans six modules comme avant — mais
un mainteneur avec un code et un répertoire de notes installe désormais une
bibliothèque au lieu d'une pile.

---

## 2.4 Comment une session est composée

L'agent de tête est **un pack comme les autres** — `system_packs/conversation/` —
versionné, éditable, et vérifiable par `agent-slapsci --validate`. Le backend
compose une session à partir de trois couches, de la plus générale à la plus
spécifique (`platform_backend/conversation/agent_session.py::build_agent_config`) :

```mermaid
flowchart TB
    L1["1 — LE PACK<br/>system_packs/conversation/config.yaml<br/>prompt, outils builtin, options, pool"]
    L2["2 — LE CATALOGUE<br/>tools_config.yaml filtré par rôle<br/>+ préférences et clés API de cet utilisateur"]
    L3["3 — LE DÉPLOIEMENT<br/>server_config.yaml → provider/model<br/>+ chemins de session : workspace, racine des packs"]
    OUT["preferences_store/&lt;user&gt;/agent/agent.yaml<br/>une vraie config agent-slapsci sur disque"]
    L1 --> OUT
    L2 --> OUT
    L3 --> OUT
    OUT --> CTRL["ControllerManager.open → SessionController<br/>clé « &lt;user&gt;:&lt;session&gt; »"]
```

Trois règles en découlent, et chacune a été payée :

- **Les noms d'outils doivent être uniques.** L'entrée `workspace.coding` du
  catalogue expose `read_file`, `write_file`, `search_files` — exactement les noms
  des groupes builtin `files` et `search` d'agent-slapsci, et un fournisseur refuse
  tout l'appel avec *« Tool names must be unique »*. Le builtin gagne ; la fonction
  du catalogue est écartée et signalée au client dans `tools_skipped`.
- **Les alias d'outils par utilisateur ont disparu.** Une entrée de catalogue avec
  `expose_as` ne peut pas s'exprimer dans un bloc `native:`. Ces entrées sont
  écartées, avec la raison — les packs les remplacent, puisqu'une mémoire atteinte
  par `delegate_to_hpc_infrastructure` porte déjà son nom.
- **`{here}` est résolu contre le répertoire du pack** avant que la config générée
  ne soit écrite ailleurs.

Un **pool d'un seul**, délibérément : `use_pack` appelle
`AgentPool.attach_agent()`, et un `Agent` nu n'a pas cette méthode. L'agent de tête
démarre seul et se donne de la compagnie.

---

## 2.5 La vie d'un tour

```mermaid
sequenceDiagram
    participant U as Navigateur
    participant BE as backend /chat/stream
    participant SC as SessionController
    participant AG as agent de tête
    participant PK as pack_kit.tools
    participant SP as pack spécialiste
    participant HR as hpc_remote
    participant PV as provenance

    U->>BE: POST /chat/stream {session_id, message}
    BE->>BE: catalogue, prefs, secrets → agent.yaml
    BE->>PV: known_handles() — instantané AVANT le tour
    BE->>SC: send(message) dans pool_context(runner)
    SC->>AG: exécute le tour
    AG->>PK: use_pack("quantum_espresso")
    PK->>PK: résolution, refusal(), llm_policy, compartiment
    PK->>SC: pool.attach_agent(...) → delegate_to_quantum_espresso
    AG->>SP: tâche déléguée (autoportante — historique effacé)
    SP-->>AG: réponse + CHEMIN absolu de ce qui a été écrit
    AG->>HR: hpc_submit(...)
    HR-->>AG: handle, répertoire d'exécution
    SC-->>BE: événements : assistant_text, tool_call, tool_result, usage, turn_ended
    BE-->>U: trames SSE, passe-plat, noms natifs
    BE->>PV: records_for_new_jobs(before) + ToolCall/LLMCall + magasin d'objets
    BE-->>U: {"type":"done","run_id":"..."}
```

Les points faciles à rater et qui portent tout :

- **`pool_context` doit être actif quand `send()` crée sa tâche.** asyncio copie le
  contexte à la création de la tâche, donc le lien survit à la sortie du bloc. Sans
  ça, `use_pack` ne trouve pas son pool.
- **Les événements voyagent bruts.** Pas de couche de traduction :
  `public/transcript/` est copié verbatim depuis `agent_slapsci/gui/transcript`, et
  la GUI bureau rend depuis la même source. Renommer ici forkerait un actif partagé
  pour le détraduire.
- **Stop est un appel serveur.** `POST /chat/cancel` → `controller.cancel()`.
  Annuler le `fetch` ne fait que couper le lecteur SSE ; le tour est une
  `asyncio.Task` sur le contrôleur et continuerait à dépenser des tokens. Annuler
  libère aussi une approbation ou un menu en attente, et un tour interrompu est
  **clos dans l'historique du modèle**, pour que les rôles continuent d'alterner et
  que l'agent sache quels outils ont déjà tourné.
- **Les jobs d'un tour sont une différence d'ensembles** sur les handles pris avant
  qu'il commence — pas d'horodatage, pas d'appariement par nom.

---

## 2.6 Où un calcul devient possible

La liste des cibles d'exécution est écrite par l'**hôte**, au moment du montage
(`platform_backend/execution/machines.py`). `hpc_add_machine` est délibérément absent de
`packs/remote_execution`, donc si l'hôte n'écrit pas `machines.yaml`, personne ne
l'écrit — et l'agent répond correctement « aucun défaut n'est défini ».

```mermaid
sequenceDiagram
    participant UI as onglet Packs / Terminal
    participant BE as backend /sessions/{id}/sidecars
    participant DC as docker-ctrl
    participant EX as platform_backend.execution.machines
    participant HR as hpc_remote

    UI->>BE: POST {name, pack?}
    BE->>BE: pack_kit.containers.container_for(pack) → spec + digest mesuré
    BE->>DC: POST /sessions/{id}/sidecars {spec}
    DC-->>BE: handle (statut « pulling » pour apptainer)
    BE->>EX: register(entry, workspace_root/user)
    EX->>HR: hpc_add_machine(nom, exec_prefix, workdir, make_default=True)
    Note over EX,HR: exec_prefix = « apptainer exec instance://X bash -c »<br/>ou « docker exec NOM bash -c »
    UI->>BE: GET /sidecars (poll) → « running », sif_sha256 mesuré
    BE->>BE: record_measured_digest écrit dans le pack
```

L'enregistrement se fait sur le **POST**, pas sur le poll de listage : rien ne
garantit qu'un poll a eu lieu avant le tour suivant. Un sidecar apptainer est
encore en `pulling` à ce moment et n'a pas d'instance vivante, mais le *nom* de son
instance est déjà fixé — la déclaration est donc juste, et une commande envoyée
trop tôt échoue honnêtement.

---

## 2.7 Les stores

Chaque store est un répertoire de fichiers plats. Il n'y a pas de base de données
dans le backend.

| store | défaut | par utilisateur | contenu |
|---|---|---|---|
| `provenance_store/` | `./provenance_store` | oui | un YAML par tour : intention, appels LLM avec tokens, appels d'outils, exécutions distantes |
| `object_store/` | `./object_store` | oui | les **octets** que les digests nomment — prompts, réponses, args/résultats d'outils, jobscripts |
| `capsule_store/` | `./capsule_store` | oui | un répertoire par calcul gelé : manifeste, `replay/`, `results/`, `CITATION.cff` |
| `method_library/` | `<packs_root>/../method_library` | **non** | les méthodes ; le partage est le but, l'id `owner/name` les distingue |
| `preferences_store/` | `./preferences_store` | oui | outils/fonctions activés, `agent.yaml` et `distiller.yaml` générés |
| `secrets_store/` | `./secrets_store` | oui | clés API, mode 0600, jamais reservies en clair |
| `audit_store/` | `./audit_store` | oui | trace append-only des activations d'outils |
| workspace | `./.dev/workspace/<user>` | oui | **le terrain neutre** — monté dans chaque conteneur à son propre chemin |
| packs | `./packs` | non | les packs installés |

`methods_root` **dérive de `packs_root`** au lieu d'avoir son propre défaut : les
packs lisent aussi la bibliothèque, via
`METHODS_ROOT: "{here}/../../method_library"`. Laissés indépendants et relatifs, le
backend publiait dans `platform-server/backend/method_library/` pendant que tous
les agents lisaient celle de la racine — deux bibliothèques, et `find_method` ne
voyait pas ce que l'écran de revue venait d'écrire.

---

## 2.8 Le lancer

```bash
./scripts/dev-install.sh     # TOUJOURS ça, jamais un `uv sync` nu
./scripts/dev.sh             # :5173 front, :8000 back, :9000/:9001 runner
```

`uv sync` seul casse l'environnement. Quatre paquets l_sim sont installés avec
`--no-deps` et un sync ordinaire les enlève ; le backend échoue alors sur
`ModuleNotFoundError: agent_slapsci`. Raison du `--no-deps` :
`agent-slapsci`, `always-on-memory` et les extracteurs épinglent `slapsci` à une
**URL git** dans leur propre `pyproject.toml`, et uv lit aussi les sources des
dépendances de chemin — les déclarer normalement échoue sur
`conflicting URLs for package slapsci`.

### Suite de vérification

```bash
uv run python -m pytest -q                                    # 455 ici, tous passent
(cd ../agent-slapsci && uv run python -m pytest -q)            # ~421 là-bas
(cd platform-server/frontend && npx tsc --noEmit)
uv run agent-slapsci --validate -c packs/<nom>/config.yaml     # doit sortir 0
uv run python -m methods method_library/ --packs-root packs    # les fichiers de méthode
uv run python -m provenance.replay <capsule>                   # $HOME vide
```

Les tests mockent **le contrôleur**, pas le LLM (`tests/_fake_agent.py`) : ce qui
mérite d'être testé ici, c'est le pont, pas slapsci.

---

## 2.9 Invariants transverses

Ils valent d'un composant à l'autre, et en casser un produit une panne loin de sa
cause.

**Ne jamais monter un répertoire sous un autre nom.** docker-ctrl monte le
workspace à son propre chemin (`--bind <dir>:<dir>`). Un montage renommant donne
deux noms à un même répertoire, et tout ce qui traverse la frontière du conteneur
doit alors savoir lequel il tient — remotemanager fait `mkdir -p` *à travers* le
conteneur puis rsync vers **la même chaîne** côté hôte, parce que rsync ne sait pas
adresser un conteneur.

**Un `✅` veut dire que l'outil est revenu.** Les outils signalent l'échec en texte
ordinaire (`[ERROR]`, `[DENIED]`, `[SECURITY]`) et sortent 0 quand même. Mesurer
l'effet, pas le code de sortie.

**Les outils destinés aux agents ne sont pas des API de pipeline.** `fetch_url`
déborde au-delà de ~30 000 caractères et renvoie un aperçu plus un chemin. Tout ce
qui le consomme par programme doit descendre d'un cran
(`pack_kit.learn._fetch_text`, `hpc_remote._load_jobs`).

**Une capacité qui ne fait que cacher un bouton est décorative.** Les panneaux sont
bornés **à l'enregistrement des routes** : un serveur de mémoire en lecture seule
n'a pas de `/clear` à appeler.

**Une contrainte déclarée qui n'est jamais passée à l'appel est décorative aussi.**
`output_schema:` ne liait que le chemin de délégation ; `Agent.run()` envoyait les
tours sans, donc le distillateur répondait par un document YAML de son invention.
Corrigé en amont dans agent-slapsci.

**La machinerie appartient à sa propre session.** Le geste de capitalisation tourne
sur sa propre clé de contrôleur (`<session>:capitalise`), alimentée par la session
reconstruite depuis la provenance — pas injectée dans la conversation de
l'utilisateur, où elle se lirait comme un mur de directives qu'il semblerait avoir
tapées, et serait renvoyée au modèle à chaque tour suivant.
</content>
