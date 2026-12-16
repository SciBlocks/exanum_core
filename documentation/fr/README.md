# ExaNum — documentation (version française)

> **Version de présentation.** La référence du dépôt reste la version anglaise,
> dans le dossier parent : `CLAUDE.md` impose l'anglais pour tout ce qui est
> produit ici. Ce dossier est une traduction destinée à présenter l'approche,
> pas une seconde source de vérité. En cas de divergence, l'anglais fait foi.

> **Sur la branche `thin-server`**, la page Terminal, JupyterLab, docker-ctrl,
> gateway-node et les conteneurs qu'ils lançaient sont **supprimés**
> (2026-12-16, `documentation/security/remaining-work.md`). Les passages qui les
> décrivent valent pour `main`, la plateforme mono-utilisateur, qui les garde.

**ExaNum** est une plateforme agentique pour la science des matériaux numérique.
Un agent de tête parle à l'utilisateur et connecte des **packs** — des agents
spécialistes qui connaissent chacun un code, une infrastructure, un métier — au
fur et à mesure que la conversation en a besoin. Ce que le travail produit est
capitalisé sous forme de **méthodes** (la procédure, généralisée et validée par
un humain) et de **capsules** (le calcul, gelé et rejouable).

---

## Ordre de lecture

| # | fichier | ce qu'il répond | public |
|---|---|---|---|
| 1 | [`01-philosophie.md`](01-philosophie.md) | Pourquoi ça existe, quel problème c'est attaqué, ce que ça refuse d'être | tout le monde — commencer ici |
| 2 | [`02-architecture.md`](02-architecture.md) | Quels processus tournent, qui appelle qui, comment se déroule un tour | architectes, intégrateurs |
| 3 | [`03-packs.md`](03-packs.md) | Ce qu'est un pack, packs système vs packs ajoutés, comment on en construit un | mainteneurs de packs |
| 4 | [`04-methodes-et-capsules.md`](04-methodes-et-capsules.md) | Comment la connaissance est capitalisée : méthode, capsule, instanciation | scientifiques, méthodologistes |
| 5 | [`05-execution-et-provenance.md`](05-execution-et-provenance.md) | Où tournent les calculs, et ce qui en est enregistré | HPC, reproductibilité |
| 6 | [`06-interface.md`](06-interface.md) | Les écrans, les gestes, et ce que chacun engage | UX, préparation de démo |
| 7 | [`07-interfaces-techniques.md`](07-interfaces-techniques.md) | Surface HTTP, flux d'événements, configuration, stores | développeurs |
| 8 | [`08-feuille-de-route.md`](08-feuille-de-route.md) | Ce qui est construit, ce qui est dû, ce qui a été rejeté — **dont la mémoire partagée des résultats** | pilotage |

---

## La version en trois minutes

```mermaid
flowchart TB
    U["Utilisateur"] -->|question| H["Agent de tête<br/>system_packs/conversation"]
    H -->|"use_pack"| P1["quantum_espresso<br/>connaît le code"]
    H -->|"use_pack"| P2["hpc_infrastructure<br/>connaît les machines"]
    H -->|"use_pack"| P3["remote_execution<br/>lance le calcul"]
    H -->|"find_method"| M["Bibliothèque de méthodes<br/>procédures validées"]
    P3 --> C["Conteneur<br/>docker ou apptainer"]
    C --> R["Résultats dans /workspace"]
    R --> PR["Provenance + magasin d'objets"]
    PR --> CAP["Capsule — gelée, rejouable"]
    CAP --> M
    M -.->|"lue avant toute planification"| H

    classDef agent fill:#1f6feb22,stroke:#1f6feb
    classDef store fill:#8957e522,stroke:#8957e5
    class H,P1,P2,P3 agent
    class M,PR,CAP store
```

Quatre affirmations tiennent l'ensemble :

1. **L'expertise est empaquetée, pas promptée.** Un pack embarque une mémoire
   ontologique construite à partir de la documentation du code lui-même — pas un
   paragraphe de prompt système.
2. **La couche agent ne parle jamais à un ordonnanceur.** Elle parle à quatre
   verbes : `submit`, `poll`, `fetch`, `cancel`. Le transport en dessous sera
   remplacé ; rien au-dessus ne bouge.
3. **Une méthode gèle les décisions et leurs propriétaires ; un script gèle les
   nombres.** Cette distinction, c'est tout le format de méthode.
4. **Un résultat qu'on ne peut pas tracer est un résultat qu'on ne peut pas
   défendre.** Chaque tour écrit un enregistrement de provenance ; chaque octet
   qu'il nomme est conservé ; un calcul gelé se rejoue avec un `$HOME` vide et se
   compare sur ses résultats, jamais sur son code de sortie.

---

## État de ce document

Écrit contre l'arbre de travail au moment de la rédaction :
**387 tests passent ici** (`uv run python -m pytest -q`), **73 dans `pack-kit`**
depuis que la machinerie a son propre dépôt, ~421 dans `agent-slapsci`,
typecheck frontend propre. Quand quelque chose est conçu mais pas
construit, c'est dit dans la même phrase.
</content>
