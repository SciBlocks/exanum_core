# 1 — Philosophie : à quoi sert ExaNum

## 1.1 Le problème a bougé, l'outillage non

DIAMOND publie environ **24 codes de simulation conteneurisés** et **3
workflows**. Deux de ces trois sont des workflows AiiDA.

Ce ratio, c'est tout le diagnostic. La conteneurisation a résolu le déploiement —
installer Quantum ESPRESSO ne coûte plus trois jours. Elle n'a rien résolu de
l'expertise : savoir quoi lui donner coûte toujours trois ans.

| ce qui bloquait hier | ce qui bloque aujourd'hui |
|---|---|
| compiler, linker, trouver les bibliothèques | choisir le code qui répond à la question |
| porter d'une machine à l'autre | écrire un input physiquement correct |
| reproduire un environnement | **savoir qu'un résultat est faux quand rien n'a planté** |

La troisième ligne est celle qui compte. Un cutoff mal choisi, une cellule trop
petite pour la liaison, une référence atomique non polarisée pour une espèce à
électrons non appariés — chacun produit un nombre, aucun ne plante, et aucun n'est
attrapé par un schéma, un linter ou un code de retour.

## 1.2 La réponse : un agent expert par code conteneurisé

**Un conteneur = un pack = un agent expert**, identifié par le **digest** de
l'image — jamais par son tag, parce que `latest` est mutable et que deux calculs à
six mois d'écart sous ce tag ne sont pas comparables.

Un pack porte la documentation de ce code sous forme de **mémoire ontologique**,
plus les prompts, les outils et la déclaration de conteneur qui lui permettent
d'agir. Il n'embarque jamais de modèle : l'hôte décide quel LLM le sert, et le
choix de l'utilisateur passe en premier.

Le précédent existe : un agent expert BigDFT, appris depuis ses tutoriels, écrit
une fonction d'énergie d'atomisation complète à partir d'un `.xyz`. ExaNum
généralise ce résultat et le rend **traçable, corrigeable et transférable**.

## 1.3 Ce qu'ExaNum n'est pas

Énoncé comme des refus, parce que chacun est une frontière que quelqu'un essaiera
de franchir :

- **Pas un remplaçant de SLURM, AiiDA ou CWL.** Il *produit* ce qu'ils exécutent.
- **Pas un analyseur in-situ.** Un LLM n'a rien à faire dans une boucle à un
  milliard d'atomes. Il configure le détecteur et lit les événements qu'il émet.
- **Pas un vérificateur de physique.** Une matrice élastique définie positive,
  c'est `numpy.linalg.eigvals`, pas un modèle de langage.
- **Pas une garantie qu'un résultat est juste.** Il garantit que vous savez **d'où
  il vient**, **qui l'a validé**, et **ce qu'on croyait avant**.

## 1.4 Cinq engagements qui structurent chaque fichier du dépôt

### La règle de couplage — quatre verbes, fixés d'avance

La couche agent ne parle jamais à un ordonnanceur. Elle parle à :

```
submit(campagne, machine) → handle
poll(handle)              → état
fetch(handle)             → résultats + adresses de ce qui reste distant
cancel(handle)            → ø
```

`remotemanager` les implémente aujourd'hui (via
`packs/remote_execution/tools/hpc_remote/`). Une suite sans credentials les
implémentera demain. **Rien au-dessus ne bouge.** C'est la seule abstraction sur
laquelle on s'est engagé à l'avance, précisément parce que c'est la seule dont on
sait déjà qu'elle sera remplacée.

### La machinerie voyage ; les modèles non

Un pack, c'est des prompts, une ontologie, une mémoire, des outils, une référence
de conteneur et un jeu de tests. Quel LLM le sert est une décision de
**déploiement**, tranchée par `pack_kit/llm_policy.py` avec un classement qui n'est
pas une préférence :

1. **le choix de l'utilisateur** — souveraineté (les prompts ne doivent pas partir
   par défaut vers le service d'un éditeur) et reproductibilité (le modèle qui a
   produit un résultat appartient à sa provenance) ;
2. ce que l'éditeur du pack propose, s'il propose quelque chose ;
3. ce que la config du pack déclare — un défaut, pas une intention.

### Une ontologie n'achète pas la vérité — elle achète la capacité de refuser

Trois choses, et seule la troisième approche la vérité :

1. **La fermeture du vocabulaire** — un modèle ne peut pas inventer un prédicat.
   Cela tue une classe d'hallucination, mais un triplet valide au schéma peut
   rester faux.
2. **L'attribution** — qui a affirmé quoi, quand, avec quelle autorité, dans quelle
   portée. Cela rend une affirmation auditable, pas vraie.
3. **La capacité de refuser.** Une fonction `mean()` n'a pas de valeur parce
   qu'elle a toujours raison, mais parce que, si on lui passe une chaîne, elle
   *lève*. C'est ce qu'on demande à un spécialiste : non pas d'avoir raison à
   l'intérieur de sa frontière, mais de savoir où est cette frontière et de le
   dire.

Donc : une mémoire **du borné et de l'attribué**. Moins flatteur, beaucoup plus
solide. Et trois garanties qu'on ne mélange jamais :

| nature | exemple | garantie | portée |
|---|---|---|---|
| **dérivable** | « ce calcul a donné −15,83 Ry » | le parseur, rejouable | ce fichier |
| **observé** | « le XML de cette image est en Hartree » | une mesure datée sur un digest | ce digest |
| **normatif** | « un atome isolé demande nspin=2 » | un expert, validé | une classe de problèmes |

La ligne du milieu est la dangereuse : ni dérivable, ni générale. **La portée fait
partie du fait, jamais de la prose autour.**

### Une méthode gèle les décisions ; un script gèle les nombres

La forme naïve de la capitalisation est un script paramétré, et elle échoue dès sa
première réutilisation, silencieusement. Une énergie d'atomisation qui marchait
pour H₂, rejouée pour N₂ « en changeant les atomes », garde le cutoff de
l'hydrogène, garde une cellule qui ne tient pas la liaison N≡N, et garde une
référence atomique non polarisée. Chacun produit un nombre et aucun ne plante.

Les entrées d'une méthode sont donc des **slots qui disent qui décide et quand** :

- `given` — l'utilisateur le fournit à l'instanciation ;
- `derived` — **on redemande au pack propriétaire**, à partir d'une règle
  enregistrée. La valeur qu'a utilisée le calcul d'origine reste à côté comme
  *témoin*, jamais comme défaut ;
- `fixed` — vérifié une fois et gelé. En changer un, c'est une nouvelle version de
  la méthode.

> Un témoin n'est jamais un défaut. Réutiliser la valeur d'un système pour un autre
> est exactement l'échec que cette plateforme existe pour empêcher.

### L'humain valide une méthode, pas une exécution

Personne n'approuvera 80 relaxations, et quelqu'un qui clique « oui » 80 fois a
arrêté de valider. Un chercheur regarde **une fois** ce qu'un agent propose, le
corrige, le valide ; les calculs suivants sont autonomes.

| point | nature | fréquence visée |
|---|---|---|
| **valider une méthode** | **structurel** | une fois par méthode |
| approuver un coût au-dessus d'un seuil | confort budgétaire | rare |
| arbitrer une fusion d'entités | sécurité | rare |

La conséquence est la partie intéressante : la boucle **décroît** avec l'usage au
lieu de s'accumuler. Une validation est liée à une **version de pack**, donc un
nouveau digest de conteneur remet l'humain dans le circuit — désagréable et
correct, puisque le format d'entrée a pu changer.

## 1.5 Ce que ça rend possible

```mermaid
flowchart LR
    A["Une question dans les mots de l'utilisateur"] --> B["Recherche de méthode<br/>find_method — avant toute planification"]
    B -->|trouvée| C["Slots à remplir<br/>given / derived / fixed"]
    B -->|rien| D["Packs spécialistes<br/>planifier depuis une connaissance documentée"]
    C --> E["Calcul — déterministe si aucun slot derived"]
    D --> E
    E --> F["Capsule : octets, digest du conteneur, jobscript"]
    F --> G["Capitaliser → nouvelle méthode, validée par un humain"]
    G -.-> B
```

Concrètement, et dans l'ordre où la valeur arrive :

1. **Une réponse qui cite ses sources.** L'agent de tête est tenu de dire si un
   nombre vient de la mémoire d'un pack, de l'utilisateur, ou de son propre
   raisonnement. Le troisième ne doit jamais être confondu avec les deux premiers.
2. **Un calcul qui nomme sa cible.** Rien ne tourne tant qu'aucun conteneur n'est
   monté ; l'agent de tête lit la cible, son répertoire de travail et si elle
   ordonnance, avant de dire un mot sur la façon dont le travail tournera.
3. **Un calcul qu'on peut donner à quelqu'un d'autre.** Une capsule contient le
   jobscript verbatim, les entrées qui lui ont été données, la référence et le
   digest du conteneur, et un `run.sh` qui reconstruit un répertoire de travail —
   avec un `sed` visible sur le chemin absolu, parce que `job.sh` est une *preuve*
   et `run.sh` une *reconstruction*.
4. **Un deuxième calcul qui coûte une fraction du premier.** La méthode est
   réinstanciée pour un autre système ; seuls les slots `derived` sont
   redécidés, par les packs qui les possèdent, avec les écarts montrés à
   l'utilisateur avant que quoi que ce soit ne tourne.
5. **Une bibliothèque qui grandit en profondeur, pas en largeur.** Les méthodes
   `use:` d'autres méthodes, épinglées à une version. La composition, c'est ce qui
   transforme un tas de scripts en corpus.

## 1.6 Les limites honnêtes, dites d'emblée

- **La stratification `derived` / `asserted`, `authorityRank`, `supersedes`** — les
  mécanismes qui font qu'une correction humaine survit à la consolidation suivante
  — sont **conçus et non construits**. C'est le plus gros manque.
- **Le contrat** (une feuille de slots négociée et validée *avant* que le travail
  commence) est conçu et non construit.
- **Les workflows multi-étapes** existent dans le format (un `run:` est une liste
  d'étapes), mais des étapes dans des conteneurs différents sont **refusées plutôt
  qu'à moitié exécutées**, et une capsule gèle un seul job.
- **Les approbations** sont implémentées dans la couche agent et délibérément
  **coupées** : ouvrir la vanne avant que le frontend n'y réponde ferait pendre
  chaque écriture.
- **Une mémoire partagée des résultats** — pour que l'agent de tête sache qu'une
  valeur a déjà été calculée et n'a pas à l'être de nouveau — **n'existe pas**.
  Elle est spécifiée dans
  [`08-feuille-de-route.md`](08-feuille-de-route.md#31-la-mémoire-partagée-des-résultats),
  et c'est le point de levier le plus fort qui reste.
</content>
