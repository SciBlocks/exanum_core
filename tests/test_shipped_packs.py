"""The packs THIS repository ships, read through pack-kit's registry.

Lived in `pack-kit/tests/test_use_pack.py` until pack-kit became its own
repository. It never tested pack-kit: it guards the CONTENT of `packs/` — a
container digest, a version, the description a head agent routes on — and a
library must not need somebody else's pack to pass its own suite. So it moved
with the packs it is about.

What it is really for: the single-file format. Everything asserted below is read
from ONE `config.yaml` plus the lead's prompt, with no `pack.yaml` and no second
source of truth, and this is what fails if that ever drifts back apart.
"""

from pathlib import Path

import pytest

from pack_kit import registry

REPO = Path(__file__).resolve().parents[1]
PACKS_ROOT = REPO / "packs"
SYSTEM_PACKS_ROOT = REPO / "system_packs"

# The packs this repository ships: the platform's own in system_packs/, and two
# still tracked in packs/. The specialist packs (quantum_espresso, pybigdft, …)
# live in a repository of their own; a local copy may sit in packs/, untracked,
# and is tested below only when it does.
SHIPPED = [
    (SYSTEM_PACKS_ROOT, "conversation"),
    (SYSTEM_PACKS_ROOT, "methods"),
    (PACKS_ROOT, "remote_execution"),
    (PACKS_ROOT, "diamond_catalog"),
]


@pytest.mark.parametrize(("root", "name"), SHIPPED)
def test_every_shipped_pack_is_readable(root, name):
    pack = registry.find_installed(name, root)

    assert pack is not None, f"{name} not found under {root}"
    assert pack.name == name
    assert pack.description, "a head agent routes on the description"


@pytest.mark.skipif(
    not (PACKS_ROOT / "quantum_espresso").is_dir(),
    reason="quantum_espresso is not shipped here; a local copy is tested when present",
)
def test_the_shipped_qe_pack_is_readable():
    pack = registry.find_installed("qe", PACKS_ROOT)     # by alias, as a user says it

    assert pack is not None, f"quantum_espresso not found under {PACKS_ROOT}"
    assert pack.name == "quantum_espresso"
    assert pack.version == "0.1.0"
    # Identity is the digest, never the tag.
    assert pack.container_digest.startswith("sha256:f523a1bb")
    assert pack.container.get("tag") == "latest"
    # The description comes from the entry agent's prompt, not from a duplicate.
    assert "pw.x" in pack.description
    # This publisher supplies no LLM, so the user's choice is what will serve it.
    assert pack.provides_llm == {}


def test_the_template_is_reachable_through_the_symlink():
    """`packs/_template` is a symlink into the pack-kit checkout.

    It is not decoration: `scaffold.template_dir` looks under the output root
    FIRST, so this is what makes `create_pack(root=<repo>/packs)` use the
    templates rather than the packaged copy — and what keeps the
    `cp -r packs/_template` of the documentation true. A dangling link here
    would only show up as a pack created from the wrong templates, which is
    invisible until somebody reads the generated comments.
    """
    template = PACKS_ROOT / "_template"
    if not template.exists() and not template.is_symlink():
        pytest.skip("no pack-kit checkout beside this repository: pack-kit uses "
                    "the templates it ships, and dev-install.sh makes no link")

    assert template.is_symlink(), (
        "packs/_template must be a symlink, never a copy — it is not tracked; "
        "scripts/dev-install.sh creates it"
    )
    assert (template / "config.yaml.tmpl").is_file(), (
        f"{template} -> {template.readlink()} does not resolve; the pack-kit "
        f"checkout is expected beside this repository"
    )


def test_no_pack_symlink_dangles():
    """Every pack's learn.sh / serve.sh crosses over into ../pack-kit.

    They were `../../pack-kit/...` while pack-kit sat in this repository. A
    broken one fails at the worst moment — a maintainer typing `./learn.sh`,
    with `bash: ./learn.sh: No such file or directory` naming a script that is
    plainly there.
    """
    dangling = [
        str(path.relative_to(PACKS_ROOT))
        for pack in PACKS_ROOT.iterdir() if pack.is_dir()
        for path in pack.iterdir()
        if path.is_symlink() and not path.exists()
    ]
    assert not dangling, f"dangling symlinks: {dangling}"
