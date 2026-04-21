 
# Palier 3 — Interface Unifiée, Vue Expérimentateur & Agent Multimodal

**Durée cible :** 3 à 4 mois après validation du Palier 2  
**Objectif stratégique :** Faire converger les deux mondes. Le numéricien et l'expérimentateur travaillent sur la **même plateforme**, partagent les **mêmes artefacts**, et peuvent se passer le relais sans friction. La plateforme devient un véritable **système d'exploitation pour la science des matériaux**.

---

## 🎯 Objectif principal

À la fin du Palier 3, deux scénarios doivent fonctionner de bout en bout, **sur la même interface**, **avec des artefacts partagés** :

> **Scénario numéricien :** *"Regarde tous les matériaux pour lesquels on a des spectres Raman expérimentaux mais pas encore de calcul de phonons. Lance les calculs manquants sur le cluster le plus disponible."*

> **Scénario expérimentateur :** *"Affiche-moi le spectre Raman de BaTiO₃ que j'ai mesuré hier, compare-le aux phonons calculés, et explique-moi les pics que je ne comprends pas."*

Ces deux scénarios **s'alimentent mutuellement** : le calcul lancé par le numéricien devient la référence consultée par l'expérimentateur le lendemain.

---

## 📦 Périmètre du Palier 3

### ✅ Inclus
- **Interface unifiée complète** avec panneaux activables (Chat, Canvas, Code, Viz, Artefacts)
- **Agent multimodal** (analyse XRD, Raman, spectres, images MEB...)
- **Vue Expérimentateur** complète (filtres NL, overlays, annotations, comparaisons)
- **Vue Numéricien** enrichie (notebook embarqué, batch sur tableaux de molécules)
- **Partage d'artefacts inter-profils** (le code du numéricien devient outil de viz de l'expérimentateur)
- **Ingestion de données expérimentales** dans AOM Matériaux
- **Ontologies v0.2** (enrichissement + alignement partiel EMMO/NOMAD)
- **Store de provenance complet** (artefacts citables, sessions reproductibles)
- **Panneau Canvas/DAG** (visualisation de l'état des workflows agentiques)
- **Gestion des droits par utilisateur** (lecture/écriture sur les artefacts)

### ❌ Explicitement hors périmètre
- Publication automatique vers des journaux scientifiques → post-MVP
- Support d'autres codes de simulation (VASP, QE) en production → post-MVP  
  *(architecture prête, mais les adaptateurs spécifiques sont laissés à des sprints dédiés)*
- Apprentissage machine sur les données agrégées (ML interatomic potentials...) → roadmap long terme
- Déploiement multi-instances / SaaS → post-MVP

---

## 🧱 Composants à construire

### 1. Interface Unifiée — panneaux activables

**Philosophie :** une seule application web, un seul contexte de session, des panneaux qui s'ouvrent selon le besoin. Pas de "mode expérimentateur" et "mode numéricien" comme deux apps séparées, mais une **densité de surface technique progressive**.

**Panneaux définis :**

| Panneau | Toujours visible | Activable | Public cible |
|---|---|---|---|
| **Chat** | ✅ | — | Tous |
| **Canvas/DAG** | ❌ | ✅ | Tous |
| **Viz/Données** | ❌ | ✅ | Expérimentateurs |
| **Code/Notebook** | ❌ | ✅ | Numériciens |
| **Artefacts** | ❌ | ✅ | Tous |
| **AOM Explorer** | ❌ | ✅ (admin) | Développeurs |

**Règles d'or de l'UI :**
- L'expérimentateur n'a **jamais besoin** d'ouvrir le panneau Code pour utiliser la plateforme
- Le numéricien peut **toujours ouvrir le capot** et voir le code généré ou exécuté
- Chaque réponse agentique dans le chat est **accompagnée d'un artefact cliquable** qui ouvre le panneau correspondant
- L'état de la session est un **DAG visible** dans le Canvas, jamais une liste de messages linéaire

**Stack UI recommandée :**
- **Framework** : Next.js (App Router) + TypeScript
- **Streaming** : Vercel AI SDK (compatible avec l'endpoint OpenAI de slapsci)
- **Viz scientifique** : Plotly.js (spectres, courbes DFT) + Three.js / 3Dmol.js (structures 3D)
- **Notebook embarqué** : Marimo (réactif, reproductible, plus adapté que JupyterLite pour ce contexte)
- **Canvas/DAG** : ReactFlow (visualisation des états d'agents)
- **Composants** : shadcn/ui (maintenable, accessible)

---

### 2. Agent Multimodal — le cœur de la Vue Expérimentateur

**Rôle :** interpréter, analyser et contextualiser des données expérimentales dans le cadre scientifique du projet. C'est **l'agent le plus différenciant** de la plateforme : un LLM générique ne peut pas faire ce que fait cet agent, parce qu'il s'appuie sur les AOM (contexte matériaux, calculs précédents) et sur des outils de traitement signal spécialisés.

#### 2a. Capacités par type de donnée

**XRD (Diffraction des Rayons X) :**
- Ingestion : fichiers `.xy`, `.dat`, `.ras`, `.xrdml`
- Prétraitement automatique : correction de fond, lissage (Savitzky-Golay), normalisation
- Analyse : identification des pics (recherche de maxima), indexation via comparaison à l'AOM Matériaux
- Sorties : identification de phases, paramètres de maille estimés, qualité cristalline, comparaison avec diffractogrammes calculés (si disponibles)
- Tool sous-jacent : `pymatgen.analysis.diffraction` + `xrayutilities`

**Raman :**
- Ingestion : fichiers `.txt`, `.csv`, `.spe`, `.wdf` (Renishaw)
- Prétraitement automatique : soustraction de fluorescence, correction cosmique, calibration
- Analyse : identification des modes, comparaison avec modes calculés (phonons DFT)
- Sorties : attribution des pics à des modes vibrationnels, détection d'impuretés, comparaison expé/calcul
- Tool sous-jacent : `rampy` ou pipeline custom + données phonons de l'AOM Matériaux

**Images (MEB, TEM) :**
- Capacités Palier 3 : description qualitative par le LLM multimodal (via slapsci), identification de morphologies, détection d'artefacts évidents
- Capacités quantitatives (mesure de taille de grains, FFT...) : **Palier 4**

**Spectroscopies génériques (UV-Vis, IR, XPS) :**
- Ingestion de fichiers tabulaires
- Comparaison à la littérature via AOM Matériaux
- Annotation collaborative : l'utilisateur peut taguer des régions d'intérêt

#### 2b. Architecture de l'agent multimodal

```
Fichier uploadé (ou chemin BDD)
        │
        ▼
┌─────────────────────┐
│  Preprocessor Tool  │  → outils Python spécialisés
│  (type détection +  │     (rampy, pymatgen, scipy)
│   nettoyage auto)   │
└─────────────────────┘
        │  données nettoyées + métadonnées
        ▼
┌─────────────────────┐
│  LLM Multimodal     │  → via slapsci
│  (via slapsci)      │     (Claude, GPT-4o, Gemini...)
│  Analyse + contexte │
└─────────────────────┘
        │  hypothèses + requêtes contextuelles
        ▼
┌─────────────────────┐
│  AOM-Query          │  → AOM Matériaux (phonons, BDD)
│  (comparaison       │     AOM Code (scripts viz validés)
│   calcul/expé)      │
└─────────────────────┘
        │  réponse enrichie + artefacts
        ▼
┌─────────────────────┐
│  Panneau Viz        │  → graphique interactif
│  (rendu + filtres)  │     avec annotations
└─────────────────────┘
```

#### 2c. Outils MCP à ajouter dans `tools_for_agent`

| Tool | Description |
|---|---|
| `exp.xrd.analyze` | Analyse complète d'un diffractogramme |
| `exp.raman.analyze` | Analyse complète d'un spectre Raman |
| `exp.compare` | Comparaison expérimental vs calculé (tout type) |
| `exp.preprocess` | Prétraitement d'un fichier de données brutes |
| `exp.ingest` | Ingestion d'une donnée expérimentale dans AOM Matériaux |
| `viz.plot` | Génération d'un graphique interactif (Plotly) |
| `viz.structure3d` | Rendu 3D d'une structure cristalline (3Dmol.js) |
| `viz.filter` | Application d'un filtre sur une visualisation existante |
| `viz.annotate` | Annotation d'une région d'un graphique |
| `viz.overlay` | Superposition de deux courbes (expé + calcul) |

---

### 3. Vue Expérimentateur — parcours complet

**Principe :** l'expérimentateur interagit principalement avec le **Chat** et le **panneau Viz**. Il ne voit du code que s'il le demande explicitement.

#### Flux d'utilisation typique

```
[1] Upload ou sélection de données
     Expérimentateur : "Voici mon spectre Raman de BaTiO₃ mesuré hier"
     → Upload fichier .txt ou sélection depuis la BDD interne

[2] Analyse automatique
     Agent multimodal : analyse, nettoie, identifie les pics
     → Panneau Viz s'ouvre avec le spectre annoté

[3] Contextualisation
     Agent AOM-Query : cherche les phonons DFT disponibles dans AOM Matériaux
     → Overlay automatique expé + calcul si données disponibles

[4] Dialogue en langage naturel
     Expérimentateur : "Ce pic à 520 cm⁻¹, c'est quoi ?"
     Agent : explique le mode vibrationnel, cite la source (calcul DFT ou littérature)

[5] Filtres et exploration
     Expérimentateur : "Montre-moi le même spectre mais pour la phase tétragonale uniquement"
     Agent : modifie le filtre, met à jour le graphique

[6] Comparaison multi-échantillons
     Expérimentateur : "Compare mes 3 mesures avant/après recuit"
     Agent : overlay des 3 courbes, identifie les différences

[7] Annotation et sauvegarde
     Expérimentateur : "Enregistre cette vue avec l'annotation sur le pic à 520"
     → Artefact créé, stocké avec provenance, partageable avec le numéricien
```

#### Filtres de visualisation en langage naturel

C'est une fonctionnalité clé : l'expérimentateur ne configure pas des paramètres, il **décrit ce qu'il veut**.

Exemples gérés :
- *"Lisse le bruit de fond"* → `scipy.signal.savgol_filter` appliqué, paramètres choisis par l'agent
- *"Zoom sur la région 400-600 cm⁻¹"* → `plotly.layout.xaxis.range` mis à jour
- *"Normalise par rapport au pic le plus intense"* → normalisation appliquée
- *"Ajoute les positions des modes calculés en DFT"* → interroge AOM Matériaux, overlay
- *"Compare avec le spectre de référence du RRUFF"* → interroge BDD externe
- *"Exporte en PDF publication-ready"* → génère un fichier haute résolution avec métadonnées

#### Espace d'annotation collaborative

- L'expérimentateur peut **annoter des régions** d'un spectre (note textuelle, tag, lien vers une publication)
- Ces annotations sont **stockées dans AOM Matériaux** (ingestion automatique)
- Le numéricien peut les voir et en tenir compte pour ses prochains calculs
- Chaque annotation porte une **provenance** (qui, quand, sur quelle donnée)

---

### 4. Vue Numéricien — enrichissements Palier 3

Le Palier 1 et 2 ont posé les bases du parcours numéricien. Le Palier 3 ajoute :

#### 4a. Opérations batch sur tableaux

La fonctionnalité demandée dans vos specs initiales : *"Maintenant, fais ce calcul sur toutes les molécules de ce tableau."*

**Flux :**
```
[1] Numéricien : upload d'un CSV/Excel ou référence à une AOM Materials query
     → Tableau de molécules/matériaux s'affiche dans le panneau Viz

[2] Numéricien : "Lance le calcul d'énergie d'atomisation sur toutes les lignes"
     → agent-slapsci crée un Dataset remotemanager avec N runs

[3] Validation HITL (Human-in-the-Loop)
     → L'agent affiche le résumé : "N calculs à lancer, cluster X, ~Y heures CPU"
     → Numéricien valide (ou ajuste N, exclut certaines entrées)

[4] Soumission via remotemanager
     → ds.run() avec N entrées
     → Progression visible dans le Canvas (DAG live)

[5] Rapatriement et ingestion
     → Résultats automatiquement ingérés dans AOM Matériaux
     → Tableau mis à jour avec les valeurs calculées
     → Artefact YAML de provenance pour chaque run
```

**Implémentation :** s'appuie sur le pattern `Dataset` de remotemanager, qui gère nativement les ensembles de runs paramétrés.

#### 4b. Notebook embarqué (Marimo)

- Un panneau **Marimo** peut être ouvert pour tout artefact de code
- Le numéricien peut **modifier les cellules**, relancer, exporter en script Python pur
- Le notebook est **lié à la session** : les variables (matériau sélectionné, paramètres) sont injectées automatiquement par l'agent
- Le notebook finalisé peut être **stocké dans AOM Code** via un bouton "Valider et archiver"

**Pourquoi Marimo plutôt que Jupyter ?**
- Réactivité : modification d'une cellule → mise à jour automatique des cellules dépendantes
- Reproductibilité : pas d'état caché lié à l'ordre d'exécution des cellules
- Exportable en script Python pur (`.py`) lisible sans serveur Jupyter

---

### 5. Partage d'artefacts inter-profils

C'est **la clé de voûte architecturale** du Palier 3 : la sortie de l'un devient l'outil de l'autre.

#### Le cycle de vie d'un artefact

```
┌─────────────────────────────────────────────────────────────┐
│                    SESSION NUMÉRICIEN                       │
│                                                             │
│  lara_hpc génère un script de calcul phonons               │
│       → Artefact A : "phonon_calc_BaTiO3.py"               │
│       → Validé par Alice (numéricien)                       │
│       → Stocké dans AOM Code (hash + provenance YAML)      │
│                         │                                   │
│  remotemanager soumet et rapatrie les résultats            │
│       → Artefact B : "phonon_BaTiO3.json"                  │
│       → Ingéré dans AOM Matériaux                          │
│       → Script de visualisation associé automatiquement     │
└─────────────────────────────────────────────────────────────┘
                          │
                          │  (le lendemain)
                          ▼
┌─────────────────────────────────────────────────────────────┐
│                  SESSION EXPÉRIMENTATEUR                    │
│                                                             │
│  Bob upload son spectre Raman de BaTiO₃                   │
│  Agent multimodal l'analyse                                │
│  Agent AOM-Query trouve l'Artefact B dans AOM Matériaux    │
│  Agent AOM-Code trouve le script de viz associé            │
│       → Overlay automatique Raman expé + phonons DFT       │
│       → Bob voit la comparaison sans ouvrir une ligne code  │
│                                                             │
│  Bob : "Ce pic ne correspond pas, tu sais pourquoi ?"      │
│  Agent : contextualise (structure, température, dopage...)  │
│       → Artefact C : annotation + hypothèse                │
│       → Notifie Alice que sa donnée a été utilisée         │
└─────────────────────────────────────────────────────────────┘
```

#### Règles de partage

- Tout artefact a un **propriétaire**, une **visibilité** (privé/équipe/public) et un **niveau de validation** (draft/validé/déprécié)
- Un artefact ne peut être **référencé dans une publication** que s'il est au statut "validé" avec provenance complète
- La **notification** inter-profils est légère : un bandeau dans l'interface, pas d'email

---

### 6. Panneau Canvas / DAG Workflow

**Rôle :** visualiser l'état réel des workflows agentiques, en temps réel, sans avoir à lire des logs.

**Ce qui s'affiche :**

```
[AOM-Query: BaTiO₃ phonons?] ──✅──▶ [AOM Matériaux: trouvé, 3 calculs]
                                              │
                                              ▼
                                   [Agent lara_hpc: génération script]
                                              │
                                      ✏️ EN COURS...
                                              │
                                              ▼
                                   [Validation utilisateur] ⏳ EN ATTENTE
                                              │
                                              ▼
                                   [remotemanager: soumission] ○ EN FILE
                                              │
                                              ▼
                                   [Résultats: rapatriement] ○ FUTUR
```

**Interactions possibles depuis le Canvas :**
- Cliquer sur un nœud → voir le détail de l'artefact correspondant
- Cliquer sur "Validation utilisateur" → ouvrir le panneau code pour valider
- Relancer un nœud en erreur
- Exporter le DAG complet (JSON) pour la provenance

---

### 7. Store de provenance complet — format final

Le Palier 1 a introduit les YAML `lara_hpc`. Le Palier 3 les **unifie et les étend** à tous les types d'artefacts.

#### Schéma unifié de provenance

```yaml
artifact:
  id: "uuid-v4"
  version: "1.0.0"
  type: "simulation_run | code_snippet | viz | analysis | experimental_data | annotation"
  title: "Calcul phonons BaTiO₃ - PBE/BigDFT"
  
  creation:
    agent: "lara_hpc v0.3.1"
    model: "claude-3.5-sonnet"
    model_version: "20241022"
    user: "alice@labo.fr"
    timestamp: "2025-11-15T14:32:00Z"
    session_id: "uuid-session"
  
  inputs:
    - artifact_id: "uuid-material-ref"
      type: "material"
      description: "BaTiO₃ structure from AOM Materials"
    - artifact_id: "uuid-code-ref"
      type: "code_snippet"
      description: "phonon_calc.py v1.2"
  
  parameters:
    # Contenu YAML lara_hpc (inchangé, juste intégré)
    code: "BigDFT"
    version: "1.9.2"
    functional: "PBE"
    hgrid: 0.35
    cluster: "jean-zay"
    partition: "v100"
    walltime: "04:00:00"
    n_nodes: 2
    n_tasks: 80
  
  outputs:
    - artifact_id: "uuid-result"
      type: "simulation_result"
      path: "results/BaTiO3_phonons.json"
      hash_sha256: "abc123..."
  
  validation:
    status: "validated"  # draft | validated | deprecated
    validated_by: "alice@labo.fr"
    validated_at: "2025-11-15T18:00:00Z"
    method: "human_review"
  
  reproducibility:
    environment_snapshot: "conda_env_snapshot.yaml"
    git_refs:
      - repo: "gitlab.com/l_sim/bigdft-suite"
        commit: "def456"
      - repo: "gitlab.com/l_sim/lara_hpc"
        commit: "ghi789"
    reproduction_command: "python phonon_calc.py --config params.yaml"
  
  citation:
    citable: true
    suggested_cite: "Alice (2025). Phonon calculation of BaTiO₃. [Dataset]. Session uuid-session."
    aom_entry: "materials/BaTiO3/phonons/2025-11-15"
```

Ce format est **le même** quel que soit le type d'artefact. Seuls les champs `parameters` et `outputs` varient.

---

### 8. Ontologies v0.2 — enrichissement ciblé

**Principe :** on enrichit uniquement là où la pratique du Palier 2 a montré des lacunes. On ne théorise pas.

#### AOM Matériaux v0.2 — ajouts

- Concept `ExperimentalMeasurement` (type, instrument, conditions, opérateur, fichier brut)
- Concept `ProcessingStep` (lien entre données brutes et données traitées)
- Relation `comparesTo` entre `ExperimentalMeasurement` et `Calculation`
- Concept `Discrepancy` (écart quantifié entre expé et calcul, avec notes)
- Alignement partiel avec **NOMAD MetaInfo** pour les propriétés calculées

#### AOM Code v0.2 — ajouts

- Concept `VisualizationScript` (spécialisé pour les scripts de rendu)
- Attribut `compatible_with` (liste de types d'artefacts que le script peut visualiser)
- Relation `derivedFrom` (traçabilité entre versions de scripts)
- Alignement partiel avec **schema.org/SoftwareSourceCode** pour l'interopérabilité

#### AOM Infrastructure v0.2 — ajouts

- Concept `StorageSystem` (scratch, home, archive, quotas)
- Concept `Environment` (modules chargés, variables d'environnement type)
- Attribut `maintenance_window` (plages d'indisponibilité connues)

---

## 🔗 Points d'intégration avec les Paliers 1 et 2

| Élément du Palier 1/2 | Évolution dans le Palier 3 |
|---|---|
| AOM Matériaux (calculs seulement) | + données expérimentales, annotations, discrepancies |
| AOM Code (scripts calcul) | + scripts de viz validés par les deux profils |
| tools_for_agent (outils HPC) | + 10 outils expé/viz |
| Interface (chat + panneau code) | + panneau Viz + Canvas + Artefacts |
| Provenance YAML lara_hpc | Schéma unifié pour tous les artefacts |
| Jumeau HPC (état live) | Inchangé, mieux intégré dans le Canvas |
| agent-slapsci | + Agent multimodal + enrichissements batch |

---

## 📋 Livrables concrets

| # | Livrable | Forme |
|---|---|---|
| L1 | Agent multimodal XRD/Raman complet | Service + tools MCP |
| L2 | Panneau Viz avec filtres en langage naturel | Composant front |
| L3 | Panneau Canvas/DAG workflow | Composant front |
| L4 | Panneau Artefacts (navigation, provenance, partage) | Composant front |
| L5 | Marimo embarqué dans le panneau Code | Intégration front |
| L6 | Opérations batch via Dataset remotemanager | Agent + UI |
| L7 | Ingestion de données expérimentales dans AOM Matériaux | Pipeline + API |
| L8 | Store de provenance unifié (schéma + implémentation) | Schéma YAML + backend |
| L9 | Ontologies v0.2 (3 fichiers) | Repo Git versionné |
| L10 | 10 nouveaux tools dans `tools_for_agent` | Merge request |
| L11 | Système de notification inter-profils (léger) | Backend + UI |
| L12 | Démo bout-en-bout des deux scénarios croisés | Vidéo + notebook |
| L13 | Guide utilisateur (expérimentateur + numéricien) | Documentation |
| L14 | Suite de tests de régression (20 cas de référence) | Tests automatisés |

---

## ⚠️ Risques identifiés et mitigations

| Risque | Impact | Mitigation |
|---|---|---|
| Formats de fichiers expérimentaux très hétérogènes | Élevé | Bibliothèque d'adaptateurs extensible ; commencer par XY/CSV/DAT (universels) ; formats propriétaires (.wdf, .spe) en second |
| L'agent multimodal hallucine sur l'attribution des pics | Critique | Toujours afficher le niveau de confiance ; citer la source de comparaison ; mode "je ne sais pas" explicite avec suggestion de consulter un expert |
| L'interface unifiée devient trop complexe pour les expérimentateurs | Élevé | Tests utilisateurs dès les wireframes (pas après le code) ; les panneaux sont **repliés par défaut** ; aucun panneau technique visible sans action volontaire |
| Marimo embarqué : conflits de dépendances Python | Moyen | Environnement isolé (container/sandbox) pour l'exécution ; le notebook tourne côté serveur, pas dans le navigateur |
| Partage d'artefacts : conflits d'édition simultanée | Moyen | Versioning optimiste (last-write-wins avec alerte) ; pas de CRDT nécessaire pour ce volume d'usage |
| Performance Viz sur gros datasets (milliers de points) | Moyen | Downsampling côté serveur avant envoi ; Plotly WebGL pour les gros jeux de données |
| Tests utilisateurs tardifs → refactoring UI coûteux | Élevé | Tests en milieu de palier (semaine 6-7) sur maquettes basse fidélité, pas sur le produit final |

---

## ✅ Critères de succès (Definition of Done)

Le Palier 3 est considéré comme réussi si :

1. **Scénario expérimentateur bout-en-bout** : upload d'un spectre → analyse → overlay DFT → annotation → partage, en moins de 5 minutes sans écrire de code
2. **Scénario numéricien batch** : "Lance ce calcul sur les 20 molécules du tableau" → validation → soumission → suivi dans le Canvas
3. **Partage d'artefacts** : un script validé par un numéricien est utilisé automatiquement par l'agent pour générer une viz demandée par un expérimentateur le lendemain
4. **Provenance complète** : tout artefact peut être retracé jusqu'à son input d'origine, en moins de 3 clics
5. **Filtres NL** : 10 filtres de visualisation exprimés en langage naturel fonctionnent correctement dans 90% des cas testés
6. **Performance** : les panneaux Viz s'ouvrent en < 2 secondes pour 95% des artefacts
7. **Utilisabilité** : un expérimentateur sans formation informatique peut utiliser la plateforme de manière autonome après 30 minutes d'onboarding
8. **Qualité multimodale** : l'agent identifie correctement > 80% des pics principaux sur un jeu de référence de 20 spectres annotés manuellement
9. **Reproductibilité** : tout artefact au statut "validé" peut être reproduced dans un environnement vierge en suivant uniquement son YAML de provenance

---

## 🚦 Jalons intermédiaires suggérés

- **Semaine 1-2** : wireframes UI validés par des utilisateurs représentatifs (1 expérimentateur + 1 numéricien)
- **Semaine 3-4** : agent multimodal XRD en prototype (pipeline de prétraitement + analyse LLM)
- **Semaine 4-5** : panneau Viz avec filtres NL basiques (5 filtres)
- **Semaine 5-6** : agent multimodal Raman + overlay expé/calcul
- **Semaine 6-7** : tests utilisateurs mi-parcours + ajustements UI
- **Semaine 7-8** : panneau Canvas/DAG + opérations batch
- **Semaine 8-9** : store de provenance unifié + panneau Artefacts
- **Semaine 9-10** : Marimo embarqué + partage inter-profils
- **Semaine 10-11** : ontologies v0.2 + ingestion données expérimentales dans AOM
- **Semaine 11-12** : tests de régression (20 cas de référence) + documentation
- **Semaine 12-13** : démo finale + rétro + préparation roadmap post-MVP

---

## 🔮 Ce qui s'ouvre après le Palier 3 — la roadmap post-MVP

Le Palier 3 marque la fin du **MVP**. La plateforme est fonctionnelle, les deux profils sont servis, les artefacts circulent. Ce qui vient ensuite :

| Axe | Description | Horizon |
|---|---|---|
| **Codes supplémentaires** | Adaptateurs VASP, Quantum Espresso, LAMMPS dans AOM Code | Court terme |
| **BDD expérimentales externes** | Connexion RRUFF (Raman), ICDD (XRD), COD | Court terme |
| **ML sur les données agrégées** | Potentiels interatomiques, prédiction de propriétés | Moyen terme |
| **Publication semi-automatique** | Génération de figures publication-ready avec provenance | Moyen terme |
| **Interopérabilité NOMAD/OPTIMADE** | Export/import standards pour la communauté | Moyen terme |
| **Multi-instances / déploiement labo** | Packaging pour déploiement dans d'autres labos | Long terme |
| **Apprentissage des préférences** | L'AOM Code apprend quels scripts un utilisateur préfère | Long terme |

---

> **Note architecturale finale :** Le Palier 3 ne modifie pas les fondations posées dans les Paliers 1 et 2. Il **étend** l'interface, **enrichit** les AOM, et **instancie** de nouveaux agents. C'est la preuve que l'architecture en couches avec contrats MCP était le bon choix : ajouter la vue expérimentateur ne nécessite pas de réécrire le moteur HPC, juste d'ajouter des tools et des panneaux.
