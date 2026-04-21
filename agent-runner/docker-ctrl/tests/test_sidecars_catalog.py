from __future__ import annotations

from pathlib import Path

from docker_ctrl.sidecars import _load_catalog, SidecarSpec


def test_load_catalog_default() -> None:
    # Loads the shipped sidecars.yaml next to the package root.
    pkg_root = Path(__file__).resolve().parent.parent
    catalog = _load_catalog(pkg_root / "sidecars.yaml")
    assert len(catalog) > 0
    names = {s.name for s in catalog}
    # Known demo sidecars.
    assert "alpine" in names
    assert "python" in names


def test_load_catalog_missing_returns_empty(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.yaml"
    catalog = _load_catalog(missing)
    assert catalog == []


def test_spec_parsing(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text(
        """
sidecars:
  - name: demo
    display_name: "Demo"
    image: busybox:latest
    user_mode: host
    command: ["sh"]
"""
    )
    catalog = _load_catalog(p)
    assert len(catalog) == 1
    s = catalog[0]
    assert isinstance(s, SidecarSpec)
    assert s.name == "demo"
    assert s.user_mode == "host"
    assert s.command == ["sh"]


def test_spec_default_user_mode(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text(
        """
sidecars:
  - name: demo
    display_name: "Demo"
    image: busybox:latest
"""
    )
    catalog = _load_catalog(p)
    assert catalog[0].user_mode == "host"
