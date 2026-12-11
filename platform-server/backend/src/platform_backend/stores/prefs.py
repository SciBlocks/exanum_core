"""Préférences utilisateur — quels outils sont activés, quelles fonctions, options.

Stockage : un fichier JSON par user_id sous Settings.preferences_root.

Note importante sur les **secrets** : les clés API ne passent JAMAIS par ce module.
Elles sont stockées séparément dans platform_backend.stores.secrets (mode 0600). C'est
intentionnel : tools.json peut être lu/dumpé par debug, les clés ne doivent pas
y apparaître.

Voir Memory_architecture.md (étape 1) et UI_evolution.md.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from platform_backend.packs.tools import Catalog, UserSelection

log = logging.getLogger(__name__)


# ── Format on-disk ────────────────────────────────────────────────────────
# {
#   "schema_version": 1,
#   "enabled": {
#     "materials.optimade": {
#       "module": true,
#       "functions": ["fetch_optimade_structures", ...]   (ou null = défaut catalogue)
#       "options": { "default_provider": "mp" }
#     },
#     ...
#   },
#   "updated_at": "2026-04-23T18:00:00Z"
# }

_SCHEMA_VERSION = 1


def _user_prefs_path(preferences_root: Path, user_id: str) -> Path:
    return preferences_root / user_id / "tools.json"


def _empty_prefs() -> dict:
    return {
        "schema_version": _SCHEMA_VERSION,
        "enabled": {},
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def load_user_prefs(preferences_root: Path, user_id: str) -> dict:
    """Charge les prefs JSON. Retourne la structure vide si pas de fichier."""
    path = _user_prefs_path(preferences_root, user_id)
    if not path.exists():
        return _empty_prefs()
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        # Fichier corrompu : on log mais on n'écrase pas — retour à l'état vide
        # en mémoire seulement pour cette requête.
        log.warning("Corrupted prefs for user %s: %s — using empty", user_id, exc)
        return _empty_prefs()


def save_user_prefs(preferences_root: Path, user_id: str, prefs: dict) -> None:
    """Écrit les prefs avec mise à jour du timestamp."""
    path = _user_prefs_path(preferences_root, user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    prefs = {**prefs, "updated_at": datetime.now(timezone.utc).isoformat()}
    if "schema_version" not in prefs:
        prefs["schema_version"] = _SCHEMA_VERSION
    # Écriture atomique : write tmp + rename, évite un fichier tronqué en cas
    # d'erreur disque ou de SIGKILL au mauvais moment.
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(prefs, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


# ── Validation contre catalogue ─────────────────────────────────────────

def validate_against_catalog(prefs: dict, catalog: Catalog) -> tuple[dict, list[str]]:
    """Filtre silencieusement les ids inconnus (admin a retiré un outil) et
    les fonctions qui n'existent plus. Retourne (prefs_clean, warnings).

    On ne lève PAS d'exception côté validation : un user qui avait activé un
    outil supprimé ne doit pas voir son chat planter. Il verra juste l'outil
    disparaître au prochain refetch du catalogue côté UI.
    """
    warnings: list[str] = []
    enabled = prefs.get("enabled", {}) or {}
    cleaned: dict[str, dict] = {}

    for entry_id, raw in enabled.items():
        cat_entry = catalog.by_id(entry_id)
        if cat_entry is None:
            warnings.append(f"unknown tool id '{entry_id}' (filtered)")
            continue
        # Filtre les fonctions qui n'existent plus.
        wanted = raw.get("functions")
        if wanted is not None:
            valid_names = {f.name for f in cat_entry.functions}
            kept = [f for f in wanted if f in valid_names]
            if len(kept) != len(wanted):
                dropped = set(wanted) - set(kept)
                warnings.append(f"{entry_id}: dropped unknown functions {sorted(dropped)}")
            wanted = kept
        cleaned[entry_id] = {
            "module": bool(raw.get("module", True)),
            "functions": wanted,
            "options": raw.get("options", {}),
        }

    return {**prefs, "enabled": cleaned}, warnings


# ── Conversion prefs → UserSelection (pour build_toolset) ───────────────

def prefs_to_selections(prefs: dict, catalog: Catalog) -> dict[str, UserSelection]:
    """Convertit le dict prefs (format on-disk) en dict d'UserSelection
    (format consommé par tools.build_toolset).

    Règle "module désactivé = aucune fonction" : si module=false, on ignore
    l'entrée (équivalent à pas de sélection). Cohérent avec UX : décocher
    le toggle module désactive tout, peu importe ce qu'il y a dans les fonctions.
    """
    out: dict[str, UserSelection] = {}
    for entry_id, raw in (prefs.get("enabled") or {}).items():
        if not raw.get("module", True):
            continue
        # Si toutes les fonctions ont été décochées dans la roue ⚙, on traite
        # comme module désactivé (cohérence UI : 0 fonction = OFF).
        functions = raw.get("functions")
        if functions is not None and len(functions) == 0:
            continue
        out[entry_id] = UserSelection(
            enabled=True,
            enabled_functions=functions,  # None = défauts du catalogue
            options=raw.get("options", {}) or {},
        )
    return out


def effective_selections_for_user(
    preferences_root: Path,
    user_id: str,
    catalog: Catalog,
) -> dict[str, UserSelection]:
    """Helper "tout-en-un" pour le chat backend : charge les prefs,
    valide, convertit en sélections. Si le user n'a pas encore de prefs,
    fallback sur les défauts du catalogue (default_enabled=true).
    """
    prefs = load_user_prefs(preferences_root, user_id)
    if not prefs.get("enabled"):
        # Premier login : pas de prefs → on prend les défauts du catalogue.
        # Le user verra dans l'UI ce qui est activé et pourra ajuster.
        from platform_backend.packs.tools import _default_selections
        return _default_selections(catalog)
    cleaned, _warnings = validate_against_catalog(prefs, catalog)
    return prefs_to_selections(cleaned, catalog)
