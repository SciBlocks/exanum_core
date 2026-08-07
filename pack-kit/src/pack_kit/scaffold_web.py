"""Le formulaire du constructeur, servi en local — `python -m pack_kit.scaffold --web`.

Un geste de mainteneur, au même titre que `learn.sh`, `--validate` et
`pack_kit.serve` : sur sa machine, pour lui seul. D'où les deux règles qui
tiennent ce fichier.

**Rien de neuf en dépendance.** `http.server` de la bibliothèque standard, une
page autonome, pas une ligne de framework. pack-kit doit rester servable depuis
un CLI, un carnet ou une plateforme web sans traîner l'un des trois — c'est
écrit dans son pyproject, et un formulaire de confort n'est pas une raison
suffisante pour l'y contredire.

**Boucle locale, jamais l'interface.** Ce serveur écrit des répertoires sur le
disque et n'a aucune authentification. Il écoute sur 127.0.0.1 et refuse de
faire autrement : la même page exposée sur un réseau serait un créateur de
fichiers anonyme. C'est la différence avec la plateforme, qui a Keycloak et des
rôles — et c'est pourquoi la fabrication a quitté la plateforme plutôt que d'y
gagner un garde de plus.

Le thème est celui de l'application (palette terre-ocre, Inter, pas de gras) :
un mainteneur qui passe d'une fenêtre à l'autre n'a pas à se demander s'il est
au bon endroit. Les valeurs sont recopiées, pas importées — pack-kit ne dépend
pas du frontend, et un fichier CSS partagé entre un paquet Python et un bundle
Vite serait une dépendance déguisée.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import scaffold
from .registry import packs_root

DEFAULT_PORT = 8899

#: Au-delà, ce n'est plus une mémoire de pack. Refuser tôt vaut mieux que
#: remplir le disque de quelqu'un.
_MAX_ADOPT_BYTES = 256 * 1024 * 1024


def serve(root: Path | None = None, port: int = DEFAULT_PORT, *, open_browser: bool = True) -> int:
    base = Path(root).resolve() if root else packs_root()
    base.mkdir(parents=True, exist_ok=True)

    handler = _make_handler(base)
    # 127.0.0.1 et non 0.0.0.0 : voir l'en-tête. Ce n'est pas un réglage.
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        url = f"http://127.0.0.1:{port}"
        print(f"packs    : {base}")
        print(f"modèles  : {base / scaffold.TEMPLATE_DIR_NAME}")
        print(f"URL      : {url}")
        print("\nStop with Ctrl-C.\n")
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print()
    return 0


def _make_handler(base: Path) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "pack-kit-scaffold"

        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A002
            print(f"  {fmt % args}")

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?")[0] == "/":
                # La racine par défaut est injectée ici plutôt que codée dans la
                # page : elle dépend de --root et de PACK_KIT_PACKS_ROOT, donc
                # du lancement, pas du fichier.
                body = PAGE.replace("__DEFAULT_ROOT__", str(base)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.split("?")[0] == "/packs":
                installed = sorted(p.name for p in base.iterdir() if (p / "config.yaml").exists())
                self._json(200, {"packs": installed})
                return
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path.split("?")[0] != "/create":
                self._json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(400, {"error": f"corps illisible : {exc}"})
                return

            try:
                self._json(201, build(payload, base))
            except scaffold.InvalidPackName as exc:
                self._json(400, {"error": str(exc)})
            except scaffold.PackExists as exc:
                self._json(409, {"error": str(exc)})
            except scaffold.TemplateMissing as exc:
                self._json(500, {"error": str(exc)})
            except FileNotFoundError as exc:
                self._json(400, {"error": str(exc)})
            except Exception as exc:  # pragma: no cover — filet
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

        def _json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


# ── Ce que le formulaire déclenche ───────────────────────────────────────


def build(payload: dict[str, Any], base: Path) -> dict[str, Any]:
    """Créer le pack décrit par *payload*, mémoire adoptée comprise.

    Séparé du handler pour être appelable — et testable — sans passer par HTTP.

    ``root`` du formulaire l'emporte sur celle du lancement : un mainteneur
    fabrique un pack pour un autre dépôt que celui d'où il a lancé la commande,
    et les modèles se trouvent de toute façon (voir ``scaffold.template_dir``).
    """
    spec = scaffold.spec_from_dict(payload)
    root = Path(str(payload["root"]).strip()).expanduser() if payload.get("root") else base
    pack_dir = scaffold.create_pack(spec, root=root)

    adopted: dict[str, str] = {}
    memory = payload.get("memory") or {}
    if memory:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                adopted = scaffold.adopt_memory(
                    pack_dir,
                    db_path=_localise(memory.get("db"), Path(tmp), ".db"),
                    ontology_path=_localise(memory.get("ontology"), Path(tmp), ".ttl"),
                )
        except Exception:
            # Un pack créé dont la mémoire n'a pas pu être posée est un pack
            # muet : il paraît prêt et ne sait rien. On défait plutôt que de le
            # laisser en l'état.
            shutil.rmtree(pack_dir, ignore_errors=True)
            raise

    return {
        "name": spec.slug,
        "path": str(pack_dir),
        "adopted": adopted,
        # Dit ici plutôt que découvert plus tard : le constructeur écrit un pack
        # qui tourne, pas un pack qui sait quelque chose.
        "next_steps": _next_steps(spec, adopted),
    }


def _next_steps(spec: scaffold.PackSpec, adopted: dict[str, str]) -> list[str]:
    steps: list[str] = []
    if not spec.description.strip():
        steps.append(
            "Écrire le premier paragraphe de prompts/lead.md : c'est la description "
            "que l'agent de tête lit pour décider de déléguer à ce pack."
        )
    if "ontology" not in adopted:
        steps.append(
            "Renommer les classes de ontology/schema.ttl avec les noms du domaine — "
            "un schéma générique produit une mémoire générique."
        )
    if "db" not in adopted:
        if spec.sources:
            steps.append(
                f"Lancer ./learn.sh ({len(spec.sources)} source(s) déclarée(s)) : la "
                "mémoire est vide tant qu'aucune ingestion n'a tourné. Compter les "
                "lignes en base ensuite, pas les ✅."
            )
        else:
            steps.append(
                "Déclarer au moins une source dans sources.yaml, puis lancer "
                "./learn.sh — sans source, la mémoire reste vide."
            )
    if spec.container and not spec.container.digest:
        steps.append(
            "Mesurer le digest de l'image et l'écrire dans le bloc container: — un "
            "tag est mutable, il ne peut pas être une identité."
        )
    steps.append(
        f"Vérifier : uv run agent-slapsci --validate -c packs/{spec.slug}/config.yaml"
    )
    return steps


def _localise(ref: Any, tmp: Path, suffix: str) -> Path | None:
    """Un chemin local pour *ref*, qui est un chemin… ou une URL.

    `urllib` et non un client HTTP tiers : c'est le seul appel réseau de
    pack-kit, et il ne justifie pas une dépendance.
    """
    if not ref:
        return None
    text = str(ref).strip()
    if not text:
        return None

    if not text.startswith(("http://", "https://")):
        path = Path(text).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"fichier introuvable : {path}")
        return path

    target = tmp / f"adopted{suffix}"
    with urllib.request.urlopen(text, timeout=120) as response:  # noqa: S310 — schéma vérifié
        written = 0
        with target.open("wb") as out:
            while chunk := response.read(64 * 1024):
                written += len(chunk)
                if written > _MAX_ADOPT_BYTES:
                    raise ValueError(
                        f"le fichier dépasse {_MAX_ADOPT_BYTES // (1024 * 1024)} Mo"
                    )
                out.write(chunk)
    return target


# ── La page ──────────────────────────────────────────────────────────────
#
# Une seule, sans build ni bundle. Le thème est recopié de
# platform-server/frontend/src/index.css : mêmes teintes, même règle — l'ocre
# pour ce qui est à l'utilisateur, le vert de clarté pour l'action.

PAGE = """<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<title>Constructeur de pack</title>
<style>
:root {
  --bg:#f5ede0; --bg2:#ffffff; --bg3:#efe4d4; --parchment:#faf7f2;
  --border:#e8ddd0; --border2:#dccdba;
  --text:#2c2420; --text-dim:#6e6157; --text-faint:#94836f;
  --accent:#c4785a; --accent-ink:#9c5942; --action:#5f7f55; --action2:#547449;
  --red:#b4463a; --radius:10px; --radius-lg:14px;
  --font-ui:'Inter','Segoe UI',system-ui,sans-serif;
  --font-mono:'DM Mono',ui-monospace,'Courier New',monospace;
}
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-family:var(--font-ui);font-size:14px;line-height:1.55}
.wrap{max-width:860px;margin:0 auto;padding:32px 24px 64px}
h1{font-size:20px;font-weight:500;margin-bottom:6px}
.sub{color:var(--text-dim);font-size:13px;max-width:70ch;margin-bottom:22px}
.tabs{display:flex;gap:2px;border-bottom:1px solid var(--border);margin-bottom:20px}
.tab{font:inherit;font-size:13px;padding:8px 14px;background:none;border:none;
     border-bottom:2px solid transparent;color:var(--text-dim);cursor:pointer}
.tab.active{color:var(--accent-ink);border-bottom-color:var(--accent)}
.panel{display:none} .panel.active{display:block}
.field{margin-bottom:16px}
label{display:block;font-size:12.5px;margin-bottom:4px}
input,textarea,select{width:100%;font:inherit;font-size:13px;color:var(--text);
  background:var(--parchment);border:1px solid var(--border2);border-radius:var(--radius);padding:8px 11px}
input:focus,textarea:focus,select:focus{outline:none;border-color:var(--accent);
  box-shadow:0 0 0 3px rgba(196,120,90,0.14)}
textarea{resize:vertical;line-height:1.5}
.hint{display:block;font-size:11.5px;color:var(--text-faint);margin-top:4px;max-width:78ch}
.err{display:block;font-size:11.5px;color:var(--red);margin-top:4px}
/* `display:block` ci-dessus l'emporte sur la feuille du navigateur, qui est la
   seule à traduire l'attribut `hidden` en `display:none`. Sans cette ligne,
   l'erreur de nom s'affiche sur un champ encore vide. */
[hidden]{display:none !important}
.section{background:var(--bg2);border:1px solid var(--border);border-radius:var(--radius);
  padding:16px 18px;margin:22px 0}
.section h2{font-size:13px;font-weight:500;margin-bottom:4px}
.section .note{font-size:12px;color:var(--text-dim);margin-bottom:14px;max-width:74ch}
.radios{display:flex;flex-direction:column;gap:10px}
.radios label{display:flex;gap:9px;align-items:flex-start;font-size:12.5px;color:var(--text-dim)}
.radios input{width:auto;margin-top:3px}
.source{background:var(--bg2);border:1px solid var(--border);border-radius:var(--radius);
  padding:14px;margin-bottom:12px;display:flex;flex-direction:column;gap:8px}
.source-head{display:flex;gap:8px;align-items:center}
.source-head input{flex:0 0 190px;font-family:var(--font-mono);font-size:12px}
.source-head select{flex:1}
button.btn{font:inherit;font-size:13px;padding:8px 16px;border:none;border-radius:var(--radius);
  cursor:pointer;transition:background .12s,transform .1s}
button.btn:active:not(:disabled){transform:scale(.96)}
.primary{background:var(--action);color:#fff}
.primary:hover:not(:disabled){background:var(--action2)}
.primary:disabled{opacity:.45;cursor:not-allowed}
.ghost{background:transparent;border:1px solid var(--border2);color:var(--text-dim)}
.ghost:hover{border-color:var(--accent);color:var(--accent-ink)}
.small{font-size:11px;padding:3px 9px;border-radius:6px}
.foot{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-top:24px;
  padding-top:16px;border-top:1px solid var(--border)}
.foot .path{font-family:var(--font-mono);font-size:11.5px;color:var(--text-faint)}
.foot .path.blocking{font-family:var(--font-ui);font-size:12.5px;color:var(--red)}
.err a{color:var(--accent-ink)}
code{font-family:var(--font-mono);font-size:12px}
.result{background:var(--bg2);border:1px solid var(--border);border-left:3px solid var(--action);
  border-radius:var(--radius);padding:16px 18px;margin-top:20px}
.result h2{font-size:14px;font-weight:500;margin-bottom:8px}
.result ol{margin:10px 0 0 18px;color:var(--text-dim);font-size:12.5px}
.result li{margin:5px 0}
.result .path{font-family:var(--font-mono);font-size:12px;color:var(--text)}
.failed{border-left-color:var(--red)}
</style>
</head>
<body>
<div class="wrap">
  <h1>Constructeur de pack</h1>
  <p class="sub">Écrit l'arborescence d'un pack depuis <code>packs/_template/</code> :
  les deux configurations agent-slapsci, les deux prompts, l'ontologie de base,
  <code>sources.yaml</code> et le lien vers <code>learn.sh</code>. Ce qui en sort
  <strong>tourne</strong> ; ce qu'il <strong>sait</strong> reste à écrire.</p>

  <div class="tabs">
    <button class="tab active" data-tab="pack">Le pack</button>
    <button class="tab" data-tab="learn">Apprentissage</button>
  </div>

  <div class="panel active" id="panel-pack">
    <div class="field">
      <label for="root">Dossier de sortie</label>
      <input id="root" value="__DEFAULT_ROOT__" spellcheck="false" autocomplete="off">
      <span class="hint">Le pack est écrit dans un sous-dossier portant son nom.
      Par défaut celui du lancement (<code>--root</code>, ou
      <code>PACK_KIT_PACKS_ROOT</code>, ou le <code>packs/</code> du dépôt). Les
      modèles, eux, sont toujours pris là où ils sont installés.</span>
    </div>

    <div class="field">
      <label for="name">Nom</label>
      <input id="name" placeholder="diamond_catalog" autocomplete="off" autofocus>
      <span class="hint">Minuscules, chiffres et tirets bas. C'est à la fois le
      répertoire, la clé de l'agent (<code>&lt;nom&gt;_lead</code>) et le préfixe
      de l'ontologie — d'où la contrainte.</span>
      <span class="err" id="name-err" hidden></span>
    </div>
    <div class="field">
      <label for="display">Nom affiché</label>
      <input id="display" placeholder="DIAMOND catalogue" autocomplete="off">
      <span class="hint">Facultatif — par défaut le nom, tirets bas remplacés par des espaces.</span>
    </div>
    <div class="field">
      <label for="description">Description</label>
      <textarea id="description" rows="3" placeholder="Ce que ce pack sait, et quand l'appeler."></textarea>
      <span class="hint">Devient le premier paragraphe de <code>prompts/lead.md</code>, donc la
      docstring que l'agent de tête lit pour décider de déléguer. C'est une règle de
      routage, pas une présentation.</span>
    </div>
    <div class="field">
      <label for="aliases">Alias</label>
      <input id="aliases" placeholder="diamond, diadem" autocomplete="off">
      <span class="hint">Séparés par des virgules : ce que l'utilisateur dira à la place du nom.</span>
    </div>

    <div class="section">
      <h2>Le conteneur</h2>
      <p class="note">Facultatif. Un pack sans conteneur n'est pas diminué :
      <code>hpc_infrastructure</code> sait tout des machines nationales sans en faire
      tourner une.</p>
      <div class="field">
        <label for="registry">Dépôt de l'image</label>
        <input id="registry" placeholder="oras://gricad-registry.univ-grenoble-alpes.fr/…/lammps.sif" autocomplete="off">
        <span class="hint"><code>oras://</code>, <code>library://</code> ou <code>shub://</code>
        désignent un apptainer ; tout le reste est lu comme une référence OCI.</span>
      </div>
      <div class="field">
        <label for="digest">Digest mesuré</label>
        <input id="digest" placeholder="sha256:…" autocomplete="off">
        <span class="hint">L'identité de l'image, vérifiée au moment du tirage. Sans lui il ne
        reste que le tag, qui est mutable : deux tirages à six mois d'intervalle ne sont pas
        comparables.</span>
      </div>
      <div class="field">
        <label for="code_version">Version du code</label>
        <input id="code_version" placeholder="7.5" autocomplete="off">
      </div>
    </div>

    <div class="section">
      <h2>Une mémoire déjà constituée</h2>
      <p class="note">Facultatif, et l'autre façon de commencer : plutôt qu'une image, le pack
      apporte un graphe qui existe déjà. Chemin local ou URL — le fichier est
      <strong>copié</strong> dans le pack, jamais référencé là où il se trouve.</p>
      <div class="field">
        <label for="mem_db">Base (.db)</label>
        <input id="mem_db" placeholder="/chemin/vers/memoire.db" autocomplete="off">
      </div>
      <div class="field">
        <label for="mem_ttl">Ontologie (.ttl)</label>
        <input id="mem_ttl" placeholder="/chemin/vers/schema.ttl" autocomplete="off">
        <span class="hint">Remplace celle du modèle : garder les deux donnerait au pack deux
        schémas dont un seul est lu.</span>
      </div>
    </div>

    <div class="section">
      <h2>Mode d'extraction</h2>
      <p class="note">Par pack, décidé par la forme du domaine — et en changer plus tard veut
      dire tout ré-ingérer.</p>
      <div class="radios">
        <label><input type="radio" name="mode" value="nary" checked>
          <span><strong>n-aire</strong> — un fait lie plusieurs choses dans un même contexte
          (« 8 à 12× <em>pour un PAW</em> »). C'est la forme de l'ontologie livrée par le
          modèle.</span></label>
        <label><input type="radio" name="mode" value="binary">
          <span><strong>binaire</strong> — les faits sont naturellement deux à deux
          (ce code → cette image, ce nœud → ce processeur).</span></label>
      </div>
    </div>
  </div>

  <div class="panel" id="panel-learn">
    <p class="sub">Ce qui est déclaré ici part dans <code>sources.yaml</code>, que
    <code>learn.sh</code> lit — un appel sans agent par page, et rien d'autre ne lit ce
    fichier. Le texte « ce qu'il faut en retenir » est repris <strong>verbatim</strong>
    dans la tâche du lecteur : toute la différence entre « ingère cette page » et
    « ingère ce qu'on te demandera plus tard ».</p>
    <div id="sources"></div>
    <button class="btn ghost" id="add-source">+ Une autre source</button>
  </div>

  <!-- Le bouton est loin du champ qui le bloque : la raison se lit ici, sous
       l'œil de qui va cliquer, et pas seulement à côté du champ resté hors
       écran. Un bouton grisé sans motif est une devinette. -->
  <div class="foot">
    <span class="path" id="target">packs/&lt;nom&gt;/</span>
    <button class="btn primary" id="create" disabled>Créer le pack</button>
  </div>

  <div id="result"></div>
</div>

<script>
const SLUG = /^[a-z][a-z0-9_]{1,39}$/;
const $ = (id) => document.getElementById(id);

document.querySelectorAll(".tab").forEach((tab) => {
  tab.onclick = () => {
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t === tab));
    document.querySelectorAll(".panel").forEach((p) =>
      p.classList.toggle("active", p.id === "panel-" + tab.dataset.tab));
  };
});

function sourceRow(index) {
  const box = document.createElement("div");
  box.className = "source";
  box.innerHTML = `
    <div class="source-head">
      <input class="s-id" placeholder="source-${index + 1}" autocomplete="off">
      <select class="s-mode">
        <option value="page">page — cette URL seulement</option>
        <option value="site">site — parcourir sous ce préfixe</option>
      </select>
      <button class="btn ghost small s-del">retirer</button>
    </div>
    <input class="s-url" placeholder="https://…" autocomplete="off">
    <input class="s-about" placeholder="Ce que cette page est, en une phrase." autocomplete="off">
    <textarea class="s-learn" rows="3" placeholder="Ce qu'il faut en retenir, et ce qu'on lui demandera plus tard. Dire de garder commandes, nombres et identifiants verbatim — une commande paraphrasée est une commande cassée."></textarea>`;
  box.querySelector(".s-del").onclick = () => box.remove();
  return box;
}
$("add-source").onclick = () =>
  $("sources").appendChild(sourceRow($("sources").children.length));
$("sources").appendChild(sourceRow(0));

// Ce qu'un nom refusé DEVIENDRAIT s'il était accepté. Proposer vaut mieux que
// répéter la règle : « diamond-catalog » et « DIAMOND catalogue » sont ce que
// tout le monde tape en premier, et les deux ont une réponse évidente.
function slugify(text) {
  const out = text.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return /^[a-z]/.test(out) ? out : "";
}

function validate() {
  const name = $("name").value.trim();
  const ok = SLUG.test(name);
  const suggestion = ok ? "" : slugify(name);

  $("name-err").hidden = ok || name === "";
  $("name-err").innerHTML = suggestion
    ? `minuscules, chiffres et tirets bas seulement — essayer <a href="#" id="fix">${suggestion}</a> ?`
    : "minuscules, chiffres et tirets bas, en commençant par une lettre";
  const fix = $("fix");
  if (fix) fix.onclick = (e) => { e.preventDefault(); $("name").value = suggestion; validate(); };

  // Le motif de blocage, là où se trouve le bouton.
  $("target").textContent = ok
    ? "packs/" + name + "/"
    : name === "" ? "il manque le nom du pack, en haut de l'onglet « Le pack »"
                  : "le nom ne peut pas être un répertoire, une clé d'agent et un préfixe";
  $("target").classList.toggle("blocking", !ok);
  $("create").disabled = !ok;
}
$("name").oninput = validate;
$("root").oninput = validate;

$("create").onclick = async () => {
  $("create").disabled = true;
  $("create").textContent = "Création…";
  const sources = [...document.querySelectorAll(".source")].map((box, i) => ({
    id: box.querySelector(".s-id").value.trim() || "source-" + (i + 1),
    url: box.querySelector(".s-url").value.trim(),
    mode: box.querySelector(".s-mode").value,
    about: box.querySelector(".s-about").value.trim(),
    learn: box.querySelector(".s-learn").value.trim(),
  })).filter((s) => s.url);

  const registry = $("registry").value.trim();
  const db = $("mem_db").value.trim(), ttl = $("mem_ttl").value.trim();
  const body = {
    root: $("root").value.trim(),
    name: $("name").value.trim(),
    display_name: $("display").value.trim(),
    description: $("description").value.trim(),
    aliases: $("aliases").value.split(",").map((a) => a.trim()).filter(Boolean),
    triplet_mode: document.querySelector("input[name=mode]:checked").value,
    container: registry ? { registry, digest: $("digest").value.trim(),
                            code_version: $("code_version").value.trim() } : null,
    memory: (db || ttl) ? { db, ontology: ttl } : null,
    sources,
  };

  let payload, ok;
  try {
    const r = await fetch("/create", { method: "POST", body: JSON.stringify(body) });
    payload = await r.json();
    ok = r.ok;
  } catch (e) {
    payload = { error: String(e) };
    ok = false;
  }
  $("create").textContent = "Créer le pack";
  validate();

  const out = $("result");
  if (!ok) {
    out.innerHTML = `<div class="result failed"><h2>Rien n'a été écrit</h2>
      <p>${payload.error || "erreur inconnue"}</p></div>`;
    return;
  }
  out.innerHTML = `<div class="result">
    <h2>Le pack existe, il ne sait encore rien</h2>
    <p class="path">${payload.path}</p>
    <ol>${payload.next_steps.map((s) => "<li>" + s + "</li>").join("")}</ol></div>`;
};

validate();
</script>
</body>
</html>
"""
