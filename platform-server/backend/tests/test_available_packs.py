"""The packs available to install: what a catalogue lists, and what survives a failure.

GitHub is replaced by an `httpx.MockTransport` serving the shapes of its API;
nothing here touches the network.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from platform_backend.core.config import Settings
from platform_backend.main import create_app
from platform_backend.packs import pack_catalogue as cat


def _asset(name: str) -> dict:
    return {"name": name, "size": 7_000_000,
            "browser_download_url": f"https://github.com/o/r/releases/download/x/{name}"}


REPOS = [
    {"name": "pybigdft", "description": "BigDFT agent pack", "html_url": "https://github.com/O/pybigdft"},
    {"name": "old_pack", "archived": True},
    {"name": "no_release"},
    {"name": "Not-A-Slug"},
    {"name": "draft_only"},
]
RELEASES = {
    "pybigdft": [{"tag_name": "v0.1.0-rc1", "prerelease": True, "published_at": "2026-12-11T18:00:00Z",
                  "assets": [_asset("pybigdft.db"), _asset("notes.tar.gz"),
                             _asset("pybigdft-0.1.0rc1.tar.gz")]}],
    "no_release": [],
    "draft_only": [{"tag_name": "v1", "draft": True, "assets": [_asset("draft_only.tar.gz")]}],
}


def _github(org_status: int = 200, fail: bool = False) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        if fail:
            return httpx.Response(503, json={"message": "unavailable"})
        path = request.url.path
        if path == "/orgs/O/repos":
            return httpx.Response(org_status, json=REPOS if org_status == 200 else {"message": "Not Found"})
        if path == "/users/O/repos":
            return httpx.Response(200, json=REPOS)
        if path.startswith("/repos/O/") and path.endswith("/releases"):
            return httpx.Response(200, json=RELEASES[path.split("/")[3]])
        return httpx.Response(404, json={})
    return httpx.Client(transport=httpx.MockTransport(handle))


@pytest.fixture(autouse=True)
def _empty_cache(monkeypatch):
    monkeypatch.setattr(cat, "_packs", [])
    monkeypatch.setattr(cat, "_errors", [])
    monkeypatch.setattr(cat, "_fetched_at", None)


def test_an_organisation_lists_its_released_packs_and_nothing_else():
    (pack,) = cat.read_source("github:O", _github())

    assert pack.name == "pybigdft" and pack.description == "BigDFT agent pack"
    assert pack.version == "0.1.0-rc1" and pack.prerelease
    assert pack.archive_url.endswith("/pybigdft-0.1.0rc1.tar.gz"), "the pack's own archive, not the first one"
    assert pack.source == "github:O"


def test_a_user_account_is_read_when_the_owner_is_not_an_organisation():
    assert [p.name for p in cat.read_source("github:O", _github(org_status=404))] == ["pybigdft"]


def test_an_unknown_kind_of_source_is_refused():
    with pytest.raises(ValueError, match="github:<owner>"):
        cat.read_source("gitlab:O", _github())


def test_a_failed_refresh_keeps_the_last_good_list_and_says_why():
    settings = Settings(pack_catalogues=["github:O"])
    cat.refresh(settings, _github())
    cat.refresh(settings, _github(fail=True))

    packs, errors, fetched_at = cat.snapshot()
    assert [p.name for p in packs] == ["pybigdft"]
    assert len(errors) == 1 and errors[0].startswith("github:O:")
    assert fetched_at is not None


def test_the_route_says_which_packs_are_already_installed(monkeypatch):
    cat.refresh(Settings(pack_catalogues=["github:O"]), _github())
    installed = SimpleNamespace(name="pybigdft", summary=lambda: {"version": "0.1.0"})
    monkeypatch.setattr(cat.registry, "list_installed", lambda root: [installed])
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {client.get('/auth/dev-token').json()['token']}"

    body = client.get("/packs/available").json()

    assert [p["name"] for p in body["packs"]] == ["pybigdft"]
    assert body["packs"][0]["installed_version"] == "0.1.0"
    assert body["errors"] == []


def test_the_list_requires_authentication():
    assert TestClient(create_app()).get("/packs/available").status_code in (401, 403)


def test_the_catalogue_is_read_at_startup_in_the_background(monkeypatch):
    read = threading.Event()
    monkeypatch.setattr(cat, "refresh", lambda settings, client=None: read.set())
    monkeypatch.setattr(cat, "_refresher", None)

    cat.start_refresher(Settings(pack_catalogues=["github:O"], pack_catalogue_refresh_s=3600))
    try:
        assert read.wait(5), "the first read happens at startup, not at the first tick"
    finally:
        cat.stop_refresher()


@pytest.mark.parametrize("settings", [
    Settings(pack_catalogues=["github:O"], pack_catalogue_refresh_s=0),
    Settings(pack_catalogues=[], pack_catalogue_refresh_s=3600),
])
def test_no_reader_runs_when_switched_off(monkeypatch, settings):
    monkeypatch.setattr(cat, "_refresher", None)
    cat.start_refresher(settings)
    assert cat._refresher is None
