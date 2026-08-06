"""Secrets utilisateur — clés API, jamais re-servies en clair après save.

Stockage séparé de prefs.py (volontairement) :
  - fichier JSON par user dans Settings.secrets_root, mode 0600
  - jamais inclus dans GET /me/tools (le frontend ne reçoit que des '••••••••')
  - lu uniquement côté backend pour injection en env vars au moment du tool-call

À terme, ce module est le bon endroit pour migrer vers un vault dédié
(Keycloak vault, Vault, secrets manager…) sans toucher au reste du code.

NB : ce module ne chiffre PAS le contenu sur disque. La protection MVP est
au niveau filesystem (mode 0600 + isolation user du process backend). Pour
chiffrement at-rest, voir TODO en bas de fichier.
"""
from __future__ import annotations

import json
import logging
import os
import stat
from pathlib import Path

log = logging.getLogger(__name__)


# ── Format on-disk ────────────────────────────────────────────────────────
# {
#   "schema_version": 1,
#   "by_tool_id": {
#     "materials.materials_project": {
#       "MP_API_KEY": "actual-secret-string"
#     },
#     ...
#   }
# }

_SCHEMA_VERSION = 1
_FILE_MODE = 0o600  # rw owner only — pas accessible aux autres users du système
_DIR_MODE = 0o700


def _user_secrets_path(secrets_root: Path, user_id: str) -> Path:
    return secrets_root / user_id / "api_keys.json"


def _ensure_perms(path: Path, mode: int) -> None:
    """Force le mode du fichier — important après une création/écriture."""
    try:
        os.chmod(path, mode)
    except OSError as exc:
        # Pas catastrophique (filesystem qui ne supporte pas chmod, comme certains
        # mount FAT). On log et on continue — la sécurité est dégradée mais l'app
        # marche.
        log.warning("chmod %o failed on %s: %s", mode, path, exc)


def load_user_api_keys(secrets_root: Path, user_id: str) -> dict[str, dict[str, str]]:
    """Charge le mapping {tool_id: {ENV_NAME: value}} pour cet user.
    Retourne {} si pas de fichier — pas d'erreur.
    """
    path = _user_secrets_path(secrets_root, user_id)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("by_tool_id") or {}
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("Corrupted secrets for user %s: %s — using empty", user_id, exc)
        return {}


def save_user_api_key(
    secrets_root: Path,
    user_id: str,
    tool_id: str,
    env_name: str,
    value: str,
) -> None:
    """Stocke une clé API. Crée le fichier en 0600 si nécessaire.
    Append/update sans toucher aux autres clés/outils.
    """
    path = _user_secrets_path(secrets_root, user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    _ensure_perms(path.parent, _DIR_MODE)

    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {"schema_version": _SCHEMA_VERSION, "by_tool_id": {}}
    else:
        data = {"schema_version": _SCHEMA_VERSION, "by_tool_id": {}}

    by_tool = data.setdefault("by_tool_id", {})
    by_tool.setdefault(tool_id, {})[env_name] = value

    # Écriture atomique + chmod 0600 systématique (avant rename pour que le
    # fichier final n'apparaisse jamais avec un mode plus permissif).
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    _ensure_perms(tmp, _FILE_MODE)
    tmp.replace(path)


def delete_user_api_key(
    secrets_root: Path,
    user_id: str,
    tool_id: str,
    env_name: str | None = None,
) -> None:
    """Supprime une clé (si env_name) ou toutes les clés d'un tool (si None)."""
    path = _user_secrets_path(secrets_root, user_id)
    if not path.exists():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    by_tool = data.get("by_tool_id", {})
    if tool_id not in by_tool:
        return
    if env_name is None:
        del by_tool[tool_id]
    else:
        by_tool[tool_id].pop(env_name, None)
        if not by_tool[tool_id]:
            del by_tool[tool_id]
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    _ensure_perms(tmp, _FILE_MODE)
    tmp.replace(path)


def mask_status_for_tools(api_keys: dict[str, dict[str, str]]) -> dict[str, dict[str, bool]]:
    """Pour le frontend : transforme {tool_id: {ENV: value}} en {tool_id: {ENV: True/False}}.
    Le frontend voit "cette clé est définie" sans jamais voir la valeur.
    """
    return {
        tool_id: {env: bool(value) for env, value in keys.items()}
        for tool_id, keys in api_keys.items()
    }


def get_perms(secrets_root: Path, user_id: str) -> int | None:
    """Helper de test — retourne le mode du fichier ou None s'il n'existe pas."""
    path = _user_secrets_path(secrets_root, user_id)
    if not path.exists():
        return None
    return stat.S_IMODE(path.stat().st_mode)


# ── TODO chiffrement at-rest ─────────────────────────────────────────────
# Piste 1 : clé maître côté backend (env var SECRETS_MASTER_KEY) + fernet/AES-GCM
#           sur la valeur. Avantage : portable. Inconvénient : la clé maître
#           doit elle-même être protégée.
# Piste 2 : Keycloak vault si on bascule en prod sur Keycloak full.
# Piste 3 : intégration HashiCorp Vault / AWS Secrets Manager / etc.
# À reprendre quand on aura un vrai cas d'usage avec clés réellement sensibles.
