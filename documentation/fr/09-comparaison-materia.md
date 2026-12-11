# 9 — ExaNum face à l'architecture fédérée Materia

## 9.1 En quoi la vision ExaNum est supérieure

Les deux architectures répondent à des problèmes différents. Materia est une
architecture d'**intégration** : un orchestrateur LLM relié à des espaces de
données et de services fédérés par MCP/A2A. ExaNum est une architecture de
**confiance dans le résultat**. Sur ce terrain, elle est supérieure sur cinq
points.

| Axe | Materia | ExaNum |
|---|---|---|
| **Où est l'expertise** | Dans un orchestrateur unique, qui appelle des outils et des modèles via des protocoles. | Dans un expert par code : 1 conteneur = 1 pack = 1 agent, identifié par son **digest** et non par un tag mutable. |
| **Résultat faux sans crash** | Non traité. Un appel MCP qui retourne un nombre est un succès. | C'est la thèse centrale (§1.1). Un mauvais cutoff, une cellule trop petite ou une référence non polarisée donnent un nombre sans erreur, et la mémoire ontologique est faite pour le refuser. |
| **Statut d'un fait** | Les données fédérées sont mises sur le même plan. | Trois garanties jamais mélangées : *derivable* (rejouable), *observed* (une mesure datée sur un digest), *normative* (un expert validé). La portée fait partie du fait. |
| **Capitaliser** | Les « shared benchmarks » et le vote communautaire sont humains et hors bande. | Une **méthode** gèle les décisions et non les chiffres : slots `given` / `derived` / `fixed`, et une valeur témoin n'est jamais un défaut. |
| **Preuve et reproductibilité** | Absente du schéma. | Provenance avec les octets conservés, capsules rejouées avec un `$HOME` vide, comparaison des résultats et non du code de sortie. |

S'y ajoutent trois différences structurelles :

- **Un seul couplage fixe.** Quatre verbes (`submit`, `poll`, `fetch`,
  `cancel`) séparent les agents de l'exécution. Changer SLURM pour autre chose ne
  touche rien au-dessus.
- **Souveraineté.** Un pack ne livre jamais de modèle : le LLM de l'utilisateur
  passe en premier. Un pack qui sort du sandbox doit déclarer
  `surface: privileged`.
- **Un existant, pas un projet.** Ce qui est dessiné correspond à du code et des
  tests de ce dépôt, alors que Materia est un schéma cible.

**Ce que Materia fait mieux, honnêtement :** la fédération multi-institutionnelle
(NOMAD, EOSC, Zenodo/HuggingFace), la couche communautaire, et les modèles de
fondation en couche de service. ExaNum n'a pas d'équivalent aujourd'hui.
L'argument de supériorité porte sur la **profondeur et la fiabilité**, pas sur
l'ampleur de la fédération.

## 9.2 Le graphique ExaNum seul

Même forme que l'original de Materia : des couches numérotées, des conteneurs
imbriqués, des flèches bidirectionnelles. Texte en anglais.

![ExaNum — architecture en couches](../assets/exanum_architecture_layers.png)

Source éditable : [`exanum_architecture_layers.svg`](../assets/exanum_architecture_layers.svg).

| Couche | Contenu |
|---|---|
| 1 | Researcher / User |
| 2 | Head Agent, avec Method Lookup et Machine Check à ses côtés |
| 3 | Ontological Memory (derivable / observed / normative) et Specialist Packs, dont Remote Execution en pointillé `privileged` |
| 4 | Execution (les quatre verbes, Apptainer/Docker, remotemanager) et Memory & Proof (Provenance, Capsules, Methods) |
| 5 | Contracts : digest d'image, ontologie OWL/TTL, format de méthode, schéma de provenance |

Seul ce qui existe dans le dépôt est dessiné : QE, ParaView, HPC Infrastructure,
Methods Index et Remote Execution. BigDFT n'a pas de pack ici et n'y figure donc
pas.

## 9.3 Le mélange des deux : un noyau ExaNum, une périphérie Materia

![Architecture hybride](../assets/hybrid_architecture_layers.png)

Source éditable : [`hybrid_architecture_layers.svg`](../assets/hybrid_architecture_layers.svg).

La légende distingue deux types de boîtes. Les boîtes bleues sont **construites
et testées dans ce dépôt**. Les boîtes vertes en pointillé sont des **cibles
reprises de la vision fédérée, pas encore construites**.

Elles ne sont pas présentées comme de l'existant. Une architecture qui promet ce
qu'elle n'a pas serait précisément le défaut qu'ExaNum reproche aux résultats
sans provenance.

| Couche | Ce qui est gardé d'ExaNum | Ce qui est repris de Materia |
|---|---|---|
| 1. User | Question, correction, validation, retour du résultat avec son origine. | Idem. |
| 2. Orchestrateur | Head agent, qui consulte une méthode avant de planifier. | **Data SubAgent** (requêtes fédérées via MCP) et **Partner Agents** (outils externes via A2A). |
| 3. Connaissance | Packs spécialistes : 1 conteneur = 1 pack, et Remote Execution `privileged`. | **Federated Data Space** (NOMAD/AFLOW, EOSC, NFDI-MatWerk) et **packs de modèles de fondation**. |
| 4. Confiance | Mémoire ontologique (derivable / observed / normative), provenance, capsules, méthodes. | Rien : c'est la couche que Materia n'a pas. |
| 5. Exécution | Les quatre verbes, Apptainer/Docker, remotemanager. | **Open & Collaborative** : dépôts ouverts, revue communautaire, benchmarks partagés. |
| 6. Contrats | Digest d'image, ontologie OWL/TTL, schémas de méthode et de provenance. | Export **JSON-LD / DCAT-AP**. |

### Les trois soudures

Le mélange tient parce que chaque emprunt à Materia est branché sur un mécanisme
ExaNum qui le rend fiable :

1. **Les données fédérées entrent comme `observed`.** Un import depuis NOMAD est
   une mesure attribuée, avec sa portée. Il n'est jamais promu en `normative`
   sans validation. Sans cela, la fédération apporterait de l'ampleur au prix de
   la rigueur.
2. **Les benchmarks partagés sont des capsules rejouables.** Materia propose des
   « shared benchmarks » communautaires. Ici, ce sont des capsules rejouées avec
   un `$HOME` vide, comparées sur les résultats et non sur le code de sortie.
3. **La revue communautaire alimente la garantie `normative`.** Le vote
   délibératif de Materia devient la source de validation d'un fait de portée
   générale. Il est ainsi relié à un statut précis, au lieu de rester une
   discussion de plateforme.

Les modèles de fondation de Materia suivent la même logique : ce sont des packs
identifiés par un digest, donc des experts qui peuvent refuser. Ils ne sont pas
des services anonymes appelés par protocole.

## 9.4 Statut

- Les boîtes vertes sont des **propositions**, pas du code. Faire du mélange une
  direction réelle suppose de décider lesquelles entrent dans `Architecture.md`
  et lesquelles restent des idées.
- Ce document n'a pas modifié `Architecture.md` ni les autres chapitres ; il
  s'ajoute à la documentation avec ses deux figures dans `documentation/assets/`.
