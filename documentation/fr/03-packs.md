# 3 — Le modèle des packs

Un **pack** est un agent spécialiste livré comme *machinerie* : prompts, ontologie,
mémoire, outils, et — quand il enveloppe un code réel — une déclaration de
conteneur. Il n'embarque jamais de modèle.

---

## 3.1 Packs système vs packs ajoutés

La distinction, c'est **ce que git suit**. Les packs qui suivent le commit sont
ceux dont un déploiement dispose d'origine : ils sont la machinerie de la
plateforme elle-même. Tout le reste sous `packs/` a été ajouté ensuite, soit par un
mainteneur, soit par la plateforme.

### Packs système — suivis, livrés, non éditables par l'utilisateur

| pack | rôle | conteneur | mémoire |
|---|---|---|---|
| `packs/_template/` | un **lien symbolique** vers le checkout pack-kit, où vivent désormais les sources `.tmpl` que `pack_kit.scaffold` copie. Le `_` initial le tient hors de `list_installed()` | — | — |
| `system_packs/conversation/` | **l'agent de tête** — la plateforme elle-même, filtré de la page Packs | — | aucune : ce qu'il sait, il le sait en demandant |
| `system_packs/methods/` | l'index de la bibliothèque de méthodes et ses outils de lecture ; trois d'entre eux câblés directement dans l'agent de tête | — | vide par construction tant qu'il n'y a pas de méthodes |
| `packs/remote_execution/` | les quatre verbes au-dessus de `remotemanager` ; le seul pack marqué `surface: privileged` | — (il *pilote* des conteneurs) | lit le graphe de DIAMOND, pas le sien |
| `packs/diamond_catalog/` | le catalogue des images DIAMOND — l'étagère sur laquelle les autres packs se construisent | — | son propre graphe, contient les références `oras://` |

### Packs ajoutés — ce qu'un déploiement, ou la plateforme, fait pousser

Présents dans l'arbre de travail, non suivis :

| pack | rôle | note |
|---|---|---|
| `packs/quantum_espresso/` | spécialiste du code, mémoire construite depuis `INPUT_PW.html` | 198 triplets n-aires ; digest du conteneur mesuré localement |
| `packs/hpc_infrastructure/` | spécialiste infrastructure — centres, partitions, nœuds | 895 triplets, 767 embeddings, hérité ; mode `binary` |
| `packs/paraview/` | spécialiste visualisation | |

Trois façons pour un pack d'apparaître :

```mermaid
flowchart LR
    A["Mainteneur<br/>python -m pack_kit.scaffold --web"] --> P["packs/&lt;nom&gt;/"]
    B["Page Packs<br/>« + » sur un conteneur disponible"] --> P
    C["Agent de tête<br/>add_pack_for_container(image)"] --> P
    P --> D["./learn.sh<br/>remplir la mémoire depuis les sources déclarées"]
    P --> E["agent-slapsci --validate<br/>doit sortir 0"]
```

La troisième voie est autorisée par l'**hôte**, pas par la conversation :
`PACK_KIT_MAY_BUILD_PACKS` est injecté par session depuis
`pack_install._may_install(user, settings)`. Un outil qui écrit dans un répertoire
de packs partagé ne doit pas être gouverné depuis la conversation qui l'appelle.

Ce qui sort des trois voies **tourne** ; ce qu'il **sait** reste à écrire. Le
constructeur le dit et liste ce qui manque : le vocabulaire de l'ontologie, le
premier paragraphe de `prompts/lead.md` (qui devient la description du pack
partout), et le texte `learn:` de chaque source.

---

## 3.2 Anatomie

```
packs/<nom>/
  config.yaml            LA surface utilisateur — lecture seule sur la mémoire, pas de réseau
  config_admin.yaml      la surface mainteneur — web, ingestion, purge
  sources.yaml           quoi apprendre, et l'instruction verbatim par source
  learn.sh               LIEN vers le CHECKOUT pack-kit — jamais une copie
  serve.sh               LIEN — l'UI mainteneur sur le graphe
  ontology/schema.ttl    le vocabulaire ; sa forme décide de ce qui peut être extrait
  prompts/lead.md        premier paragraphe = la description du pack partout
  prompts/curator.md     l'agent côté mainteneur
  memory/<nom>.db        le graphe — créé par learn.sh, jamais committé
  tools/                 optionnel, quand le pack embarque ses propres outils
  sandbox/               workdir de repli quand aucun workspace partagé n'est configuré
```

**Un seul fichier par pack.** Le bloc `pack:` est en tête de `config.yaml` ;
agent-slapsci ignore les clés qu'il ne connaît pas. Il n'y a pas de `pack.yaml` —
le chemin de l'ontologie, celui de la base et la description existent déjà comme
`MEMORY_ONTOLOGY`, `MEMORY_DB` et premier paragraphe du prompt du lead. Les répéter
créerait une seconde source de vérité.

```yaml
pack:
  version: "0.1.0"
  aliases: [qe, quantum-espresso, espresso, pwscf]
  admin_config: config_admin.yaml
  container:
    digest: "sha256:f523a1bb…"      # MESURÉ, le nôtre — DIAMOND ne publie que `latest`
    registry: "oras://gricad-registry…/quantum-espresso.sif"
    tag: "latest"                    # informatif seulement
    code_version: "7.5"
    ships_pseudopotentials: false    # vérifié : l'image n'en embarque aucun
```

---

## 3.3 Quatre surfaces, quatre publics

| | qui | quoi |
|---|---|---|
| `config.yaml` | **utilisateur** | lecture seule sur la mémoire, pas de réseau |
| `config_admin.yaml` | mainteneur | web, ingestion, purge — exploration et curation |
| `learn.sh` | mainteneur | ingestion en masse, déterministe |
| `python -m pack_kit.serve <pack>` | mainteneur | inspecter le graphe, arbitrer les fusions, injecter |
| la page **Packs** | les deux | les panneaux que chaque bibliothèque déclare, sous les capacités que le rôle accorde |

`use_pack` ne charge **que `config.yaml`**. La conversation d'un utilisateur ne
peut pas atteindre le scraper — structurellement, pas par politique.

### Aucune des quatre n'a besoin de cette plateforme

Trois de ces lignes sont `pack-kit`, qui est une **bibliothèque frère** et non
une partie du serveur : `learn.sh` et `serve.sh` sont des liens vers son
checkout, et `config.yaml` n'est lu que par `agent-slapsci`. Un mainteneur avec
un code, un répertoire de notes et une question a besoin de `pack-kit`, de
`agent-slapsci` et d'un checkout de `always-on-memory-slapsci` — pas de backend,
pas de frontend, pas de runner.

Deux choses qu'il rencontrera, toutes deux documentées en 07 :

- **`memory_tools.py` n'est pas empaqueté.** La roue d'always-on-memory ne livre
  que `memory_agent*`, donc le `- file:` des deux configs doit nommer un checkout
  sur disque. `pack_kit.scaffold` en cherche un au-dessus du pack et écrit ce
  qu'il trouve ; s'il n'en trouve pas, il garde une supposition et le dit.
- **Les scripts exigent un interpréteur qui importe `pack_kit` et `slapsci`.**
  Ils en cherchent un ; `PACK_KIT_PYTHON` le nomme explicitement.

La quatrième ligne — la page Packs — est la seule qui appartienne à la
plateforme, et elle compose ce que les packs et leurs bibliothèques déclarent
déjà.

---

## 3.4 Connecter un pack : `use_pack`

```mermaid
flowchart TB
    A["use_pack('qe')"] --> B{"déjà connecté ?"}
    B -->|oui| Z1["already_connected — déléguer directement"]
    B -->|non| C["registry.resolve — nom, répertoire ou alias"]
    C -->|échec| Z2["not_found — aucun registre de bundles d'agents n'existe encore"]
    C --> D{"désactivé pour cet utilisateur ?"}
    D -->|oui| Z3["disabled — le dire, répondre sans lui"]
    D -->|non| E{"pack.refusal()"}
    E -->|"déclare web/external/shell"| Z4["refused — réessayer refusera à l'identique"]
    E -->|propre| F["llm_policy.resolve<br/>utilisateur &gt; éditeur &gt; défaut du pack"]
    F --> G["compartiment = workspace/&lt;pack&gt;/"]
    G --> H["pool.attach_agent(config, workdir, surcharges LLM)"]
    H --> Z5["connected → delegate_to_&lt;pack&gt; existe désormais"]
```

### Le refus au moment de l'attachement

`FORBIDDEN_BUILTIN_GROUPS = {web, external, shell, shell_background}` — ces quatre
et pas d'autres, parce que ce sont les quatre qui **sortent du bac à sable**.
Écrire des fichiers n'en fait pas partie : `_validate_path` confine chaque outil
fichier builtin au compartiment de l'agent, et un pack qui produit un fichier que
le pack suivant lit est tout l'intérêt de ce compartiment.

La config est relue à **chaque** appel, délibérément : le danger, c'est précisément
une config qui a changé. `use_pack` est appelé par un **modèle**, sur un fichier
posé à côté d'un workspace que le même agent peut écrire — un agent agissant sur du
contenu injecté qui ajouterait `builtin: [web]` puis attacherait aurait élargi ses
propres capacités sans que personne ne décide quoi que ce soit.

L'exception écrite est `surface: privileged`, dans le fichier, visible dans un
diff. `packs/remote_execution` la déclare. **Manque connu :** `Pack.refusal()` ne
lit que `tools.builtin`, donc un pack qui sort du bac à sable par une entrée
`native:` passe inaperçu — `remote_execution` s'attacherait avec ou sans la
déclaration. La déclaration est une intention ; le mécanisme est dû.

### La délégation, et ce qu'elle doit survivre

- **L'historique d'un agent délégué est effacé avant chaque tâche**, exprès, pour
  que des travaux sans rapport ne déteignent pas l'un sur l'autre. Chaque tâche
  doit donc être autoportante : sur quoi on travaille, les choix déjà faits et par
  qui, le chemin absolu de ce qui a été produit, et ce qui a déjà été essayé.
- **slapsci n'enregistre que l'entrée utilisateur et le texte final.** Les blocs
  `tool_result` partent avec le tour — donc la réponse d'une délégation
  disparaissait et l'assistant semblait oublier en cours de conversation.
  `make_delegate_tool(caller=…)` l'écrit maintenant dans l'historique de l'appelant.
- **Les fichiers voyagent en chemins, jamais en contenus.** La sortie d'un délégué
  passe par le texte du modèle et peut revenir altérée.

### Les compartiments

`use_pack` passe `<workspace>/<pack>/` comme `workdir` de l'agent. Pas un bac à
sable privé : ce qu'un pack produit doit être lisible par celui qui l'exécutera
ensuite — le pack d'exécution distante, ou l'utilisateur. Pas la racine du
workspace non plus : un pack ne doit pas écraser la sortie d'un autre, ni les
fichiers de l'utilisateur. Sans `PACK_KIT_WORKSPACE`, le pack garde son `sandbox/`
et `use_pack` dit franchement que rien de ce qu'il écrit ne peut voyager.

---

## 3.5 Quel LLM sert un pack

`pack_kit/llm_policy.py`, une fonction, trois sources classées :

```mermaid
flowchart LR
    U["choix épinglé par l'utilisateur<br/>ollama, llama.cpp, un fournisseur payant"] -->|gagne| C["LLMChoice"]
    P["provides_llm de l'éditeur"] -->|"comble un vide"| C
    D["ce que déclare la config du pack"] -->|"dernier recours"| C
```

Le classement n'est pas une préférence. **Souveraineté :** utiliser le LLM d'un
pack signifie que structures, paramètres et résultats partent vers le service de
son éditeur, et cela ne peut pas arriver par défaut sans être dit.
**Reproductibilité :** le modèle qui a produit un résultat appartient à sa
provenance ; s'il change parce qu'un pack a été mis à jour, le résultat cesse
d'être comparable et rien ne le signale.

`LLMChoice.note` est fait pour être **montré**, pas journalisé : une substitution
que personne ne voit est une substitution que personne ne peut contester.

---

## 3.6 Le conteneur, déclaré une seule fois

```mermaid
flowchart LR
    PC["packs/&lt;nom&gt;/config.yaml<br/>container: digest, registry, tag, code_version"]
    CK["pack_kit.containers.container_for<br/>→ ContainerSpec, runtime déduit du schéma d'URL"]
    BE["sessions.py::_pack_container_spec<br/>traduit vers le schéma de docker-ctrl"]
    DC["docker-ctrl<br/>pull, vérifie le sha256, démarre l'instance"]
    PC --> CK --> BE --> DC
    DC -->|"digest mesuré"| PC
```

Il était déclaré trois fois — dans le pack, dans le `tools_config.yaml` du backend,
et dans le `sidecars.yaml` du runner, les deux derniers portant un tag `latest`
mutable là où le pack porte un digest. `sidecars.yaml` ne garde plus que les
environnements **génériques** (alpine, python, jupyterlab, une démo X11) : un
conteneur générique n'enveloppe aucun code, donc pas d'ontologie, pas de mémoire,
pas de pack.

Une conséquence qui vaut le déplacement : le digest mesuré n'était lu par personne
et devient une **vérification contre le `.sif` tiré**. Et le trajet retour se
boucle — quand un pull se termine, `sessions.py::_record_measured_digests` réécrit
le sha256 mesuré dans un pack qui n'en déclarait pas. C'est idempotent, ça n'écrase
jamais une déclaration, et c'est une écriture dans un GET pour une raison énoncée :
l'alternative était de laisser le navigateur reposter l'identité d'une image.

`container: null` n'est pas un manque. `hpc_infrastructure` sait tout des machines
nationales sans en faire tourner une. La page Packs rend exactement cette
distinction visible : **un pack lié à un conteneur se lance, les autres se
consultent.**

---

## 3.7 Panneaux — l'interface propre d'un kit, composée plutôt que réécrite

Un pack est assemblé à partir de bibliothèques, et plusieurs apportent déjà leur
interface. always-on-memory a une UI web complète sur le graphe. La réécrire dans
la SPA créerait une seconde source de vérité, et il faudrait recommencer pour
chaque bibliothèque ajoutée ensuite.

```mermaid
sequenceDiagram
    participant FE as Packs.tsx
    participant BE as platform_backend/packs/panels.py
    participant PK as pack_kit.panels
    participant PROV as fournisseur (point d'entrée)
    participant SRV as serveur always-on-memory

    FE->>BE: GET /packs/{pack}/panels
    BE->>PK: panels_for(pack_dir)
    PK->>PROV: detect(pack_dir) pour chaque fournisseur installé
    PROV-->>PK: PanelSpec{id, label, kind, capabilities}
    BE-->>FE: descripteurs + ce que CET utilisateur obtient
    FE->>BE: POST /packs/{pack}/panels/{id}/open
    BE->>BE: rôles → capacités (READ_ONLY | MAINTAINER)
    BE->>PROV: launch(pack_dir, granted, port_libre)
    BE->>SRV: sous-processus, poll /capabilities jusqu'au prêt
    BE-->>FE: url + cookie (une iframe ne peut pas poser d'en-tête)
    FE->>BE: iframe → /packs/{pack}/panels/{id}/app/…  (reverse proxy)
```

Trois responsabilités dans `platform_backend/packs/panels.py`, et pas une de plus :
**traduire un rôle en capacités** (le seul endroit qui sait qui est
l'utilisateur), **tenir le cycle de vie** (le fournisseur dit *comment*, l'hôte
décide *quand*), et **proxifier** (le panneau écoute sur la boucle locale, sans
authentification et avec un CORS ouvert — le proxy est sa porte, et il porte
l'identité, ce qui fait qu'on ne peut pas le court-circuiter).

Le vocabulaire de capacités tient en six mots — `read`, `ingest`, `curate`,
`purge`, `configure`, `optimize` — dupliqué délibérément dans
`pack_kit/panels.py` plutôt qu'importé, pour que pack-kit n'exige aucune
bibliothèque sœur. Un **jeu de capacités différent est un autre serveur**, pas le
même serveur reconfiguré : les routes sont enregistrées au démarrage, et c'est
tout l'intérêt.

**La règle à ne pas casser en modifiant `Packs.tsx` :** les onglets sont rendus
depuis les descripteurs du backend. Un kit qui arrive avec un composant inconnu
gagne son onglet sans qu'une ligne de TSX ne bouge. Les seuls onglets écrits en dur
sont ceux que la plateforme ajoute d'elle-même, et ils sont désactivés tant que le
mécanisme derrière n'est pas tranché.

`pack_kit.panels` est pour l'interface **propre à une bibliothèque**. Une page que
la plateforme sert sur ses propres routes — Méthodes — n'est pas un panneau, et la
faire passer par le point d'entrée ajouterait une indirection et rien d'autre.

---

## 3.8 La mémoire

Une mémoire par pack : un stockage SQLite plus une ontologie **non instanciée** qui
borne ce qui peut être exprimé.

### La remplir — un pipeline déterministe, pas un agent

```
fetch (Python pur) → un appel LLM sans état PAR PAGE → un add_text par page
                     le digest de l'ontologie est DANS le prompt · « SKIP » hors sujet
```

La version agent a été essayée d'abord : à qui on dit « apprends ce site », il
crawle, lit un fichier, et écrit un résumé unique de sa fabrication — **une mémoire
pour une page de 41 Ko**. Le pipeline donne un appel court par page, sans
historique : cent pages coûtent cent petits appels au lieu d'un contexte qui se
remplit et oublie.

Un pack peut fournir son propre `fetcher:`, et c'est ainsi que la détection de
changement par empreinte survit — une page qui n'a pas bougé est écartée **avant
tout appel LLM**.

### `triplet_mode` est par pack, décidé par la forme du domaine

| | `binary` | **`nary`** |
|---|---|---|
| violations de domaine (QE, même page, même modèle) | 133 / 211 | **0 / 198** |
| classes sujets | `Parameter` ×188 — une feuille portant des prédicats dont elle n'est pas le domaine | `Prescription` 118, `Assignment` 60, `Pitfall` 20 |
| nœuds pivots | 5 pour 121 triplets de prescription | **47**, dont 21 portent trois rôles ou plus |

Un pivot ressemble alors à
`['appliesToPseudoKind', 'justification', 'multiplierMax', 'multiplierMin', 'onParameter']`
— *« ecutrho vaut 8 à 12 × ecutwfc **pour un PAW**, parce que … »* — tenu dans un
seul nœud. En extraction binaire, le « pour un PAW » existait sur un autre sujet,
rattaché à rien.

`hpc_infrastructure` reste en `binary` : son ontologie est en forme d'entités
(`CPU`, `ComputeNode`, `Partition`) où les faits sont naturellement par paires.

### Écrire une ontologie

`nary_extractor` dérive ses cadres de `rdfs:domain` : une classe qui est le domaine
d'au moins une propriété devient un **pivot** que le modèle peut émettre comme
situation entière ; une classe qui n'est jamais un domaine est une **feuille**
qu'il se contente de nommer. Un seul `rdfs:domain` mal placé transforme une feuille
en cadre.

`system_packs/methods/ontology/schema.ttl` est l'endroit où deux règles cessent d'être
mémorisées : `mth:Pitfall` est `owl:disjointWith mth:Method`, donc une requête de
méthode **ne peut pas** renvoyer un échec ; et `mth:decidedBy` / `mth:rule` ont
`mth:DerivedSlot` pour domaine, pas `mth:Slot`, donc un slot fixe ne peut pas
revendiquer un propriétaire.

### Deux mesures qui ne veulent pas dire ce qu'elles ont l'air de dire

- **`dead_letters = 0` est une question, pas une réponse.** Le validateur force par
  correspondance floue au-dessus de ~85 %, donc zéro rejet peut aussi bien vouloir
  dire que l'extracteur n'a rien proposé. Par contraste, `hpc_infrastructure` a 75
  rejets sur 895 triplets — voilà à quoi ressemble un corpus qui met un schéma à
  l'épreuve.
- **Vérifier la forme, pas seulement le compte.** 211 triplets ressemblaient à un
  succès ; l'audit a montré 133 violations de domaine et 5 pivots là où on en
  attendait 121.

### `MEMORY_*` est global au processus ; les modules non

Deux packs dans un processus partageraient la configuration importée en dernier —
un agent QE répondant depuis le graphe HPC, un pack réglé en `nary` ingérant en
`binary`. Le wrapper capture sa configuration **à l'import**, ce qui est par pack
puisque agent-slapsci donne à chaque entrée `native:` son propre objet module.

Corollaire : **une fonction native est enregistrée sous son propre `__name__`.**
Deux entrées `native:` exposant `query_memory` ne coexistent pas — la seconde
écrase la première, silencieusement. C'est pourquoi `remote_execution` câble la
base de DIAMOND et pas la sienne : ce qu'il a besoin de chercher, c'est comment un
code s'invoque à l'intérieur de son conteneur, et diamond_catalog a déjà ingéré la
page qui le dit. Lu depuis le graphe plutôt que délégué, pour la même raison que
`list_known_containers` existe — **une ligne de commande passée par un modèle est
une paraphrase, et une commande paraphrasée ne tourne pas.**
</content>
