from platform_backend.config import Settings
from platform_backend.sessions import _sidecar_info, _web_url


def _settings() -> Settings:
    return Settings(
        gateway_node_public_ws="ws://gateway:9000",
        gateway_node_public_http="http://gateway:9000",
    )


def test_web_url_is_relative_with_trailing_slash() -> None:
    # Relative path so the iframe lives on the frontend origin (cookies OK).
    url = _web_url(_settings(), "sess123", "jupyterlab")
    assert url == "/web/sess123/jupyterlab/"


def test_sidecar_info_terminal_has_no_web_proxy() -> None:
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "python",
        "container_name": "bigdft-sidecar-u-sess123-python",
        "image": "python:3.11-slim",
        "status": "running",
        "type": "terminal",
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.type == "terminal"
    assert info.pty_ws_url == "ws://gateway:9000/pty/sess123/python"
    assert info.web_proxy_url is None


def test_sidecar_info_web_has_proxy_url() -> None:
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "jupyterlab",
        "container_name": "bigdft-sidecar-u-sess123-jupyterlab",
        "image": "jupyter/scipy-notebook:latest",
        "status": "running",
        "type": "web",
        "ip_address": "172.17.0.5",
        "web_port": 8888,
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.type == "web"
    assert info.web_proxy_url == "/web/sess123/jupyterlab/"
    # pty_ws_url is still built (harmless placeholder; frontend dispatches on type).
    assert info.pty_ws_url == "ws://gateway:9000/pty/sess123/jupyterlab"


def test_sidecar_info_missing_type_defaults_to_terminal() -> None:
    # Older docker-ctrl deployments may omit the type field.
    entry = {
        "user_id": "u",
        "session_id": "sess123",
        "sidecar_name": "alpine",
        "container_name": "bigdft-sidecar-u-sess123-alpine",
        "image": "alpine:latest",
        "status": "running",
    }
    info = _sidecar_info(_settings(), "sess123", entry)
    assert info.type == "terminal"
    assert info.web_proxy_url is None
