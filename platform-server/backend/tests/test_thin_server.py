"""Step 2 of thin-server.md: today's routes, served by a daemon behind the relay.

A real thin server (role=server, uvicorn on a free port), a real daemon
(exanum_daemon.client.Daemon) running the platform's app in role=daemon, and a
browser (httpx) that only ever talks to the server. The head agent replays a
script (tests/_fake_agent.py): what is tested is the path, not a model.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
import yaml

pytest.importorskip("exanum_daemon")

from exanum_daemon.app import Served  # noqa: E402
from exanum_daemon.client import Daemon  # noqa: E402

from platform_backend.core.auth import get_auth_backend  # noqa: E402
from platform_backend.core.config import get_settings  # noqa: E402
from platform_backend.core.server_config import load_server_config  # noqa: E402
from platform_backend.relay import hub as relay  # noqa: E402

from . import _fake_agent as fake  # noqa: E402


@pytest.fixture
def stack(tmp_path: Path, monkeypatch):
    """(server address, daemon app) — every store of the daemon under tmp_path."""
    cfg = tmp_path / "server_config.yaml"
    cfg.write_text(yaml.safe_dump({"slapsci_server": {"base_url": "http://unused",
                                                      "api_key": "unused",
                                                      "model": "anthropic/claude-test"},
                                   "chat": {"system_prompt": "test"}}))
    for name, value in {
        "SERVER_CONFIG_PATH": cfg, "PROVENANCE_ROOT": tmp_path / "provenance",
        "PREFERENCES_ROOT": tmp_path / "prefs", "WORKSPACE_ROOT": tmp_path / "ws",
        "EXECUTION_ROOT": tmp_path / "execution", "SECRETS_ROOT": tmp_path / "secrets",
        "PACK_CATALOGUES": "[]",
    }.items():
        monkeypatch.setenv(f"PLATFORM_{name}", str(value))
    load_server_config.cache_clear()
    get_auth_backend.cache_clear()
    monkeypatch.setattr(relay, "hub", relay.DaemonHub())

    from platform_backend import main
    from platform_backend.conversation import agent_session

    async def scripted(key, generated):
        return fake.FakeController([fake.text("Bonjour."), fake.turn_ended("Bonjour.")],
                                   session_id=key)

    monkeypatch.setattr(agent_session, "controller_for", scripted)

    # Both apps live in this one process, so the role is set while each is BUILT;
    # at request time the daemon's routes read role=daemon, which is what the
    # daemon process would hold, and the server's forwarding never reads it.
    monkeypatch.setenv("PLATFORM_ROLE", "server")
    monkeypatch.setenv("PLATFORM_ALLOW_MOCK", "1")      # a test server, reachable by nobody
    server_app = main.create_app()
    monkeypatch.setenv("PLATFORM_ROLE", "daemon")
    monkeypatch.setenv("PLATFORM_DAEMON_USER", "devuser")
    daemon_app = main.create_app()

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(server_app, host="127.0.0.1", port=port,
                                        log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    yield f"127.0.0.1:{port}", daemon_app
    srv.should_exit = True
    thread.join(timeout=5)


async def _with_daemon(stack, body):
    """Run *body(browser)* while a daemon serving devuser is connected."""
    address, daemon_app = stack
    token = get_auth_backend().issue_dev_token()            # the page's
    daemon_token = get_auth_backend().issue_dev_token(get_settings().keycloak_daemon_client_id)

    async def token_source() -> str:
        return daemon_token

    daemon = Daemon(f"http://{address}", token_source, lambda owner: Served(asgi=daemon_app),
                    installation="test-installation")
    running = asyncio.create_task(daemon.run_forever())
    try:
        await asyncio.wait_for(daemon.connected.wait(), 10)
        async with httpx.AsyncClient(base_url=f"http://{address}", timeout=20,
                                     headers={"Authorization": f"Bearer {token}"}) as browser:
            return await body(browser)
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


@pytest.mark.asyncio
async def test_a_target_declared_through_the_server_lands_on_the_daemon(stack, tmp_path):
    async def body(browser):
        put = await browser.put("/execution/targets/aqmo", json={
            "name": "aqmo", "ebservice_url": "https://eb.example.org/api/v1",
            "ebuffer_url": "https://buf.example.org/api/v1", "instance": "lab"})
        return put, (await browser.get("/execution/targets")).json()

    put, listed = await _with_daemon(stack, body)
    assert put.status_code == 200, put.text
    assert [t["name"] for t in listed["targets"]] == ["aqmo"]
    assert (tmp_path / "execution" / "devuser" / "targets.json").is_file()


@pytest.mark.asyncio
async def test_the_packs_page_is_answered_by_the_daemon(stack):
    async def body(browser):
        return await browser.get("/packs")

    r = await _with_daemon(stack, body)
    assert r.status_code == 200, r.text
    assert "packs" in r.json()


@pytest.mark.asyncio
async def test_a_chat_turn_streams_through_the_relay(stack, tmp_path):
    async def body(browser):
        events = []
        async with browser.stream("POST", "/chat/stream", json={"message": "salut"}) as r:
            assert r.status_code == 200, await r.aread()
            assert r.headers["content-type"].startswith("text/event-stream")
            async for line in r.aiter_lines():
                if line.startswith("data: "):
                    events.append(json.loads(line[len("data: "):]))
        return events

    events = await _with_daemon(stack, body)
    assert [e["type"] for e in events] == ["meta", "assistant_text", "turn_ended", "done"]
    # The turn's record is written by the daemon, under the daemon's stores.
    assert list((tmp_path / "provenance" / "devuser").glob("*.yaml"))


@pytest.mark.asyncio
async def test_the_server_keeps_identity_and_forwards_the_rest(stack):
    address, _ = stack
    token = get_auth_backend().issue_dev_token()
    async with httpx.AsyncClient(base_url=f"http://{address}") as browser:
        health = (await browser.get("/healthz")).json()
        unauth = await browser.get("/packs")
        no_daemon = await browser.get("/packs", headers={"Authorization": f"Bearer {token}"})
    assert health["role"] == "server"
    assert unauth.status_code == 401
    assert no_daemon.status_code == 503 and no_daemon.json()["error"] == "daemon_not_connected"


@pytest.mark.asyncio
async def test_opening_a_panel_sets_the_cookie_on_the_server(stack):
    """The browser's token stops at the server, so the server sets the cookie the
    panel's iframe will authenticate with — and an iframe request carrying only
    that cookie is carried to the daemon."""
    from fastapi import FastAPI

    tiny = FastAPI()

    @tiny.post("/packs/{pack}/panels/{panel}/open")
    async def open_(pack: str, panel: str) -> dict:
        return {"url": f"/packs/{pack}/panels/{panel}/app/"}

    @tiny.get("/packs/{pack}/panels/{panel}/app/")
    async def app_(pack: str, panel: str) -> dict:
        return {"served": True}

    address, _ = stack

    async def body(browser):
        opened = await browser.post("/packs/qe/panels/memory/open")
        cookie = opened.cookies.get("bigdft_panel_token")
        async with httpx.AsyncClient(base_url=f"http://{address}") as iframe:
            frame = await iframe.get("/packs/qe/panels/memory/app/",
                                     cookies={"bigdft_panel_token": cookie or ""})
        return opened, cookie, frame

    opened, cookie, frame = await _with_daemon((address, tiny), body)
    assert opened.status_code == 200
    assert cookie, "no panel cookie: the iframe could not authenticate"
    assert frame.status_code == 200 and frame.json() == {"served": True}


def test_a_server_refuses_mock_mode_unless_told_it_is_a_development_one(monkeypatch):
    """Mock mode gives a valid token to whoever asks (documentation/security, R12)."""
    from platform_backend import main

    monkeypatch.setenv("PLATFORM_ROLE", "server")
    monkeypatch.setenv("PLATFORM_AUTH_MODE", "mock")
    monkeypatch.delenv("PLATFORM_ALLOW_MOCK", raising=False)
    with pytest.raises(RuntimeError, match="mock auth mode"):
        main.create_app()
    monkeypatch.setenv("PLATFORM_ALLOW_MOCK", "1")
    assert main.create_app() is not None
