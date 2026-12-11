from platform_backend.core.config import Settings
from platform_backend.runner.sessions import _sidecar_info, _web_url


def _settings() -> Settings:
    return Settings(
        gateway_node_public_ws="ws://gateway:9000",
        gateway_node_public_http="http://gateway:9000",
    )


def test_web_url_is_relative_with_trailing_slash() -> None:
    # Relative path so the iframe lives on the frontend origin (cookies OK).
    url = _web_url(_settings(), "sess123", "jupyterlab")
    assert url == "/web/sess123/jupyterlab/"


def test_sidecar_info_terminal_only() -> None:
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "python",
        "container_name": "bigdft-sidecar-u-sess123-python",
        "image": "python:3.11-slim",
        "status": "running",
        "capabilities": ["terminal"],
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.capabilities == ["terminal"]
    assert info.pty_ws_url == "ws://gateway:9000/pty/sess123/python"
    assert info.web_proxy_url is None


def test_sidecar_info_web_only() -> None:
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "jupyterlab",
        "container_name": "bigdft-sidecar-u-sess123-jupyterlab",
        "image": "jupyter/scipy-notebook:latest",
        "status": "running",
        "capabilities": ["web"],
        "ip_address": "172.17.0.5",
        "web_port": 8888,
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.capabilities == ["web"]
    assert info.web_proxy_url == "/web/sess123/jupyterlab/"
    # No terminal cap → no PTY URL emitted.
    assert info.pty_ws_url is None


def test_sidecar_info_terminal_and_web() -> None:
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "dual",
        "container_name": "bigdft-sidecar-u-sess123-dual",
        "image": "foo:latest",
        "status": "running",
        "capabilities": ["terminal", "web"],
        "web_port": 8080,
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.capabilities == ["terminal", "web"]
    assert info.pty_ws_url == "ws://gateway:9000/pty/sess123/dual"
    assert info.web_proxy_url == "/web/sess123/dual/"


def test_sidecar_info_native_only_has_no_urls() -> None:
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "xeyes",
        "container_name": "bigdft-sidecar-u-sess123-xeyes",
        "image": "alpine:latest",
        "status": "running",
        "capabilities": ["native"],
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.capabilities == ["native"]
    assert info.pty_ws_url is None
    assert info.web_proxy_url is None


def test_sidecar_info_missing_capabilities_defaults_to_terminal() -> None:
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "alpine",
        "container_name": "bigdft-sidecar-u-sess123-alpine",
        "image": "alpine:latest",
        "status": "running",
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.capabilities == ["terminal"]
    assert info.pty_ws_url is not None
    assert info.web_proxy_url is None
