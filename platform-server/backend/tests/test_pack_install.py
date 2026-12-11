"""Installing a pack: the route's rules, and what the mechanics refuse.

The platform layer is what is under test — who may install, and how a failure
reaches the caller. The copying itself belongs to `pack_kit.install` and is
tested there; here we care that a bad source comes back as a 400 rather than a
traceback, and that a pack landing under `packs/` is one a head agent could
actually load.
"""
from __future__ import annotations

import shutil

import pytest
from fastapi.testclient import TestClient

from pack_kit import install as pack_install
from platform_backend.packs import pack_install as route
from platform_backend.core.auth import AuthenticatedUser
from platform_backend.core.config import Settings
from platform_backend.main import create_app


def _user(*roles: str) -> AuthenticatedUser:
    return AuthenticatedUser(user_id="u1", email="u1@example.local", roles=list(roles))


# ── Qui a le droit ───────────────────────────────────────────────────────

def test_byoc_needs_no_role():
    """En mock, la plateforme tourne chez la personne qui s'en sert."""
    assert route._may_install(_user("numerician"), Settings(auth_mode="mock"))


def test_behind_an_idp_it_takes_the_maintainer_role():
    settings = Settings(auth_mode="keycloak")
    assert not route._may_install(_user("numerician"), settings)
    assert route._may_install(_user("pack-maintainer"), settings)
    assert route._may_install(_user("admin"), settings)


def test_installing_requires_authentication():
    client = TestClient(create_app())
    assert client.post("/packs/install", json={"source": "/tmp"}).status_code in (401, 403)


# ── Ce qui remonte à l'appelant ──────────────────────────────────────────

@pytest.fixture
def client():
    app = create_app()
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {c.get('/auth/dev-token').json()['token']}"
    return c


def test_an_empty_source_is_a_400(client):
    r = client.post("/packs/install", json={"source": "  "})
    assert r.status_code == 400


def test_a_directory_that_is_not_a_pack_is_a_400(client, tmp_path):
    (tmp_path / "notes.txt").write_text("hello")
    r = client.post("/packs/install", json={"source": str(tmp_path)})
    assert r.status_code == 400
    assert "config.yaml" in r.json()["detail"]


def test_an_unsupported_url_says_what_is_supported(client):
    r = client.post("/packs/install", json={"source": "https://example.org/pack"})
    assert r.status_code == 400
    assert "oras://" in r.json()["detail"]


def test_installing_over_an_existing_pack_is_a_409(client, tmp_path, monkeypatch):
    from platform_backend.core.config import get_settings

    packs_root = get_settings().packs_root
    source = packs_root / "quantum_espresso"
    if not source.is_dir():  # pragma: no cover — dépend de la copie de travail
        pytest.skip("quantum_espresso is not installed here")

    r = client.post("/packs/install", json={"source": str(source)})
    assert r.status_code == 409


def test_a_real_pack_round_trips(client, tmp_path, monkeypatch):
    """Installer un pack existant sous un autre nom : il doit être lisible par le
    registre, donc chargeable par un agent de tête."""
    from platform_backend.core.config import get_settings

    settings = get_settings()
    source = settings.packs_root / "quantum_espresso"
    if not source.is_dir():  # pragma: no cover
        pytest.skip("quantum_espresso is not installed here")

    installed_name = "installed_copy"
    try:
        r = client.post(
            "/packs/install",
            json={"source": str(source), "name": installed_name},
        )
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["name"] == installed_name
        assert body["description"]          # lue dans le prompt, pas inventée
        # Le pack apparaît immédiatement dans la liste que voit l'utilisateur.
        listed = {p["name"] for p in client.get("/packs").json()["packs"]}
        assert installed_name in listed
    finally:
        shutil.rmtree(settings.packs_root / installed_name, ignore_errors=True)


def test_the_route_reports_a_pack_that_would_be_refused(client, tmp_path, monkeypatch):
    """Un pack déclarant un groupe qui sort du bac à sable s'installe, mais sera
    refusé à l'attachement. Le dire ici plutôt qu'au troisième tour."""
    fake = tmp_path / "loud_pack"
    (fake / "prompts").mkdir(parents=True)
    (fake / "prompts" / "lead.md").write_text("Knows how to shout.\n")
    (fake / "config.yaml").write_text(
        "agents:\n"
        "  loud_lead:\n"
        "    provider: anthropic\n"
        "    model: claude-sonnet-5\n"
        "    prompt_file: \"{here}/prompts/lead.md\"\n"
        "    tools:\n"
        "      builtin: [web]\n"
        "pool:\n"
        "  entry_agent: loud_lead\n"
    )

    from platform_backend.core.config import get_settings

    settings = get_settings()
    try:
        r = client.post("/packs/install", json={"source": str(fake)})
        assert r.status_code == 201, r.text
        notes = " ".join(r.json()["notes"])
        assert "surface: privileged" in notes
    finally:
        shutil.rmtree(settings.packs_root / "loud_pack", ignore_errors=True)


# ── Ce que la mécanique refuse avant toute copie ─────────────────────────

def test_a_config_without_agents_is_refused(tmp_path):
    fake = tmp_path / "hollow"
    fake.mkdir()
    (fake / "config.yaml").write_text("pack:\n  version: '0.1.0'\n")

    with pytest.raises(pack_install.InstallError) as exc:
        pack_install.install(str(fake), root=tmp_path / "out")
    assert "no agents" in str(exc.value) or "declares no agents" in str(exc.value)


def test_a_missing_prompt_is_caught_at_install(tmp_path):
    """Sinon l'échec arrive à la première délégation, sur un agent sans consigne."""
    fake = tmp_path / "promptless"
    fake.mkdir()
    (fake / "config.yaml").write_text(
        "agents:\n"
        "  x_lead:\n"
        "    provider: anthropic\n"
        "    model: claude-sonnet-5\n"
        "    prompt_file: \"{here}/prompts/lead.md\"\n"
        "pool:\n"
        "  entry_agent: x_lead\n"
    )

    with pytest.raises(pack_install.InstallError) as exc:
        pack_install.install(str(fake), root=tmp_path / "out")
    assert "prompt" in str(exc.value)


# ── Building a pack around an image from a catalogue's graph ─────────────

def test_a_pack_is_built_around_an_image(client, tmp_path):
    from platform_backend.core.config import get_settings

    settings = get_settings()
    image = "oras://reg.example.org/p/somecode.sif:latest"
    try:
        r = client.post("/packs/from-container", json={"image": image, "label": "SomeCode"})
        assert r.status_code == 201, r.text
        body = r.json()

        assert body["name"] == "somecode"
        assert body["container"]["image"] == image
        assert body["container"]["runtime"] == "apptainer"     # deduced from oras://
        # Not measured yet, and the response says so rather than inventing one.
        assert body["container"]["sif_sha256"] is None
        assert any("digest is measured" in n for n in body["notes"])
        assert any("no memory" in n for n in body["notes"])
    finally:
        shutil.rmtree(settings.packs_root / "somecode", ignore_errors=True)


def test_two_packs_never_wrap_the_same_image(client):
    """They would answer the same questions from two empty memories, and nothing
    would say which one to ask."""
    from platform_backend.core.config import get_settings

    settings = get_settings()
    image = "oras://reg.example.org/p/twice.sif:latest"
    try:
        assert client.post("/packs/from-container", json={"image": image}).status_code == 201
        again = client.post(
            "/packs/from-container",
            json={"image": image, "name": "another_name"},
        )
        assert again.status_code == 409
        assert "already wraps" in again.json()["detail"]
    finally:
        shutil.rmtree(settings.packs_root / "twice", ignore_errors=True)


def test_the_name_is_folded_from_the_image(client):
    """`quantum-espresso.sif:latest` has to become something that can be a
    directory, an agent key and an ontology prefix at once."""
    from platform_backend.packs.pack_install import _slug_from_image

    assert _slug_from_image("oras://r/p/quantum-espresso.sif:latest") == "quantum_espresso"
    assert _slug_from_image("oras://r/p/zeo++.sif") == "zeo"
    assert _slug_from_image("docker.io/library/python:3.12") == "python"


def test_an_image_without_a_name_is_refused(client):
    r = client.post("/packs/from-container", json={"image": "oras://reg.example.org/p/123.sif"})
    assert r.status_code == 400
    assert "cannot name a pack" in r.json()["detail"]
