"""Les panneaux d'un kit, servis dans l'application.

Un pack est assemblé à partir de bibliothèques, et plusieurs d'entre elles
apportent déjà leur propre interface. Ce module ne dessine rien : il énumère ce
que `pack_kit.panels` découvre, démarre le processus correspondant avec le jeu
de capacités qui va avec l'appelant, et le proxifie sous l'origine de la
plateforme.

Trois responsabilités, et pas une de plus :

1. **Traduire un rôle en capacités.** C'est le seul endroit du système qui sait
   qui est l'utilisateur. `pack_kit.panels` connaît le vocabulaire,
   always-on-memory l'applique, aucun des deux ne sait à qui il a affaire.

2. **Tenir le cycle de vie.** Le fournisseur dit *comment* démarrer ; c'est ici
   qu'on décide *quand*, et qu'on arrête. Un processus par (utilisateur, pack,
   panneau) : deux personnes regardant le même pack avec des droits différents
   obtiennent deux serveurs, ce qui est la seule façon d'appliquer des capacités
   à l'enregistrement des routes.

3. **Proxifier.** Le panneau n'est jamais joignable directement : il écoute sur
   la boucle locale, sans authentification, avec un CORS ouvert. C'est le proxy
   qui porte l'identité, et c'est pour ça qu'il ne peut pas être court-circuité.

Ce que ce module ne fait pas : décider ce qu'un panneau montre. Un panneau en
lecture seule n'est pas un panneau dont on a caché les boutons, c'est un
processus où les routes d'écriture n'existent pas.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse

from pack_kit import containers
from pack_kit import known_containers as known_containers_reader
from pack_kit import panels as kit_panels
from pack_kit import registry
from platform_backend.conversation.agent_session import HEAD_PACK
from platform_backend.core.auth import (
    PANEL_COOKIE,
    AuthBackend,
    AuthenticatedUser,
    daemon_owner,
    get_auth_backend,
    refuse_daemon_token,
    require_user,
)
from platform_backend.core.config import Settings, get_settings

log = logging.getLogger(__name__)

router = APIRouter(prefix="/packs", tags=["panels"])

# ── Rôles → capacités ────────────────────────────────────────────────────
#
# La correspondance vit ici, une fois, et vaut pour tous les panneaux de tous
# les kits. C'est l'intérêt d'un vocabulaire commun : ajouter un composant
# n'ajoute pas un dialecte de politique.
#
# Un utilisateur ordinaire voit tout et ne touche à rien. Le BYOC ne change pas
# ça : le kit est chez lui, ses ressources, son LLM — mais ce qu'il veut régler
# (modèle, endpoint, clé) passe par la couche session, pas par une écriture
# depuis un panneau. Ce qui écrit ici écrit dans la mémoire du pack, et c'est un
# geste de mainteneur.
ROLE_CAPABILITIES: dict[str, frozenset[str]] = {
    "pack-maintainer": kit_panels.MAINTAINER,
    "admin": kit_panels.MAINTAINER,
}

DEFAULT_CAPABILITIES = kit_panels.READ_ONLY

# Le serveur de mémoire charge des modèles d'embedding au démarrage : compter en
# secondes, pas en millisecondes. On rend la main dès qu'il répond.
_BOOT_TIMEOUT_S = 120.0
_HEALTH_INTERVAL_S = 0.5


def capabilities_for(user: AuthenticatedUser) -> frozenset[str]:
    """Ce que cet utilisateur peut faire, tous panneaux confondus."""
    granted: set[str] = set(DEFAULT_CAPABILITIES)
    for role in user.roles:
        granted |= ROLE_CAPABILITIES.get(role, frozenset())
    return kit_panels.normalise(granted)


# ── L'identité d'une iframe ──────────────────────────────────────────────
#
# Une iframe ne peut pas poser d'en-tête `Authorization`, et les sous-requêtes
# de la page (ses fetch vers /status, /graph…) non plus, puisqu'elles partent
# d'un document qu'on ne contrôle pas. Il faut donc un porteur que le navigateur
# attache tout seul : un cookie.
#
# Il n'est PAS accepté par `require_user` global, seulement par le proxy des
# panneaux. La différence compte : élargir l'authentification de toute l'API à un
# cookie, c'est ouvrir chaque route POST au CSRF pour le confort d'une iframe.
# Ici la portée est une seule route, et son contenu est le jeton que le
# navigateur détient déjà — aucun pouvoir nouveau, un second véhicule.


async def require_panel_user(
    request: Request,
    backend: AuthBackend = Depends(get_auth_backend),
) -> AuthenticatedUser:
    """Comme `require_user`, mais accepte aussi le cookie posé par `open`."""
    header = request.headers.get("authorization", "")
    owner = daemon_owner()
    if owner is not None:
        return owner
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(PANEL_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token or panel cookie")
    return refuse_daemon_token(await backend.verify(token))


# ── Cycle de vie des processus ───────────────────────────────────────────

@dataclass
class RunningPanel:
    key: tuple[str, str, str]
    port: int
    granted: frozenset[str]
    process: subprocess.Popen
    health_path: str
    ready: bool = False
    #: Sérialise les démarrages concurrents : deux onglets ouverts en même temps
    #: ne doivent pas lancer deux serveurs sur la même mémoire.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def alive(self) -> bool:
        return self.process.poll() is None


_running: dict[tuple[str, str, str], RunningPanel] = {}
_registry_lock = asyncio.Lock()


def _free_port() -> int:
    """Un port libre sur la boucle locale.

    Ouvrir puis refermer laisse une fenêtre de course avant que l'enfant ne
    reprenne le port. Elle est étroite et le coût d'une collision est un
    démarrage en échec, visible immédiatement — pas une corruption silencieuse.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _pack_dir(settings: Settings, pack_name: str) -> Path:
    pack = registry.find_installed(pack_name, settings.packs_root)
    if pack is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown pack '{pack_name}'")
    return pack.root


async def _await_ready(panel: RunningPanel) -> bool:
    """Attend que le serveur réponde, ou que le processus meure."""
    deadline = asyncio.get_event_loop().time() + _BOOT_TIMEOUT_S
    async with httpx.AsyncClient(timeout=2.0) as client:
        while asyncio.get_event_loop().time() < deadline:
            if not panel.alive():
                return False
            try:
                r = await client.get(panel.base_url + panel.health_path)
                if r.status_code < 500:
                    panel.ready = True
                    return True
            except httpx.HTTPError:
                pass
            await asyncio.sleep(_HEALTH_INTERVAL_S)
    return False


async def _ensure_running(
    settings: Settings, user: AuthenticatedUser, pack_name: str, panel_id: str
) -> RunningPanel:
    granted = capabilities_for(user)
    key = (user.user_id, pack_name, panel_id)

    async with _registry_lock:
        existing = _running.get(key)
        # Un jeu de capacités différent est un autre serveur, pas le même serveur
        # reconfiguré : les routes ont été enregistrées au démarrage.
        if existing and (not existing.alive() or existing.granted != granted):
            _stop(existing)
            existing = None
        if existing is None:
            pack_dir = _pack_dir(settings, pack_name)
            try:
                launch = kit_panels.launch_for(panel_id, pack_dir, granted, _free_port())
            except LookupError as exc:
                raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc

            port = int(launch.argv[launch.argv.index("--port") + 1])
            log.info(
                "panel %s/%s for %s: starting on :%d with %s",
                pack_name, panel_id, user.user_id, port, sorted(granted),
            )
            # The user's workspace, the same directory the head agent works in:
            # a pack's agent writes where the user's other work is, not into the
            # pack's own sandbox. Per user, because the panel process is per user.
            workspace = (settings.workspace_root / user.user_id).resolve()
            process = subprocess.Popen(
                launch.argv,
                env={**os.environ, **launch.env, "PACK_KIT_WORKSPACE": str(workspace)},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                # Un panneau ne lit jamais l'entrée standard, et un enfant qui
                # hérite de celle du serveur peut le bloquer à l'arrêt.
                stdin=subprocess.DEVNULL,
            )
            existing = RunningPanel(
                key=key, port=port, granted=granted,
                process=process, health_path=launch.health_path,
            )
            _running[key] = existing

    async with existing.lock:
        if not existing.ready and not await _await_ready(existing):
            _stop(existing)
            _running.pop(key, None)
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"panel '{panel_id}' did not come up for pack '{pack_name}'",
            )
    return existing


def _stop(panel: RunningPanel) -> None:
    with contextlib.suppress(Exception):
        panel.process.terminate()
        panel.process.wait(timeout=5)
    with contextlib.suppress(Exception):
        panel.process.kill()


async def shutdown_all() -> None:
    """Appelé à l'arrêt du backend : ne pas laisser d'orphelins derrière soi."""
    async with _registry_lock:
        for panel in list(_running.values()):
            _stop(panel)
        _running.clear()


# ── Routes ───────────────────────────────────────────────────────────────

@router.get("")
async def list_packs(
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Les packs installés — les spécialistes, pas la machinerie.

    Le pack de dialogue est exclu. C'est bien un pack (versionné, validable,
    éditable, c'est tout l'intérêt), mais c'est *la plateforme elle-même* : il
    n'est pas installé par un utilisateur, il ne se connecte pas, et il n'a rien
    à proposer dans une liste dont chaque entrée répond à « voulez-vous parler à
    ce spécialiste ? ». Filtré sur la constante que le backend utilise déjà pour
    le charger, pas sur son nom écrit ici une seconde fois.
    """
    out = []
    for pack in registry.list_installed(settings.packs_root):
        if pack.root.name == HEAD_PACK:
            continue
        # `container` absent signifie « ce pack renseigne, il n'exécute pas » —
        # hpc_infrastructure sait tout des machines nationales sans en faire
        # tourner une. C'est la distinction que la page rend visible : un pack
        # lié à un conteneur se lance, les autres se consultent.
        spec = containers.container_for(pack)
        out.append({
            **pack.summary(),
            "container": spec.to_dict() if spec else None,
            "panels": [s.to_dict() for s in kit_panels.panels_for(pack.root)],
        })
    return {"packs": out, "capabilities": sorted(capabilities_for(user))}


@router.get("/available-containers")
async def available_containers(
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """What could be installed, gathered from every catalogue this user has.

    A pack whose memory holds published image references is a shelf, and the
    shelves belong together: the question "what can I add?" is asked once, not
    once per pack. Declared BEFORE `/{pack_name}/…` in this file so that the
    literal path wins over the parameter — otherwise this reads as a pack named
    "available-containers", and answers 404.

    Deduplicated on the reference without its tag, because two catalogues
    describing the same image describe one installable thing. The pack that named
    it is kept as provenance: it is what the built pack's description will cite.
    """
    declared = _declared_images(settings)

    merged: dict[str, dict[str, Any]] = {}
    for pack in registry.list_installed(settings.packs_root):
        for item in known_containers_reader.known_containers(pack.root):
            key = known_containers_reader.image_key(item.image)
            entry = merged.setdefault(
                key,
                {
                    "image": item.image,
                    "slug": item.slug,
                    "label": item.label,
                    "tag": item.tag,
                    "mentions": 0,
                    "from_packs": [],
                    "installed_as": declared.get(key),
                },
            )
            entry["mentions"] += item.mentions
            if pack.name not in entry["from_packs"]:
                entry["from_packs"].append(pack.name)
            # A catalogue that names it wins over one that only cites its file.
            if item.label and not entry["label"]:
                entry["label"] = item.label

    containers_out = sorted(
        merged.values(),
        # Installable first: the list exists to be acted on, and what is already
        # here is context rather than an offer.
        key=lambda c: (c["installed_as"] is not None, c["label"].lower() or c["slug"]),
    )
    return {"count": len(containers_out), "containers": containers_out}


def _declared_images(settings: Settings) -> dict[str, str]:
    """Image -> the pack that already wraps it."""
    out: dict[str, str] = {}
    for pack in registry.list_installed(settings.packs_root):
        spec = containers.container_for(pack)
        if spec:
            out[known_containers_reader.image_key(spec.image)] = pack.name
    return out


@router.get("/{pack_name}/known-containers")
async def known_containers(
    pack_name: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """The images this pack's memory knows about — read from its graph.

    A catalogue pack does not wrap one container, it describes a shelf of them.
    Read structurally rather than through `query_memory`: the value of these rows
    is that each URL is exact, and a semantic search returns a paraphrase served
    by a process that spends tens of seconds loading models.

    Nothing here is DIAMOND-specific. Any pack whose memory holds `oras://`
    references answers this route, which is why it is a property of a pack rather
    than a tab drawn for one.
    """
    pack_dir = _pack_dir(settings, pack_name)

    # A pack already declaring an image is already installed for it: showing it
    # as installable would offer to build a second pack around the same code.
    declared = _declared_images(settings)

    found = known_containers_reader.known_containers(pack_dir)
    return {
        "pack": pack_name,
        "containers": [
            {
                "image": item.image,
                "slug": item.slug,
                "label": item.label,
                "tag": item.tag,
                "mentions": item.mentions,
                # Named rather than boolean: "installed" alone would leave the
                # user hunting for which pack already has it.
                "installed_as": declared.get(known_containers_reader.image_key(item.image)),
            }
            for item in found
        ],
    }


@router.get("/{pack_name}/panels")
async def list_panels(
    pack_name: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    pack_dir = _pack_dir(settings, pack_name)
    granted = capabilities_for(user)
    return {
        "pack": pack_name,
        "capabilities": sorted(granted),
        "panels": [
            {
                **spec.to_dict(),
                # Ce que ce panneau-ci accordera réellement : l'intersection de
                # ce que l'utilisateur a et de ce que le panneau implémente.
                "granted": sorted(granted & set(spec.capabilities)),
                "url": f"/packs/{pack_name}/panels/{spec.id}/app/",
            }
            for spec in kit_panels.panels_for(pack_dir)
        ],
    }


@router.post("/{pack_name}/panels/{panel_id}/open")
async def open_panel(
    pack_name: str,
    panel_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Démarre le panneau s'il ne tourne pas, et rend l'URL à afficher.

    Séparé du proxy pour deux raisons. Le front peut montrer « démarrage… »
    pendant les quelques dizaines de secondes que met le serveur de mémoire à
    charger ses modèles, plutôt qu'une iframe blanche. Et c'est ici que le
    cookie est posé, sur une requête qui porte, elle, un vrai en-tête — l'iframe
    qui suivra n'en aura pas l'occasion.
    """
    panel = await _ensure_running(settings, user, pack_name, panel_id)
    response = JSONResponse({
        "url": f"/packs/{pack_name}/panels/{panel_id}/app/",
        "capabilities": sorted(panel.granted),
        "ready": panel.ready,
    })
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        # Behind the relay (role=daemon) there is no browser token here: the
        # server keeps it, and sets this cookie itself on the way back
        # (relay.hub), since it is the server that checks the iframe's requests.
        return response
    response.set_cookie(
        PANEL_COOKIE,
        header[7:],
        httponly=True,
        samesite="lax",
        # Portée `/` et non le chemin du panneau : en développement le proxy
        # Vite réécrit `/api/packs/...` en `/packs/...`, donc un cookie scopé sur
        # le chemin que voit le backend ne serait jamais renvoyé par le
        # navigateur, qui ne connaît que le chemin préfixé.
        path="/",
        secure=request.url.scheme == "https",
    )
    return response


@router.delete("/{pack_name}/panels/{panel_id}")
async def close_panel(
    pack_name: str,
    panel_id: str,
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, str]:
    key = (user.user_id, pack_name, panel_id)
    async with _registry_lock:
        panel = _running.pop(key, None)
    if panel is not None:
        _stop(panel)
    return {"status": "closed"}


#: En-têtes qui décrivent la connexion vers l'amont, pas le contenu : les
#: relayer casse le transfert (`Content-Length` faux après décompression,
#: `Transfer-Encoding` que Starlette refait lui-même).
_HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
    "content-encoding", "content-length",
}


@router.api_route(
    "/{pack_name}/panels/{panel_id}/app/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
)
async def proxy_panel(
    pack_name: str,
    panel_id: str,
    path: str,
    request: Request,
    user: AuthenticatedUser = Depends(require_panel_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Relaie vers le panneau de CET utilisateur.

    L'identité est vérifiée ici, à chaque requête, et la clé du processus
    contient `user.user_id` : il n'existe aucun chemin par lequel la requête de
    quelqu'un atteigne le serveur d'un autre. Le panneau lui-même n'a pas
    d'authentification à contourner — il n'écoute que sur la boucle locale, et
    c'est ce proxy qui est sa porte.
    """
    panel = await _ensure_running(settings, user, pack_name, panel_id)
    url = f"{panel.base_url}/{path}"

    body = await request.body()
    forwarded = {
        k: v for k, v in request.headers.items()
        if k.lower() not in _HOP_BY_HOP | {"host", "authorization", "cookie"}
    }

    client = httpx.AsyncClient(timeout=None)
    try:
        upstream = await client.send(
            client.build_request(
                request.method, url,
                params=request.query_params, headers=forwarded, content=body,
            ),
            stream=True,
        )
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc

    async def stream():
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        stream(),
        status_code=upstream.status_code,
        headers={
            k: v for k, v in upstream.headers.items()
            if k.lower() not in _HOP_BY_HOP
        },
        media_type=upstream.headers.get("content-type"),
    )
