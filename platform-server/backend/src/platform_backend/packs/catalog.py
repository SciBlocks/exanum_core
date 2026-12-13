"""Endpoints du catalogue d'outils et des préférences user.

Cinq routes :
  GET  /tools/catalog              — catalogue filtré par les rôles de l'user
  GET  /me/tools                   — prefs user (avec masquage des secrets)
  PUT  /me/tools                   — sauvegarde des prefs user
  PUT  /me/tools/{tool_id}/api-key — sauvegarde d'une clé API
  DELETE /me/tools/{tool_id}/api-key/{env_name} — suppression d'une clé

La règle de gating est centrée sur Keycloak `roles[]` :
  - GET /tools/catalog filtre les entries dont requires_role n'est pas couvert.
  - PUT /me/tools rejette (403) toute tentative d'activer un outil hors role.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from platform_backend.runner import apptainers as apptainers_mod
from platform_backend.packs import pack_catalog
from platform_backend.core import audit
from platform_backend.stores import prefs
from platform_backend.stores import local_keys, secrets
from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings
from platform_backend.packs.tools import Catalog, load_catalog

log = logging.getLogger(__name__)

router = APIRouter(tags=["catalog"])


# ── Helpers communs ──────────────────────────────────────────────────────

def _catalog_for_user(user: AuthenticatedUser) -> Catalog:
    """Recharge à chaud + filtre par rôles. Reload à chaque requête : trivial
    en perf et garantit que les modifs admin du YAML sont vues immédiatement.

    Les packs installés sont ajoutés ici, et pas seulement dans la réponse de
    `GET /tools/catalog` : `validate_against_catalog` écarte silencieusement
    toute préférence dont l'id n'est pas au catalogue, donc un pack absent d'ici
    verrait son réglage effacé au premier rechargement.
    """
    cat = load_catalog().filter_by_roles(user.roles)
    cat.entries.extend(pack_catalog.pack_entries(get_settings().packs_root))
    return cat


# ── GET /tools/catalog ───────────────────────────────────────────────────

@router.get("/tools/catalog")
async def get_catalog(
    user: AuthenticatedUser = Depends(require_user),
) -> dict[str, Any]:
    """Catalogue serialisable, filtré par rôles. Le frontend consomme ça
    pour rendre le modal — refetch à chaque ouverture.
    """
    cat = _catalog_for_user(user)
    return {
        "options": cat.options,
        "entries": [e.to_public_dict() for e in cat.entries],
    }


# ── GET /me/tools ────────────────────────────────────────────────────────

@router.get("/me/tools")
async def get_my_tools(
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Renvoie les prefs de l'user, validées contre le catalogue actuel
    (les ids supprimés depuis sont silencieusement filtrés).
    Inclut le statut de chaque clé API (set / not set), JAMAIS la valeur.
    """
    cat = _catalog_for_user(user)
    raw = prefs.load_user_prefs(settings.preferences_root, user.user_id)
    cleaned, warnings = prefs.validate_against_catalog(raw, cat)
    api_keys = secrets.load_user_api_keys(settings.secrets_root, user.user_id)
    return {
        "prefs": cleaned,
        "api_keys_status": secrets.mask_status_for_tools(api_keys),
        "key_entry": local_keys.key_entry(settings),
        "warnings": warnings,
    }


# ── PUT /me/tools ────────────────────────────────────────────────────────

class ToolEntryPrefs(BaseModel):
    """Préférences user pour une entry — permissive par design car le catalogue
    évolue (versions futures peuvent ajouter des champs)."""
    module: bool = True
    functions: list[str] | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class UpdateToolsPrefsRequest(BaseModel):
    enabled: dict[str, ToolEntryPrefs]


@router.put("/me/tools")
async def update_my_tools(
    req: UpdateToolsPrefsRequest,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Sauvegarde les prefs. Rejette 403 si l'user tente d'activer un outil
    hors de son périmètre de rôles (defense in depth — le frontend ne
    devrait même pas montrer ces outils, mais on vérifie côté serveur).
    """
    # _catalog_for_user et non load_catalog : les packs y sont ajoutés, et sans
    # eux enregistrer « ce pack, non » repartirait en 403 « outil inconnu ».
    visible_ids = {e.id for e in _catalog_for_user(user).entries}

    # Audit : on diffe avec l'état précédent pour ne logger que les vraies
    # transitions (enable/disable) plutôt qu'une "save" de l'état complet.
    previous = prefs.load_user_prefs(settings.preferences_root, user.user_id).get("enabled", {}) or {}

    new_enabled: dict[str, dict] = {}
    for entry_id, e in req.enabled.items():
        if entry_id not in visible_ids:
            # 403 : peut être une entrée inconnue OU réservée à un autre rôle
            # (on ne distingue pas pour ne pas leak l'info).
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Tool '{entry_id}' is not accessible with current roles.",
            )
        new_enabled[entry_id] = {
            "module": e.module,
            "functions": e.functions,
            "options": e.options,
        }

    new_prefs = {"enabled": new_enabled}
    prefs.save_user_prefs(settings.preferences_root, user.user_id, new_prefs)

    # Logs audit — un événement par transition.
    for entry_id, new in new_enabled.items():
        old = previous.get(entry_id)
        if old is None and new["module"]:
            audit.append_event(settings.audit_root, user.user_id, "tools.enable", entry_id, {"functions": new["functions"]})
        elif old and old.get("module") != new["module"]:
            verb = "tools.enable" if new["module"] else "tools.disable"
            audit.append_event(settings.audit_root, user.user_id, verb, entry_id)
        elif old and old.get("functions") != new["functions"]:
            audit.append_event(settings.audit_root, user.user_id, "tools.functions_changed", entry_id, {"functions": new["functions"]})
    for entry_id in previous.keys() - new_enabled.keys():
        audit.append_event(settings.audit_root, user.user_id, "tools.disable", entry_id, {"reason": "removed from prefs"})

    # Renvoie la nouvelle vue (ré-utilise la même logique que GET /me/tools).
    return await get_my_tools(user=user, settings=settings)


# ── PUT /me/tools/{tool_id}/api-key ──────────────────────────────────────

class SetApiKeyRequest(BaseModel):
    env_name: str = Field(..., description="Nom de la variable d'env (ex: MP_API_KEY)")
    value: str = Field(..., min_length=1)


@router.put("/me/tools/{tool_id}/api-key", dependencies=[Depends(local_keys.refuse_typed_keys)])
async def set_tool_api_key(
    tool_id: str,
    req: SetApiKeyRequest,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Sauvegarde une clé API pour un outil donné. La valeur n'est jamais
    renvoyée par la suite — l'user doit la re-saisir s'il veut la changer.
    """
    cat = _catalog_for_user(user)
    if cat.by_id(tool_id) is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool id '{tool_id}'")

    secrets.save_user_api_key(
        settings.secrets_root, user.user_id, tool_id, req.env_name, req.value
    )
    audit.append_event(
        settings.audit_root,
        user.user_id,
        "tools.api_key_set",
        tool_id,
        {"env_name": req.env_name},
    )
    return {"status": "ok", "tool_id": tool_id, "env_name": req.env_name, "value_set": True}


# ── DELETE /me/tools/{tool_id}/api-key/{env_name} ────────────────────────

# ── Apptainers : status / install / uninstall ───────────────────────────
# Les routes passent par la couche ApptainerExecutor (apptainers.py) qui
# permettra plus tard de router vers un exécuteur distant sans toucher l'API.

@router.get("/tools/apptainers/{tool_id}/status")
async def apptainer_status(
    tool_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """État d'install d'un apptainer (ready / not_installed / downloading / failed / unknown)."""
    cat = _catalog_for_user(user)
    entry = cat.by_id(tool_id)
    if entry is None or entry.kind != "apptainer":
        raise HTTPException(status_code=404, detail=f"Apptainer '{tool_id}' inconnu")
    if not entry.sidecar_name:
        raise HTTPException(status_code=500, detail=f"Apptainer '{tool_id}' sans sidecar_name")
    executor = apptainers_mod.get_executor(settings.docker_ctrl_url)
    status_obj = await executor.status(entry.sidecar_name, user.user_id)
    return {"tool_id": tool_id, **status_obj.to_dict()}


@router.post("/tools/apptainers/{tool_id}/install")
async def apptainer_install(
    tool_id: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Déclenche l'install d'un apptainer.
    NB MVP : non encore branché à docker-ctrl (501) — l'install effective passe
    actuellement par le démarrage du sidecar via SidecarBar côté frontend.
    Cette route existe pour figer l'API : le frontend peut s'y connecter
    dès qu'on ajoute le endpoint dédié côté docker-ctrl.
    """
    cat = _catalog_for_user(user)
    entry = cat.by_id(tool_id)
    if entry is None or entry.kind != "apptainer":
        raise HTTPException(status_code=404, detail=f"Apptainer '{tool_id}' inconnu")
    if not entry.sidecar_name:
        raise HTTPException(status_code=500, detail=f"Apptainer '{tool_id}' sans sidecar_name")
    executor = apptainers_mod.get_executor(settings.docker_ctrl_url)
    try:
        status_obj = await executor.install(entry.sidecar_name, user.user_id)
    except NotImplementedError as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    audit.append_event(settings.audit_root, user.user_id, "apptainer.install", tool_id)
    return {"tool_id": tool_id, **status_obj.to_dict()}


@router.delete("/me/tools/{tool_id}/api-key/{env_name}")
async def delete_tool_api_key(
    tool_id: str,
    env_name: str,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Supprime une clé API. Pas d'erreur si elle n'existait pas (idempotent)."""
    cat = _catalog_for_user(user)
    if cat.by_id(tool_id) is None:
        raise HTTPException(status_code=404, detail=f"Unknown tool id '{tool_id}'")

    secrets.delete_user_api_key(settings.secrets_root, user.user_id, tool_id, env_name)
    audit.append_event(
        settings.audit_root,
        user.user_id,
        "tools.api_key_deleted",
        tool_id,
        {"env_name": env_name},
    )
    return {"status": "ok", "tool_id": tool_id, "env_name": env_name, "value_set": False}
