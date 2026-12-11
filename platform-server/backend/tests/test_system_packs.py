"""The platform's own packs: kept apart from the packs root, mounted into it."""
from __future__ import annotations

import os
from pathlib import Path

from platform_backend.packs import system_packs
from platform_backend.core.config import Settings

REPO_SYSTEM_PACKS = Path(__file__).resolve().parents[3] / "system_packs"


def _settings(tmp_path: Path) -> Settings:
    return Settings(packs_root=tmp_path / "packs", system_packs_root=REPO_SYSTEM_PACKS,
                    methods_root=tmp_path / "library")


def test_the_system_packs_are_mounted_as_links(tmp_path) -> None:
    settings = _settings(tmp_path)

    mounted = system_packs.mount(settings)

    assert mounted == ["conversation", "methods"]
    for name in mounted:
        link = settings.packs_root / name
        assert link.is_symlink(), "a link, never a copy"
        assert link.resolve() == REPO_SYSTEM_PACKS / name


def test_mounting_twice_changes_nothing(tmp_path) -> None:
    settings = _settings(tmp_path)
    system_packs.mount(settings)

    assert system_packs.mount(settings) == ["conversation", "methods"]


def test_a_stale_link_is_replaced(tmp_path) -> None:
    settings = _settings(tmp_path)
    settings.packs_root.mkdir()
    elsewhere = tmp_path / "old-checkout" / "conversation"
    elsewhere.mkdir(parents=True)
    (settings.packs_root / "conversation").symlink_to(elsewhere)

    system_packs.mount(settings)

    assert (settings.packs_root / "conversation").resolve() == REPO_SYSTEM_PACKS / "conversation"


def test_a_real_directory_of_the_same_name_is_left_alone(tmp_path) -> None:
    """Somebody's pack: deleting it to make room is not the mount's call."""
    settings = _settings(tmp_path)
    theirs = settings.packs_root / "methods"
    theirs.mkdir(parents=True)
    (theirs / "config.yaml").write_text("agents: {}\n")

    mounted = system_packs.mount(settings)

    assert "methods" not in mounted
    assert not theirs.is_symlink() and (theirs / "config.yaml").exists()


def test_the_method_roots_are_exported_by_the_host(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("METHODS_ROOT", raising=False)
    monkeypatch.delenv("METHODS_PACKS_ROOT", raising=False)
    settings = _settings(tmp_path)

    system_packs.export_roots(settings)

    assert os.environ["METHODS_ROOT"] == str((tmp_path / "library").resolve())
    assert os.environ["METHODS_PACKS_ROOT"] == str((tmp_path / "packs").resolve())
