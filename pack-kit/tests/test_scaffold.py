"""Le constructeur de pack : ce qu'il écrit, et ce qu'il refuse d'écrire.

Ce qui est vérifié ici, c'est le contrat que les autres modules supposent —
`registry.list_installed` doit voir le pack, `containers.container_for` doit
retrouver son image, `agent-slapsci --validate` doit accepter les deux configs.
Le rendu des modèles n'est testé qu'à travers ces conséquences : un test qui
comparerait le YAML produit à une chaîne attendue casserait à chaque virgule
ajoutée dans un commentaire, ce qui est précisément ce qu'on veut pouvoir faire
librement.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from pack_kit import containers, registry, scaffold
from pack_kit.scaffold import Container, PackSpec, Source

REPO_TEMPLATE = Path(__file__).resolve().parents[2] / "packs" / scaffold.TEMPLATE_DIR_NAME


@pytest.fixture
def packs_root(tmp_path):
    """Une racine de packs jetable, avec les VRAIS modèles du dépôt.

    Pas des modèles de test : ce sont eux qui portent les commentaires que le
    pack généré hérite, et un doublon de test dériverait sans que rien ne le
    dise.
    """
    root = tmp_path / "packs"
    root.mkdir()
    shutil.copytree(REPO_TEMPLATE, root / scaffold.TEMPLATE_DIR_NAME)
    return root


def test_writes_the_ten_files(packs_root):
    pack_dir = scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)

    written = {p.relative_to(pack_dir).as_posix() for p in pack_dir.rglob("*") if p.is_file() or p.is_symlink()}
    assert written == {
        "config.yaml",
        "config_admin.yaml",
        "sources.yaml",
        "README.md",
        ".gitignore",
        "learn.sh",
        "serve.sh",
        "ontology/schema.ttl",
        "prompts/lead.md",
        "prompts/curator.md",
    }
    # memory/ doit exister avant qu'always-on-memory n'ouvre sa base.
    assert (pack_dir / "memory").is_dir()
    assert (pack_dir / "sandbox").is_dir()


@pytest.mark.parametrize("script", ["learn.sh", "serve.sh"])
def test_scripts_are_relative_symlinks(packs_root, script):
    """Des liens, jamais des copies — et les DEUX. Un pack qui n'emportait que
    learn.sh laissait son mainteneur ingérer sans jamais voir ce qui était
    entré : serve.sh est la seule fenêtre sur le graphe."""
    pack_dir = scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)
    link = pack_dir / script

    assert link.is_symlink()
    assert not Path(link.readlink()).is_absolute()
    assert link.resolve().is_file()          # la cible existe bel et bien


def test_no_placeholder_survives(packs_root):
    """Un `{{slug}}` oublié partirait dans un prompt, et le modèle le lirait
    comme du texte sans rien en dire."""
    pack_dir = scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)

    for path in pack_dir.rglob("*"):
        if path.is_file() and not path.is_symlink():
            assert "{{" not in path.read_text(encoding="utf-8"), path


def test_registry_sees_it_with_its_description(packs_root):
    """La description vient du premier paragraphe du prompt, une seule fois."""
    scaffold.create_pack(
        PackSpec(slug="demo_pack", description="Knows one thing, and says when to call it."),
        root=packs_root,
    )

    pack = registry.find_installed("demo_pack", packs_root)
    assert pack is not None
    assert pack.description == "Knows one thing, and says when to call it."
    # Surface utilisateur : aucun groupe qui sort du bac à sable.
    assert pack.refusal() is None


def test_aliases_reach_the_registry(packs_root):
    scaffold.create_pack(PackSpec(slug="demo_pack", aliases=("dp", "demo")), root=packs_root)

    pack = registry.find_installed("dp", packs_root)
    assert pack is not None and pack.name == "demo_pack"


def test_container_block_becomes_a_spec(packs_root):
    scaffold.create_pack(
        PackSpec(
            slug="withctr",
            container=Container(
                registry="oras://example.org/reg/qe.sif",
                digest="sha256:abc123",
                code_version="7.5",
            ),
        ),
        root=packs_root,
    )

    pack = registry.find_installed("withctr", packs_root)
    spec = containers.container_for(pack)
    assert spec is not None
    assert spec.runtime == "apptainer"          # déduit du schéma oras://
    assert spec.image == "oras://example.org/reg/qe.sif:latest"
    assert spec.sif_sha256 == "abc123"          # vérifié au tirage


def test_no_container_is_not_a_lack(packs_root):
    """hpc_infrastructure renseigne sur des machines qu'il ne fait pas tourner."""
    scaffold.create_pack(PackSpec(slug="informer"), root=packs_root)

    pack = registry.find_installed("informer", packs_root)
    assert containers.container_for(pack) is None


def test_sources_are_declared_as_yaml(packs_root):
    scaffold.create_pack(
        PackSpec(
            slug="demo_pack",
            sources=(
                Source(id="doc", url="https://example.org/doc", mode="site",
                       about="The documentation index.", learn="Keep commands verbatim."),
            ),
        ),
        root=packs_root,
    )

    declared = yaml.safe_load((packs_root / "demo_pack" / "sources.yaml").read_text())
    assert declared["sources"] == [
        {
            "id": "doc",
            "url": "https://example.org/doc",
            "mode": "site",
            "about": "The documentation index.",
            "learn": "Keep commands verbatim.\n",
        }
    ]


def test_triplet_mode_is_the_same_in_both_configs(packs_root):
    """Deux modes dans un même pack donneraient au graphe deux formes
    incompatibles — l'une écrite par learn.sh, l'autre par le curateur."""
    scaffold.create_pack(PackSpec(slug="demo_pack", triplet_mode="binary"), root=packs_root)

    def mode_of(name):
        config = yaml.safe_load((packs_root / "demo_pack" / name).read_text())
        agent = next(iter(config["agents"].values()))
        return agent["tools"]["native"][0]["env"]["MEMORY_TRIPLET_MODE"]

    assert mode_of("config.yaml") == "binary"
    assert mode_of("config_admin.yaml") == "binary"


def test_user_surface_cannot_write_to_memory(packs_root):
    """config.yaml n'expose que la lecture ; l'ingestion est dans config_admin."""
    scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)

    user = yaml.safe_load((packs_root / "demo_pack" / "config.yaml").read_text())
    agent = next(iter(user["agents"].values()))
    assert agent["tools"]["native"][0]["functions"] == ["query_memory"]
    assert "web" not in agent["tools"]["builtin"]

    admin = yaml.safe_load((packs_root / "demo_pack" / "config_admin.yaml").read_text())
    curator = next(iter(admin["agents"].values()))
    assert "web" in curator["tools"]["builtin"]
    assert "add_text" in curator["tools"]["native"][0]["functions"]


@pytest.mark.parametrize(
    "bad",
    ["", "A", "Demo", "demo-pack", "1demo", "../escape", "demo pack", "d" * 41],
)
def test_refuses_names_that_cannot_be_all_three(packs_root, bad):
    with pytest.raises(scaffold.InvalidPackName):
        scaffold.create_pack(PackSpec(slug=bad), root=packs_root)


def test_never_overwrites(packs_root):
    scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)
    with pytest.raises(scaffold.PackExists):
        scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)


def test_writes_outside_the_repo_using_the_installed_templates(tmp_path):
    """Fabriquer ailleurs que dans packs/ : les modèles se trouvent quand même.

    Sans cette reprise, choisir un dossier de sortie échouait sur des modèles
    absents — un faux problème, puisqu'ils sont toujours au même endroit dans
    l'installation.
    """
    elsewhere = tmp_path / "un" / "autre" / "endroit"

    pack_dir = scaffold.create_pack(PackSpec(slug="demo_pack"), root=elsewhere)

    assert pack_dir == elsewhere.resolve() / "demo_pack"
    assert (pack_dir / "config.yaml").exists()
    assert (pack_dir / "ontology" / "schema.ttl").exists()


def test_local_templates_win_over_the_installed_ones(packs_root):
    """Un dépôt de packs peut vouloir les siens : c'est la seule façon de les
    adapter, et ils ne serviraient à rien s'ils étaient ignorés."""
    marker = "# CE DÉPÔT A SES PROPRES MODÈLES\n"
    local = packs_root / scaffold.TEMPLATE_DIR_NAME / "config.yaml.tmpl"
    local.write_text(marker + local.read_text(encoding="utf-8"), encoding="utf-8")

    pack_dir = scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)

    assert (pack_dir / "config.yaml").read_text(encoding="utf-8").startswith(marker)


def test_refuses_when_no_template_exists_anywhere(tmp_path, monkeypatch):
    monkeypatch.setattr(scaffold, "REPO_TEMPLATE_DIR", tmp_path / "nulle_part")
    with pytest.raises(scaffold.TemplateMissing):
        scaffold.create_pack(PackSpec(slug="demo_pack"), root=tmp_path / "packs")


def test_leaves_nothing_behind_when_it_fails(packs_root, monkeypatch):
    """Un pack à moitié écrit serait vu par list_installed : sans prompt, donc
    sans description, donc invisible à l'agent de tête pour une raison qu'aucun
    message n'expliquerait."""
    real = scaffold._render

    def explode(template_path, target, values):
        if target.name == "curator.md":
            raise OSError("disque plein")
        return real(template_path, target, values)

    monkeypatch.setattr(scaffold, "_render", explode)

    with pytest.raises(OSError):
        scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)

    assert not (packs_root / "demo_pack").exists()
    assert list(packs_root.glob(".*partial")) == []


def test_adopt_memory_copies_rather_than_references(packs_root, tmp_path):
    """Un pack qui pointerait vers un fichier resté ailleurs casserait au premier
    rangement de disque."""
    pack_dir = scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)
    db = tmp_path / "elsewhere.db"
    db.write_bytes(b"SQLite format 3\x00")
    ttl = tmp_path / "elsewhere.ttl"
    ttl.write_text("# a schema\n")

    written = scaffold.adopt_memory(pack_dir, db_path=db, ontology_path=ttl)

    assert Path(written["db"]) == pack_dir / "memory" / "demo_pack.db"
    assert (pack_dir / "memory" / "demo_pack.db").read_bytes() == b"SQLite format 3\x00"
    assert (pack_dir / "ontology" / "schema.ttl").read_text() == "# a schema\n"
    db.unlink()  # la source disparaît : le pack tient toujours
    assert (pack_dir / "memory" / "demo_pack.db").exists()


def test_adopt_memory_says_what_is_missing(packs_root):
    pack_dir = scaffold.create_pack(PackSpec(slug="demo_pack"), root=packs_root)
    with pytest.raises(FileNotFoundError):
        scaffold.adopt_memory(pack_dir, db_path="/nowhere/at/all.db")


def test_spec_from_dict_ignores_what_it_does_not_know(packs_root):
    """Le formulaire peut gagner un champ avant que ce module ne le sache."""
    spec = scaffold.spec_from_dict(
        {
            "name": "demo_pack",
            "aliases": ["dp", " "],
            "container": {"registry": "oras://example.org/i.sif"},
            "sources": [{"url": "https://example.org"}, {"url": "   "}],
            "champ_du_futur": True,
        }
    )

    assert spec.slug == "demo_pack"
    assert spec.aliases == ("dp",)          # le vide est écarté
    assert spec.container.tag == "latest"
    assert len(spec.sources) == 1           # la source sans URL aussi


# ── Containers a pack's memory knows about ───────────────────────────────
#
# The reader that turns a catalogue pack's graph into a list of installable
# images, without an LLM. Tested on a hand-built store rather than on
# diamond_catalog's: a test that depended on a scraped memory would fail the day
# somebody re-ingests, for reasons that have nothing to do with this code.

def _store_with(triplets, db_path):
    import sqlite3

    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE triplets (subject_label TEXT, predicate TEXT, object_label TEXT)"
    )
    conn.executemany("INSERT INTO triplets VALUES (?,?,?)", triplets)
    conn.commit()
    conn.close()


def test_image_key_ignores_the_scheme_colon():
    """`image.split(":")[0]` is the obvious version, and it makes every oras://
    reference collapse to the single key "oras" — so every image compares equal
    to every other. Measured on the real page: every row claimed to be already
    installed as the same pack."""
    from pack_kit.known_containers import image_key

    assert image_key("oras://reg.example.org/x/lammps.sif:latest") == "oras://reg.example.org/x/lammps.sif"
    assert image_key("oras://reg.example.org/x/lammps.sif") == "oras://reg.example.org/x/lammps.sif"
    assert image_key("docker.io/library/python:3.12") == "docker.io/library/python"


def test_reads_images_from_the_graph(packs_root):
    from pack_kit.known_containers import known_containers

    pack_dir = scaffold.create_pack(PackSpec(slug="cat_pack"), root=packs_root)
    _store_with(
        [
            # The direction the extractor picks varies from page to page; both
            # were observed in the same store.
            ("apptainer pull lammps.sif oras://reg.org/p/lammps.sif:latest", "documentedIn", "LAMMPS"),
            ("CP2K | DIAMOND", "documentedIn", "apptainer pull cp2k.sif oras://reg.org/p/cp2k.sif:latest"),
        ],
        pack_dir / "memory" / "cat_pack.db",
    )

    found = {c.slug: c for c in known_containers(pack_dir)}
    assert set(found) == {"lammps", "cp2k"}
    assert found["lammps"].image == "oras://reg.org/p/lammps.sif:latest"
    assert found["lammps"].label == "LAMMPS"
    assert found["lammps"].tag == "latest"
    # The page title leaks into the label; stripped here, not in the ontology.
    assert found["cp2k"].label == "CP2K"


def test_a_command_is_never_taken_for_a_name(packs_root):
    """The other side of an edge is often the pull command itself, which would
    make a spectacularly bad pack label."""
    from pack_kit.known_containers import known_containers

    pack_dir = scaffold.create_pack(PackSpec(slug="cat_pack"), root=packs_root)
    _store_with(
        [("oras://reg.org/p/xtb.sif:latest", "documentedIn",
          "apptainer pull xtb.sif oras://reg.org/p/xtb.sif:latest")],
        pack_dir / "memory" / "cat_pack.db",
    )

    (found,) = known_containers(pack_dir)
    assert found.slug == "xtb"
    assert found.label == ""            # nothing usable, and no invention


def test_documentation_examples_are_not_codes(packs_root):
    from pack_kit.known_containers import known_containers

    pack_dir = scaffold.create_pack(PackSpec(slug="cat_pack"), root=packs_root)
    _store_with(
        [("oras://reg.org/p/tutorial.sif:latest", "documentedIn", "Apptainer")],
        pack_dir / "memory" / "cat_pack.db",
    )

    assert known_containers(pack_dir) == []


def test_a_pack_without_a_memory_yet_is_not_an_error(packs_root):
    """Ingestion has not run: that is a state, not a failure to report."""
    from pack_kit.known_containers import known_containers

    pack_dir = scaffold.create_pack(PackSpec(slug="cat_pack"), root=packs_root)
    assert known_containers(pack_dir) == []


# ── Recording a digest that was actually measured ────────────────────────

def test_a_measured_digest_replaces_the_placeholder(packs_root):
    """The template writes "NO MEASURED DIGEST — pull the image, hash the .sif,
    and write it here". This is what turns that comment into the fact."""
    pack_dir = scaffold.create_pack(
        PackSpec(slug="demo_pack", container=Container(registry="oras://reg.org/p/x.sif")),
        root=packs_root,
    )

    assert scaffold.record_measured_digest(pack_dir, "abc123", source="oras://reg.org/p/x.sif")

    text = (pack_dir / "config.yaml").read_text(encoding="utf-8")
    assert 'digest: "sha256:abc123"' in text
    assert "NO MEASURED DIGEST" not in text
    assert "Measured on this machine at pull time" in text
    # And the registry reads it as an identity to verify at the next pull.
    pack = registry.find_installed("demo_pack", packs_root)
    assert containers.container_for(pack).sif_sha256 == "abc123"


def test_the_comments_survive_the_write(packs_root):
    """A yaml.safe_dump round-trip would return a semantically identical file
    with every explanation gone — and those explanations are half of what a
    maintainer receives."""
    pack_dir = scaffold.create_pack(
        PackSpec(slug="demo_pack", container=Container(registry="oras://reg.org/p/x.sif")),
        root=packs_root,
    )
    before = (pack_dir / "config.yaml").read_text(encoding="utf-8")

    scaffold.record_measured_digest(pack_dir, "abc123")

    after = (pack_dir / "config.yaml").read_text(encoding="utf-8")
    for marker in ("READ-ONLY BY CONSTRUCTION", "A pack ships MACHINERY", "MEMORY_TRIPLET_MODE"):
        assert marker in after, marker
    # Only the placeholder block is gone.
    assert len(after.splitlines()) < len(before.splitlines())


def test_a_declared_digest_is_never_overwritten(packs_root):
    """If a measurement disagrees with a declaration, that is a mismatch for the
    puller to report — not a value to quietly correct."""
    pack_dir = scaffold.create_pack(
        PackSpec(
            slug="demo_pack",
            container=Container(registry="oras://reg.org/p/x.sif", digest="sha256:declared"),
        ),
        root=packs_root,
    )

    assert scaffold.record_measured_digest(pack_dir, "measured") is False
    assert 'sha256:declared' in (pack_dir / "config.yaml").read_text(encoding="utf-8")


def test_recording_is_idempotent(packs_root):
    """It runs on every poll of the sidecar list while a pull is in flight."""
    pack_dir = scaffold.create_pack(
        PackSpec(slug="demo_pack", container=Container(registry="oras://reg.org/p/x.sif")),
        root=packs_root,
    )

    assert scaffold.record_measured_digest(pack_dir, "abc123") is True
    assert scaffold.record_measured_digest(pack_dir, "abc123") is False


def test_a_pack_with_no_container_is_left_alone(packs_root):
    pack_dir = scaffold.create_pack(PackSpec(slug="informer"), root=packs_root)
    assert scaffold.record_measured_digest(pack_dir, "abc123") is False
