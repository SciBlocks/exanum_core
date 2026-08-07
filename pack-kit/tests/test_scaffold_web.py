"""Le formulaire local du constructeur.

On teste `build()` — la fonction que le handler appelle — et la seule règle du
serveur qui ne soit pas du confort : il écoute sur la boucle locale. Un
créateur de répertoires sans authentification exposé sur une interface serait
une porte ouverte, et c'est la raison pour laquelle la fabrication a quitté la
plateforme au lieu d'y gagner un garde de plus.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from pack_kit import scaffold, scaffold_web

REPO_TEMPLATE = Path(__file__).resolve().parents[2] / "packs" / scaffold.TEMPLATE_DIR_NAME


@pytest.fixture
def packs_root(tmp_path):
    root = tmp_path / "packs"
    root.mkdir()
    shutil.copytree(REPO_TEMPLATE, root / scaffold.TEMPLATE_DIR_NAME)
    return root


def test_builds_from_a_form_payload(packs_root):
    result = scaffold_web.build(
        {
            "name": "formmade",
            "description": "Made through the form.",
            "triplet_mode": "binary",
            "container": {"registry": "oras://example.org/i.sif", "digest": "sha256:abc"},
            "sources": [{"url": "https://example.org/doc", "mode": "page"}],
        },
        packs_root,
    )

    assert result["name"] == "formmade"
    assert (packs_root / "formmade" / "config.yaml").exists()
    assert result["adopted"] == {}


def test_says_what_is_left_to_do(packs_root):
    """« Le pack existe, il ne sait encore rien » : le dire vaut mieux qu'un ✓."""
    result = scaffold_web.build({"name": "barepack"}, packs_root)

    steps = " ".join(result["next_steps"])
    assert "lead.md" in steps          # la description manque
    assert "schema.ttl" in steps       # l'ontologie est générique
    assert "sources.yaml" in steps     # rien à apprendre
    assert "--validate" in steps


def test_a_measured_digest_removes_one_step(packs_root):
    # Les noms ne contiennent pas « digest » : la dernière étape cite le chemin
    # du pack, et un nom trop bavard ferait passer le test pour la mauvaise raison.
    with_digest = scaffold_web.build(
        {"name": "packa", "container": {"registry": "oras://e.org/i.sif", "digest": "sha256:a"}},
        packs_root,
    )
    without = scaffold_web.build(
        {"name": "packb", "container": {"registry": "oras://e.org/i.sif"}},
        packs_root,
    )

    assert not any("digest" in s for s in with_digest["next_steps"])
    assert any("digest" in s for s in without["next_steps"])


def test_a_pack_whose_memory_failed_is_not_left_behind(packs_root):
    """Il paraîtrait prêt et ne saurait rien — pire qu'une erreur franche."""
    with pytest.raises(FileNotFoundError):
        scaffold_web.build(
            {"name": "halfmade", "memory": {"db": "/nowhere/at/all.db"}},
            packs_root,
        )

    assert not (packs_root / "halfmade").exists()


def test_adopted_memory_lands_in_the_pack(packs_root, tmp_path):
    db = tmp_path / "existing.db"
    db.write_bytes(b"SQLite format 3\x00")

    result = scaffold_web.build({"name": "adopter", "memory": {"db": str(db)}}, packs_root)

    assert result["adopted"]["db"].endswith("memory/adopter.db")
    # La mémoire est là : plus besoin de dire « lance learn.sh ».
    assert not any("learn.sh" in s for s in result["next_steps"])


def test_the_page_carries_its_own_style(packs_root):
    """Autonome par construction : pas de CDN, pas de bundle, pas de build."""
    assert "<style>" in scaffold_web.PAGE
    assert "http://" not in scaffold_web.PAGE.split("<script>")[0].replace("http://127.0.0.1", "")
    assert "src=" not in scaffold_web.PAGE


def test_binds_to_the_loopback_only():
    # Sur le littéral de liaison, pas sur l'absence du mot ailleurs : le
    # commentaire qui explique le choix contient lui-même l'adresse à éviter.
    source = Path(scaffold_web.__file__).read_text(encoding="utf-8")
    assert 'ThreadingHTTPServer(("127.0.0.1", port)' in source


def test_the_form_can_send_its_own_output_folder(packs_root, tmp_path):
    """Le dossier de sortie du formulaire l'emporte sur celui du lancement."""
    chosen = tmp_path / "ailleurs"

    result = scaffold_web.build({"name": "moved", "root": str(chosen)}, packs_root)

    assert result["path"] == str(chosen.resolve() / "moved")
    assert not (packs_root / "moved").exists()
