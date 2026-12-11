"""Packs in the tools catalogue, and the switch that takes one out of reach.

The rule under test is the one that is easy to get backwards: for a tool, the
tick ADDS; for a pack, the tick REMOVES. Installed means available, so a pack
with no stored preference must stay available — otherwise every freshly
installed pack would be off the moment the user has ever saved anything.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from platform_backend.packs import pack_catalog
from platform_backend.core.config import get_settings
from platform_backend.main import create_app


@pytest.fixture
def client():
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {c.get('/auth/dev-token').json()['token']}"
    return c


def test_installed_packs_are_in_the_catalogue(client):
    entries = {e["id"]: e for e in client.get("/tools/catalog").json()["entries"]}

    assert "pack.quantum_espresso" in entries
    entry = entries["pack.quantum_espresso"]
    assert entry["kind"] == "pack"
    assert entry["category"] == "packs"
    # Installed means available: the tick is there to take it away.
    assert entry["default_enabled"] is True
    assert entry["description"]          # read from the lead prompt, not invented


def test_the_head_pack_is_not_offered(client):
    ids = {e["id"] for e in client.get("/tools/catalog").json()["entries"]}
    assert "pack.conversation" not in ids


def test_no_preference_means_available():
    """The case that decides whether the default is honest: a pack installed
    after the user last saved has no entry at all."""
    off = pack_catalog.disabled_packs({"enabled": {}}, get_settings().packs_root)
    assert off == []


def test_an_explicit_no_switches_a_pack_off():
    prefs = {"enabled": {"pack.quantum_espresso": {"module": False}}}
    off = pack_catalog.disabled_packs(prefs, get_settings().packs_root)
    assert off == ["quantum_espresso"]


def test_an_explicit_yes_leaves_it_available():
    prefs = {"enabled": {"pack.quantum_espresso": {"module": True}}}
    assert pack_catalog.disabled_packs(prefs, get_settings().packs_root) == []


def test_a_pack_preference_can_be_saved(client):
    """`PUT /me/tools` validates against the catalogue: without the pack entries
    in it, saving "not this pack" came back as 403 unknown tool."""
    body = {"enabled": {"pack.quantum_espresso": {"module": False, "functions": None, "options": {}}}}
    r = client.put("/me/tools", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["prefs"]["enabled"]["pack.quantum_espresso"]["module"] is False

    # And it survives the read-back, rather than being filtered as unknown.
    again = client.get("/me/tools").json()
    assert again["prefs"]["enabled"]["pack.quantum_espresso"]["module"] is False

    client.put("/me/tools", json={"enabled": {}})   # leave no trace for other tests
