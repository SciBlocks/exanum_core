# Évolution de l'interface — vision adoption scientifique

> Document de réflexion daté 2026-04-23. Complémente `Architecture_palier_1.md` (section "Vision agent BYOC + apptainers comme outils + triplet-store") en se concentrant sur la **couche UI/UX** : comment rendre la plateforme adoptable par des numériciens **et** des expérimentateurs, au-delà de la base technique déjà construite (chat, terminal polymorphe, workspace, sidecars Docker + Apptainer).

---

## Le vrai enjeu : vaincre la "blank chat box"

La base technique actuelle (Chat + Terminal + Workspace + sidecars hybrides) est **complète techniquement** mais ressemble à un IDE de développeur. Le numéricien peut s'y retrouver ; l'expérimentateur fuit. Trois risques d'abandon, par ordre de gravité :

1. **"Par où je commence ?"** — pas d'entrée guidée, le user doit inventer son prompt.
2. **"Je ne sais pas ce qu'il fait."** — trust surface insuffisante quand un LLM génère un input QE ou modifie des données expérimentales.
3. **"C'est pour les devs, pas pour moi."** — terminal visible = barrière psychologique forte chez les expérimentateurs.

Trois risques → trois axes d'UI à poser **par-dessus** ce qui existe, sans jeter la base.

---

## Axe 1 — Entrées guidées par persona + recipe shelf

### Au premier login : choix de posture

Deux cartes, pas plus : **"Je fais des calculs"** (numéricien) / **"J'analyse des données"** (expérimentateur). Ce choix n'est pas enfermant — il configure juste :

- **Quels sidecars pré-proposés** (numéricien : `qe`, `jupyter` ; expé : un viewer spectres + `jupyter` + `ovito` quand il sera dispo).
- **Quels exemples/templates** apparaissent dans le chat.
- **Quel layout par défaut** (numéricien : terminal visible ; expé : terminal replié, workspace au centre).
- **Quel ton adopte le chat conseiller** (le numéricien veut les flags, l'expé veut le résultat).

### Une étagère de "recettes" (gros apport adoption)

Sur l'écran d'accueil, 6-10 **cartes de tâches concrètes** curées :

> - "Calcule l'énergie d'atomisation d'une molécule"
> - "Compare mon spectre Raman à la base DFT"
> - "Optimise une géométrie avec QE"
> - "Identifie les phases dans mon diffractogramme XRD"
> - "Trouve un matériau qui a telle propriété" (via Materials Project / OPTIMADE)
> - "Calcule les modes phonons d'un cristal"

Cliquer une carte → préremplit le chat + lance les sidecars nécessaires + pose un squelette de workspace + oriente vers le bon viewer de sortie. Chaque recette est un **YAML stocké** :

```yaml
# recipes/raman_comparison.yaml
name: raman_comparison
persona: experimentator
display_name: "Compare mon spectre Raman à la base DFT"
estimated_time: "~2 min après upload"
inputs_expected:
  - kind: file
    formats: [".xy", ".csv", ".txt"]
    hint: "spectre Raman expérimental"
sidecars_required: [jupyter]
chat_prompt_template: |
  L'utilisateur a uploadé un spectre Raman dans {workspace_path}.
  Lis-le, identifie les pics principaux, interroge la BDD matériaux
  pour trouver des candidats, génère un plot de comparaison dans
  /workspace/<user>/raman/compare.png.
output_viewer: spectra_overlay
```

Ces recettes sont **le premier contenu du triplet-store centralisé** : la couche "conseiller" peut dire *"il existe une recette qui fait ça, ou si tu veux plus de contrôle va en chat libre"*.

### Implication architecturale

- Nouveau registre `platform-server/backend/recipes/` (YAML) — même logique que `sidecars.yaml`, curé par l'équipe.
- Extension du chat serveur : injecter les recettes pertinentes dans le system prompt quand le user choisit sa posture.
- Persona stockée dans le profil user (Keycloak claim custom ou table côté backend).

---

## Axe 2 — Trust surface : "montre-moi le code avant de le lancer"

**Le point le plus important** pour la crédibilité chez les scientifiques. Jamais de soumission silencieuse.

### Pattern "generate → review → run"

Quand Claude Code (container user) ou le chat (serveur) génère un input QE ou un script python, **ne pas l'exécuter directement** — l'ouvrir dans le panneau Workspace (Monaco est déjà là) avec un bandeau de revue :

```
┌─────────────────────────────────────────────┐
│ ✎ calc.qe.in — généré par l'agent           │
│                                             │
│ [contenu éditable dans Monaco]              │
│                                             │
│ [Lancer sur jean-zay-cpu ▾] [Modifier] [✗] │
└─────────────────────────────────────────────┘
```

Le user **doit cliquer** pour lancer. Il peut éditer. C'est un pattern que les numériciens reconnaissent — ils ont toujours édité leurs inputs à la main. On leur donne un assistant qui écrit un **premier jet**, pas un oracle qui décide.

### Pour les expérimentateurs : preview avant transformation

Avant toute transformation de leurs données (lissage, déconvolution, normalisation, baseline correction), afficher : *"je vais appliquer `savgol_filter(window=11, polyorder=3)`, voici un aperçu du résultat, OK ?"*. Case *"ne plus demander pour cette session"* pour les users confiants.

### Implication architecturale

- **Mode d'interception** côté Claude Code : intercepter les `Write`/`Run` avant exécution, pousser dans une queue côté frontend, le user valide. Pattern connu (= "plan mode" de Claude Code), à réutiliser/adapter.
- Côté chat serveur : tout `materials.fetch` ou `workspace.write` est déjà explicite, rien à changer. Ce sont les opérations **lourdes ou transformatives** qui ont besoin du gate.
- Queue de "pending approvals" côté backend, poussée en SSE au frontend.

---

## Axe 3 — Layout adaptatif + résultats-first

### Ne pas imposer les 3 panneaux en permanence

Proposition de layout contextualisé :

```
┌─────┬──────────────────────────────────┐
│ S   │  Zone centrale (contextuelle)    │
│ I   │                                  │
│ D   │  - mode chat       : chat plein  │
│ E   │  - mode viz        : viewer 3D/  │
│ B   │                      spectres    │
│ A   │  - mode code       : Monaco      │
│ R   │  - mode run        : dashboard   │
│     │                      avec live   │
│     │                      logs + plots│
│ SC  ├──────────────────────────────────┤
│     │  Dock bas (toujours présent,     │
│     │  collapsable) : Chat compact +   │
│     │  Terminal + Workspace            │
└─────┴──────────────────────────────────┘
```

- **Dock bas** (façon VS Code terminal) rend les outils présents mais non invasifs.
- **Zone centrale** s'adapte à l'état du travail — on ne regarde jamais un chat et un viewer molécule en même temps, ça n'a pas de sens cognitif.
- Le user peut détacher/réarranger (power user), mais le défaut est contextuel.

### Vue "Run dashboard" — manquante et critique

Quand un calcul tourne sur cluster, montrer **une carte dédiée** :

```
🟢 h2o-atomization · jean-zay-cpu · 00:04:12
   SCF iter 12/60, ΔE = 1.3e-5
   [courbe de convergence live, plot ΔE vs iter]
   [Voir log] [Abort] [📋 Provenance en cours]
```

Pour le scientifique, *voir sa convergence en direct* est énorme — c'est ce qu'il fait aujourd'hui via `tail -f` dans un terminal SSH. Remplacer ça par une jolie courbe de convergence + un log replié = **gain immédiat perçu**, un des premiers "waouh" possibles pour fidéliser.

### Résultats-first : auto-open du viewer

Quand un calcul finit, **ouvrir le viewer approprié** sans que le user ait à chercher :
- optimisation géométrie → 3Dmol avec la structure finale (+ RMSD vs structure initiale)
- calcul de bandes → plot de bandes
- phonons → spectre + modes animables (plus tard)
- spectre Raman expé → overlay avec la BDD DFT

Cela se branche sur le **type sémantique du résultat** (détecté via extension + contenu + recette employée), pas juste l'extension. Chaque recette YAML déclare son `output_viewer`.

---

## Axe 4 — Provenance visible mais pas bruyante

La provenance YAML est déjà écrite. Ne pas la montrer brute. Pattern :

- **Badge discret** à côté de chaque artefact du workspace : `✓ reproducible` / `⚠ partial` / `—`
- **Click → panneau latéral** avec la chaîne visuelle :
  ```
  structure (mp-1234) → input QE (généré 2026-04-23) →
  run (jean-zay-cpu, 4 CPU × 2h12) → result.yaml (SHA abc…)
  ```
  + bouton "Télécharger YAML brut" pour les power users.
- **Export citable** : bouton **"Copier citation BibTeX"** qui inclut hash artefact + version code + cluster + DOI (si connu). **Énorme pour l'adoption académique** — c'est la fonctionnalité qui fait que le scientifique recommande l'app à son collègue parce qu'elle fait gagner 20 min à chaque soumission d'article.
- **"Rejouer cette session"** : dropper un YAML provenance dans l'app → reconstruit le workspace minimal pour rerunner.

---

## Axe 5 — Onboarding : un workspace démo pré-rempli

Premier login : le workspace n'est **pas vide**. Il contient un exemple jouet :

```
/workspace/<user>/
├── demo/
│   ├── water.xyz              ← une structure
│   ├── water-calc.py          ← un script PyBigDFT commenté
│   ├── water-result.yaml      ← un résultat déjà calculé
│   └── water-provenance.yaml  ← la provenance correspondante
└── my-work/                   ← vide, pour le user
```

Le chat peut dire *"ouvre `demo/water.xyz` et explique-moi ce qu'il y a dedans"* — le user voit immédiatement la boucle fonctionner **sans rien lancer**. Friction zéro. Idéal pour les expérimentateurs qui hésiteraient à polluer leur dossier avec leurs vraies données tant qu'ils ne sont pas rassurés.

Un démo *par persona* peut même se justifier : démo numéricien (H₂O optimisation + atomization) vs démo expé (spectre Raman SiC + comparaison DFT).

---

## Récapitulatif architectural

| Élément | Où | Effort | Impact adoption |
|---|---|---|---|
| Choix de persona au login | Frontend + user profile | Faible | **Haut** |
| Registre de recettes YAML | `backend/recipes/` + chat serveur | Moyen | **Très haut** |
| Intercept generate→review→run | Claude Code hooks + frontend queue | Moyen-fort | **Très haut** |
| Run dashboard (convergence live) | Frontend + tail logs gateway | Moyen | Haut |
| Auto-open viewer par type | Smart renderer étendu + détection sémantique | Faible-moyen | Moyen |
| Provenance badges + citation BibTeX | Frontend workspace + YAML reader | Faible | Haut (académique) |
| Démo pré-remplie au login | Backend seed | Très faible | Haut |
| Layout adaptatif zone centrale | Frontend refacto modéré | Moyen | Moyen-haut |

---

## Priorisation proposée (progression 3 paliers)

### Palier 1c — ce qui peut être fait dans la continuité
- Démo pré-remplie au login (très faible effort, gros effet)
- Choix de persona au login
- Registre de 3-4 recettes YAML couvrant les cas les plus demandés
- Provenance badges visibles sur les artefacts

### Palier 2 — consolidation de la confiance
- Pattern generate→review→run (Claude Code + chat serveur)
- Run dashboard avec convergence live
- Auto-open viewer par type sémantique

### Palier 3 — polish adoption large
- Catalogue de recettes étendu (10-20), alimenté par le triplet-store central
- Export BibTeX / "rejouer cette session"
- Layout adaptatif complet
- Démos par persona

---

## Question ouverte critique

**Quel est le premier utilisateur cible réel pour le dogfood** — un numéricien du labo ou un expérimentateur ?

- **Si expé** : layout par défaut cache le terminal, recette #1 du catalogue = *"Compare mon spectre à la DFT"*, UI d'upload soignée en priorité.
- **Si numéricien** : terminal au centre, recette #1 = *"Génère mon input QE depuis une structure"*, dashboard de convergence live prioritaire.

Ce choix conditionne **quelle UI on polit en premier** et quel effet "waouh" on construit d'abord. Polir les deux en parallèle = effort double et retard d'adoption sur les deux fronts.

---

## Cohérence avec les décisions déjà actées

- **Keycloak** en place → la persona est un claim naturel (custom attribute).
- **Monaco + 3Dmol + TanStack** déjà dans le workspace → le pattern generate→review→run et les viewers sémantiques se greffent dessus sans nouveau stack frontend.
- **Provenance YAML** déjà écrite automatiquement → il reste à la *rendre visible joliment*, pas à la construire.
- **Catalogue sidecars** déjà YAML-driven → le catalogue de recettes suit le même pattern, cohérent.
- **Chat serveur conseiller** (vision 2026-04-23) ← les recettes sont son carburant principal au départ, avant l'industrialisation du triplet-store.
- **Claude Code dans container user** ← la revue avant exécution se pose au bon endroit (hooks Claude Code) et n'ajoute pas de LLM côté serveur.
