# Une plateforme intégrée pour la science des matériaux assistée par agents IA
## Concept, architecture et conditions d'adoption

---

## Pourquoi ce projet existe

Tout chercheur en science des matériaux qui travaille à l'interface entre l'expérience et la simulation numérique connaît bien la situation suivante : une journée de travail commence par extraire manuellement des données d'un spectromètre, les reformater dans un script Python hérité, comparer à la main avec des résultats de calculs stockés dans une arborescence de répertoires dont la logique n'est connue que de leur auteur, puis tenter de soumettre un nouveau calcul sur un cluster dont la documentation a changé depuis la dernière fois. Entre la question scientifique posée le matin et le début de la réponse computationnelle, plusieurs heures se sont écoulées — en tâches de plomberie.

Ce n'est pas un problème de compétence. C'est un problème d'infrastructure.

La communauté a produit des outils remarquables : des codes de simulation matures (BigDFT, VASP, Quantum Espresso), des bibliothèques de traitement de données puissantes (PyBigDFT, pymatgen, ASE), des bases de données structurées (Materials Project, ICSD, NOMAD), des gestionnaires de workflows (remotemanager, AiiDA). Mais ces outils, excellents dans leur domaine respectif, ne se parlent pas naturellement. Chaque chercheur reconstruit, dans son coin, les ponts entre eux. Ce travail n'est ni publié, ni réutilisé, ni mutualisé.

Par ailleurs, l'émergence des grands modèles de langage (LLM) a ouvert une possibilité nouvelle : celle de relier ces outils non plus par du code de glue écrit à la main, mais par des agents capables de comprendre une intention en langage naturel, de choisir les bons outils, et d'orchestrer leur exécution. Cette possibilité est réelle. Elle est aussi, si on n'y prend pas garde, une source de nouveaux problèmes : résultats non traçables, hallucinations silencieuses dans des paramètres de simulation, dette technique accumulée rapidement.

C'est dans cet espace de tension — entre la promesse de l'automatisation agentique et les exigences de rigueur scientifique — que ce projet prend place.

---

## Le concept en une phrase

Construire une plateforme qui **relie l'infrastructure scientifique existante à une couche agentique**, en préservant la traçabilité de chaque action, et en restant utilisable aussi bien par un expérimentateur que par un numéricien.

Cette formulation volontairement sobre cache plusieurs choix architecturaux qui méritent d'être explicités.

---

## Ce que cette plateforme est — et ce qu'elle n'est pas

### Ce qu'elle est

**Un système d'orchestration, pas un système de remplacement.** Les codes de simulation ne sont pas réimplémentés. Les bases de données ne sont pas dupliquées. Les clusters HPC ne sont pas abstraits au point de disparaître. La plateforme agit comme une **couche de coordination** entre des ressources qui existent déjà et des utilisateurs qui savent ce qu'ils veulent obtenir mais passent trop de temps à l'obtenir.

**Un système à mémoire persistante et structurée.** Le cœur de l'architecture n'est pas le LLM — il est interchangeable. Le cœur, ce sont les **mémoires** : trois bases de connaissance spécialisées (infrastructure HPC, matériaux, code scientifique), construites selon des ontologies légères, alimentées en continu par des agents dédiés. Ces mémoires sont ce qui rend le système utile dans la durée, contrairement à un chatbot qui oublie tout à chaque session.

**Un système à provenance obligatoire.** Chaque action agentique — génération de code, soumission de calcul, analyse d'un spectre — produit un enregistrement structuré : qui, quand, avec quel modèle, quels paramètres, quels résultats, validé par qui. Ce n'est pas une fonctionnalité optionnelle ajoutée à la fin. C'est une contrainte architecturale de départ, parce que sans elle, la plateforme ne peut pas prétendre produire de la science.

**Un système human-in-the-loop par conception.** Les agents ne soumettent pas de calculs sans validation explicite de l'utilisateur. Ils ne modifient pas des paramètres physiques sans les exposer. Ils ne choisissent pas un pseudopotentiel sans le justifier. L'automatisation est un outil pour accélérer le travail humain, pas pour le contourner.

### Ce qu'elle n'est pas

**Ce n'est pas un "AI scientist" autonome.** La plateforme n'est pas conçue pour conduire des recherches sans intervention humaine. Elle assiste, propose, exécute — mais la décision scientifique reste avec le chercheur.

**Ce n'est pas une solution universelle clés en main.** Elle est construite sur un écosystème spécifique (BigDFT, remotemanager, les clusters HPC de la communauté francophone). Certains composants sont généralisables ; d'autres sont intentionnellement adaptés à ce contexte. La généralisation excessive est un piège que ce projet cherche explicitement à éviter.

**Ce n'est pas un outil sans dette de maintenance.** Les mémoires vieillissent si elles ne sont pas alimentées. Les ontologies dérivent si elles ne sont pas gouvernées. Les agents se dégradent si les LLM sous-jacents changent. Adopter cette plateforme, c'est aussi adopter la responsabilité de la maintenir.

---

## L'architecture en trois couches

La plateforme s'organise autour de trois couches qui communiquent par des contrats explicites.

**La couche des ressources** regroupe tout ce qui existe déjà : les clusters HPC avec leurs schedulers Slurm, les codes de simulation (BigDFT et ses pairs), les bases de données matériaux internes et externes, les instruments expérimentaux (XRD, Raman, etc.). Cette couche ne change pas. Elle n'a pas besoin de changer.

**La couche agentique** est le nouveau composant central. Elle comprend un fournisseur LLM unifié (slapsci) qui abstrait le choix du modèle, un orchestrateur d'agents (agent-slapsci) qui coordonne les tâches, trois mémoires persistantes (AOM Infrastructure, AOM Matériaux, AOM Code) alimentées et interrogeables en continu, un agent de codage (Claude Code ou équivalent) pour la génération et l'édition de scripts, un agent multimodal pour l'analyse de données expérimentales, et un jumeau numérique pour l'état live des clusters. La communication entre agents et ressources se fait exclusivement via des outils (tools) exposés selon le protocole MCP — ce choix de standardisation est délibéré et discutable architecturalement.

**La couche interface** est une application web à panneaux activables : un chat en langage naturel toujours visible, des panneaux de visualisation, de code, de workflow et d'artefacts qui s'ouvrent selon le besoin. L'interface ne cache pas la complexité au numéricien qui veut l'explorer. Elle ne l'impose pas à l'expérimentateur qui n'en a pas besoin.

---

## Le pari de l'ontologie minimale

L'un des choix les plus importants — et les plus discutables — de cette architecture est le recours à des **ontologies légères et spécialisées** plutôt qu'à des ontologies de référence complètes comme EMMO ou NOMAD MetaInfo.

Ce choix mérite justification. Les ontologies de référence sont rigoureuses et interopérables. Elles sont aussi volumineuses, en évolution permanente, et partiellement incompatibles entre elles sur les points qui intéressent précisément ce projet. Les adopter intégralement en début de projet est un risque d'immobilisme.

L'approche retenue est différente : partir de **20 à 25 concepts par domaine**, définis par la pratique (quelles questions pose-t-on vraiment à ces mémoires ?), versionnés strictement, et enrichis par itération. L'alignement vers les standards de la communauté se fait progressivement, quand les concepts locaux sont stabilisés par l'usage.

Ce n'est pas le choix intellectuellement le plus pur. C'est le choix qui rend le projet livrable.

---

## Ce qui est nécessaire pour que ça marche

### Sur le plan technique

**Un déploiement serveur stable.** La plateforme n'est pas un outil de bureau. Elle requiert des services persistants (les mémoires AOM, le proxy LLM slapsci, le backend API) qui tournent en continu. Un serveur dédié — physique ou cloud — avec au minimum 16 Go de RAM et un stockage persistant est nécessaire. Les mémoires AOM ne sont pas volumineuses en soi, mais elles doivent être disponibles en permanence.

**Un accès SSH aux clusters.** Le jumeau numérique et remotemanager supposent des connexions SSH aux clusters HPC, avec des credentials par utilisateur. Cela nécessite une gestion des clés SSH rigoureuse et une réflexion sur les bastions et proxies propres à chaque centre.

**Un fournisseur LLM choisi et budgété.** slapsci supporte OpenAI, Anthropic, Google, Mistral, Ollama et llama.cpp. Le choix n'est pas neutre : un modèle cloud (Claude, GPT-4) est plus performant mais coûte des tokens ; un modèle local (Ollama, llama.cpp) est gratuit mais suppose du matériel. Les agents de consolidation des AOM consomment des tokens en continu — ce coût doit être estimé et budgété avant déploiement, pas après.

**Une gestion des identités et des droits.** Chaque utilisateur a des credentials propres pour les clusters et des droits propres sur les artefacts. Ce point doit être adressé dès le départ, même simplement (table utilisateurs + rôles dans une base Postgres), pour éviter les problèmes de sécurité et de quota.

### Sur le plan organisationnel

**Un porteur technique identifié.** Cette plateforme n'est pas un outil qu'on installe une fois et qu'on oublie. Les mémoires doivent être alimentées, les ontologies gouvernées, les agents mis à jour quand les LLM évoluent. Il faut qu'une personne ou une petite équipe se sente responsable de sa maintenance dans la durée. Sans porteur identifié, la plateforme se dégradera silencieusement.

**Une validation scientifique des premiers résultats.** Les premiers calculs produits par la plateforme doivent être comparés à des calculs de référence produits par la méthode habituelle. Cet exercice de validation n'est pas optionnel : c'est ce qui permet de faire confiance aux YAML de provenance, de calibrer les garde-fous, et de convaincre les utilisateurs sceptiques.

**Un processus de validation des artefacts.** Qui valide un script généré par lara_hpc avant soumission ? Qui approuve l'ajout d'un nouveau dépôt dans l'AOM Code ? Ces questions semblent triviales au départ et deviennent des sources de friction réelle si elles ne sont pas décidées à l'avance.

### Sur le plan humain

C'est probablement le point le plus sous-estimé dans ce type de projet.

**L'expérimentateur doit faire confiance à une boîte noire partielle.** Quand l'agent multimodal attribue un pic Raman à un mode vibrationnel particulier, l'expérimentateur ne voit pas le raisonnement complet. Il voit une réponse et une source citée. Pour que ça fonctionne, l'agent doit être calibré sur des cas connus, les erreurs doivent être visibles et signalables facilement, et la plateforme ne doit jamais donner l'impression de certitude qu'elle n'a pas.

**Le numéricien doit accepter de perdre du contrôle apparent pour en gagner du réel.** Laisser un agent choisir un cluster ou formater un input VASP peut sembler inconfortable pour quelqu'un qui le faisait à la main depuis des années. Le bénéfice — traçabilité automatique, réutilisabilité, batch sur 50 molécules en une commande — doit être rendu tangible rapidement, dès le Palier 1, sinon l'adoption ne viendra pas.

**La collaboration inter-profils doit être cultivée, pas seulement outillée.** Le principe selon lequel "l'artefact du numéricien devient l'outil de l'expérimentateur" est techniquement réalisable. Il ne se produit pas spontanément. Il faut des pratiques de travail (revues d'artefacts communes, notifications légères, documentation des choix de représentation) que l'outil peut encourager mais pas imposer.

---

## Les limites qu'il faut nommer

Il serait malhonnête de présenter cette architecture sans en nommer les limites.

**Les LLM hallucinent.** Dans le contexte de la simulation numérique, une hallucination sur un paramètre physique peut être indétectable si la vérification humaine est absente. Les garde-fous (validation obligatoire, YAML de provenance, comparaison à des références) réduisent ce risque mais ne l'éliminent pas.

**Les mémoires vieillissent.** Une AOM qui n'est pas alimentée régulièrement devient une source de désinformation. Si les pages web des centres HPC changent et que le cycle de scraping ne tourne plus, les agents prendront de mauvaises décisions sur les clusters disponibles. La fraîcheur des mémoires est une responsabilité opérationnelle permanente.

**L'interopérabilité est partielle.** Cette plateforme est construite autour de l'écosystème L_Sim / BigDFT. L'intégration d'autres codes (VASP, Quantum Espresso) est architecturalement possible — les contrats MCP le permettent — mais nécessite un travail d'adaptation non trivial pour chaque nouveau code.

**Le coût en tokens peut surprendre.** Trois agents de consolidation AOM, un agent multimodal, un agent de codage, un agent d'interrogation : en production active, la consommation de tokens peut être significative. Elle doit être mesurée dès le Palier 1 et des mécanismes de throttling ou de remplacement par des modèles locaux doivent être prévus avant d'être nécessaires.

**La reproductibilité a des limites intrinsèques.** Le YAML de provenance documente tout ce qui est documentable. Mais si le modèle LLM qui a généré un script n'est plus disponible dans six mois (déprécation d'une version API), la reproductibilité exacte de la génération du code n'est plus garantie. Les sorties scientifiques (le calcul, ses résultats) sont reproductibles ; la traçabilité complète de la génération agentique l'est moins.

---

## Les conditions de succès

Ce projet a des chances sérieuses de réussir si trois conditions sont réunies.

**La première est de livrer tôt quelque chose de réel.** Le Palier 1 — un calcul d'énergie d'atomisation soumis de bout en bout avec YAML de provenance — doit être livré avant que quiconque ne soit découragé par la complexité de l'architecture globale. Un "walking skeleton" fonctionnel est plus convaincant que trois mois de conception.

**La deuxième est de ne pas vouloir tout faire en même temps.** L'architecture décrite ici est le résultat de plusieurs mois de réflexion. Elle ne doit pas être implémentée en plusieurs mois. Chaque palier doit apporter une valeur utilisable indépendamment du suivant. Si le Palier 2 ne peut être utile qu'une fois le Palier 3 terminé, c'est que le découpage est mauvais.

**La troisième est de traiter la gouvernance comme un problème technique.** Les ontologies qui dérivent, les artefacts non validés qui s'accumulent, les credentials SSH partagés "provisoirement" : ces problèmes organisationnels ont des solutions techniques (versioning, statuts, gestion des droits). Les ignorer au départ, c'est les retrouver plus tard avec intérêt.

---

## Une remarque finale sur le positionnement

Ce projet ne prétend pas résoudre un problème que personne d'autre n'a vu. Des plateformes comme AiiDA, Atomate, ou les outils de self-driving labs développés dans plusieurs groupes de recherche mondiaux adressent des questions voisines. Ce qui distingue cette approche, c'est la combinaison de plusieurs choix spécifiques : l'usage d'agents LLM comme orchestrateurs plutôt que de workflows prédéfinis, l'intégration de mémoires persistantes ontologiques comme source de vérité, la cible explicite d'une plateforme accessible aux expérimentateurs et pas seulement aux numériciens, et l'ancrage dans un écosystème logiciel existant et maintenu (BigDFT, remotemanager) plutôt qu'une réécriture from scratch.

Ce n'est pas nécessairement la meilleure approche dans l'absolu. C'est celle qui est réaliste pour l'équipe et le contexte qui portent ce projet. Et c'est probablement, en sciences, la contrainte la plus honnête à respecter.
