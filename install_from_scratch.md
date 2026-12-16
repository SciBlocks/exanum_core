# Étape 1 — L'administrateur publie et lance les runtimes (avant le serveur)

## 1a. Récupérer haps

```bash
mkdir -p ~/sciblocks-deploy && cd ~/sciblocks-deploy
git clone https://github.com/SciBlocks-packs/haps.git
cd haps
uv sync
```

## 1b. Voir ce que les packs demandent

```bash
uv run haps scan
```

**Attendu :** pybigdft → pybigdft.compute et pybigdft.dryrun, plus une ligne Asymille … NO SERVICE here. Cette dernière n'est pas une erreur : elle dit qu'aucun service ne sert ce pack.

## 1c. L'image BigDFT

Vous l'avez déjà. Un lien physique évite de retélécharger 1,25 Go et ne prend aucune place :

```bash
mkdir -p services/pybigdft/.images
ln ~/PycharmProjects/Demo_ExaAtow/Demo_3_machines/bigdft_haps_service/.images/*.sif services/pybigdft/.images/bigdft.sif
```

Quelqu'un qui n'a pas l'image ferait `uv run haps pull` à la place.

## 1d. Vérifier sans rien changer

```bash
chmod 600 ~/.config/haps/aqmo-test.env
uv run haps status --env ~/.config/haps/aqmo-test.env
```

Cette commande se connecte au serveur et ne fait que lire.

**Attendu :** not published pour les deux applications, ou ce qui reste de vos essais précédents avec la démo.

Si `WARNING: … runtime(s) of another account` apparaît, votre HAPS_APPLICATION_INSTANCE est déjà prise par quelqu'un d'autre.

## 1e. Publier (une fois)

Publier et faire tourner sont deux gestes séparés. Ainsi, les applications et leurs runtimes gardent les mêmes UUID d'un `serve` à l'autre.

```bash
uv run haps publish --env ~/.config/haps/aqmo-test.env
```

`publish` déclare sur le serveur HAPS chaque application dont un pack a besoin, avec son runtime, puis s'arrête. Il n'y a rien à relancer ensuite.

**Attendu :** une ligne `published …` pour `bigdft` et une pour `bigdft-dryrun`.

Pour vérifier, lancez `uv run haps status --env ~/.config/haps/aqmo-test.env`. Chaque application et chaque runtime y apparaît avec son UUID entre parenthèses. Ces UUID ne changeront plus tant que vous ne dépubliez pas.

Relancer `publish` ne change rien : ce qui est déjà publié est réutilisé tel quel.

## 1f. Servir (aussi souvent que nécessaire)

```bash
uv run haps serve --env ~/.config/haps/aqmo-test.env
```

Laissez ce terminal ouvert : c'est votre machine qui exécutera les calculs.

`serve` réutilise ce qui est publié. Si quelque chose manque, il le publie à l'identique. Puis il démarre les runtimes sur cette machine.

**Attendu :** `── bigdft: checking … is published on …`, puis deux lignes `runtime started`, puis `── serving.`

Les journaux sont dans `~/sciblocks-deploy/haps/state/logs/`.

**Arrêter de servir :** Ctrl-C. Les runtimes s'arrêtent, mais les applications **restent publiées** : `── stopped. The applications stay published…`. Un calcul soumis pendant ce temps attend (état PENDING) le prochain `serve`. Il n'attend toutefois que tant que ses buffers d'entrée vivent, soit une heure au plus. Relancez `haps serve` pour reprendre : mêmes applications, mêmes UUID.

## 1g. Dépublier (seulement pour retirer les applications)

```bash
uv run haps unpublish --env ~/.config/haps/aqmo-test.env
```

`unpublish` supprime les applications, puis leurs runtimes.

**Attendu :** `unpublished application …` et `deleted runtime …`. Ensuite, `haps status` affiche `not published`.

Ne le faites que pour retirer le service, ou pour repartir de zéro. Le prochain `publish` donnera de **nouveaux** UUID.

> N'utilisez pas le serve_remote.sh de la démo en même temps : il publierait les mêmes applications sous la même instance, et les dépublierait en s'arrêtant.

---

# Étape 2 — Le serveur exanum (dans un deuxième terminal)

Les ports 5173, 8000, 9000 et 9001 sont libres.

## 2a. Cloner et installer

```bash
cd ~/sciblocks-deploy
git clone https://github.com/SciBlocks/exanum_core.git exanum
cd exanum
./scripts/dev-install.sh
```

**Attendu :** à la fin, chaque paquet l_sim est marqué ✓ … published, avec aucune ligne checkout.

## 2b. Les dépendances Node

```bash
(cd platform-server/frontend && npm install)
(cd agent-runner/gateway-node && npm install)
```

L'image du shell (`./container-image/build.sh`) ne sert qu'à l'onglet Terminal. Vous pouvez la sauter pour ce test.

## 2c. Le modèle de l'agent

```bash
cp platform-server/backend/server_config.example.yaml platform-server/backend/server_config.yaml
```

Dans `server_config.yaml`, mettez la même valeur que dans votre déploiement habituel :

```yaml
model: "anthropic/claude-sonnet-5"
```

Le préfixe `anthropic/` fait appeler l'API Anthropic directement. Les lignes `base_url` et `api_key` ne servent alors à rien.

Il faut en revanche la clé dans le terminal :

```bash
export ANTHROPIC_API_KEY=...
```

## 2d. Démarrer

```bash
./scripts/dev.sh
```

**Attendu :** dev stack up:, puis ouvrez http://localhost:5173.

Le serveur démarre sans pack spécialiste. Deux packs fournis avec le dépôt apparaîtront quand même sur la page Packs, remote_execution et diamond_catalog, ainsi que methods, qui fait partie de la plateforme.

J'ai remarqué deux défauts de documentation dans le dépôt, que je corrigerai après votre essai :

- server_config.example.yaml propose un modèle ancien ;
- dev.sh annonce un « slapsci-server » qu'il ne démarre pas.

---

# Configuration

| Paramètre | Valeur |
|:---|:---|
| **Name** | `aqmo-test` |
| **Ebservice URL** | `HAPS_SERVERS_EBSERVICE_URL` de votre fichier |
| **Ebuffer URL** | `HAPS_SERVERS_EBUFFER_URL` |
| **Publisher** | `HAPS_MAINTAINER_EMAIL` |
| **Instance** | `HAPS_APPLICATION_INSTANCE` (visible aussi dans la sortie de `haps serve`) |
| **Username** | `HAPS_USER_USERNAME` |
| **Output buffer** | `256` |

Ensuite, saisissez `HAPS_USER_PASSWORD` dans le champ de la clé et cliquez **Save**.

Le bouton **Check** doit lister `bigdft` et `bigdft-dryrun`, marqués `served`.

Lancez ensuite un premier calcul depuis la conversation, par exemple l'énergie de HCl : si un résultat revient, l'installation mono-utilisateur est terminée.

---

# Étape 3 — Le serveur mince et le démon (branche `thin-server`)

Jusqu'ici, un seul processus faisait tout. À partir d'ici, le serveur ne fait que relayer. Le démon fait le travail et garde les données et les clés :

- **le serveur mince** (:8000) authentifie, puis relaie chaque requête vers le démon de l'utilisateur ;
- **le démon** (`exanum-daemon`) tourne chez l'utilisateur et appelle lui-même le serveur : aucun port à ouvrir chez lui. Il garde les packs, les cibles, les clés et les jobs.

Règle des branches, dans tous les dépôts :

- `main` est la version mono-utilisateur. Elle reste déployable telle quelle (étapes 1 et 2).
- `thin-server` est la version multi-utilisateur, avec Keycloak. Elle porte le même nom dans chaque dépôt qu'elle touche : aujourd'hui `exanum` (exanum_core) et `exanum_daemon`.

Tout ce qui suit se fait sur `thin-server`, dans les deux dépôts.

## 3a. Arrêter la pile

Faites Ctrl-C dans le terminal de `dev.sh`. Laissez `haps serve` tourner dans le premier terminal.

## 3b. Passer sur la branche et cloner le démon

```bash
cd ~/sciblocks-deploy/exanum
git fetch
git checkout thin-server
git pull

cd ~/sciblocks-deploy
git clone -b thin-server https://github.com/SciBlocks/exanum_daemon.git
```

Si `exanum_daemon` est déjà cloné, faites-le passer sur la branche :

```bash
cd ~/sciblocks-deploy/exanum_daemon
git fetch
git checkout thin-server
git pull
```

Le démon doit être cloné **à côté** d'`exanum`, dans `~/sciblocks-deploy/exanum_daemon` : c'est là que `dev-install.sh` le cherche.

Si `git checkout` refuse à cause des `package-lock.json` modifiés par `npm install`, annulez ces modifications puis recommencez :

```bash
git restore platform-server/frontend/package-lock.json agent-runner/gateway-node/package-lock.json
```

## 3c. Réinstaller

```bash
cd ~/sciblocks-deploy/exanum
./scripts/dev-install.sh
```

**Attendu :** une ligne `→ exanum-daemon from …/sciblocks-deploy/exanum_daemon (editable, --no-deps)`.

Si elle indique `from github.com/SciBlocks/exanum_daemon@thin-server`, le clone n'est pas au bon endroit. Le démon fonctionnera quand même, mais ne suivra pas vos `git pull` dans `exanum_daemon`.

## 3d. Démarrer en mode mince

Toujours depuis `~/sciblocks-deploy/exanum`, avec `ANTHROPIC_API_KEY` exporté dans ce terminal (c'est le démon qui appelle le modèle) :

```bash
EXANUM_THIN=1 ./scripts/dev.sh
```

`EXANUM_THIN=1` doit être **sur la même ligne** que `./scripts/dev.sh`. Seule sur sa propre ligne, la variable ne s'applique pas à `dev.sh`, qui démarrerait la pile mono-utilisateur sans rien dire.

**Attendu :**

- `starting the thin server on :8000` ;
- `starting the daemon (it dials out to the server)` ;
- `connected to ws://127.0.0.1:8000/daemon/connect as devuser` (la ligne peut arriver après `dev stack up:`) ;
- `dev stack up:`, avec `(thin server; daemon: /api/daemon/status)` sur la ligne `backend`.

Ouvrez http://localhost:5173. La page est la même qu'à l'étape 2, mais chaque requête passe par le serveur jusqu'au démon.

## 3e. Les clés se saisissent dans le terminal

En mode mince, une clé n'est jamais envoyée par le navigateur. Sur la page Execution et dans les outils, le champ de la clé est remplacé par la commande à taper.

En mode `mock`, l'utilisateur reste `devuser` et les données sont rangées au même endroit qu'à l'étape 2. La cible `aqmo-test` et sa clé sont donc déjà là. Pour déclarer une nouvelle cible, remplissez le formulaire comme dans la table **Configuration**, puis donnez sa clé dans un terminal :

```bash
cd ~/sciblocks-deploy/exanum
.venv/bin/exanum-daemon key set haps:aqmo-test       # demande la valeur (HAPS_USER_PASSWORD), sans l'afficher
.venv/bin/exanum-daemon key list                     # quelles clés sont posées, jamais leur valeur
```

Le démon doit avoir démarré une fois avant le premier `key set` : c'est en démarrant qu'il indique où se trouve son magasin de clés. Le démon lit la clé à chaque appel, sans redémarrage.

**Attendu :** **Check** liste `bigdft` et `bigdft-dryrun`, marqués `served`, et le calcul HCl de l'étape 2 fonctionne de nouveau.

---

# Étape 4 — Connexion Keycloak (plusieurs utilisateurs)

Cette étape demande Docker et le port 8080 libre. Les deux clones doivent être à jour sur `thin-server` :

```bash
(cd ~/sciblocks-deploy/exanum && git fetch && git checkout thin-server && git pull)
(cd ~/sciblocks-deploy/exanum_daemon && git fetch && git checkout thin-server && git pull)
```

Si `exanum-daemon login` répond `invalid choice: 'login'`, c'est que `exanum_daemon` n'est pas sur `thin-server`, ou pas à jour.

## 4a. Démarrer Keycloak

Arrêtez d'abord `dev.sh` (Ctrl-C), puis :

```bash
cd ~/sciblocks-deploy/exanum
docker compose -f infra/keycloak/docker-compose.yml down     # retire un ancien conteneur, s'il y en a un
docker compose -f infra/keycloak/docker-compose.yml up -d
```

Keycloak importe le realm `bigdft-platform` **au premier démarrage seulement**. Un ancien conteneur garderait l'ancien realm, d'où le `down` préalable. C'est indispensable depuis le 16 décembre : le realm fait maintenant tourner les jetons du démon (un jeton de rafraîchissement ne sert qu'une fois), et limite sa connexion à 14 jours d'inactivité et 60 jours au plus. Après le `down`, refaites `exanum-daemon login` (étape 4c).

Le démarrage prend environ 30 secondes. Pour vérifier :

```bash
curl -s http://localhost:8080/realms/bigdft-platform | head -c 80; echo
```

**Attendu :** du JSON qui commence par `{"realm":"bigdft-platform"`.

Deux comptes sont fournis : `devuser` / `devuser` et `alice` / `alice`. La console d'administration est sur http://localhost:8080, avec `admin` / `admin`.

## 4b. Démarrer la pile en mode Keycloak

```bash
AUTH_MODE=keycloak EXANUM_THIN=1 ./scripts/dev.sh
```

**Attendu :** `auth mode : keycloak`, et un rappel de la commande `exanum-daemon login`.

Le démon n'a pas encore d'identité. Il l'écrit toutes les 30 secondes et attend : ce n'est pas une erreur.

## 4c. Connecter le démon (une seule fois)

Dans un autre terminal :

```bash
cd ~/sciblocks-deploy/exanum
.venv/bin/exanum-daemon login http://127.0.0.1:8000
```

La commande affiche une adresse et un code. Ouvrez l'adresse dans un navigateur, puis connectez-vous avec le nom d'utilisateur `devuser` et le mot de passe `devuser`. Ce sont des comptes de test, déclarés dans `infra/keycloak/realm-export.json`. Acceptez ensuite l'accès demandé par le démon.

**Attendu :** `Signed in as devuser.`

Dans les 30 secondes qui suivent, le terminal de `dev.sh` affiche `connected to ws://127.0.0.1:8000/… as <un UUID>`.

Le démon garde son accès dans `~/.config/exanum-daemon/credentials.json`, en mode 0600. Les démarrages suivants n'ont plus besoin de `login`. Pour l'oublier :

```bash
.venv/bin/exanum-daemon logout http://127.0.0.1:8000
```

## 4d. Se connecter dans la page

Ouvrez **http://localhost:5173**, avec `localhost` et non `127.0.0.1` : Keycloak n'accepte de renvoyer que vers `localhost`.

La page vous envoie sur l'écran de connexion de Keycloak. Connectez-vous en `devuser` / `devuser`.

**Attendu :** retour dans la plateforme, avec un bouton **Sign out** dans l'en-tête.

## 4e. Un nouvel espace

Avec Keycloak, l'utilisateur est identifié par un UUID, et non plus par le nom `devuser`. Vous arrivez donc dans un espace vide :

1. redéclarez la cible sur la page Execution, avec les valeurs de la table **Configuration**. À la place du champ de la clé, la page affiche la commande à taper ;
2. posez sa clé, **depuis `~/sciblocks-deploy/exanum`** :

   ```bash
   cd ~/sciblocks-deploy/exanum
   .venv/bin/exanum-daemon key set haps:aqmo-test
   ```

   **Attendu :** `haps:aqmo-test: set for <votre UUID>` ;
3. cliquez **Check**, puis relancez le calcul HCl.

`exanum-daemon` n'est pas dans le `PATH` : appelez-le par `.venv/bin/`, ou ajoutez cet alias à votre `~/.bashrc` :

```bash
alias exanum-daemon=~/sciblocks-deploy/exanum/.venv/bin/exanum-daemon
```

Les données du mode `mock` restent rangées sous `devuser`. Vous les retrouvez en relançant sans `AUTH_MODE=keycloak`.

## 4f. Voir un deuxième utilisateur

Ouvrez une fenêtre privée sur http://localhost:5173 et connectez-vous en `alice` / `alice`.

**Attendu :** `daemon not connected`. Alice n'a pas de démon. Elle ne voit rien de `devuser`, et ses requêtes ne sont jamais servies par le démon de `devuser`.

Ne faites pas `exanum-daemon login` en tant qu'alice depuis ce même compte Unix : son accès remplacerait celui de `devuser`. Chaque utilisateur fait tourner son propre démon, chez lui.

## 4g. La page Workspace, et ce qui a disparu

Sur `thin-server`, l'onglet **Terminal**, JupyterLab et docker-ctrl ont été **supprimés** (16 décembre, pour la sécurité : voir `documentation/security/remaining-work.md`). `main` les garde. Il n'y a donc plus d'image du shell à construire, ni de ports 9000/9001 sur cette branche.

1. **Le Workspace :** ouvrez l'onglet **Workspace**. Il lit maintenant votre dossier directement dans le démon.

   **Attendu :** l'arbre des fichiers de l'espace, et un clic sur un fichier l'affiche.

2. **La déconnexion du démon révoque :** `exanum-daemon logout http://127.0.0.1:8000`.

   **Attendu :** `signed out: the sign-in is revoked and forgotten`. Dans la console Keycloak (realm `bigdft-platform`, Sessions), la session hors ligne du démon a disparu. Refaites `exanum-daemon login` pour continuer.

---

# Étape 5 — Le démon installé comme chez un utilisateur (sans clone)

Jusqu'ici, le démon tournait depuis le clone `exanum`, lancé par `dev.sh`. Un utilisateur réel n'a pas de clone : il installe le démon sur sa machine et le connecte à un serveur hébergé ailleurs. Cette étape fait exactement cela, sur votre machine. La page de référence pour l'utilisateur est `docs/user-guide.md` dans `exanum_daemon`.

Il faut : `uv`, `git` et quelques Go d'espace disque. Ni Node.js ni Docker pour le démon (Node.js reste nécessaire pour la page, côté serveur).

## 5a. Le serveur seul

Arrêtez `dev.sh` (Ctrl-C), puis relancez-le en ne démarrant que le serveur et la page :

```bash
cd ~/sciblocks-deploy/exanum
git pull
EXANUM_THIN=server ./scripts/dev.sh
```

Avec Keycloak, ajoutez `AUTH_MODE=keycloak` devant, comme à l'étape 4.

**Attendu :** `starting the thin server on :8000`, puis `no daemon here: start yours (…)`.

## 5b. Installer le démon

Dans un autre terminal, depuis n'importe quel dossier :

```bash
uvx --from git+https://github.com/SciBlocks/exanum_daemon@thin-server \
    exanum-daemon setup --server http://127.0.0.1:8000
```

`setup` :

- télécharge la plateforme dans `~/.local/share/exanum-daemon/platform` et l'installe, en quelques minutes la première fois ;
- écrit la configuration dans `~/.config/exanum-daemon/` ;
- place la commande `exanum-daemon` dans `~/.local/bin`.

**Attendu :** à la fin, `installed: …/.local/bin/exanum-daemon -> …`, puis la liste des étapes suivantes.

Si `~/.local/bin/exanum-daemon` existe déjà et ne vient pas de cette installation, `setup` refuse de le remplacer. Ajoutez `--force` pour le remplacer quand même.

## 5c. La clé du modèle, et la connexion

- **Le modèle** est écrit dans `~/.config/exanum-daemon/server_config.yaml`. Par défaut c'est `anthropic/claude-sonnet-5` ; modifiez ce fichier si besoin.
- **La clé du modèle**, pour le service : ouvrez `~/.config/exanum-daemon/env` (lisible par vous seul) et ajoutez une ligne `ANTHROPIC_API_KEY=…`. Pour lancer le démon dans un terminal, exportez-la dans ce terminal, comme d'habitude.
- **Avec Keycloak :** `exanum-daemon login http://127.0.0.1:8000`, comme à l'étape 4c.

## 5d. Démarrer

**En service, en arrière-plan** : c'est ce que ferait un utilisateur.

```bash
exanum-daemon service install
journalctl --user -u exanum-daemon -f        # pour suivre ses journaux
```

**Ou dans un terminal**, pour voir ce qui se passe :

```bash
exanum-daemon run
```

**Attendu**, dans les journaux :

- `connected to ws://127.0.0.1:8000/daemon/connect as …`.

Ouvrez http://localhost:5173 : la page fonctionne comme aux étapes précédentes.

## 5e. Un espace neuf

Le démon installé range ses données dans `~/.local/share/exanum-daemon/data`, et non dans le clone. Comme à l'étape 4e :

1. redéclarez la cible sur la page Execution ;
2. posez sa clé avec `exanum-daemon key set haps:aqmo-test` ;
3. relancez le calcul HCl.

## 5f. Mettre à jour, arrêter, désinstaller

- **Mettre à jour :** `exanum-daemon setup`, puis `systemctl --user restart exanum-daemon`. La plateforme est remplacée ; vos données, votre configuration et vos clés sont gardées.
- **Arrêter le service :** `systemctl --user stop exanum-daemon`.
- **Désinstaller :**

  ```bash
  exanum-daemon service uninstall
  rm -rf ~/.local/share/exanum-daemon/platform ~/.local/bin/exanum-daemon
  ```

  `~/.local/share/exanum-daemon/data` contient vos données : ne le supprimez que si c'est voulu.

Pour revenir au démon lancé par `dev.sh` (étapes 3 et 4) :

1. arrêtez le service : `systemctl --user stop exanum-daemon` ;
2. relancez `EXANUM_THIN=1 ./scripts/dev.sh`.

Sans l'étape 1, deux démons de deux installations différentes seraient connectés à votre compte : le second attendrait votre accord dans la page (bandeau sous l'en-tête).

---

# Étape 6 — Arrêter

Arrêtez dans cet ordre :

1. **La pile :** Ctrl-C dans le terminal de `dev.sh`. Cela arrête le serveur, le démon et le frontend (et, sur `main`, le runner). Si vous avez fait l'étape 5, arrêtez aussi le service : `systemctl --user stop exanum-daemon`.
2. **Les runtimes HAPS :** Ctrl-C dans le terminal de `haps serve`. Les applications restent publiées : le prochain `haps serve` reprend avec les mêmes UUID. Pour les retirer vraiment, lancez `uv run haps unpublish --env ~/.config/haps/aqmo-test.env` (étape 1g).
3. **Keycloak :** `docker compose -f infra/keycloak/docker-compose.yml down`.

Pour revenir au mono-utilisateur, faites `git checkout main` dans `exanum`, puis `./scripts/dev.sh` sans `EXANUM_THIN` ni `AUTH_MODE`. `exanum_daemon` peut rester sur `thin-server` : `main` ne s'en sert pas. Les données et les clés de `devuser` sont les mêmes dans les deux modes.

---

# Dépannage

| Symptôme | Cause probable |
|:---|:---|
| La page fonctionne, mais aucune ligne `thin server` au démarrage | `EXANUM_THIN=1` a été tapé seul sur sa ligne, ou depuis un autre dossier |
| `daemon not connected` (503) | Le démon ne tourne pas, ou n'est pas encore connecté (mode Keycloak : `exanum-daemon login`) |
| `retrying in 30 s` en boucle dans les journaux du démon | Mode Keycloak sans `login`, ou serveur arrêté |
| Keycloak affiche `Invalid parameter: redirect_uri` | La page a été ouverte sur `127.0.0.1` au lieu de `localhost` |
| Keycloak refuse `offline_access`, ou le démon se connecte « as None » | Ancien realm : `docker compose … down` puis `up -d` (étape 4a) |
| `exanum-daemon: command not found` | Appel sans `.venv/bin/`, ou depuis un autre dossier que `~/sciblocks-deploy/exanum` |
| `invalid choice: 'login'` | `exanum_daemon` n'est pas sur la branche `thin-server`, ou pas à jour |
| `pathspec 'thin-server' did not match` | La branche a été créée après le clone : `git fetch` d'abord |
| Le service démarre mais la page dit `daemon not connected` | `journalctl --user -u exanum-daemon -f` ; souvent `exanum-daemon login` à faire (Keycloak) |
| Avec le démon installé, l'agent ne répond rien | La clé du modèle manque dans `~/.config/exanum-daemon/env` (service), ou dans le terminal (`run`) |
| `key set` répond `no daemon state at …` | Le démon n'a jamais démarré sur cette machine : lancez `dev.sh` une fois |
| Le démon répète « the sign-in … is no longer valid (invalid_grant) » | Le realm a été recréé, ou le jeton a été utilisé ailleurs (rotation) : `exanum-daemon login` à nouveau. Si ce n'est pas vous, voyez la ligne « daemon you do not recognise » du guide utilisateur |
| Un calcul reste en PENDING | Aucun `haps serve` ne tourne : relancez-le (étape 1f). Au-delà d'une heure environ, ses buffers d'entrée ont expiré : resoumettez-le |
| `haps status` montre d'autres UUID qu'avant | Les applications ont été dépubliées puis republiées (`unpublish`, ou le `serve_remote.sh` de la démo) |
| Un calcul échoue avec HTTP 409 (`BackendWriteError`) | Le compte HAPS a trop de buffers vivants : attendez une heure, ou baissez **Output buffer** |
