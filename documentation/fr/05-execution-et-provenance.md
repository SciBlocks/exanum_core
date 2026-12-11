# 5 — Exécution et provenance

Où tourne un calcul, comment il y arrive, et ce qui en est enregistré.

---

## 5.1 La séparation BYOC

**Serveur central = conseiller et rapatrier. Conteneur utilisateur = calculer.**
Les credentials et le calcul restent chez l'utilisateur ; le conseil reste sur le
serveur.

Cela répond aussi à la question de savoir où vit un spécialiste : *les deux*. Sa
mémoire est interrogeable côté serveur, et le même pack mémoire est monté dans le
conteneur pour l'agent local. Un pack, deux consommateurs.

Au MVP les deux moitiés tiennent sur un hôte. La séparation existe dans le code —
le backend ne touche jamais Docker ni Apptainer directement, il appelle docker-ctrl
en HTTP — donc déplacer le runner est un changement d'URL, pas une refonte.

**Asymétrie connue, et il est honnête de la dire :** l'agent de tête tourne côté
serveur, donc un `ssh` depuis `hpc_remote` voudrait la clé privée de l'utilisateur
sur le serveur, ce qui contredit la séparation. Le mode local ne marche aujourd'hui
que parce que docker-ctrl est sur le même hôte. Le vrai domicile de `hpc_remote`
est docker-ctrl, qui a déjà le `~/.ssh` de l'utilisateur **et** ses conteneurs — et
**les quatre verbes sont la couture qui permet ce déménagement sans que rien
au-dessus ne change.**

---

## 5.2 Trois endroits où un calcul peut tourner

```mermaid
flowchart TB
    subgraph LOCAL["La machine de l'utilisateur"]
        SH["conteneur shell<br/>persistant, Claude Code CLI + PyBigDFT"]
        GEN["environnements génériques<br/>alpine · python · jupyterlab"]
        PKC["conteneurs de packs<br/>QE · ParaView · …<br/>déclarés par le pack, digest vérifié"]
    end
    subgraph REMOTE["Un centre HPC"]
        SLURM["SLURM / PBS<br/>via remotemanager"]
    end
    WS[("/workspace/&lt;user&gt;<br/>bind identitaire — un chemin, des deux côtés")]
    SH --- WS
    GEN --- WS
    PKC --- WS
    WS -->|"rsync côté hôte"| SLURM
```

Deux runtimes, une API. `docker-ctrl` pilote les deux :

| | Docker | Apptainer |
|---|---|---|
| image | référence OCI, tirée d'un registre | `.sif`, tiré paresseusement en ORAS dans un cache par utilisateur |
| identité | tag ou digest | **sha256 des octets reçus, toujours mesuré** |
| utilisateur | `-u host_uid:host_gid` (`user_mode: host`) ou celui de l'image | tourne comme l'utilisateur hôte ; pas de démon, pas d'ACL |
| workspace | `-v <dir>:<dir>` bind identitaire + ACL | `--bind <dir>:<dir>` |
| durée de vie | conteneur | **`apptainer instance start`** |

### Un sidecar doit être une instance, pas une série d'`exec`

Un processus détaché lancé dans un `apptainer exec` unique meurt avec cet exec,
donc « soumettre et sonder » n'avait plus rien à sonder. `_pull_and_start` démarre
l'instance dans le même thread de fond que le pull, et l'échec de l'un ou l'autre
marque le handle `failed` — **un `.sif` tiré n'est pas encore un sidecar.**

Deux drapeaux qui ne peuvent pas partager un helper : **`apptainer instance start`
refuse `--pwd` ; `exec` l'exige.** D'où `bind_args` et `pwd_args`, deux fonctions
dans `docker_ctrl/apptainer.py`. Et un `exec` hérite du répertoire de *l'appelant*,
pas de celui de l'instance, donc omettre `--pwd` ouvre les terminaux dans le
répertoire où le serveur a été lancé.

### Le bind identitaire

```
--bind /home/alice/.dev/workspace/alice : /home/alice/.dev/workspace/alice
```

**Ne jamais monter un répertoire sous un autre nom.** Un montage renommant donne
deux noms à un même répertoire, et tout ce qui traverse la frontière doit alors
savoir lequel il tient. remotemanager est exactement ce cas : il fait `mkdir -p`
*à travers* le conteneur puis rsync vers **la même chaîne** côté hôte, parce que
rsync ne sait pas adresser un conteneur. Sous `--bind <dir>:/workspace`, la seconde
moitié écrit dans un `/workspace` hôte qui n'existe pas — et `execution.register()`
déclare le workdir de la machine en ne connaissant que le chemin HÔTE, donc un job
faisait `mkdir /home/<user>/…` *à l'intérieur* du conteneur et récoltait
« Permission denied », ce qui se lit comme un problème de droits et est un problème
de nommage. Docker utilise maintenant le bind identitaire aussi.

---

## 5.3 Les quatre verbes

`packs/remote_execution/tools/hpc_remote/hpc_remote.py` — 1 552 lignes, 18 outils,
dont **8 sont câblés** dans le pack destiné à l'utilisateur :

| outil | verbe | note |
|---|---|---|
| `hpc_check_machine` | — | la seule lecture ; **aussi câblée dans l'agent de tête** |
| `hpc_submit` | submit | renvoie un handle ; enregistre commande, uploads, machine, jobscript dans `jobs.json` |
| `hpc_status` | poll | un aller-retour ssh par job |
| `hpc_output` | poll | stdout/stderr vivants du job, **tronqués pour un modèle** |
| `hpc_fetch` | fetch | rapatrie le répertoire d'exécution, confiné à `_root` |
| `hpc_cancel` | cancel | `scancel` / `qdel` / `kill` |
| `hpc_run` | — | court, bloquant : `which pw.x`, `ls` |
| `hpc_upload` | — | mettre en place des données qu'aucun job ne possède (pseudopotentiels…) |

**Les sept les plus importants sont ceux qui ne sont pas câblés.**
`hpc_add_machine`, `hpc_remove_machine` et `hpc_list_machines` permettraient à
l'agent de déclarer une cible et d'en faire le défaut — exactement l'autorité que
détient le contrôle local/HPC. Leur absence est ce qui rend ce contrôle réel plutôt
que consultatif, et comme `hpc_list_machines` est parti aussi, l'agent **n'a aucun
nom à deviner** : un `machine=` inventé revient en
`Unknown machine 'x'. Declared machines: …`, une erreur qu'un modèle corrige seul.

Basculer le défaut en vol est sûr parce que `jobs.json` enregistre la machine **au
moment de la soumission** — un job démarré localement continue d'être sondé
localement après que l'utilisateur est passé sur un centre.

`raise_errors=False` couvre ce qu'un transport *rapporte*, pas ce qu'il rencontre
en chemin : une `OSError` venue de `transport.transfer()` arrivait à l'agent sous
forme de traceback, sur lequel il ne peut pas agir. `_push` et `_pull` renvoient le
message à la place.

---

## 5.4 Déclarer une machine

```mermaid
stateDiagram-v2
    [*] --> AucuneMachine: session fraîche
    AucuneMachine --> Declaree: un conteneur est monté — register, make_default
    Declaree --> Declaree: un autre conteneur monté — il devient le défaut
    Declaree --> AucuneMachine: sidecar ou session arrêté — unregister
    AucuneMachine --> [*]
```

`platform_backend/execution/machines.py` est la moitié hôte du contrat : un conteneur
démarre → il devient une machine et le défaut ; un conteneur s'arrête → la machine
part avec lui. Rien d'autre. Une machine ici correspond toujours à quelque chose de
réellement monté.

L'`exec_prefix` est la façon d'adresser le conteneur :

```
apptainer :  apptainer exec instance://<nom> bash -c
docker    :  docker exec <container_name> bash -c
```

`None` plutôt qu'une supposition quand le runtime est inconnu : une machine qu'on
ne sait pas adresser est pire que pas de machine — l'agent essaierait, échouerait
obscurément, et n'aurait aucun moyen de distinguer une mauvaise configuration d'un
conteneur encore en démarrage.

**Quel conteneur, quand plusieurs tournent :** le plus récemment démarré, par
`make_default=True`. C'est ce que le geste implique déjà — monter un conteneur,
c'est dire « voilà avec quoi je travaille ».

**L'agent de tête peut le voir.** `hpc_check_machine` est câblé dans
`system_packs/conversation` en lecture `native:`. Avant cela, l'agent de tête devait
attacher `remote_execution` et déléguer juste pour savoir si quoi que ce soit
pouvait tourner — il planifiait donc contre une cible qu'il ne savait pas nommer,
et ne pouvait pas dire à l'utilisateur d'en monter une puisqu'il ignorait qu'il n'y
en avait aucune. Son prompt exige maintenant l'appel avant toute planification de
calcul, et nomme **lequel des deux endroits** viser : un environnement générique
depuis l'onglet **Terminal**, le conteneur d'un code depuis l'onglet **Packs**.

**Limite connue :** `hpc_remote` lit `$HPC_REMOTE_HOME`, sinon
`~/.config/hpc_remote/`. L'état est donc **par déploiement, pas par utilisateur**.
Fixer la variable par utilisateur n'aiderait pas — l'`env:` d'un bloc `native:`
atterrit dans `os.environ` au chargement alors que `_state_dir()` la relit à chaque
appel, donc la dernière session ouverte gagnerait pour tout le monde (le piège
`MEMORY_*`). Le correctif est `_state_dir()` retombant sur
`<_root>/.hpc_remote/`, `_root` étant déjà lié par agent par le loader.

---

## 5.5 La provenance

Un YAML par tour, sous `provenance_store/<user>/<run_id>.yaml`.

```yaml
schema_version: "0.1.0"
run_id: 8ada0943-…
timestamp: 2026-08-10T09:14:22Z
user_id: devuser
session_id: sess-devuser-0001
intent: "calculer l'énergie d'atomisation de N2"
llm_calls:                      # UN PAR ALLER-RETOUR MODÈLE, pas un par tour
  - provider: anthropic
    model: claude-sonnet-5
    prompt_hash: "sha256:…"
    response_hash: "sha256:…"   # seulement sur le dernier — c'est lui qui a produit la réponse
    input_tokens: 12043
    output_tokens: 388
tool_calls:
  - name: hpc_submit
    arguments_hash: "sha256:…"
    result_hash: "sha256:…"
    duration_ms: 812
remote_executions:
  - backend: hpc_remote
    url: pack-quantum_espresso     # la machine, telle que résolue À LA SOUMISSION
    dataset_id: qe-scf-1a2b-0001   # le handle du job — le lien vers la capsule
    scheduler: null                # null = détaché sur le nœud de login, une vraie distinction
    job_id: null
    script_hash: "sha256:…"        # le JOBSCRIPT, pas la commande
```

### Un hash n'est pas un relevé

`ProvenanceRecord` nommait des octets — `prompt_hash`, `arguments_hash`,
`script_hash` — que **rien ne conservait**. `provenance/store.py` les garde
désormais, adressés par contenu sur le format de digest exact que `chat.py` écrivait
déjà (`"sha256:" + sha256(text)`), donc les enregistrements antérieurs au magasin
l'indexent toujours. Écritures atomiques, digests validés avant d'atteindre le
système de fichiers, objets en lecture seule sur disque, `verify_all` pour
l'intégrité.

Un échec du magasin perd les octets et **pas l'enregistrement** : un trou qu'on peut
trouver vaut mieux qu'un relevé qu'on n'a jamais écrit.

### Le relevé d'exécution

`remote_executions` était dans le schéma et écrit par personne : la provenance
couvrait la conversation et rien du calcul. `platform_backend/execution/runs.py` corrige
cela, avec trois règles :

- **Lire dans le registre, jamais dans la réponse de l'outil.** `hpc_submit`
  renvoie de la prose pour un modèle — un handle, un répertoire, un message
  tronqué. La parser serait l'erreur `fetch_url` un cran plus bas.
- **Les jobs d'un tour sont une différence d'ensembles sur les handles pris
  avant.** Déplacer l'instantané dans le callback de fin n'enregistre rien et a
  l'air identique.
- **`stdout_hash` reste absent** plutôt que de hacher ce que `hpc_output` a tronqué.
  Une mesure manquante est honnête ; une mesure fausse ne l'est pas. Il est rempli
  quand le répertoire d'exécution est rapatrié entier — le travail de la capsule.

### Les tokens

Chaque fournisseur attache ses compteurs à son étape `LLM_END`, et `from_step`
laissait tomber `LLM_END` en entier — donc aucun client ne pouvait voir ce qu'une
conversation avait coûté. Il y a maintenant un `EventType.USAGE` par aller-retour
modèle, portant la répartition (entrée et sortie **jamais additionnées** — prix
différents, énergie différente) et le modèle qui l'a produit, puisqu'un délégué peut
tourner sur un autre.

Deux règles qui ressemblent à des détails et n'en sont pas :

- une étape dont les `tokens` valent `None` n'émet **rien** plutôt qu'une ligne de
  zéros. Un compteur à 0 est une mesure fausse là où une mesure absente est un trou
  honnête ;
- les compteurs d'entrée d'un tour **se recouvrent largement**, parce qu'un tour
  qui utilise des outils renvoie toute la conversation à chaque itération. Ce n'est
  pas un double comptage — c'est ce qui est facturé, et ce qui a réellement été
  calculé.

---

## 5.6 D'un tour à un résultat citable

```mermaid
sequenceDiagram
    participant BE as backend
    participant HR as hpc_remote
    participant CAP as capsules.py
    participant CST as capsule_store

    BE->>HR: hpc_fetch(handle, local_dir=.capsules/<handle>, _root=workspace)
    Note over BE,HR: c'est le BACKEND qui rapatrie — « l'agent l'a peut-être<br/>rapatrié quelque part » n'est pas une clôture exploitable
    BE->>CAP: build_from_job(handle)
    CAP->>HR: _load_jobs()[handle] — uploads, rundir, script, machine, scheduler
    CAP->>CAP: découpe le répertoire rapatrié sur les uploads ENREGISTRÉS
    CAP->>CAP: container_for_machine → la déclaration du PACK, digest, version du code
    CAP->>CAP: external_references, scan $HOME, replayable = conclusion
    CAP->>CST: capsule-<id>/ manifeste + replay/ + results/ + CITATION.cff
```

Deux copies du jobscript atteignent une capsule : celle du registre, écrite à la
soumission, et celle que `hpc_fetch` a rapatriée depuis la machine. Elles devraient
concorder. **Quand ce n'est pas le cas, c'est la chose la plus importante qu'une
capsule pourrait dire à un lecteur** — donc c'est énoncé dans `notes`, pas résolu.

`CITATION.cff` est écrit pour chaque capsule. RO-Crate est la projection au moment
de la soumission, et n'est pas encore construit.
</content>
