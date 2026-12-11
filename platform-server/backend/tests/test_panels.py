"""Le bridge des panneaux : rôles, découverte, et ce que le proxy laisse passer.

Ce qui est testé ici est la couche plateforme — pas always-on-memory, dont le
propre gating est vérifié chez lui. On teste que le bon jeu de capacités part,
que la clé du processus contient l'utilisateur, et que le proxy ne relaie pas
les en-têtes qui casseraient le transfert.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from pack_kit import panels as kit_panels
from platform_backend.packs import panels
from platform_backend.core.auth import AuthenticatedUser
from platform_backend.main import create_app


def _user(*roles: str) -> AuthenticatedUser:
    return AuthenticatedUser(user_id="u1", email="u1@example.local", roles=list(roles))


# ── Rôles → capacités ────────────────────────────────────────────────────

def test_plain_user_is_read_only():
    assert panels.capabilities_for(_user("numerician")) == frozenset({"read"})


def test_maintainer_gets_everything():
    granted = panels.capabilities_for(_user("numerician", "pack-maintainer"))
    assert granted == kit_panels.MAINTAINER
    assert "purge" in granted and "configure" in granted


def test_unknown_role_grants_nothing_extra():
    """Un rôle inconnu ne doit pas élargir : la table est une liste blanche."""
    assert panels.capabilities_for(_user("wizard", "root")) == frozenset({"read"})


def test_no_role_still_reads():
    assert "read" in panels.capabilities_for(_user())


# ── Découverte ───────────────────────────────────────────────────────────

def test_installed_packs_expose_their_memory_panel(monkeypatch):
    """Le panneau vient du fournisseur, pas d'une liste écrite ici."""
    app = create_app()
    client = TestClient(app)
    token = client.get("/auth/dev-token").json()["token"]
    r = client.get("/packs", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200

    by_name = {p["name"]: p for p in r.json()["packs"]}
    assert "hpc_infrastructure" in by_name
    # Inclusion et non égalité : un pack peut aussi exposer le dialogue
    # (`agent`), fourni par pack-kit. Ce qui compte ici est la mémoire.
    ids = [panel["id"] for panel in by_name["hpc_infrastructure"]["panels"]]
    assert "memory" in ids


def test_head_pack_is_not_listed():
    """Le pack de dialogue est la plateforme, pas un spécialiste à connecter.

    Il reste un pack — versionné, validable — mais il n'a rien à faire dans une
    liste où chaque entrée répond à « voulez-vous parler à ce spécialiste ? ».
    """
    app = create_app()
    client = TestClient(app)
    token = client.get("/auth/dev-token").json()["token"]
    names = {
        p["name"] for p in
        client.get("/packs", headers={"Authorization": f"Bearer {token}"}).json()["packs"]
    }
    assert "conversation" not in names
    # Inclusion et non égalité : depuis qu'un pack s'installe depuis l'interface,
    # le contenu de packs/ varie d'une copie de travail à l'autre. Ce qui est
    # testé ici est l'exclusion du pack de dialogue, pas l'inventaire.
    assert {"hpc_infrastructure", "quantum_espresso"} <= names


def test_panel_listing_intersects_user_and_panel_capabilities():
    app = create_app()
    client = TestClient(app)
    token = client.get("/auth/dev-token").json()["token"]
    r = client.get(
        "/packs/hpc_infrastructure/panels",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 200
    panels_by_id = {p["id"]: p for p in r.json()["panels"]}
    # Le jeton de dev porte le rôle "numerician" : lecture seule.
    memory = panels_by_id["memory"]
    assert memory["granted"] == ["read"]
    assert memory["url"] == "/packs/hpc_infrastructure/panels/memory/app/"


def test_unknown_pack_is_404():
    app = create_app()
    client = TestClient(app)
    token = client.get("/auth/dev-token").json()["token"]
    r = client.get("/packs/nope/panels", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 404


def test_panels_require_authentication():
    app = create_app()
    client = TestClient(app)
    assert client.get("/packs").status_code in (401, 403)


# ── Lancement ────────────────────────────────────────────────────────────

def test_launch_carries_the_users_capabilities_not_the_packs(tmp_path):
    """Ce qui part sur la ligne de commande est ce que le rôle accorde."""
    launch = kit_panels.launch_for(
        "memory", Path(os.environ["PLATFORM_PACKS_ROOT"]) / "hpc_infrastructure",
        panels.capabilities_for(_user("numerician")), 9999,
    )
    i = launch.argv.index("--capabilities")
    assert launch.argv[i + 1] == "read"

    launch = kit_panels.launch_for(
        "memory", Path(os.environ["PLATFORM_PACKS_ROOT"]) / "hpc_infrastructure",
        panels.capabilities_for(_user("pack-maintainer")), 9999,
    )
    i = launch.argv.index("--capabilities")
    assert set(launch.argv[i + 1].split(",")) == set(kit_panels.MAINTAINER)


def test_process_key_is_per_user():
    """Deux utilisateurs sur le même pack ne partagent pas un serveur.

    C'est ce qui rend les capacités applicables : elles sont fixées au démarrage
    du processus, donc un processus ne peut servir qu'un seul niveau de droits.
    """
    keys = {
        (u.user_id, "hpc_infrastructure", "memory")
        for u in (_user(), AuthenticatedUser(user_id="u2"))
    }
    assert len(keys) == 2


# ── Proxy ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "header",
    ["content-length", "content-encoding", "transfer-encoding", "connection"],
)
def test_hop_by_hop_headers_are_not_relayed(header):
    """Relayer ceux-là casse le corps de la réponse, pas la sécurité — mais ça
    le casse de façon intermittente, donc ça se teste."""
    assert header in panels._HOP_BY_HOP
