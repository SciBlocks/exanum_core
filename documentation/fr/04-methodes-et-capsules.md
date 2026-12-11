# 4 — Méthodes et capsules : comment la connaissance est capitalisée

Deux objets, et les confondre est l'erreur.

| | **méthode** | **capsule** |
|---|---|---|
| ce que c'est | la *classe* — comment on s'y prend | l'*instance* — ce qui a réellement tourné |
| mutable | oui : corrigeable, versionnée, validée par un humain | non : octets gelés |
| contient | slots, règles, propriétaires, prose, commandes | jobscript, entrées, résultats, digest du conteneur |
| paquet | `methods/` | `provenance/capsule.py` |
| vit dans | `method_library/` (partagée, pas par utilisateur) | `capsule_store/<user>/` |

Une méthode sans capsule est **une affirmation**. Une capsule sans méthode est **un
calcul que personne ne peut refaire pour un autre cas**.

---

## 4.1 Le format de méthode

Markdown avec front matter YAML — et c'est une décision. L'exécuteur est un agent,
pas un moteur de DAG ; ce qu'il faut, c'est un document de procédure qu'un
physicien corrigera vraiment. Le corps est préservé **octet pour octet** à travers
un cycle load/dump, parce qu'un format qui reformate la prose de quelqu'un est un
format qu'il cesse d'éditer.

```yaml
---
id: devuser/simpson_integration_bash_python     # owner/name — namespacé dès le premier fichier
version: 0.1.0
title: Intégration de Simpson à une tolérance donnée
requires: [remote_execution]                    # packs que cette méthode a besoin d'attacher
uses: [someone/total_energy@1.2.0]              # autres méthodes, chacune ÉPINGLÉE
container: oras://…/quantum-espresso.sif
inputs:
  integrand:      {kind: given,   type: expression}
  n_intervals:    {kind: derived, owner: remote_execution,
                   rule: "doubler jusqu'à |I_n − I_2n| < tol",
                   witness: {value: 200, for: "e^{-x²} sur [0,3]"}}
  interpreter:    {kind: fixed,   value: /usr/bin/python3, why: "mesuré dans l'image"}
run:
  files:   {integrate.py: "sha256:…", params.txt: "sha256:…"}   # les octets vivent À CÔTÉ
  docs:    {README.md: "sha256:…"}                              # pour un LECTEUR seulement
  upload:  []
  steps:
    - name: integrate
      command: "python3 integrate.py {n_intervals}"
      outputs: [result.txt]
checks:
  pre:  ["l'intervalle est fini"]
  gate: []
  post: ["la borne d'erreur est sous la tolérance demandée"]     # LA vérification qui compte
reference:
  case: "e^{-x²} sur [0,3]"
  capsule: capsule-9f2a41c0b7de
  given:  {integrand: "math.exp(-x*x)"}        # un RELEVÉ, jamais un défaut
validated_by: devuser
validated_on: 2026-08-10
---
De la prose. Préservée verbatim. C'est ce qu'un physicien lit et corrige.
```

### Les trois sortes de slot, en union discriminée

```mermaid
flowchart TB
    S["Slot"] --> G["given<br/>l'utilisateur le fournit à l'instanciation"]
    S --> D["derived<br/>on REDEMANDE AU PACK PROPRIÉTAIRE<br/>owner + rule OBLIGATOIRES"]
    S --> F["fixed<br/>vérifié une fois et gelé<br/>en changer un = nouvelle version"]
    D -.->|"à côté, jamais comme défaut"| W["witness : la valeur qu'a utilisée<br/>le calcul d'origine, et pour quel cas"]
```

Une union plutôt qu'un modèle unique à champs optionnels : un slot `derived` sans
`owner` ni `rule` est alors une **erreur de parsing**, pas un avertissement — c'est
la différence entre une règle qui tient et une règle dont on se souvient. C'est
aussi exactement à quoi ressemblerait une valeur gelée déguisée en décision.

`extra="forbid"` sur chaque modèle. Pydantic ignore les clés inconnues par défaut,
ce qui veut dire qu'un `value:` écrit sur un slot `given` disparaît et que l'auteur
croit qu'il a été pris — un défaut que personne n'a accepté, sous le mot « given ».
Dans un format que des humains éditent à la main, une clé silencieusement perdue
est le pire résultat disponible.

### Deux règles sur ce qui appartient à une méthode

- **Le conteneur appartient à la méthode ; la machine non.** L'image fixe la
  version du code, dont les résultats dépendent. *Où* ça tourne se choisit à chaque
  fois — le même conteneur sur un portable, un cluster, un centre national — donc
  un slot nommant une machine est `given`, jamais `fixed`, et le validateur
  avertit quand on en gèle un. Une méthode qui figerait sa cible serait
  inutilisable partout sauf sur le bureau où elle a été écrite.
- **`run:` est une LISTE d'étapes, et ses fichiers vivent à côté.** Une énergie
  d'atomisation, c'est une énergie totale trois fois ; un calcul suivi d'un rendu,
  ce sont deux images. Les étapes partagent un répertoire d'exécution pour qu'une
  étape tardive lise ce qu'une étape antérieure a écrit. Cinquante lignes de script
  dans le front matter coûteraient au format sa seule propriété — qu'une personne
  le lise et le corrige — donc les octets vivent dans un répertoire à côté de la
  méthode et le front matter porte `nom → sha256`. Les `docs` sont **séparés des
  `files`** : un README dans `files` atterrit dans le répertoire d'exécution,
  devient une entrée de la capsule suivante, et brouille la séparation
  entrées/sorties.

Vérifier une méthode :

```bash
uv run python -m methods method_library/ --packs-root packs
```

`refusal()` fait passer `requires:` par le même `Pack.refusal()` que `use_pack`.
Un `_` initial veut dire « pas une méthode » (`_template.md`) — la convention que
`packs/_template/` utilisait déjà, ajoutée après que `template.md` et chaque `.md`
sous `src/`/`tests/` aient été indexés comme méthodes et qu'un agent de tête ait
planifié depuis des valeurs de remplissage.

---

## 4.2 Capitalisation : transformer une session qui a marché en méthode

Le geste est un bouton — **Capitaliser**, à côté du compositeur de chat — qui
ajoute un *message* et aucune capacité.

```mermaid
sequenceDiagram
    autonumber
    participant U as Utilisateur
    participant FE as MethodReview.tsx
    participant BE as methods_api.py
    participant DI as distillateur (clé de contrôleur propre)
    participant PR as provenance + magasin d'objets
    participant HR as jobs.json de hpc_remote
    participant LIB as method_library/

    U->>FE: Capitaliser
    FE->>BE: POST /methods/promotion/distil {session_id}
    BE->>PR: session_digest — reconstruit la session depuis records + octets
    BE->>HR: les SubmittedRun de la session : commande, uploads, machine, image
    BE->>DI: un agent, AUCUN OUTIL, output_schema = draft_schema.yaml
    DI-->>BE: un unique JSON structuré
    BE->>BE: write_draft — stage les fichiers, les templatise, vérifie l'aller-retour
    BE-->>FE: method_draft.md + ajustements / erreurs / avertissements
    U->>FE: revue — slots, calculs choisis, problèmes, voisins
    U->>BE: POST /capsules {handle} — geler le(s) calcul(s)
    U->>BE: POST /methods/promotion/promote {capsule, run_files, docs}
    BE->>LIB: owner__name-version.md + un répertoire d'octets à côté
```

### Pourquoi l'écriture n'est pas un outil

La mémoire de tous les autres packs est apprise depuis une documentation écrite par
des gens qui connaissent le code. Celle-ci apprendrait **de ses propres succès**,
et son unique garde-fou est un humain validant chaque méthode une fois. Un
`store_method` entre les mains d'un modèle mettrait un seul appel d'outil entre un
accident et une prescription faisant autorité.

Donc : l'agent écrit un brouillon dans son compartiment, et la **plateforme** le
promeut. Un brouillon avec des **erreurs** est refusé ; les **avertissements** ne
le sont pas — un brouillon est par définition non validé et n'a pas encore de
capsule.

### La séparation qui pilote le distillateur

> **Ce qu'ont été les calculs est un fait. Lesquels constituent la méthode est un
> jugement.**

On a un jour demandé la méthode entière au distillateur, et chaque champ qui était
un *fait* est revenu paraphrasé : `hpc_submit(command=…)` comme commande d'étape,
des `result.txt` récupérés listés comme entrées, et un id sans namespace — où en
inventer un aurait signé à la place de quelqu'un. Les trois étaient dans
`jobs.json` et dans la session, exacts, depuis le début.

| ce que le modèle répond | ce que la plateforme lit dans son propre relevé |
|---|---|
| `run_handles` — quels calculs constituent la méthode | la commande, les uploads, l'image, le propriétaire |
| les slots et leurs sortes | les digests |
| les règles, vérifications, substitutions, prose | le conteneur, quand les calculs choisis s'accordent |

Un modèle ne peut pas introduire une différence dans ce qu'on ne lui demande jamais
de répéter.

### Quatre garde-fous, chacun payé par un échec mesuré

1. **`propose_method` a disparu ; le brouillon est une réponse structurée.**
   `create_tool_from_function` émet des types **plats** — un paramètre `dict`
   arrive au modèle comme `{"type": "object"}` sans `properties`. À qui on dit
   qu'un champ est « un objet », il invente : `witness` en phrase libre sur un slot
   `given`, refusé, réessayé, une forme fausse différente à chaque fois. On ne lui
   en avait jamais montré une, donc refuser encore ne pouvait rien lui apprendre.
   Désormais `methods/draft_schema.yaml` décrit le brouillon **comme donnée**,
   `schema_from_yaml` en fait un modèle pydantic, et son JSON Schema est
   l'`output_schema:` du distillateur.
2. **Ne jamais retaper un fichier.** `run_files` nomme des chemins ; la plateforme
   lit les octets. Pour en templatiser un, `substitutions` cite le littéral qui
   doit devenir un slot — et un littéral absent du fichier est **refusé plutôt
   qu'appliqué**, parce qu'une substitution qui rate en silence laisse la valeur
   propre à ce calcul gelée dans un fichier qui se prétend paramétré.
3. **Un fichier sans `{slot}` est la seule preuve mécanique qu'un brouillon décrit
   un CAS.** Mesuré : un distillateur à qui on donnait 24 000 caractères — une
   dérivation, une borne d'erreur, une vérification de convergence — a répondu avec
   **un** slot et laissé `params.txt` contenant `0.0 3.0 200` verbatim. Rien ne l'a
   refusé : le fichier est valide, les digests correspondent, la méthode se publie,
   et l'instancier pour une autre intégrale recalculerait silencieusement celle-ci.
   `promotion.frozen_on_its_own_case` avertit par fichier. Ça ne peut pas vivre
   dans `methods.validate`, qui juge une `Method` — des digests, pas des octets.
4. **Un workspace est un bureau, pas un calcul.** `run_inputs` prend la liste que
   `hpc_submit` a mise en scène, jamais le contenu du workspace : une première
   version a embarqué deux carnets vides et un script de Mandelbrot sans rapport
   dans le contexte d'une intégration de Simpson. Vide veut dire vide — une liste
   dans laquelle deviner est pire que pas de liste.

### Le cas de référence, et pourquoi les témoins étaient inobservables

`resolve()` écarte chaque témoin s'il ne peut pas comparer les `given` à ceux du
calcul de référence. Ceux-ci étaient lus dans `<capsule>/instantiation.json`, **un
fichier que rien n'a jamais écrit** — donc la comparaison répondait toujours
« inconnu », chaque témoin était toujours écarté, et la règle *semblait* marcher
parce que sa branche conservatrice est indiscernable de sa branche correcte.

Les valeurs du cas de référence vivent maintenant sous `reference.given` — jamais
sur le slot, où une valeur sur un slot `given` serait le défaut que personne n'a
accepté. La capsule prime toujours : **un manifeste est une mesure,
`reference.given` est la lecture d'un transcript par un modèle.**

---

## 4.3 Instanciation : une méthode → un calcul concret

```mermaid
flowchart LR
    R["resolve<br/>chaque slot reçoit une valeur ET la trace de qui a décidé"]
    V["review<br/>la personne voit l'écart avec le calcul qui a établi la méthode"]
    N["render<br/>fichiers et commandes, {slot} substitué, digests vérifiés"]
    R --> V --> N --> RUN["submit"]
```

### La façon dont une valeur a été résolue voyage avec elle

`typed` · `carried` · `witness` · `pack:<nom>` — jusque dans la capsule. Un calcul
dont les valeurs `derived` viennent d'un modèle n'est pas la même preuve qu'un
calcul où une personne les a tapées, et six mois plus tard rien d'autre ne les
distingue.

Une personne peut décider elle-même un slot `derived` — c'est le **mode
déterministe**, aucun modèle dans la boucle — et c'est enregistré comme `typed`.
L'attribuer au pack serait le mensonge flatteur, celui qui rend impossible de
savoir plus tard quelles valeurs un spécialiste a réellement décidées.

> **Une méthode sans aucun slot `derived` tourne sans aucun modèle nulle part.**
> Mesuré de bout en bout.

### La règle de péremption

Un témoin n'est proposé **que tant que les `given` n'ont pas bougé**. Dès qu'un
`given` change, tous les témoins sont écartés et le slot est signalé comme
demandant une décision. C'est de la physique, pas une politique : un cutoff qui
suivait le pseudopotentiel de l'hydrogène est faux pour l'azote.

### Le rendu, et les deux grammaires qui se sont télescopées

`integrate.py` écrit son résultat avec `f"{result:.8f}"`. L'ancien `fill` cherchait
les slots manquants avec une regex d'identifiants nus — donc `{result:.8f}` n'en
était pas un — puis substituait avec `string.Formatter().vformat`, qui analyse
**chaque** champ qu'il trouve : il a cherché `result` parmi les slots, ne l'a pas
trouvé, et a tué le rendu d'une méthode parfaitement formée une ligne après avoir
annoncé qu'il ne manquait rien. Une seule grammaire désormais : `{nom_nu}` est
substitué, toute autre accolade passe. Une f-string Python, une macro LaTeX et un
corps JSON survivent tous au statut de fichier d'exécution.

Chaque fichier d'exécution est **rehaché contre son digest avant substitution**.
Une méthode dont le script a été modifié depuis sa validation n'est plus la méthode
validée, et la différence apparaîtrait sinon comme un nombre faux plutôt que comme
une erreur.

**Limite actuelle :** des étapes dans des conteneurs différents sont **refusées**
plutôt qu'à moitié exécutées (HTTP 501). Les enchaîner suppose d'attendre un job et
d'en soumettre un autre ailleurs — une tâche de fond, pas une requête. Voir
[`08-feuille-de-route.md`](08-feuille-de-route.md#23-étape-2--létape-devient-lunité).

---

## 4.4 La capsule

```
capsule-<id>/
  manifest.yaml     ce qui a tourné, où, depuis quel enregistrement de provenance
  replay/
    run.sh          GÉNÉRÉ : reconstruit un répertoire de travail et réexécute
    job.sh          L'ORIGINAL, verbatim — une preuve, pas une commodité
    container.txt   image, digest, runtime, et où se la procurer à nouveau
    inputs/         les fichiers qui ont été DONNÉS au calcul
  results/          ce qui est revenu
  CITATION.cff
```

**L'agent n'est jamais dans le chemin du replay.** Une capsule qui aurait besoin
d'un LLM pour être rejouée n'est pas rejouable — non-déterminisme, modèles
dépréciés, coût. Deux zones étanches : `replay/`, qui ne contient aucune trace de
modèle, et les `llm_calls` du manifeste, qui sont l'empreinte du modèle pour
l'audit et jamais pour l'exécution.

### Les règles d'honnêteté, chacune une décision et pas un détail

- **`job.sh` est une preuve et `run.sh` une reconstruction.** Le jobscript porte un
  `cd <rundir>` absolu vers un répertoire qui n'existe nulle part ailleurs, donc
  exactement un `sed` sépare les deux — et il est écrit à découvert plutôt que
  cuit dans un fichier qui prétendrait être l'original.
- **Ce qui compte comme entrée est déclaré, jamais inféré.** Le répertoire
  d'exécution est découpé sur les noms que `hpc_submit` a enregistrés comme
  `uploads`. Découper dans l'autre sens — « une sortie, c'est un de ces noms
  connus » — classe la réponse du code (`pw.out`, un `.xml`) sous `inputs/`, et le
  replay recopie alors la réponse avant de la recalculer, de sorte que la
  comparaison ne prouve rien. **Aucune liste de noms de sortie ne pourrait
  marcher : rien côté hôte ne sait quels fichiers un code invente.**
- **`replayable` est une conclusion**, fausse tant que quelque chose n'est pas
  élucidé. Une capsule a le droit d'être incomplète ; elle n'a pas le droit d'en
  *avoir l'air* complète.
- **`external_references` sur-signale exprès.** C'est ce qui fait remonter le
  `.UPF` qu'un deck QE nomme et que la capsule n'a pas — sans qu'on ait jamais
  appris à quoi que ce soit ce qu'est un pseudopotentiel. Un calibrage mesuré :
  l'extension doit commencer par une lettre, sinon `H 1.008 H.pbe-….UPF` signale la
  masse atomique comme fichier manquant et la liste cesse d'être lue.
- **Un jobscript qui passe par `$HOME` est signalé à la construction.** Apptainer
  monte `$HOME` automatiquement, et c'est ainsi que les pseudopotentiels QE
  atteignent un conteneur qui n'en embarque pas — et **emporter le fichier ne
  répare rien**, puisque `run.sh` réécrit le répertoire d'exécution, pas `$HOME`.
  La méthode doit nommer un chemin qu'une capsule puisse porter.

### Le replay — la recette de vérification

```bash
uv run python -m provenance.replay <capsule>
```

`provenance/replay.py` reconstruit l'environnement depuis une liste blanche (seul
`PATH` survit), vide `$HOME`, et met en scène la capsule hors de son propre arbre.

> **Comparer les résultats, jamais le code de sortie.** Mesuré : un job qui va
> chercher dans `$HOME` un fichier que la capsule n'a jamais porté se rejoue avec
> **returncode 0** — le wrapper exécute la commande dans un sous-shell et
> enregistre son statut dans `exit_code`. Seul le rehachage de `energy.out` contre
> le manifeste l'attrape.

`volatile` nomme ce qui ne peut pas correspondre par construction. **Pas encore
exécuté à l'intérieur d'un conteneur**, donc l'image enregistrée n'est jamais mise
à l'épreuve — un tag mutable ou une archive manquante ne se verraient pas. C'est dû.

---

## 4.5 La chaîne, de bout en bout

```mermaid
flowchart LR
    T["un tour"] --> PR["ProvenanceRecord<br/>run_id, intent, llm_calls, tool_calls,<br/>remote_executions"]
    PR --> OS["ObjectStore<br/>les octets que chaque digest nomme"]
    PR -->|"dataset_id = handle du job"| CAP["Capsule<br/>manifeste + replay/ + results/"]
    CAP -->|"reference.capsule"| M["Méthode<br/>method_library/"]
    M -->|"instanciation"| T2["un nouveau tour, un autre système"]
    T2 --> PR
```

Deux liens qui portent toute la chaîne et qu'il est facile de perdre :

- `runs.py` écrit le handle du job dans `RemoteExecution.dataset_id`, et
  l'enregistrement porte la session — donc `handles_of_session` peut répondre
  *quels calculs ont établi cette méthode* depuis la provenance, plutôt que de le
  laisser à qui clique.
- **Une capsule est attachée à la capitalisation et jamais après.** Un calcul gelé
  plus tard peut venir d'une autre session, après un changement, et la méthode
  pointerait alors vers un calcul qui ne l'a pas produite.
</content>
