"""Audit append-only des actions sensibles sur les outils.

Sert de trace pour : qui a activé quel outil quand, quand a-t-on rensaisi
une clé API, etc. Important dès qu'on autorise des outils dangereux comme
`run_command` ou `hpc.submit` (sécurité plateforme + traçabilité user).

Format : un fichier JSONL par user dans Settings.audit_root :
  audit_store/<user_id>/tools.log
Chaque ligne = un événement JSON autonome (lecture facile, append-only).

Pas de schéma rigide — on accumule des événements typés.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)


def _user_audit_path(audit_root: Path, user_id: str) -> Path:
    return audit_root / user_id / "tools.log"


def append_event(
    audit_root: Path,
    user_id: str,
    action: str,
    tool_id: str | None = None,
    detail: dict | None = None,
) -> None:
    """Ajoute un événement à la fin du log audit.

    action : convention "tools.<verbe>" — ex: "tools.enable", "tools.disable",
             "tools.api_key_set", "tools.functions_changed", "apptainer.install".
    """
    path = _user_audit_path(audit_root, user_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "user_id": user_id,
        "action": action,
    }
    if tool_id:
        event["tool_id"] = tool_id
    if detail:
        event["detail"] = detail
    try:
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError as exc:
        # L'audit ne doit jamais empêcher l'opération principale d'aboutir,
        # mais on signale fort.
        log.error("Failed to write audit event for %s: %s", user_id, exc)
