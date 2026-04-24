from __future__ import annotations

from pathlib import Path

from docker_ctrl.sidecars import (
    SidecarSpec,
    _load_catalog,
    _substitute_placeholders,
)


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


def test_spec_default_capability_is_terminal(tmp_path: Path) -> None:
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
    caps = catalog[0].capabilities
    assert caps.terminal is not None
    assert caps.web is None
    assert caps.native is None
    assert caps.as_list() == ["terminal"]


def test_spec_web_capability_parsing(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text(
        """
sidecars:
  - name: jl
    display_name: "JupyterLab"
    image: jupyter/scipy-notebook:latest
    user_mode: image
    capabilities:
      web:
        port: 8888
        command_template:
          - start-notebook.py
          - --ServerApp.base_url=/web/{session_id}/{sidecar_name}/
"""
    )
    catalog = _load_catalog(p)
    s = catalog[0]
    assert s.capabilities.web is not None
    assert s.capabilities.web.port == 8888
    assert s.capabilities.web.command_template is not None
    assert len(s.capabilities.web.command_template) == 2
    assert s.capabilities.terminal is None
    assert s.capabilities.as_list() == ["web"]


def test_spec_native_capability_parsing(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text(
        """
sidecars:
  - name: gui
    display_name: "Native GUI"
    image: debian:12
    user_mode: image
    capabilities:
      native:
        command: ["/usr/bin/xeyes"]
        ipc_host: true
        net_host: false
"""
    )
    catalog = _load_catalog(p)
    s = catalog[0]
    assert s.capabilities.native is not None
    assert s.capabilities.native.command == ["/usr/bin/xeyes"]
    assert s.capabilities.native.ipc_host is True
    assert s.capabilities.native.net_host is False
    # Defaults for omitted field.
    assert s.capabilities.native.x11_socket is True


def test_spec_multiple_capabilities(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text(
        """
sidecars:
  - name: multi
    display_name: "Multi"
    image: foo:latest
    capabilities:
      terminal: {}
      web:
        port: 8080
"""
    )
    catalog = _load_catalog(p)
    s = catalog[0]
    assert s.capabilities.as_list() == ["terminal", "web"]


def test_substitute_placeholders_basic() -> None:
    out = _substitute_placeholders(
        "--base=/web/{session_id}/{sidecar_name}/",
        session_id="S1",
        sidecar_name="jl",
        user_id="U1",
    )
    assert out == "--base=/web/S1/jl/"


def test_substitute_placeholders_preserves_json_braces() -> None:
    # Non-placeholder braces (JSON) must pass through unchanged.
    arg = '--tornado={"headers":{"CSP":"frame-ancestors *"}}'
    out = _substitute_placeholders(
        arg, session_id="S", sidecar_name="N", user_id="U"
    )
    assert out == arg


def test_shipped_catalog_has_jupyterlab() -> None:
    pkg_root = Path(__file__).resolve().parent.parent
    catalog = _load_catalog(pkg_root / "sidecars.yaml")
    jup = next((s for s in catalog if s.name == "jupyterlab"), None)
    assert jup is not None
    assert jup.capabilities.web is not None
    assert jup.capabilities.web.port == 8888
    assert any(
        "base_url=/web/{session_id}/{sidecar_name}/" in a
        for a in (jup.capabilities.web.command_template or [])
    )


def test_spec_default_runtime_is_docker(tmp_path: Path) -> None:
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
    assert catalog[0].runtime == "docker"
    assert catalog[0].sif_sha256 is None


def test_spec_apptainer_parsing(tmp_path: Path) -> None:
    p = tmp_path / "c.yaml"
    p.write_text(
        """
sidecars:
  - name: qe-test
    display_name: "QE Apptainer"
    runtime: apptainer
    image: oras://registry.example/org/qe.sif:latest
    description: "desc"
    sif_sha256: "deadbeef"
"""
    )
    catalog = _load_catalog(p)
    s = catalog[0]
    assert s.runtime == "apptainer"
    assert s.image.startswith("oras://")
    assert s.sif_sha256 == "deadbeef"
    assert s.command is None


def test_shipped_catalog_has_qe_apptainer() -> None:
    pkg_root = Path(__file__).resolve().parent.parent
    catalog = _load_catalog(pkg_root / "sidecars.yaml")
    qe = next((s for s in catalog if s.name == "qe"), None)
    assert qe is not None
    assert qe.runtime == "apptainer"
    assert qe.image.startswith("oras://")
    assert "diamond" in qe.image.lower()
    # Apptainer entries are terminal-only today.
    assert qe.capabilities.as_list() == ["terminal"]
