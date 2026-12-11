# 7 — Interfaces techniques : surface HTTP, flux d'événements, configuration

Une référence pour développeur. Tout est lu dans les routeurs.

---

## 7.1 Backend — `platform_backend`, `:8000`

La SPA l'atteint par `/api/*` (proxy Vite en dev, reverse proxy en prod) ;
`apiFetch` ajoute ce préfixe lui-même.

### Identité

| méthode | chemin | note |
|---|---|---|
| GET | `/healthz` | statut + `auth_mode` |
| GET | `/auth/dev-token` | mode mock seulement |
| GET | `/me` | l'utilisateur authentifié, avec ses rôles |

Deux backends interchangeables via `AUTH_MODE`, la même variable pilotant backend
et gateway : `mock` (utilisateur unique `devuser`, JWT signés avec `MOCK_SECRET`) et
`keycloak` (OIDC PKCE, vérification JWKS, audience `bigdft-platform-spa`).

### Chat et agents

| méthode | chemin | note |
|---|---|---|
| POST | `/chat` | sans flux, sans outils — un chemin de repli |
| POST | `/chat/stream` | **le vrai** : un tour de l'agent de tête, en SSE |
| POST | `/chat/cancel` | interrompt le tour en cours ; libère aussi une approbation ou un menu en attente |
| POST | `/chat/approve` | répond à un `APPROVAL_REQUESTED` — implémenté, vanne coupée aujourd'hui |
| POST | `/chat/choose` | répond à un `CHOICE_REQUESTED` |

### Catalogue d'outils et préférences

| méthode | chemin |
|---|---|
| GET | `/tools/catalog` |
| GET / PUT | `/me/tools` |
| PUT | `/me/tools/{tool_id}/api-key` |
| DELETE | `/me/tools/{tool_id}/api-key/{env_name}` |
| GET | `/tools/apptainers/{tool_id}/status` |
| POST | `/tools/apptainers/{tool_id}/install` |

### Sessions, sidecars, workspace

| méthode | chemin | note |
|---|---|---|
| POST / DELETE | `/sessions`, `/sessions/{id}` | supprimer **déclare aussi hors service chaque machine** que la session avait déclarée |
| GET / POST | `/sessions/{id}/sidecars` | le POST accepte `{name}` ou `{name, pack}` — la forme pack transporte le digest mesuré |
| DELETE | `/sessions/{id}/sidecars/{name}` | retire la machine **après** que l'arrêt a réussi |
| POST | `/sessions/{id}/detach-terminal` | et la variante par sidecar |
| POST | `/sessions/{id}/sidecars/{name}/launch-native` | fenêtre X11 sur le bureau de l'hôte |
| POST | `/sessions/{id}/jobs` | commande unique dans un sidecar |
| GET | `/sessions/{id}/workspace/tree`, `/workspace/file` | |
| GET | `/sidecars/catalog` | les environnements **génériques** seulement |

### Packs et panneaux

| méthode | chemin | note |
|---|---|---|
| GET | `/packs` | packs installés ; le pack de tête est filtré sur la constante que le backend utilise déjà pour le charger |
| GET | `/packs/available-containers` | fusionné sur tous les packs catalogues — déclaré **avant** `/{pack_name}/…` pour que le chemin littéral gagne |
| GET | `/packs/{pack}/known-containers` | lu structurellement dans le graphe de ce pack |
| GET | `/packs/{pack}/panels` | descripteurs + ce que cet utilisateur obtient |
| POST | `/packs/{pack}/panels/{id}/open` | démarre le processus, pose le cookie de panneau |
| DELETE | `/packs/{pack}/panels/{id}` | |
| ANY | `/packs/{pack}/panels/{id}/app/{path}` | le reverse proxy — identité vérifiée à chaque requête |
| POST | `/packs/from-container`, `/packs/install` | construire ou installer un pack ; conditionné au rôle |

### Méthodes et capsules

| méthode | chemin | note |
|---|---|---|
| GET | `/methods` | listage de la bibliothèque ; les fichiers malformés sont **signalés, pas ignorés** |
| GET | `/methods/{owner}/{slug}` | le fichier **verbatim** |
| GET | `/methods/promotion/prompt` | |
| POST | `/methods/promotion/distil` | lance le distillateur sur sa propre clé de contrôleur |
| GET | `/methods/promotion/draft` | charge utile de revue : slots, étapes, problèmes, voisins, capsules candidates |
| POST | `/methods/promotion/draft/slot` | un slot corrigé, appliqué via le modèle pydantic |
| POST | `/methods/promotion/promote` | écrit dans la bibliothèque + un répertoire d'octets à côté |
| POST | `/methods/{owner}/{slug}/plan` | résout les slots ; signale ce qui n'est pas tranché et ce qui a bougé |
| POST | `/methods/{owner}/{slug}/instantiate` | rend et soumet |
| GET / POST | `/capsules` | lister / geler un job (idempotent par handle) |
| GET | `/capsules/jobs` | ce qui pourrait être gelé, avec `this_session` par entrée |
| GET | `/capsules/{id}`, `/capsules/{id}/inputs` | |
| POST | `/capsules/{id}/replay` | la recette de vérification ; compare les **résultats**, pas les codes de sortie |

---

## 7.2 Le flux SSE

`POST /chat/stream` répond en `text/event-stream`. Les trames sont
`data: {json}\n\n`.

```mermaid
sequenceDiagram
    participant C as client
    participant S as serveur
    S-->>C: {"type":"meta", session_id, model, tools_enabled, tools_skipped}
    loop le tour
        S-->>C: événements agent-slapsci, PASSE-PLAT, noms natifs
        Note over S,C: assistant_text · thinking · tool_call · tool_result ·<br/>usage · notice · approval_requested · choice_requested
    end
    S-->>C: {"type":"turn_ended", ...}
    S-->>C: {"type":"done", "run_id": "..."}
```

Deux types de trame seulement appartiennent à cette plateforme :

- **`meta`**, en premier — le rendu ignore ce qu'il ne connaît pas, et le client a
  besoin de savoir quel modèle et quels outils il a obtenus ;
- **`done`**, en dernier — le rendu clôt le tour sur `turn_ended`, mais le client a
  besoin de l'**id de provenance** pour lier l'échange à son enregistrement.

Tout ce qui est entre les deux est le protocole propre d'agent-slapsci, non
modifié. Il y avait autrefois une couche de traduction renommant `assistant_text`
→ `chunk` et `tool_call` → `tool_call_start` ; elle perdait `thinking`,
`approval_requested`, `choice_requested`, et le champ `agent` qui permet à une
délégation de s'afficher comme son propre fil.

---

## 7.3 docker-ctrl — `:9001`

| méthode | chemin |
|---|---|
| GET | `/healthz` |
| POST / DELETE | `/sessions`, `/sessions/{id}` |
| GET | `/sidecars/catalog` |
| GET / POST | `/sessions/{id}/sidecars` |
| DELETE | `/sessions/{id}/sidecars/{name}` |
| POST | `/sessions/{id}/detach-terminal`, `/sessions/{id}/sidecars/{name}/detach-terminal` |
| POST | `/sessions/{id}/sidecars/{name}/launch-native` |
| GET / POST | `/sessions/{id}/jobs` |
| GET | `/sessions/{id}/workspace/tree`, `/workspace/file` |

`POST /sessions/{id}/sidecars` accepte un champ **`spec:`** — la déclaration de
conteneur propre au pack, transportée par le backend — pour qu'un conteneur de
spécialiste n'ait jamais à être répété dans `sidecars.yaml`. Pour une image
apptainer, l'appel revient immédiatement en `status: "pulling"` ; le pull et le
`instance start` se font dans un seul thread de fond, et l'échec de l'un ou l'autre
marque le handle `failed`.

## 7.4 gateway-node — `:9000`

- `ws://…/pty/{session_id}` — le PTY du conteneur shell ;
- `ws://…/pty/{session_id}/{sidecar_name}` — celui d'un sidecar ;
- `http://…/web/{session_id}/{sidecar_name}/…` — reverse proxy vers une UI web
  conteneurisée, avec un cookie `SameSite=Lax` pour que l'iframe soit traitée comme
  same-site.

Le runtime n'est **pas encodé dans la cible** : le gateway demande à docker-ctrl
l'argv à lancer, donc un nouveau runtime s'ajoute sans toucher à ce processus.

---

## 7.5 Configuration

### Backend — préfixe `PLATFORM_`

| variable | défaut | effet |
|---|---|---|
| `AUTH_MODE` | `mock` | `mock` ou `keycloak` ; pilote backend **et** gateway |
| `PLATFORM_PACKS_ROOT` | `./packs` | où sont trouvés les packs installés |
| `PLATFORM_METHODS_ROOT` | *dérivé de packs_root* | la bibliothèque — voir la note ci-dessous |
| `PLATFORM_WORKSPACE_ROOT` | `./.dev/workspace` | doit correspondre à `RUNNER_WORKSPACE_ROOT` |
| `PLATFORM_PROVENANCE_ROOT` / `OBJECT_ROOT` / `CAPSULE_ROOT` | `./provenance_store` … | les stores |
| `PLATFORM_PREFERENCES_ROOT` / `SECRETS_ROOT` / `AUDIT_ROOT` | `./preferences_store` … | par utilisateur |
| `PLATFORM_AGENT_RUNNER_URL` | `http://127.0.0.1:9001` | où est docker-ctrl |
| `PLATFORM_GATEWAY_NODE_PUBLIC_WS` | `ws://127.0.0.1:9000` | ce que le frontend utilise pour le PTY |
| `PLATFORM_SERVER_CONFIG_PATH` | `./server_config.yaml` | quel LLM sert l'agent de tête |

> **`methods_root` dérive de `packs_root`** — `<packs_root>/../method_library`,
> littéralement l'expression que les packs utilisent via
> `METHODS_ROOT: "{here}/../../method_library"`. Toutes les autres racines sont
> écrites et lues par le backend seul, donc un défaut relatif au cwd les met
> simplement là où le backend a été lancé. Celle-ci est lue par les packs aussi :
> laissée indépendante, le backend publiait dans
> `platform-server/backend/method_library/` pendant que tous les agents lisaient
> celle de la racine du dépôt. Un `PLATFORM_METHODS_ROOT` explicite gagne toujours.
>
> Conséquence pour les tests : dériver une racine d'une autre veut dire qu'épingler
> l'une n'isole plus l'autre. Une fixture pointant `packs_root` sur le vrai dépôt
> publiait dans la vraie bibliothèque tant qu'elle n'épinglait pas les deux.

> **Une racine relative devient dépendante du cwd dès qu'on cesse d'importer.**
> `packs_root` vaut `./packs` par défaut, ce qui était sans effet tant que
> `hpc_remote` était une distribution installée. Le charger *par chemin* faisait
> retourner `None` au loader après tout `chdir` — aucune machine déclarée, aucun
> calcul enregistré, un `log.info`. Elle est maintenant résolue en absolu et mise en
> cache au premier succès, et l'échec journalise un **avertissement** nommant le
> chemin résolu et le cwd, parce que le symptôme (« aucun défaut ») ne pointe nulle
> part près de la cause.

### Runner — préfixe `RUNNER_`

| variable | défaut | effet |
|---|---|---|
| `RUNNER_WORKSPACE_ROOT` | `./.dev/workspace` | racine hôte des workspaces utilisateur |
| `RUNNER_PROVENANCE_ROOT` | `./.dev/provenance` | |
| `RUNNER_HOST_UID` / `GID` | courants | passés aux sidecars en `user_mode: host` |
| `RUNNER_ACL_ENABLED` | `true` | ACL par défaut sur `/workspace/<user>/` — Docker seulement |
| `RUNNER_SIDECARS_CATALOG` | `sidecars.yaml` packagé | environnements génériques seulement |
| `RUNNER_APPTAINER_IMAGES_ROOT` | `/srv/bigdft/apptainer-images` | `<root>/<user>/<sidecar>.sif` |
| `RUNNER_FILE_READ_MAX_BYTES` | `10485760` | plafond de l'endpoint fichier |
| `DOCKER_CTRL_URL` | `http://127.0.0.1:9001` | utilisé par gateway-node pour résoudre une cible PTY |

### Pack-kit — lues par la bibliothèque elle-même, non injectées

| variable | lue par | effet |
|---|---|---|
| `PACK_KIT_PACKS_ROOT` | `registry.packs_root()` | où vivent les packs, quand personne ne le passe |
| `PACK_KIT_PYTHON` | `learn.sh`, `serve.sh` | l'interpréteur qui les exécute |

> **Une racine dérivée de `__file__` est un pari sur l'endroit où vit le code.**
> `packs_root()` retombait sur `Path(__file__).parents[3] / "packs"` — le
> monorepo où pack-kit siégeait. Devenue bibliothèque frère, c'est le répertoire
> qui se trouve au-dessus du checkout, ou au-dessus de `site-packages` :
> `list_installed()` renvoie une liste vide, aucun pack n'est trouvé, et **rien
> ne lève**. « Il n'y a pas de packs » a exactement la forme de « aucun défaut
> défini » — une phrase vraie qui ne pointe nulle part près de sa cause. L'ordre
> est désormais : l'argument explicite, `PACK_KIT_PACKS_ROOT`, `./packs`, puis le
> cwd avec un avertissement le nommant.
>
> Les MODÈLES de pack sont passés dans le paquet pour la même raison : une donnée
> atteinte par `parents[n]` ne survit pas à une installation, et `create_pack`
> refuse de tourner plutôt que de retomber sur des chaînes gravées en Python.

> **`PACK_KIT_PYTHON` existe parce qu'un pack peut vivre loin de tout projet.**
> `learn.sh` et `serve.sh` lançaient `uv run --project <trois niveaux plus haut>`,
> qui était le monorepo et qui est maintenant le répertoire contenant le checkout
> pack-kit — dont le projet déclare `pyyaml` et rien d'autre. `_runner.sh` essaie
> `$PACK_KIT_PYTHON`, le virtualenv actif, `python3`, `<pack>/.venv`, puis un
> projet trouvé en remontant **depuis le pack**, et TESTE chaque candidat : il
> doit importer `pack_kit` *et* `slapsci`. Un `pyproject.toml` au-dessus d'un pack
> prouve que quelqu'un a un projet là, pas que son environnement fait tourner le
> pipeline. Si rien ne qualifie, les scripts le disent et n'exécutent rien.

### Pack-kit — injecté par session par le backend

| variable | source |
|---|---|
| `PACK_KIT_PACKS_ROOT` | `settings.packs_root` |
| `PACK_KIT_WORKSPACE` | `workspace_root/<user>` — active les compartiments inter-packs |
| `PACK_KIT_DISABLED_PACKS` | les packs que cet utilisateur a désactivés dans Outils |
| `PACK_KIT_MAY_BUILD_PACKS` | `pack_install._may_install(user, settings)` |
| `PACK_KIT_USER_PROVIDER` / `MODEL` / `API_URL` / `API_KEY` | le LLM épinglé par l'utilisateur |
| `PACK_KIT_ACCEPT_PACK_LLM` | si un endpoint fourni par un éditeur peut être utilisé du tout |

### Quel LLM sert l'agent de tête

`server_config.yaml`, lu par `provider_and_model()` — **la seule fonction qui lit
`provider/model`**, et par laquelle passe chaque agent que ce backend génère :

```yaml
slapsci_server:
  model: "anthropic/claude-sonnet-5"   # provider/model → parler DIRECTEMENT au fournisseur
  # model: "gpt-4o"                    # un nom nu → la route proxy compatible OpenAI
  base_url: "http://127.0.0.1:8001/v1" # utilisé seulement sur la route proxy
  api_key: "…"
```

Un slash signifie que l'agent parle directement au fournisseur, exactement comme
toutes les autres configs agent-slapsci de cet écosystème, et slapsci trouve les
credentials tout seul. Passer par slapsci-server reste possible mais n'est plus le
défaut : son chemin compatible OpenAI route vers l'API Responses, qui refuse le
`max_tokens` que slapsci envoie.

> Le distillateur a un temps codé en dur `provider="anthropic"` et passé le nom
> configuré **entier**, donc on demandait à l'API un modèle nommé
> `anthropic/claude-sonnet-5`. Le tour mourait chez le fournisseur, la réponse
> revenait vide, rien ne parsait, et l'écran de revue n'affichait ni brouillon ni
> raison. **Quel fournisseur sert un agent est une question de déploiement,
> tranchée une fois.**

---

## 7.6 Le schéma d'outil, et un piège qui a touché tous les outils

Un schéma d'outil est construit depuis la signature Python — donc
`from __future__ import annotations` faisait de **chaque paramètre une chaîne**.
Sous PEP 563 l'annotation est le *texte* `"int"`, `create_tool_from_function` la
comparait à `int`, ratait, et retombait sur son défaut `{"type": "string"}`. Le
modèle envoyait alors `"40"` pour un timeout et l'échec surgissait très loin :
`'<=' not supported between instances of 'str' and 'int'`, levé dans remotemanager.
Corrigé dans slapsci avec `get_type_hints`, plus le déballage d'`Optional[X]`.

> Si un outil se comporte mal sur le **type** d'une valeur plutôt que sur son
> contenu, imprimez son schéma avant de lire son code.

**« La signature est le schéma » ne vaut que pour les scalaires.** Les types émis
restent **plats** : un paramètre `dict` arrive au modèle en `{"type": "object"}`
sans `properties`, une `list` en tableau sans `items`. C'est pourquoi le brouillon
de méthode est une **réponse structurée** avec un `output_schema:` plutôt qu'un
appel d'outil.

**`SUPPORTS_EXPLICIT_ROOT` est lu sur le module que vous nommez : nommez donc le
sous-module.** `module: hpc_remote` importe un paquet qui réexporte toutes les
fonctions et les outils marchent — mais le drapeau vit sur `hpc_remote.hpc_remote`,
donc le loader voit `False`, ne lie aucun `_root`, et sort l'agent de l'exécution
concurrente. Rien n'échoue ; `--validate` imprime une ligne d'avertissement, et
c'est tout le signal. `packs/remote_execution` charge désormais
`file: {here}/tools/hpc_remote/hpc_remote.py`, qui nomme le fichier module et ne
peut pas nommer le paquet réexportant par accident.

---

## 7.7 Modifications portées dans les dépôts frères

Invisibles dans un diff de ce dépôt. Listées parce qu'un clone frais sans elles se
comporte différemment.

| dépôt | modification |
|---|---|
| `agent-slapsci` | `schema_to_pydantic` conserve l'imbrication (tableaux d'objets, `enum` → `Literal`, `anyOf` → `Optional`, `$ref` contre `$defs`) ; `AgentPool.attach_agent()` ; câblage retenu ; surcharges LLM sur les pools ; mémoire de délégation ; `alias` sur les outils de délégation ; `.tool-out` n'est plus un scroller plafonné ; `EventType.USAGE` ; un tour interrompu est clos dans l'historique (`_mark_interrupted`) ; **`output_schema:` lie `Agent.run()`** et pas seulement `run_as_tool` |
| `always-on-memory-slapsci` | capture de config à l'import ; `purge_source` ; déduplication de triplets ; `MEMORY_COREFERENCE` ; `run_coreference` ; **capacités** (`memory_agent/capabilities.py`, `--capabilities`, `/capabilities`, tâches de fond bornées) ; noms d'env préfixés `MEMORY_` acceptés par le serveur ; la SPA dérive sa base d'API de sa propre URL |
| `tools_for_agent` | `triplet_mode` propagé — il était silencieusement perdu |
| `slapsci` | `create_tool_from_function` résout les annotations via `get_type_hints` et déballe `Optional` |
</content>
