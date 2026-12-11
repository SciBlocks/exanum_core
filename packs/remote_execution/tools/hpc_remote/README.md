# hpc_remote — piloter un HPC depuis un agent LLM

Outils `native` (convention `howtoaddtools.md`) construits sur `remotemanager`.
L'agent manipule deux concepts seulement :

- une **machine** : un profil de connexion nommé, enregistré une fois pour toutes ;
- un **job** : une unité de travail identifiée par un *handle*, qu'elle tourne
  via `sbatch` ou en tâche de fond sur la frontale — les mêmes outils la suivent
  dans les deux cas.

Aucun objet Python n'est manipulé par le modèle : tout passe par des noms et des
handles, ce qui rend les appels reproductibles d'un tour de conversation à l'autre.

---

## Installation

Rien à installer : ces outils **font partie du pack** qui les déclare. Ils
vivent dans `packs/remote_execution/tools/hpc_remote/` et sont chargés depuis là
par leurs deux consommateurs — le pack par `file:` dans son `config.yaml`, et
`platform_backend.execution.machines` par chemin, puisque c'est lui qui écrit
`machines.yaml` au montage d'un conteneur.

Seule dépendance réelle : `remotemanager`, la bibliothèque sur laquelle ces
outils sont bâtis.

Prérequis côté poste : `ssh <machine>` doit fonctionner **sans mot de passe**
(clé ssh ou `ssh-agent`), et `rsync` doit être installé localement.

---

## Exposition à l'agent

```yaml
# config_tools.yaml du projet agent
tools:
  native:
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_add_machine
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_list_machines
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_check_machine
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_run
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_upload
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_download
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_list_files
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_read_file
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_write_file
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_submit
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_run_python
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_status
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_output
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_wait
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_cancel
    - file: "{here}/tools_for_agent/hpc_remote/hpc_remote.py"
      function: hpc_fetch
```

`hpc_remove_machine` et `hpc_forget_job` existent aussi ; ne les exposez que si
vous voulez que l'agent puisse nettoyer son propre registre.

---

## Les outils

| Outil | Rôle |
|---|---|
| `hpc_add_machine` | déclarer une machine (host, workdir, scheduler, template) |
| `hpc_list_machines` | lister les machines connues |
| `hpc_check_machine` | vérifier la connexion, voir user/host/home/schedulers dispo |
| `hpc_run` | commande courte, bloquante, retour immédiat de stdout/stderr |
| `hpc_upload` / `hpc_download` | transfert de fichiers et répertoires (rsync) |
| `hpc_list_files` | `ls -lh` distant, avec glob optionnel |
| `hpc_read_file` / `hpc_write_file` | lire/écrire un fichier texte distant sans transfert |
| `hpc_submit` | lancer un vrai calcul → renvoie un **handle** |
| `hpc_run_python` | idem à partir de code Python |
| `hpc_status` | état d'un job ou de tous les jobs |
| `hpc_output` | la sortie live du job (le « tty ») |
| `hpc_wait` | bloquer jusqu'à la fin, puis renvoyer l'état + la sortie |
| `hpc_cancel` | `scancel`/`qdel`, ou `kill` pour un job de fond |
| `hpc_fetch` | rapatrier tout le répertoire de run |

---

## Parcours type

```python
hpc_add_machine("jeanzay", host="jean-zay.idris.fr", user="abc123",
                workdir="$WORK", submitter="sbatch", modules=["python/3.11"])
hpc_check_machine()

hpc_upload(["run/input.inp", "run/data"], "campagne1")

h = hpc_submit("srun ./solver input.inp",
               name="solver", time_limit="02:00:00",
               nodes=2, ntasks=64, partition="cpu_p1", account="abc@cpu",
               upload=["run/input.inp"])
# -> handle : jeanzay-solver-20260807-101500

hpc_status()                      # PENDING / RUNNING / DONE / FAILED (exit N)
hpc_output(h)                     # les dernières lignes de stdout et stderr
hpc_fetch(h, "resultats/solver")  # tout redescend en local
```

Le handle est persistant : l'agent peut relancer `hpc_status` dans une
conversation ultérieure, ou depuis un autre processus.

---

## Ce qui rend l'exécution homogène

Chaque job reçoit son propre répertoire distant
`<workdir>/agent_jobs/<handle>/` contenant :

```
job.sh        le script réellement soumis (inspectable en cas de doute)
pid           pid du process (job de fond)
jobid         identifiant scheduler (job batch)
started       timestamp de démarrage
stdout.log    sortie standard, en écriture continue
stderr.log    sortie d'erreur
exit_code     code de retour, écrit à la toute fin
finished      timestamp de fin
```

Le script redirige lui-même stdout/stderr dans ce répertoire, au lieu de laisser
le scheduler choisir (`slurm-%j.out` et ses équivalents). Conséquence :
`hpc_output` et `hpc_status` fonctionnent identiquement pour un job batch et un
job de fond, et l'état d'un job se lit en un seul aller-retour ssh — même pour
plusieurs jobs à la fois.

La commande de l'utilisateur tourne dans un sous-shell `( … )`, de sorte qu'un
`exit N` final ne court-circuite pas l'écriture de `exit_code`.

### États renvoyés

`PENDING` · `RUNNING` · `DONE` · `FAILED (exit N)` · `CANCELLED` ·
`INTERRUPTED` (démarré, plus de process, pas de code de retour : nœud tombé,
walltime dépassé, OOM) · `GONE` (répertoire de run disparu).

---

## Sécurité et robustesse

- **Pas d'injection de quotes.** Tout part en `printf %s <base64> | base64 -d | bash`.
  Le payload sur le fil ne contient ni `'` ni `"`, donc aucune chaîne utilisateur
  ne peut s'échapper du `ssh '...'` construit par `URL.cmd`. Les commandes ne
  sont jamais ré-échappées ni réinterprétées côté Python.
- **Erreurs rendues, pas levées.** Les outils renvoient un message d'erreur
  exploitable plutôt qu'une traceback : un agent sait agir sur la première.
- **Sorties bornées.** Chaque outil coupe à `max_chars` (4000 par défaut) en
  gardant début et fin — une erreur se trouve presque toujours à l'un des deux bouts.
- **Sandbox locale.** Les outils qui résolvent des chemins locaux acceptent un
  `_root` keyword-only injecté par l'hôte (`SUPPORTS_EXPLICIT_ROOT = True`) :
  les écritures locales (téléchargements) y sont confinées, les lectures y sont
  résolues sans y être confinées.
- **Pas de suppression distante.** Aucun outil ne supprime de fichier distant ;
  `hpc_forget_job` n'oublie qu'une entrée du registre local. Un `rm` reste
  possible via `hpc_run`, donc explicite et visible dans la trace.

---

## État persistant

Dans `$HPC_REMOTE_HOME`, sinon `~/.config/hpc_remote/` :

- `machines.yaml` — les profils de connexion et la machine par défaut ;
- `jobs.json` — le registre des jobs (machine, rundir, jobid, commande).

Aucun secret n'y est stocké : l'authentification reste celle de votre `ssh`.

---

## Machines à template

Pour un centre dont le jobscript ne se réduit pas à quelques directives, on
fournit un template `remotemanager` (syntaxe `Script`, placeholders `#nom#`) :

```python
template = """#!/bin/bash
#SBATCH --job-name=#name#
#SBATCH --ntasks=#mpi#
#SBATCH --cpus-per-task=#omp#
#SBATCH --time=#time#
#SBATCH --partition=#partition#
module load system/fx700 FJSVstclanga/1.0.30.01
export OMP_NUM_THREADS=${SLURM_CPUS_PER_TASK}
"""
hpc_add_machine("fugaku", host="login.cloud.r-ccs.riken.jp",
                submitter="sbatch", template=template)

hpc_submit("./a.out", machine="fugaku", name="bench",
           time_limit="01:00:00", template_args={"mpi": 128, "omp": 4})
```

Les définitions du dépôt
[remotemanager-computers](https://gitlab.com/l_sim/remotemanager-computers)
s'utilisent telles quelles :

```python
hpc_add_machine("adastra", host="adastra", computer_yaml="~/computers/adastra.yaml")
```

Sans template, un en-tête générique est produit à partir du scheduler détecté
via `submitter` : Slurm (`sbatch`), PBS (`qsub`), LSF (`bsub`).

---

## Cibler un conteneur (Apptainer, Docker…) au lieu d'une machine ssh

Utile pour **tester un agent sans HPC sous la main** : la cible devient un
conteneur qui tourne à côté de l'agent. On remplace le canal ssh par un
`exec_prefix` — n'importe quel wrapper qui accepte une commande en dernier
argument :

```python
hpc_add_machine("box",
                exec_prefix="apptainer exec instance://mybox bash -c",
                workdir="/data/shared")          # pas de host, pas de ssh
```

```bash
apptainer instance start --writable-tmpfs mon_image.sif mybox
```

Les commandes deviennent `apptainer exec instance://mybox bash -c '<commande>'`.
Tous les outils fonctionnent tels quels : `hpc_run`, `hpc_write_file`,
`hpc_submit`, `hpc_output`, `hpc_fetch`. Pour Docker :
`exec_prefix="docker exec mycontainer bash -c"`.

### Deux régimes d'écriture, à ne pas confondre

| Destination | Qui la voit | Par quel outil |
|---|---|---|
| Répertoires **bind-mountés** (`$HOME`, `/tmp`, `/var/tmp`, `$PWD`, vos `--bind`) | conteneur **et** hôte | `hpc_upload` / `hpc_download` (rsync local) **et** `hpc_write_file` |
| Chemins **de l'image** (`/var`, `/usr`, `/opt`…) | conteneur seulement | `hpc_write_file` / `hpc_run` uniquement |

Écrire dans les chemins de l'image exige un conteneur inscriptible :
`--writable-tmpfs` (éphémère, perdu à l'arrêt de l'instance) ou un sandbox
lancé avec `--writable`. Sans cela, l'image est en lecture seule et l'écriture
échoue avec un `Read-only file system` remonté tel quel par l'outil.

**Conséquence pratique :** mettez le `workdir` de la machine sur un répertoire
bind-mounté. `hpc_upload`/`hpc_fetch` passent par le système de fichiers de
l'hôte (rsync ne sait pas adresser un conteneur), donc ils n'atteignent que les
chemins partagés — c'est aussi ce qui les rend instantanés. Les chemins propres
à l'image restent accessibles par le canal exec.

### Vérifié sur une instance réelle

Testé de bout en bout contre `apptainer instance start --writable-tmpfs` :
commande dans le conteneur, écriture dans `/var` invisible depuis l'hôte,
écriture dans le workdir partagé visible des deux côtés, `hpc_upload`, job de
fond suivi jusqu'à `DONE`, `hpc_fetch` des résultats. Une image sans `python3`
fait remonter `FAILED (exit 127)` avec `python3: command not found` — préciser
alors `hpc_add_machine(..., python="/chemin/vers/python")`.

---

## Limites connues

- Un job batch suppose que `workdir` est sur un système de fichiers vu par les
  nœuds de calcul (le cas usuel : `$WORK`, `$SCRATCH` — pas `/tmp`).
- `hpc_write_file` refuse au-delà de ~48 ko de contenu et renvoie vers
  `hpc_upload` : au-delà, la ligne de commande ssh n'est plus le bon véhicule.
- `hpc_run` est fait pour les commandes courtes ; passé `timeout`, l'appel est
  tué (le travail, lui, appartient à `hpc_submit`).
- Le suivi batch interroge `squeue`/`qstat`/`bjobs`. Sur un site dont la sortie
  diffère, l'état reste déductible de `exit_code` — la détection ne dépend pas
  du scheduler pour savoir si un job est terminé.
