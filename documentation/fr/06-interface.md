# 6 — L'interface utilisateur

React + Vite, `platform-server/frontend/src/`. Cinq pages dans la barre latérale,
un contexte de session, et une règle qui gouverne l'essentiel : **la plateforme
compose des interfaces, elle ne les réécrit pas.**

---

## 6.1 Carte des écrans

```mermaid
flowchart TB
    APP["App.tsx — SessionProvider + Shell"]
    APP --> CH["Chat<br/>la conversation, le transcript, Capitaliser"]
    APP --> PK["Packs<br/>les spécialistes et leurs propres panneaux"]
    APP --> ME["Méthodes<br/>la bibliothèque et les calculs gelés"]
    APP --> TE["Terminal<br/>shell + un onglet par sidecar, environnements génériques"]
    APP --> WO["Workspace<br/>l'arbre de fichiers et le rendu intelligent"]
    CH -.->|"un conteneur lancé depuis Packs<br/>s'amarre sous le chat"| DK["DockedContainer"]
    APP -.-> SOON["Provenance · HPC — réservés, désactivés"]
```

`SessionProvider` (`session.tsx`) possède ce dont chaque page a besoin : la
session, la liste des sidecars, le catalogue générique, et les actions
(`startSidecar`, `startPackContainer`, `stopSidecar`, `detachTerminal`,
`launchNative`). Il sonde les sidecars toutes les 10 s, et toutes les 2 s tant
qu'un est en `pulling`, pour que la pastille bascule vite en « running » après un
pull de `.sif` en tâche de fond.

Les pages restent **montées et cachées** (`display: none`) plutôt que démontées :
un terminal qui se remonte perd son tampon, et une iframe de panneau qui se remonte
relance une page qui met des dizaines de secondes à charger.

---

## 6.2 Chat — la conversation

Le compositeur, le catalogue d'outils, la session et l'annulation d'un tour
appartiennent à cette plateforme. **Le rendu, non.**

`Transcript.tsx` embarque `public/transcript/` — trois fichiers copiés
**verbatim** depuis `agent_slapsci/gui/transcript`, dont la GUI bureau se sert
aussi. Un navigateur appelle `window.transcript.setHost(obj)` et le fichier ne
demande aucune modification. Les événements voyagent donc **bruts** : noms natifs,
aucune couche de traduction.

> **Ne jamais forker `public/transcript/`.** `index.html` est la seule exception,
> et c'est une *soustraction* : la copie retire le
> `<script src="qrc:///qtwebchannel/qwebchannel.js">` amont, qui ne se résout que
> dans Qt. Copiez `transcript.css` et `transcript.js` ; faites un diff sur
> `index.html` et attendez-vous exactement à cette ligne.

Un rendu maison antérieur interprétait le flux lui-même — accumuler le texte,
ouvrir une carte sur `tool_call_start`, la fermer sur `tool_call_end`. Il couvrait
quatre types d'événements et laissait tomber tout le reste : `thinking`,
`approval_requested`, `choice_requested`, et le champ `agent` qui permet à une
délégation de s'afficher comme son propre fil plutôt qu'en bruit entrelacé.

### Ce que porte l'en-tête du chat

- **le modèle et les outils** que le tour a réellement reçus, depuis la trame
  `meta` ;
- **`tools_skipped`** — les entrées que le catalogue offrait et qu'un bloc
  `native:` ne peut pas exprimer. Signalées plutôt qu'écartées : un outil que
  l'utilisateur a coché et n'a jamais eu est pire qu'un outil refusé à voix haute ;
- **un compteur de tokens** — entrée et sortie séparées jusqu'à l'écran (prix
  différents, énergie différente), `null` jusqu'au premier appel modèle, et `null`
  il reste avec un fournisseur qui n'en rapporte pas. *Non mesuré* ne doit pas
  s'afficher comme *mesuré à zéro*.

### Stop

Le bouton prend la place d'Envoyer pendant qu'un tour tourne. Il appelle
**`POST /chat/cancel` d'abord**, puis annule le flux — jamais l'inverse. Annuler le
`fetch` ne fait que couper le lecteur SSE ; le tour est une `asyncio.Task` sur le
contrôleur et continuerait à appeler des outils et à payer des tokens sans personne
pour regarder. L'annulation publie `TURN_ENDED`, donc le flux se termine tout seul ;
l'abort n'est gardé que pour le cas où la requête d'annulation elle-même échoue.

### Une boîte scrollable dans le transcript rend la page non scrollable

Le navigateur verrouille un geste de molette sur le premier élément qui le
consomme, donc avec le pointeur sur un bloc `overflow: auto` plafonné, la page
s'arrête net dès que ce bloc atteint sa propre fin. Mesuré sur `.tool-out` : 320 px
de haut, 43 % de la fenêtre, six occurrences dans une conversation — rapporté comme
*« le chat se fige et je n'arrive pas à atteindre le bas »*. Corrigé en amont en
retirant le plafond ; le `<details>` autour faisait déjà ce travail. `.ask-preview`
garde le sien exprès — les boutons de sa carte doivent rester à l'écran.

### Un résultat d'outil tronqué doit dire qu'il l'a été

`MAX_RESULT_CHARS = 4000` borne ce qui voyage vers une UI, et `ToolResultInfo`
porte `truncated`, `total_chars` et le texte entier dans `full`. Le rendu
n'affichait que `result`, donc un fichier s'arrêtait en milieu de phrase et le
lecteur prenait la troncature pour le contenu. Corrigé en amont.

---

## 6.3 Capitaliser — le dialogue de promotion

Un bouton à côté du compositeur, qui ouvre `MethodReview.tsx` (982 lignes — le plus
gros composant, et celui où le geste se produit réellement).

```mermaid
flowchart LR
    S1["1 — distiller<br/>le transcript de la session propre au distillateur"]
    S2["2 — revoir<br/>calculs choisis · slots en formulaire · problèmes · voisins"]
    S3["3 — geler<br/>les jobs de cette session, attacher une capsule"]
    S4["4 — publier<br/>dans method_library/"]
    S1 --> S2 --> S3 --> S4
```

Points de conception, chacun ayant d'abord été un bug :

- **Les échecs du distillateur voyagent sur le flux** en trame `error` que le
  transcript sait déjà rendre, sous la réponse qui l'a causée — et `distil()` reste
  sur l'étape qui montre ce transcript au lieu d'avancer vers un éditeur vide. Un
  échec attrapé, journalisé et abandonné donnait **aucun brouillon et aucune
  raison**, indiscernable d'un bouton qui ne fait rien.
- **Un `useCallback` avec `[]` gèle les props du PREMIER rendu**, et le chat
  apprend son id de session à la première trame `meta`. `MethodReview` se monte
  avec la page, bien avant qu'une session existe, donc `load` capturait
  `sessionId = null` pour de bon : chaque requête partait vide, le backend
  répondait `this_session: false` pour chaque job, et l'étape 3 annonçait *« aucun
  run à geler dans cette session »* à propos d'une session qui venait d'en lancer
  deux — pendant que `distil()`, lisant depuis la portée du rendu, emportait
  précisément les calculs que l'écran de gel ne voyait pas.
  **Une partie d'un dialogue juste et une autre fausse sur le même fait, c'est une
  fermeture périmée, pas un backend.**
- **Un rechargement qui relit le fichier défait ce que le clic vient
  d'attacher.** `freeze()` posait la capsule puis appelait `load()`, qui la
  réassigne depuis le `reference.capsule` du brouillon — nul sur un brouillon frais.
  Recharger d'abord, attacher ensuite. La forme générale : **dans un dialogue où un
  état est à la fois récupéré et choisi, chaque récupération doit savoir laquelle
  des deux elle a le droit de gagner.**
- **Les calculs choisis sont montrés en premier.** Lesquels constituent la méthode
  est le seul jugement que fait le distillateur, et rien ne l'affichait — donc un
  mauvais choix (la tentative exploratoire plutôt que le calcul qui a établi le
  résultat) atteignait la bibliothèque sans être vu.
- **Le formulaire de slots passe par le modèle, en Python**
  (`POST /methods/promotion/draft/slot`). Un formulaire qui réécrirait du YAML dans
  le navigateur serait une seconde implémentation d'un format que
  `methods/model.py` possède — et la première chose qu'il perdrait serait le corps,
  que ce format garde octet pour octet.
- **Les voisins sont affichés au-dessus de l'éditeur**, parce que la réponse
  correcte la plus fréquente à « enregistre cette méthode » est d'en enrichir une
  qui existe déjà.

---

## 6.4 Packs — les spécialistes

```mermaid
flowchart TB
    L["Liste : nom · version · description · alias · surface"]
    L --> C{"conteneur déclaré ?"}
    C -->|oui| RUN["« Lancer » — POST /sessions/id/sidecars avec le pack<br/>s'amarre sous l'onglet Chat"]
    C -->|non| CONS["consultation seule — hpc_infrastructure connaît des machines qu'il ne fait pas tourner"]
    L --> T["Onglets — RENDUS DEPUIS LES DESCRIPTEURS DU BACKEND"]
    T --> P1["Mémoire (UI graphe always-on-memory, iframe proxifiée)"]
    T --> P2["…ce qu'un futur kit déclarera"]
    T --> P3["Dialogue / … — onglets plateforme, désactivés tant que non tranchés"]
    L --> ADD["« + » — conteneurs disponibles, réunis depuis tous les packs catalogues"]
```

**La règle à ne pas casser dans `Packs.tsx` :** les onglets viennent de
`GET /packs/{nom}/panels`, que le backend tient de `pack_kit.panels`. Un kit qui
arrive demain avec un composant inconnu gagne son onglet sans qu'une ligne de TSX
ne bouge.

Une iframe ne peut pas poser d'en-tête `Authorization`, ni ses sous-requêtes. Donc
`POST …/open` — une requête qui, elle, porte un vrai en-tête — démarre le panneau
et pose un **cookie** de portée `/`, que l'iframe renvoie ensuite toute seule. Ce
cookie n'est accepté **que par le proxy des panneaux**, jamais par `require_user`
globalement : élargir l'authentification de toute l'API à un cookie ouvrirait chaque
POST au CSRF pour le confort d'une iframe.

`POST …/open` est séparé du proxy pour une seconde raison : le front peut afficher
*« démarrage… »* pendant les dizaines de secondes que met le serveur de mémoire à
charger ses modèles d'embedding, plutôt qu'une iframe blanche.

### Le bouton « + »

`GET /packs/available-containers` fusionne ce que la mémoire de chaque pack
catalogue connaît, dédupliqué sur la référence d'image **sans son tag** — deux
catalogues décrivant la même image décrivent une seule chose installable. Le pack
qui l'a nommée est conservé comme provenance, et `installed_as` nomme le pack qui
l'enveloppe déjà, parce qu'un simple « installé : oui » laisserait l'utilisateur
chercher lequel.

Lu **structurellement dans le graphe**, pas via `query_memory` : la valeur de ces
lignes est que chaque URL est exacte, et une recherche sémantique renvoie une
paraphrase servie par un processus qui passe des dizaines de secondes à charger des
modèles.

---

## 6.5 Méthodes — la bibliothèque et les calculs gelés

Une **page de la plateforme, pas un panneau de pack**. Le contrat
`pack_kit.panels` existe pour embarquer l'interface propre d'une bibliothèque ; la
bibliothèque de méthodes n'en a pas, et elle est servie par les routes `/methods` et
`/capsules` de cette plateforme. La faire passer par le point d'entrée ajouterait
une indirection et rien d'autre.

Deux moitiés, et la seconde justifie la page :

| moitié | ce qu'elle montre |
|---|---|
| **Méthodes** | ce qui existe, avec ses slots. En ouvrir une renvoie le fichier **verbatim** — une procédure résumée est une procédure fausse. Les lignes disent *sans capsule — une affirmation* et *non validée* quand c'est le cas. |
| **Capsules** | les calculs gelés, chacun avec un bouton **Rejouer** qui exécute la recette de vérification avec un `$HOME` vide et montre la **comparaison résultat par résultat**, jamais le code de sortie. |

> C'est ici que *« un lecteur vérifie en réexécutant plutôt qu'en faisant
> confiance »* cesse d'être une phrase dans un document.

**Consulter est une consultation ; capitaliser est une action sur une session** et
vit à côté du compositeur. Il n'y a délibérément pas de bouton « créer une
méthode » ici : ce serait un second chemin vers le même objet, et un seul des deux
passe par la revue.

---

## 6.6 Terminal

`xterm.js` sur un WebSocket vers `gateway-node`. Un onglet pour le conteneur shell
persistant, plus un par capacité de sidecar :

| capacité | onglet |
|---|---|
| `terminal` | un onglet PTY |
| `web` | une iframe via `/web/{session}/{sidecar}/` — le `base_url` de JupyterLab est réglé exactement sur ce chemin, slash final compris |
| `native` | **pas d'onglet** : une fenêtre X11 apparaît sur le bureau de l'hôte |

N'importe quel terminal peut être **détaché** dans l'émulateur natif de l'hôte
(`POST …/detach-terminal`).

**Cet onglet est aussi là où vivent les environnements génériques.** Python,
JupyterLab et Alpine ne sont pas sur la page Packs pour une bonne raison — un
conteneur générique n'enveloppe aucun code, donc pas d'ontologie, pas de mémoire,
pas de pack — mais « pas là » était devenu « nulle part » : `session.tsx`
récupérait `/sidecars/catalog` et **aucun composant ne le lisait**, donc ils étaient
inatteignables et `startSidecar` n'avait jamais eu d'appelant. Ils vivent ici
maintenant, là où on va quand ce qu'on veut est un shell. En démarrer un déclare
aussi la machine par défaut, donc c'est ce qui débloque l'agent de tête.

---

## 6.7 Workspace

Arbre `react-arborist` sur `/sessions/{id}/workspace/tree`, plus un **rendu
intelligent** choisi par extension :

| fichiers | rendu |
|---|---|
| `.xyz` `.cif` `.pdb` | 3Dmol.js, 3D interactif |
| `.csv` `.tsv` | TanStack Table — tri, pagination |
| `.md` | vue Markdown |
| `.html` | iframe sandboxée (exports Plotly/Bokeh) |
| code / texte | Monaco, chargé paresseusement, éditable |
| images | blob URL |
| tout le reste | un repli qui le dit |

C'est le même répertoire que chaque conteneur monte à son propre chemin, donc **ce
que l'utilisateur parcourt est ce qui a réellement tourné.**

---

## 6.8 Modale Outils

`ToolsModal.tsx` sur `/tools/catalog` et `/me/tools`. Par utilisateur : quelles
entrées de catalogue sont activées, quelles fonctions à l'intérieur, quelles clés
API sont posées (écriture seule — un secret n'est jamais reservi en clair), et
**quels packs sont désactivés**.

Un pack est installé pour le déploiement et écarté par utilisateur : l'objectif est
de tenir le vocabulaire d'un spécialiste à l'écart quand on n'en veut pas — un pack
infrastructure qui répond sur les files d'attente pendant qu'on écrit un fichier
d'entrée, c'est du bruit, et pire, du bruit qui a l'air autorisé. Les packs
désactivés sont **cachés de `list_packs` et refusés par `use_pack`**, parce que les
cacher seulement laisserait un modèle libre d'en attacher un par son nom.

---

## 6.9 Pièges frontend à connaître avant d'éditer

**`apiFetch` préfixe déjà `/api`, et TypeScript ne vous le dira jamais.**
`auth.ts::buildRequest` fait ``fetch(`/api${path}`)``, donc
`apiFetch("/api/methods")` demande `/api/api/methods` — ça typecheck, ça build, et
ça 404 seulement à l'exécution. Chaque appel s'écrit `apiFetch("/methods/…")`. Le
`fetch` nu de `Chat.tsx` pour le flux SSE est l'exception et écrit le préfixe
lui-même.

**`position: absolute; inset: 0` s'ancre à la fenêtre quand rien d'autre n'est
positionné.** `.terminal-host` et `.web-pane-iframe` reposent sur
`.terminal-hosts` en `position: relative`. Déposés dans un nouveau conteneur sans
elle, ils recouvraient tout l'écran — ce qui ressemble à un bug du nouveau composant
et est une ligne manquante dedans.

**Borner un contrôle en le retirant rend toute lecture de ce contrôle
optionnelle.** L'UI mainteneur supprime les éléments `[data-capability]` que le
serveur n'a pas accordés. `graphUrl()` lisait toujours le champ de surcharge
d'ontologie, obtenait `null`, levait, et `loadGraph()` mourait avant d'assigner
`src` : le graphe n'apparaissait jamais, sans erreur visible. La suppression reste
le bon choix — un « Clear All » grisé invite à une question dont la réponse est
« cette route n'existe pas dans ce processus » — mais chaque `getElementById` sur
un élément borné doit tolérer `null`.

**pyvis va chercher sur le réseau sauf si on le lui interdit.** Son défaut
`cdn_resources="local"` émet un `<script src="lib/bindings/utils.js">` relatif à
côté d'un fichier que `render_net` lit puis supprime, plus vis-network depuis
cdnjs. Utilisez `in_line`. Sur un réseau fermé, l'échec n'est pas une erreur mais un
**blocage** : chaque requête attend son timeout, et un graphe qui met vingt secondes
se lit comme cassé.
</content>
