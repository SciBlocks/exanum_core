 
# Palier 2 — Introduction des AOM et du Jumeau Numérique HPC

**Durée cible :** 2 à 3 mois après validation du Palier 1  
**Objectif stratégique :** Passer d'un système "hardcodé" à un système "interrogeable". L'agent ne sait plus parce qu'on le lui a dit dans son prompt, mais parce qu'il interroge des mémoires persistantes structurées par ontologie.

---

## 🎯 Objectif principal

À la fin du Palier 2, un numéricien doit pouvoir poser la requête suivante **sans qu'aucune information cluster, matériau ou code ne soit écrite en dur** dans le système :

> *"J'ai une molécule X, trouve-moi le bon code pour calculer son énergie d'atomisation et le bon cluster disponible, puis lance le calcul."*

Le système doit résoudre cette requête en orchestrant **trois interrogations d'AOM** + **une interrogation du jumeau numérique** + **une soumission via remotemanager**.

---

## 📦 Périmètre du Palier 2

### ✅ Inclus
- **AOM Infrastructure** (instanciation de `hpc_center_monitoring` en production)
- **AOM Matériaux** (nouvelle instance d'`always-on-memory-slapsci`)
- **AOM Code** (nouvelle instance d'`always-on-memory-slapsci`)
- **Jumeau numérique HPC** (état live via SSH + commandes Slurm)
- **Agent AOM-Query unifié** (routage des requêtes vers la bonne AOM)
- **Ontologies minimales** (v0.1) pour les trois AOM
- **Extension de `tools_for_agent`** avec les nouveaux outils d'interrogation
- **Panneau AOM Explorer** dans l'interface (vue debug/admin pour inspecter les mémoires)

### ❌ Explicitement hors périmètre
- Agent multimodal (XRD, Raman) → **Palier 3**
- Vue Expérimentateur complète → **Palier 3**
- Visualisations avancées → **Palier 3**
- Ontologies exhaustives (on reste minimal) → **évolution continue post-Palier 3**
- Multi-tenancy avancé → **post-MVP**

---

## 🧱 Composants à construire

### 1. AOM Infrastructure — passage en production

**Base existante :** `hpc_center_monitoring` + `always-on-memory-slapsci`

**Travail à réaliser :**
- Configurer l'`IngestAgent` pour scraper les pages des 2-3 centres HPC prioritaires (IDRIS, TGCC, CINES ou vos clusters internes)
- Définir l'**ontologie v0.1** (voir section Ontologies)
- Paramétrer le `ConsolidateAgent` avec un cycle hebdomadaire (les infos HPC changent peu)
- Exposer le `QueryAgent` via un serveur MCP / endpoint API
- **Séparation critique** : cette AOM ne contient que l'**information statique** (architecture des nœuds, partitions, modules disponibles, politiques de queue, documentation). L'état dynamique (charge, files d'attente, quotas) est géré par le jumeau numérique.

**Livrable :** un service `aom-infra` interrogeable avec une API stable.

---

### 2. AOM Matériaux — nouvelle instance

**Base :** clone d'`always-on-memory-slapsci` avec une nouvelle ontologie

**Sources d'ingestion :**
- **BDD internes** : résultats des calculs BigDFT précédents (logfiles YAML produits par PyBigDFT)
- **BDD externes via OPTIMADE** : Materials Project, AFLOW, OQMD (protocole standardisé)
- **Résultats expérimentaux** : à terme, mais hors Palier 2

**Travail à réaliser :**
- Adaptateurs d'ingestion pour chaque source (logfiles BigDFT → mémoire structurée)
- Ontologie v0.1 (voir section dédiée)
- `ConsolidateAgent` qui **détecte les lacunes** : "matériau X a une énergie totale mais pas de bandgap calculé"
- `QueryAgent` capable de répondre à : *"quels calculs manquent sur [matériau]"*, *"liste les matériaux avec bandgap entre 1 et 2 eV calculés en PBE"*

**Point d'attention :** le `ConsolidateAgent` consomme du LLM via slapsci. Budgéter le coût en tokens et le rendre configurable (passer à un modèle local pour les gros volumes).

**Livrable :** un service `aom-materials` avec ingestion automatique des nouveaux logfiles BigDFT.

---

### 3. AOM Code — nouvelle instance (catalogue sémantique)

**Base :** clone d'`always-on-memory-slapsci`

**Philosophie (clarifiée avec vous) :** cette AOM ne **stocke pas** le code, elle **catalogue** les dépôts Git et leur sait-faire. Elle répond à : *"quel dépôt contient une fonction qui calcule un bandgap avec BigDFT ?"*

**Sources d'ingestion :**
- Scans de dépôts Git sélectionnés (votre écosystème L_Sim : `bigdft-suite`, `PyBigDFT`, `remotemanager`, `v_sim`, `atlab`, vos dépôts `lara_hpc`...)
- READMEs, docstrings, noms de fonctions, exemples de tutoriels
- Métadonnées : licence, dernière mise à jour, statut de validation

**Travail à réaliser :**
- Scraper Git spécialisé (au-delà du simple clone : parsing AST Python pour extraire signatures et docstrings)
- Ontologie v0.1 focalisée sur le lien **"capacité scientifique ↔ dépôt/fonction"**
- `QueryAgent` capable de répondre à des requêtes du type : *"je veux calculer une énergie d'atomisation sur une molécule, quelle fonction utiliser ?"*

**Livrable :** un service `aom-code` qui retourne, pour une intention scientifique, un ou plusieurs dépôts/fonctions candidats avec leur niveau de confiance.

---

### 4. Jumeau numérique HPC — composant nouveau

**Rationale :** l'état dynamique d'un cluster n'est pas scrapable depuis une page web. Il faut des commandes live via SSH.

**Ce que fait le jumeau :**
- Se connecte en SSH au cluster (credentials par utilisateur, conformément à votre modèle)
- Exécute des commandes Slurm/PBS à la demande : `sinfo`, `squeue`, `sacct`, `sshare`
- Parse la sortie et retourne une réponse structurée
- **Ne persiste pas** (ou très peu, cache court de quelques minutes max)
- Est exposé comme un **tool** dans `tools_for_agent` : `hpc.status(cluster_id)`, `hpc.queue_info(cluster_id, partition)`, `hpc.user_quota(cluster_id, user)`

**Différence avec l'AOM Infra :**

| Aspect | AOM Infra | Jumeau HPC |
|---|---|---|
| Nature | Statique, connaissance | Dynamique, état |
| Source | Scraping web + doc | SSH + commandes live |
| Fréquence maj | Hebdomadaire | À la demande |
| Persistance | Longue (graphe) | Cache court |
| Exemple requête | "Quels modules BigDFT sur cluster X ?" | "Combien de nœuds libres sur partition gpu maintenant ?" |

**Livrable :** un service `hpc-twin` avec API REST + tools MCP.

---

### 5. Agent AOM-Query unifié

**Rôle :** router intelligemment une question utilisateur vers la/les bonne(s) AOM.

**Pourquoi c'est nécessaire :** un utilisateur ne devrait pas dire "interroge l'AOM Matériaux". Il dit *"quels calculs sur BaTiO₃ ?"* et le routeur comprend qu'il faut interroger **AOM Matériaux** (pour les calculs déjà faits) et potentiellement **AOM Code** (pour savoir comment les rejouer).

**Implémentation :** un agent dans `agent-slapsci` qui :
1. Analyse l'intention via le LLM
2. Décide quelle(s) AOM interroger
3. Agrège les réponses
4. Retourne une synthèse

**Livrable :** un agent supplémentaire dans `agent-slapsci`.

---

### 6. Extension de `tools_for_agent`

Ajouter les tools suivants, tous exposés au format MCP :

| Tool | Description |
|---|---|
| `aom.infra.query` | Interroger l'AOM Infrastructure |
| `aom.materials.query` | Interroger l'AOM Matériaux |
| `aom.materials.find_gaps` | Identifier les calculs manquants pour un matériau |
| `aom.code.query` | Interroger l'AOM Code |
| `aom.code.find_function` | Trouver une fonction par intention scientifique |
| `hpc.status` | État live d'un cluster |
| `hpc.queue_info` | Info sur une partition |
| `hpc.user_quota` | Quota restant d'un utilisateur |

---

## 🧬 Ontologies minimales v0.1

**Principe directeur :** 15-25 concepts maximum par AOM. Mieux vaut enrichir par la pratique que concevoir en chambre.

### Ontologie AOM Infrastructure

Concepts clés :
- `HPCCenter` (nom, organisation, URL doc)
- `Cluster` (nom, centre parent, architecture)
- `Partition` (nom, type de nœud, limites de temps, politique)
- `NodeType` (CPU/GPU, nb cœurs, RAM, accélérateurs)
- `SoftwareModule` (nom, version, dépendances, commande de chargement)
- `QueuePolicy` (max_jobs, max_walltime, priorité)
- `AccessMethod` (SSH host, bastion, authentification)

Relations : `hasPartition`, `providesModule`, `runsOn`, `managedBy`.

### Ontologie AOM Matériaux

Concepts clés :
- `Material` (formule, structure, source)
- `Structure` (type cristallin, groupe d'espace, paramètres de maille)
- `Calculation` (type, méthode, fonctionnelle, code utilisé)
- `Property` (énergie totale, bandgap, phonons, etc.)
- `CalculationStatus` (done, failed, missing)
- `Provenance` (qui, quand, avec quel script, hash YAML)

Relations : `hasProperty`, `computedBy`, `derivedFrom`, `missingCalculation`.

**Point clé** : l'ontologie doit faciliter les requêtes "quels calculs manquent" → besoin d'un concept explicite `ExpectedCalculation` vs `PerformedCalculation`.

### Ontologie AOM Code

Concepts clés :
- `Repository` (URL Git, organisation, licence)
- `Module` (chemin dans le repo, langage)
- `Function` (nom, signature, docstring)
- `ScientificCapability` (ex: "atomization energy", "bandgap calculation", "structure relaxation")
- `InputFormat` / `OutputFormat`
- `ValidationStatus` (untested, tested, production)
- `RequiredCode` (BigDFT, VASP, QE...)

Relations : `providesCapability`, `dependsOn`, `usesCode`, `validatedBy`.

---

## 🔗 Points d'intégration avec le Palier 1

Le Palier 1 a livré un walking skeleton avec infos cluster hardcodées. Dans le Palier 2 :

1. **Suppression du hardcodage** : les infos cluster sont remplacées par des appels à `aom.infra.query` + `hpc.status`
2. **Enrichissement du flux lara_hpc** : avant de générer le YAML, lara_hpc interroge `aom.code.find_function` pour voir si une fonction existe déjà
3. **Stockage automatique en AOM Matériaux** : chaque résultat de calcul remontant via remotemanager est automatiquement ingéré dans l'AOM Matériaux
4. **Nouveau panneau UI "AOM Explorer"** : mode admin/debug pour visualiser les trois graphes de connaissance

---

## 📋 Livrables concrets

| # | Livrable | Forme |
|---|---|---|
| L1 | Service `aom-infra` en production | Container + API |
| L2 | Service `aom-materials` avec ingestion auto des logs BigDFT | Container + API |
| L3 | Service `aom-code` avec catalogue initial de 10 dépôts | Container + API |
| L4 | Service `hpc-twin` avec tools MCP | Container + API |
| L5 | Agent `AOM-Query` intégré dans `agent-slapsci` | Code + prompts |
| L6 | 3 fichiers d'ontologie v0.1 (YAML/OWL) dans un dépôt dédié | Repo Git versionné |
| L7 | `tools_for_agent` étendu (8 nouveaux tools) | Merge request |
| L8 | Panneau "AOM Explorer" dans l'UI | Composant front |
| L9 | Démo bout-en-bout du scénario cible | Vidéo + notebook |
| L10 | Documentation utilisateur du nouveau flux | Markdown |

---

## ⚠️ Risques identifiés et mitigations

| Risque | Impact | Mitigation |
|---|---|---|
| Coût en tokens des `ConsolidateAgent` (3 AOM tournant en continu) | Élevé | Cycle de consolidation configurable ; modèle local (Ollama) pour la consolidation par défaut ; metrics sur tokens consommés |
| Ontologies qui dérivent sans contrôle | Moyen | Versioning strict (semver) ; PR obligatoire pour modifier ; tests de régression sur les requêtes |
| Divergence AOM Infra (statique) / Jumeau HPC (dynamique) | Moyen | Règle claire : la doc → AOM, les commandes live → jumeau. Jamais l'inverse |
| Scraping Git fragile si parsing AST trop ambitieux | Moyen | Commencer par docstrings + noms de fonctions ; AST en v0.2 |
| Utilisateur ne comprend pas *pourquoi* l'agent a choisi tel cluster | Élevé | Réponses de l'agent **citent systématiquement** la source (ex: "selon AOM Infra v2025-11-15, partition gpu sur cluster X…") |
| Authentification SSH multi-utilisateurs pour le jumeau | Moyen | Chaque utilisateur fournit ses credentials ; pas de mutualisation ; cohérent avec votre modèle "droits par individu" |

---

## ✅ Critères de succès (Definition of Done)

Le Palier 2 est considéré comme réussi si, **sans aucune info hardcodée** :

1. Un utilisateur tape *"quel statut des calculs sur H₂O ?"* → l'agent interroge AOM Matériaux et répond avec citations
2. Un utilisateur tape *"lance un calcul d'énergie d'atomisation sur N₂"* → l'agent enchaîne : AOM Code (trouve la fonction) → AOM Infra (choisit un cluster) → Jumeau HPC (vérifie disponibilité) → lara_hpc (génère) → remotemanager (soumet)
3. Les trois AOM sont interrogeables en < 2 secondes pour 95 % des requêtes
4. Un nouveau cluster peut être ajouté à l'AOM Infra sans modifier le code des agents (juste scraping + consolidation)
5. Un nouveau dépôt Git peut être ajouté à l'AOM Code en < 5 minutes de configuration
6. Chaque réponse agent cite explicitement la ou les sources AOM utilisées
7. Le panneau "AOM Explorer" permet de naviguer dans les trois graphes de connaissance

---

## 🚦 Jalons intermédiaires suggérés

- **Semaine 2-3** : ontologies v0.1 validées en atelier, repo dédié créé
- **Semaine 4-5** : AOM Infra en production + jumeau HPC fonctionnel
- **Semaine 6-7** : AOM Matériaux avec ingestion automatique
- **Semaine 8-9** : AOM Code + catalogue initial
- **Semaine 10** : Agent AOM-Query unifié + intégration
- **Semaine 11** : Panneau UI + tests bout-en-bout
- **Semaine 12** : Démo, documentation, rétro

---

## 🔮 Ce qui s'ouvre après le Palier 2

Une fois le Palier 2 livré, deux axes deviennent possibles en parallèle :

- **Palier 3A — Vue Expérimentateur** : agent multimodal XRD/Raman, panneaux viz, filtres NL
- **Palier 3B — Enrichissement sémantique** : passage des ontologies v0.1 à v0.2 avec alignement EMMO/NOMAD pour l'interopérabilité externe

Le Palier 2 est donc le **pivot** qui rend le reste du projet possible : sans mémoires interrogeables, la vue expérimentateur ne serait qu'un chatbot déconnecté.
