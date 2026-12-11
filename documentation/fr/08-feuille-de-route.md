# 8 — Ce qui est construit, ce qui est dû, ce qui a été rejeté

Trois listes, tenues séparées exprès. Une feuille de route qui les mélange est une
feuille de route sur laquelle personne ne peut planifier.

---

## 1. Construit et vérifié

| | |
|---|---|
| **agent de tête sur agent-slapsci** | pool d'un seul, composé depuis son pack ; ~800 lignes de boucle d'outils artisanale supprimées |
| **`use_pack` / `attach_agent`** | un pack se connecte en cours de conversation, une seule porte, internes namespacés |
| **l'invariant au moment de l'attachement** | `use_pack` refuse un pack déclarant `web`/`external`/`shell`/`shell_background`, avec une exception `surface: privileged` écrite |
| **les packs** | `quantum_espresso` (198 triplets n-aires depuis `INPUT_PW.html`), `hpc_infrastructure` (895 triplets, 767 embeddings), `diamond_catalog`, `paraview`, `methods`, `remote_execution`, `conversation` |
| **`remote_execution`** | les quatre verbes sur `remotemanager` ; 8 outils sur 18 câblés, les sept qui laisseraient un agent choisir sa machine délibérément écartés |
| **les sidecars apptainer sont des instances** | `apptainer instance start`, rejointes en `instance://` pour les terminaux. Mesuré de bout en bout contre apptainer 1.5.2 : un job rapporte `RUNNING` après le retour de l'appel qui l'a lancé, puis `DONE` — ce qu'un `exec` unique ne pouvait pas faire |
| **le bind identitaire** | `--bind <dir>:<dir>` sur les deux runtimes. Vérifié : l'hôte lit ce que le conteneur a écrit, au même chemin, et `hpc_fetch` le rapatrie |
| **monter un conteneur déclare une cible d'exécution** | démarrage → il devient la machine par défaut ; arrêt → la machine part avec lui. `hpc_check_machine` passe de « aucun défaut » à un conteneur joignable et revient |
| **le pipeline d'apprentissage** | déterministe, par page, avec découpage et fetchers fournis par les packs |
| **l'UI mainteneur** | celle d'always-on-memory — 25 routes, graphe, lettres mortes, fusions en attente |
| **le rendu du transcript** | celui d'agent-slapsci, porté verbatim : 1 270 lignes partagées avec la GUI bureau |
| **les capacités** | six mots, bornage **à l'enregistrement des routes** et sur les tâches de fond ; 41 routes complètes, 14 en lecture seule, vérifié en HTTP |
| **le contrat de panneaux** | `pack_kit.panels` + points d'entrée ; deux consommateurs d'une seule définition de lancement |
| **la page Packs** | onglets rendus depuis les descripteurs du backend, jamais écrits dans le TSX |
| **le conteneur, dédupliqué** | une déclaration dans le pack, spec transportée au runner, digest mesuré vérifié contre le `.sif` tiré et réécrit dans le pack |
| **Stop** | `POST /chat/cancel` → `controller.cancel()` ; un tour interrompu est clos dans l'historique du modèle |
| **le compteur de tokens** | `EventType.USAGE` par aller-retour, entrée et sortie séparées, attribuées au modèle qui les a produites ; absent, pas zéro, quand un fournisseur ne rapporte rien |
| **le magasin d'objets** | adressé par contenu sur le format de digest que `chat.py` écrivait déjà, donc les anciens enregistrements se résolvent inchangés ; un prompt, une réponse, les arguments d'un outil et son résultat se résolvent **jusqu'à leurs octets à travers les vraies routes** |
| **le relevé d'exécution** | `remote_executions`, lu dans le `jobs.json` propre à `hpc_remote` et jamais dans la prose de l'outil ; une différence d'ensembles sur les handles dit quels jobs un tour a lancés ; le **jobscript** est conservé pour que `script_hash` résolve vers ce qui a tourné |
| **la capsule** | écrite, assemblée, et **rejouée dans un répertoire qui n'a jamais existé**, même résultat. `external_references` signale le `.UPF` qu'un deck nomme et que la capsule n'a pas, sans aucune connaissance de QE nulle part |
| **la recette de vérification** | `python -m provenance.replay <capsule>` — `$HOME` vide, environnement issu d'une liste blanche, résultats **rehachés contre le manifeste**. Mesuré : le job qui passe par `$HOME` sort en 0 et n'est attrapé que par `differ: energy.out` |
| **le format de méthode** | slots en union discriminée, clés inconnues refusées partout, erreurs distinctes des avertissements, `refusal()` sur `requires:` par le même contrôle que `use_pack` |
| **`system_packs/methods`** | l'index de la bibliothèque ; `find_method`/`read_method`/`list_methods` câblés dans `system_packs/conversation` pour que la recherche soit une obligation, pas une délégation à laquelle penser |
| **le geste de promotion** | distillateur avec `output_schema:` et sans outils, écran de revue en formulaire, capsule attachée par la plateforme, validateur estampillé depuis la session |
| **l'instanciation** | `plan` + `instantiate` ; un témoin proposé seulement tant que les `given` n'ont pas bougé ; la façon dont chaque valeur a été résolue voyage jusque dans la capsule. **Une méthode sans slot `derived` tourne sans aucun modèle nulle part** — mesuré |
| **la page Méthodes** | bibliothèque et calculs gelés, avec un bouton **Rejouer** par capsule montrant la comparaison résultat par résultat |
| **les tests** | **455 ici, tous passent** ; ~421 dans `agent-slapsci` ; typecheck frontend propre |

---

## 2. La file d'attente immédiate

Dans l'ordre, d'après le plan de travail. Les étapes 0 et 1 ont
atterri.

### 2.1 ✅ Étape 0 — une méthode ne peut pas nommer des fichiers qu'elle ne porte pas

Publier sans capsule gardait les digests du brouillon et ne copiait aucun octet,
donc la bibliothèque pouvait contenir une méthode dont la **première instanciation
échoue sur un fichier manquant** — loin d'ici, devant quelqu'un qui essaie de
calculer. `promote()` refuse désormais, et `Selection` retombe sur la mise en scène
du brouillon quand il n'y a pas de capsule.

### 2.2 ✅ Étape 1 — l'écran de revue est un formulaire

L'écran se dégradait en zone de texte YAML brute exactement quand on en avait
besoin, et ne montrait rien de ce que le distillateur avait **choisi**. Il liste
maintenant les calculs sélectionnés en premier, une carte par slot, les problèmes
ancrés à leur champ, et un brouillon qui ne parse pas garde l'éditeur au lieu de se
vider.

### 2.3 Étape 2 — l'étape devient l'unité

La première vraie méthode produite par ce dépôt — une intégration de Simpson à une
tolérance donnée — est **deux calculs** : un balayage de convergence qui fixe le
nombre d'intervalles, puis l'intégration. La plateforme a correctement enregistré
les deux et **ne sait pas les exprimer**.

Trois murs, une racine :

- `Run.files` est une table **plate**, donc une méthode ne peut pas dire quel
  fichier appartient à quelle étape ;
- une capsule gèle **un** job, donc `reference.capsule` ne peut jamais fournir deux
  étapes ;
- `instantiate` **refuse** deux étapes dans deux conteneurs avec un 501.

La racine est que les étapes partagent un répertoire d'exécution, donc le lien entre
elles est le système de fichiers et n'est écrit nulle part.

```yaml
steps:
  - name: scf
    outputs: [pw.out, "{prefix}.save/"]
  - name: nscf
    needs:
      - from: scf
        take: ["{prefix}.save/", "*.xml"]     # répertoires et globs, rendus comme tout template
        bind: {n_intervals: n_intervals.txt}  # le CONTENU D'UN FICHIER dans un SLOT
```

Deux décisions à conserver :

- **Une arête déplace des chemins, pas des noms de fichiers, et peut lier une
  valeur.** Le couplage d'un calcul QE est un répertoire `.save` dont le nom suit un
  slot, et sa taille se compte en gigaoctets — donc le séquenceur le fait passer par
  rsync et ne lit jamais d'octets dans le processus backend. `bind` est le cas que
  Simpson cache : une étape tardive a besoin d'une **valeur** calculée par une
  antérieure, et cela ajoute une quatrième garantie à côté de
  `typed`/`carried`/`witness`/`pack:<nom>` — **`step:<nom>`**.
- **`outputs` est une déclaration, pas une liste fermée.** Un code invente des
  fichiers dont personne n'a jamais parlé à la plateforme, donc un `take` qui nomme
  quelque chose qu'aucune étape antérieure n'a déclaré est un **avertissement**,
  jamais une erreur — l'inverse ferait échouer la publication de toute vraie
  méthode.

`Run.files` est **supprimé, pas déprécié** : les clés inconnues sont interdites
partout dans ce format exprès, donc un ancien fichier devient une entrée `broken`
dans le listage de la bibliothèque, avec sa raison. Une couche de migration serait
plus de code que la bibliothèque ne vaut aujourd'hui.

### 2.4 Étape 3 — le séquenceur

Une **machine à états reprenable, par étape**. Pas un moteur de DAG : une liste
avec des arêtes déclarées, pas de conditionnelles, pas de boucles, pas d'éventail.

```mermaid
stateDiagram-v2
    [*] --> waiting
    waiting --> staged: arêtes résolues, fichiers rendus
    staged --> submitted: hpc_submit
    submitted --> finished: hpc_status
    finished --> fetched: hpc_fetch
    fetched --> done: une capsule par étape
    waiting --> failed
    staged --> failed
    submitted --> failed
    done --> [*]
```

- persisté en un JSON par exécution de workflow sous une nouvelle racine
  `workflow_runs/`, pour qu'un redémarrage du backend **reprenne** au lieu de perdre
  le fil ;
- piloté par une seule tâche asyncio dans `main._lifespan` — la seule machinerie de
  fond que ce backend posséderait. Le `_launch_pull_thread` de docker-ctrl est le
  précédent pour la règle d'échec : **une étape dont la mise en scène échoue est
  marquée `failed`, jamais laissée à l'air d'être en attente** ;
- transport par arête : `hpc_fetch` vers l'hôte, puis l'upload de l'étape suivante.
  Même machine et même conteneur → l'arête est un **no-op** et le répertoire est
  réutilisé ;
- **des étapes consécutives sur la même machine et le même conteneur sont soumises
  comme un seul job**. Ce n'est pas une optimisation à ajouter plus tard : trois
  étapes QE mises en file séparément sur un centre national attendent trois fois ;
- la machine est résolue **par étape, en paramètre de requête**
  (`machines: {étape: machine}`), jamais en slot. Dix slots pour un workflow à dix
  étapes serait une méthode incomposable. **Le conteneur reste dans la méthode ; la
  machine n'y entre jamais.**

---

## 3. Conçu et dû

### 3.1 La mémoire partagée des résultats

> *Pour que l'agent de tête sache qu'une valeur n'a pas besoin d'être recalculée,
> parce qu'elle existe déjà.*

**C'est le point de levier le plus fort qui reste, et rien ne l'implémente
aujourd'hui.**

#### Ce qui manque, précisément

La plateforme sait déjà **comment** une chose a été calculée (`find_method`), et
elle détient chaque calcul qui en a produit une (`capsule_store/`,
`provenance_store/`). Ce pour quoi elle n'a aucun index, c'est le sens **question →
valeur**. Demandez deux fois l'énergie d'atomisation de N₂ avec la même méthode, le
même conteneur et les mêmes `given`, et la plateforme soumet deux fois. Pire : un
second *utilisateur*, sur le même déploiement, n'a aucun moyen de savoir que le
premier a déjà payé.

Toutes les pièces existent. Ce qui manque, c'est le registre qui les relie et la
consultation obligatoire qui le lit.

#### Le problème de la clé est toute la conception

Un résultat n'est réutilisable **que si toute la détermination est identique**.
Réutiliser un nombre parce que la question se ressemblait, c'est **le piège du
témoin un cran au-dessus**, et c'est exactement l'échec que cette plateforme existe
pour empêcher : un nombre plausible, faux, qui ne plante pas.

La clé est donc une **empreinte**, pas une question :

```
result_key = sha256(
    method_id @ method_version
  + chaque valeur de slot résolue, triée, avec son unité
  + image du conteneur + digest mesuré + code_version
  + la version de schéma de ce registre
)
```

Trois remarques sur cette liste, chacune une décision :

- **tous** les slots, `fixed` et `derived` compris — un slot `fixed` qui bouge est
  une nouvelle version de méthode, mais un slot `derived` redécidé différemment est
  la même version avec une autre détermination, et les deux ne doivent pas se
  télescoper ;
- **le digest mesuré, jamais le tag.** Deux calculs à six mois d'écart sous
  `latest` ne sont pas comparables, ce qui est la règle sur laquelle tout le modèle
  de packs est bâti ;
- **l'unité fait partie de la valeur**, déclarée à l'ouverture du slot. Vérifier
  après coup revient à compter sur quelqu'un pour remarquer un nombre plausible, et
  le facteur deux Ry/Hartree n'attrape personne.

#### La forme

```
results_store/                      PARTAGÉ, pas par utilisateur — comme
  <empreinte>.yaml                  method_library, et pour la même raison :
                                    la réutilisation est le but
```

```yaml
schema_version: "0.1.0"
fingerprint: "sha256:…"
method: devuser/atomisation_energy_qe@0.3.0
container: {image: "oras://…/quantum-espresso.sif", digest: "sha256:f523…", code_version: "7.5"}
inputs:                        # chaque slot, avec COMMENT il a été résolu
  system:   {value: N2,   how: typed}
  ecutwfc:  {value: 80,   unit: Ry, how: "pack:quantum_espresso",
             because: "8–12× pour ce pseudopotentiel NC"}
  nspin:    {value: 2,    how: carried}
outputs:
  atomisation_energy: {value: 9.79, unit: eV}
warrant: derived               # derived | observed | asserted — §1.4 de 01-philosophie
capsule: capsule-9f2a41c0b7de  # LA preuve : octets, jobscript, rejouable
run_id: 8ada0943-…             # l'enregistrement de provenance
user_id: devuser               # qui l'a payé
created_at: 2026-08-10T…
validated_by: null             # renseigné seulement si un humain a signé
superseded_by: null            # une correction ne supprime pas, elle supplante
```

#### Les deux gestes

```mermaid
flowchart LR
    subgraph WRITE["écrit par la PLATEFORME, jamais par un outil"]
        C["capsule construite"] --> I["relevé d'instanciation :<br/>slots + comment + conteneur"]
        I --> K["empreinte"]
        K --> L["results_store/&lt;empreinte&gt;.yaml"]
    end
    subgraph READ["lu par l'AGENT DE TÊTE, obligatoirement"]
        Q["une question qui ferait calculer quelque chose"] --> FM["find_method"]
        FM --> P["plan → résoudre chaque slot"]
        P --> FR["find_result(empreinte)"]
        FR -->|trouvé| SHOW["montrer la valeur, sa garantie, sa capsule,<br/>et PROPOSER de recalculer"]
        FR -->|absent| RUN["soumettre"]
    end
```

**Écriture.** Au moment de la construction de la capsule et nulle part ailleurs — la
capsule détient déjà la référence du conteneur, le manifeste et le répertoire
d'exécution, et `find_instantiation` lit déjà comment chaque slot a été résolu. La
même règle que pour les méthodes s'applique : **l'écriture n'est pas un outil.** Un
`store_result` entre les mains d'un modèle met un appel entre un accident et un
nombre faisant autorité.

**Lecture.** Un outil `find_result` câblé dans `system_packs/conversation` à côté de
`find_method` — même raisonnement, deux fois :

- **découverte** : la question de l'utilisateur ne contient aucun mot qui dise
  « ceci existe peut-être déjà », donc rien ne le rappellera à l'agent. Ce doit être
  une obligation, comme la recherche de méthode ;
- **pas de paraphrase** : la valeur revient verbatim avec son unité, sa garantie et
  son id de capsule. Un nombre qui a transité par la prose d'un délégué est un
  nombre que personne ne devrait citer.

La consultation a lieu **après `plan`**, pas avant — l'empreinte ne peut pas être
construite tant que chaque slot n'est pas résolu. Cet ordre est ce qui rend la
réutilisation sûre : un succès signifie *cette détermination exacte a été menée*, et
non *quelque chose qui y ressemble*.

#### Quatre règles qui le gardent honnête

1. **Un succès est proposé, jamais substitué en silence.** L'agent dit : *« ceci a
   été calculé le 12/06/2026 par devuser, garantie `derived`, capsule
   `capsule-9f2a…` — le réutiliser, ou recalculer ? »* Une valeur qui apparaît sans
   que l'utilisateur sache qu'elle est en cache est une valeur qu'il lira comme
   fraîche.
2. **Un nouveau digest de conteneur invalide.** Même règle que la validation d'une
   méthode liée à une version de pack : désagréable et correct, puisque le code a
   changé.
3. **Une absence doit être bon marché et muette.** Un registre vide est l'état
   normal au début, exactement comme la bibliothèque de méthodes.
4. **Les corrections supplantent, elles ne suppriment pas.** `superseded_by` est ce
   qui permet à une correction humaine de survivre — et c'est le même mécanisme que
   `authorityRank` / `supersedes` doit au niveau ontologique (§3.2 ci-dessous).
   Construire le registre de résultats sans lui créerait un second endroit où les
   corrections se perdent.

#### Pourquoi ça vaut le coup maintenant

C'est la première fonctionnalité qui fait **décroître le coût de la plateforme avec
l'usage**, et elle le fait sur des preuves déjà écrites. Elle transforme aussi le
magasin de capsules d'archive en index — aujourd'hui une capsule n'est jamais lue
que par qui connaît son id.

#### Ce que ce n'est pas

Pas un cache indexé sur une question en langue naturelle. Pas une mémoïsation des
appels d'outils. Pas un moyen de sauter la validation : une valeur réutilisée porte
la garantie du calcul qui l'a produite, pas plus.

### 3.2 `derived` / `asserted`, `authorityRank`, `supersedes`

**Le plus gros manque de la couche mémoire.** Les mécanismes qui font qu'une
correction humaine survit à la consolidation suivante. Les schémas existent dans
`ontologies/core/` ; rien ne les consomme. `Philosophie.md` nommait le problème en
avril sans le mécanisme : *« les mémoires vieillissent »*.

### 3.3 Le contrat

Un YAML de **slots** négocié avec l'utilisateur *avant* que rien ne tourne, rempli
par les agents, vérifié avant insertion. Quatre invariants : l'unité est déclarée à
l'ouverture du slot ; `unserved` est une issue légitime avec sa raison ; le contrat
vit dans le graphe dès la validation 1, slots vides ; **la forme d'un contrat est
elle-même une méthode** — donc la deuxième molécule ne renégocie rien.

```
négocier les slots ── VALIDATION 1 ── les agents remplissent ── VALIDATION 2 ── insertion
   (conversation)       coût = 0                                 coût = 0        (graphe)
                 « est-ce ce qu'on veut ? »            « est-ce cohérent ? »
```

L'humain est présent exactement là où le coût est nul et le levier maximal, et
absent entre les deux. Conçu, **non construit**.

### 3.4 Tout le reste, à peu près par ordre de levier

| point | pourquoi ça compte |
|---|---|
| **ingérer les fichiers de méthode dans le graphe** | `query_memory` sur `system_packs/methods` ne répond rien aujourd'hui. Délibéré tant qu'il n'y a pas de méthodes ; il faut un id de source par fichier avec `purge_source` avant chaque relecture |
| **rejouer à l'intérieur d'un conteneur** | chaque replay exécute le jobscript directement, donc l'image enregistrée n'est jamais mise à l'épreuve — un tag mutable ou une archive manquante ne se verraient pas. `REPLAY_TIMEOUT` dit aussi où ça s'arrête : un vrai calcul le dépasse, et la vérification appartient alors à un job |
| **`refusal()` aveugle aux modules natifs** | `remote_execution` déclare `surface: privileged` par écrit et s'attacherait à l'identique sans. Tant que le contrôle ne regarde pas les modules natifs sensibles, « une conversation ne peut pas atteindre le scraper » est structurel pour les builtins et **déclaratif** pour les natifs |
| **l'état de `hpc_remote` est par déploiement, pas par utilisateur** | le correctif est `_state_dir()` retombant sur `<_root>/.hpc_remote/`, `_root` étant déjà lié par agent ; il faut ajouter `_root` aux cinq outils qui ne le prennent pas |
| **la séparation BYOC côté HPC** | l'agent de tête tourne côté serveur, donc un `ssh` voudrait la clé de l'utilisateur sur le serveur. Le vrai domicile de `hpc_remote` est docker-ctrl — et les quatre verbes sont la couture qui permet le déménagement |
| **le contrôle local/HPC** | moitié atterrie : monter déclare une machine. Ce qui manque, c'est le *choix* — un profil HPC que personne n'écrit, et un contrôle pour arbitrer entre cibles |
| **activer les approbations** | implémentées et coupées ; ça doit atterrir avec le frontend qui y répond, sinon chaque écriture pend |
| **une session liée à ce qu'elle a accordé** | `refusal()` dit si les packs d'une méthode sont attachables en général, pas si *cette* conversation a le droit de les attacher |
| **`code_artifact_hash`** | dans le schéma, écrit par personne. Puis l'empreinte de méthode |
| **`ontologies/container.ttl`** | `observations.ttl` écrit déjà contre `cnt:` sans schéma qui le définisse. Les chemins de registre appartiennent là, pas dans une ontologie de calcul |
| **un seul wrapper mémoire, pas deux** | rustiné dans les deux sens ; la prochaine fonctionnalité ajoutée d'un côté rouvre l'écart |
| **le routage sémantique** | chaque pack détient des embeddings de nœuds ; router sur la similarité plutôt que sur les alias permettrait à *« où je fais tourner ça »* de trouver le pack HPC sans le mot |
| **`purge_source` pour le réapprentissage différentiel** | présent, pas encore utilisé |
| **RO-Crate à la soumission** | `CITATION.cff` est écrit par capsule ; la projection ne l'est pas |

### 3.5 Points d'interface déjà relevés

Depuis la liste de travail, petits et méritant d'être soldés :

- le formulaire de création de pack doit se fermer à la soumission, et prendre la
  forme des packs ;
- une roue qui tourne dans le chat pendant que l'agent travaille, et un bouton
  **clear** ;
- connecter directement un conteneur Python au démarrage ;
- **différencier les packs système des packs utilisateur dans l'UI web** — les packs
  système (`conversation`, `methods`, `remote_execution`, `diamond_catalog`) sont la
  machinerie de la plateforme et ne doivent pas être éditables depuis le navigateur ;
- streaming au niveau du token, si le chemin fournisseur le permet ;
- rendu LaTeX dans le transcript — une dérivation avec `$$…$$` se lit aujourd'hui
  comme du source ;
- *« shown: 4000 of 4031 characters — show all »* ne montre rien de plus ;
- fermer la fenêtre Capitaliser doit arrêter le distillateur ;
- une erreur subsiste à l'étape 2 du dialogue de capitalisation.

---

## 4. Essayé et rejeté, avec la raison

| | pourquoi non |
|---|---|
| un agent qui ingère la documentation | une mémoire pour une page de 41 Ko |
| un rendu de chat maison | perdait thinking, approbations, choix, et le fil par agent |
| une couche de traduction sur les noms d'événements | forkerait un actif partagé pour le détraduire |
| un second manifeste par pack | trois valeurs avaient déjà un domicile |
| router l'agent de tête par slapsci-server par défaut | son chemin OpenAI route vers l'API Responses, qui refuse le `max_tokens` que slapsci envoie |
| générer la config de l'agent de tête depuis le code | son prompt et ses options appartiennent à un fichier versionné et validable |
| `propose_method` en outil typé | schémas plats : à qui on dit qu'un champ est « un objet », le modèle invente une forme fausse différente à chaque fois |
| éventail, conditionnelles et boucles dans le format de méthode | faire tourner une méthode sur vingt valeurs, c'est l'**instancier vingt fois** — une fonctionnalité séparée avec un nom séparé. L'y laisser entrer retransforme le document en pipeline que personne ne lit |
| un moteur de DAG pour les workflows | une liste avec des arêtes déclarées couvre ce qui existe ; les états de jobflow-remote sont empruntés comme vocabulaire, le moteur est le nôtre au-dessus des transports de remotemanager |
| un bouton « créer une méthode » sur la page Méthodes | un second chemin vers le même objet, et un seul des deux passe par la revue |

---

## 5. La version en une diapositive

```mermaid
flowchart LR
    B["CONSTRUIT<br/>packs · exécution · provenance ·<br/>capsules · méthodes · instanciation"]
    Q["EN FILE<br/>l'étape comme unité ·<br/>le séquenceur"]
    O["DÛ<br/>MÉMOIRE PARTAGÉE DES RÉSULTATS ·<br/>autorité &amp; supplantation ·<br/>le contrat"]
    B --> Q --> O
    classDef done fill:#2da44e22,stroke:#2da44e
    classDef next fill:#bf871722,stroke:#bf8717
    classDef owed fill:#cf222e22,stroke:#cf222e
    class B done
    class Q next
    class O owed
```

**Construit :** une conversation peut connecter un spécialiste, lancer un calcul
dans un conteneur identifié par son digest, et geler ce calcul en quelque chose
qu'un inconnu peut rejouer et comparer.

**Ensuite :** une méthode faite de plusieurs étapes, et la machine qui les exécute
dans l'ordre.

**Dû :** la mémoire qui empêche la plateforme de recalculer ce qu'elle sait déjà —
et le mécanisme d'autorité qui laisse une correction humaine survivre à la
consolidation suivante.
</content>
