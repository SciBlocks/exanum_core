"""Couche d'abstraction pour le lifecycle des apptainers (.sif).

Cette couche est volontairement séparée du reste du backend pour permettre
l'évolution future vers le **déploiement distant** : un apptainer pourra
être installé sur la machine de l'user ou sur une autre machine (cluster,
VM dédiée…) selon le contexte. Toute logique de pull/uninstall passe par
l'interface ApptainerExecutor — jamais directement.

État actuel (MVP) :
  - LocalApptainerExecutor : check de présence du .sif via docker-ctrl HTTP.
  - L'install effective passe encore par le démarrage du sidecar via la
    SidecarBar (ensure_image est appelé là-dedans). Étape suivante : ajouter
    GET/POST /apptainers/{name}/{status,install,uninstall} côté docker-ctrl
    pour pouvoir déclencher l'install à l'avance.

Voir Memory_architecture.md (Q1 install local vs distant) et
UI_evolution.md (statut apptainer dans le modal).
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

log = logging.getLogger(__name__)


# ── États possibles d'un apptainer côté UI ──────────────────────────────
# Convention pour le frontend (statut polling). Sérialisé tel quel en JSON.

@dataclass
class ApptainerStatus:
    state: str  # "ready" | "not_installed" | "downloading" | "failed" | "unknown"
    progress: int | None = None       # 0-100 si downloading
    size_bytes: int | None = None
    error: str | None = None

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "progress": self.progress,
            "size_bytes": self.size_bytes,
            "error": self.error,
        }


# ── Interface abstraite ─────────────────────────────────────────────────
# C'est cette interface que le reste du backend connaît. Au MVP, seule
# l'impl locale existe ; plus tard on aura une RemoteApptainerExecutor
# qui parle à un agent distant via le même contrat.

class ApptainerExecutor(ABC):
    @abstractmethod
    async def status(self, sidecar_name: str, user_id: str) -> ApptainerStatus: ...

    @abstractmethod
    async def install(self, sidecar_name: str, user_id: str) -> ApptainerStatus: ...

    @abstractmethod
    async def uninstall(self, sidecar_name: str, user_id: str) -> ApptainerStatus: ...


# ── Implémentation locale (parle à docker-ctrl localhost) ───────────────

class LocalApptainerExecutor(ApptainerExecutor):
    """Délègue tout à docker-ctrl HTTP. docker-ctrl tourne sur la même machine
    que le backend au MVP. Le path "même machine" disparaîtra quand on aura
    plusieurs machines user.

    Au MVP, docker-ctrl n'a pas encore d'endpoints dédiés install/status —
    on infère le statut en cherchant le .sif dans le catalogue sidecars
    (présence du .sif sur disque = ready). Install/uninstall via cette
    interface lèvent NotImplementedError pour l'instant : la voie d'install
    actuelle passe par le démarrage du sidecar (SidecarBar côté frontend).
    """

    def __init__(self, docker_ctrl_url: str) -> None:
        self.base_url = docker_ctrl_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=10.0)

    async def status(self, sidecar_name: str, user_id: str) -> ApptainerStatus:
        # Stratégie minimale : on appelle GET /sidecars/catalog (existant) et
        # GET /sessions/{sid}/sidecars (existant) pour déduire si le .sif est
        # déjà installé. Pas idéal — on demandera un vrai endpoint dédié à
        # docker-ctrl quand on aura le cycle install async.
        try:
            # Le catalogue dit quels sidecars existent dans sidecars.yaml.
            catalog_resp = await self._client.get(f"{self.base_url}/sidecars/catalog")
            catalog_resp.raise_for_status()
            catalog = catalog_resp.json()
            entry = next((c for c in catalog if c.get("name") == sidecar_name), None)
            if entry is None:
                return ApptainerStatus(state="unknown", error=f"sidecar '{sidecar_name}' non déclaré dans le catalogue")
        except httpx.HTTPError as exc:
            return ApptainerStatus(state="unknown", error=f"docker-ctrl injoignable: {exc}")

        # On ne peut pas (encore) demander à docker-ctrl la présence du .sif sans
        # endpoint dédié. On retourne "unknown" avec un hint pour le frontend.
        # TODO: ajouter GET /apptainers/{name}/status à docker-ctrl pour résoudre.
        return ApptainerStatus(state="unknown")

    async def install(self, sidecar_name: str, user_id: str) -> ApptainerStatus:
        raise NotImplementedError(
            "Install dédié non encore implémenté côté docker-ctrl. "
            "L'install se déclenche actuellement au premier démarrage du sidecar "
            "via la SidecarBar (frontend) — voir Memory_architecture.md."
        )

    async def uninstall(self, sidecar_name: str, user_id: str) -> ApptainerStatus:
        raise NotImplementedError(
            "Uninstall dédié non encore implémenté côté docker-ctrl."
        )


# ── Stub pour l'évolution future "machine distante" ─────────────────────
# Ne sera utilisé que quand on saura router une install vers un agent distant.

class RemoteApptainerExecutor(ApptainerExecutor):
    """Place-holder : install d'un apptainer sur une machine distante (ex: cluster).
    L'utilisateur a évoqué cette évolution dès le départ — l'interface est
    en place pour qu'on puisse switcher implementation sans toucher au reste.
    """

    def __init__(self, agent_url: str, auth_token: str | None = None) -> None:
        self.agent_url = agent_url
        self.auth_token = auth_token

    async def status(self, sidecar_name: str, user_id: str) -> ApptainerStatus:
        raise NotImplementedError("Remote apptainer executor pas encore implémenté")

    async def install(self, sidecar_name: str, user_id: str) -> ApptainerStatus:
        raise NotImplementedError("Remote apptainer executor pas encore implémenté")

    async def uninstall(self, sidecar_name: str, user_id: str) -> ApptainerStatus:
        raise NotImplementedError("Remote apptainer executor pas encore implémenté")


# ── Singleton (par config) ───────────────────────────────────────────────
# Au MVP : toujours LocalApptainerExecutor. Plus tard : factory selon le
# claim user "execution_target" ou une config admin par utilisateur.

_executor: ApptainerExecutor | None = None


def get_executor(docker_ctrl_url: str) -> ApptainerExecutor:
    """Retourne le singleton ApptainerExecutor courant.
    Cached par process — pas thread-safe mais OK pour FastAPI/asyncio.
    """
    global _executor
    if _executor is None:
        _executor = LocalApptainerExecutor(docker_ctrl_url)
    return _executor
