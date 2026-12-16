"""Step 5 of thin-server.md: terminals and web sidecars, through the relay.

A real thin server, a real daemon, and a browser that only ever reaches the
server. First the tunnel itself, against a tiny app; then the whole path, with
the platform's own app in role=daemon carrying each socket on to a stand-in
gateway — which records what it was told, so the test can check who the daemon
vouched for and that the browser's token never got that far.
"""

from __future__ import annotations

import asyncio
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import uvicorn
import websockets
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import JSONResponse
from jose import jwt

pytest.importorskip("exanum_daemon")

from exanum_daemon.app import Served  # noqa: E402
from exanum_daemon.client import Daemon  # noqa: E402

from platform_backend.core.auth import get_auth_backend  # noqa: E402
from platform_backend.core.config import get_settings  # noqa: E402
from platform_backend.runner.sessions import _pty_url  # noqa: E402

from .test_thin_server import stack  # noqa: E402,F401  (the fixture)


def _token(user: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user, "aud": "bigdft-platform-dev", "name": user,
                       "iat": int(now.timestamp()),
                       "exp": int((now + timedelta(hours=1)).timestamp())},
                      get_settings().mock_secret, algorithm="HS256")


def _serve(app) -> tuple[str, uvicorn.Server, threading.Thread]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return f"127.0.0.1:{port}", srv, thread


async def _with_daemon(address: str, app, body):
    """Run *body()* while a daemon serving devuser, answering from *app*, is connected."""
    token = get_auth_backend().issue_dev_token(get_settings().keycloak_daemon_client_id)

    async def token_source() -> str:
        return token

    daemon = Daemon(f"http://{address}", token_source, lambda owner: Served(asgi=app),
                    installation="test-installation")
    running = asyncio.create_task(daemon.run_forever())
    try:
        await asyncio.wait_for(daemon.connected.wait(), 10)
        return await body()
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


# ── The tunnel ───────────────────────────────────────────────────────────────


def _echo_app(record: dict) -> FastAPI:
    app = FastAPI()

    @app.websocket("/pty/{session}")
    async def pty(socket: WebSocket, session: str):
        record.setdefault("queries", []).append(socket.url.query)
        record["headers"] = record.get("headers") or dict(socket.headers)
        await socket.accept(subprotocol=(socket.scope["subprotocols"] or [None])[0])
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                record["browser_closed"] = True
                return
            if message.get("text") == "bye":
                await socket.close(code=4001, reason="asked to")
                return
            if message.get("text") is not None:
                await socket.send_text(f"{session}: {message['text']}")
            else:
                await socket.send_bytes(message["bytes"][::-1])

    @app.get("/web/s1/jupyterlab/")
    async def web_home(request: Request):
        return {"query": request.url.query}

    @app.websocket("/web/s1/jupyterlab/api/kernels/k/channels")
    async def kernel(socket: WebSocket):
        await socket.accept()
        await socket.send_text("kernel ready")
        await socket.close()

    return app


@pytest.mark.asyncio
async def test_a_terminal_socket_goes_through_both_ways(stack):
    address, _ = stack
    record: dict = {}
    token = get_auth_backend().issue_dev_token()

    async def body():
        async with websockets.connect(
            f"ws://{address}/pty/s1?token={token}&cols=80",
            subprotocols=["v1.test"],
            additional_headers={"X-Exanum-User": "alice", "Origin": "http://page"},
        ) as ws:
            assert ws.subprotocol == "v1.test"
            await ws.send("ls")
            assert await ws.recv() == "s1: ls"
            await ws.send(b"\x01\x02")
            assert await ws.recv() == b"\x02\x01"
        await asyncio.sleep(0.3)                # the close travels to the app

        async with websockets.connect(f"ws://{address}/pty/s1?token={token}") as ws:
            await ws.send("bye")
            with pytest.raises(websockets.ConnectionClosed):
                await ws.recv()
            return ws.close_code, ws.close_reason

    code, reason = await _with_daemon(address, _echo_app(record), body)
    assert (code, reason) == (4001, "asked to")           # the app's close reaches the browser
    assert record["browser_closed"]                       # and the browser's reaches the app
    assert record["queries"] == ["cols=80", ""]           # the token stopped at the server
    assert "x-exanum-user" not in record["headers"]       # so did a forged identity
    assert record["headers"]["origin"] == "http://page"


@pytest.mark.asyncio
async def test_a_socket_needs_a_user_and_reaches_only_that_user_s_daemon(stack):
    address, _ = stack
    record: dict = {}

    async def body():
        outcomes = []
        for url in (f"ws://{address}/pty/s1",                          # no token
                    f"ws://{address}/pty/s1?token=forged",             # a bad one
                    f"ws://{address}/pty/s1?token={_token('alice')}"):  # alice: no daemon
            try:
                async with websockets.connect(url) as ws:
                    await ws.recv()
                outcomes.append("opened")
            except (websockets.InvalidStatus, websockets.ConnectionClosed):
                outcomes.append("refused")
        return outcomes

    assert await _with_daemon(address, _echo_app(record), body) == ["refused"] * 3
    assert "queries" not in record                        # devuser's daemon saw none of them


@pytest.mark.asyncio
async def test_a_web_sidecar_trades_its_query_token_for_the_cookie(stack):
    address, _ = stack
    token = get_auth_backend().issue_dev_token()

    async def body():
        async with httpx.AsyncClient(base_url=f"http://{address}") as iframe:
            first = await iframe.get(f"/web/s1/jupyterlab/?bigdft_token={token}&x=1")
            cookie = first.cookies.get("bigdft_panel_token")
            page = await iframe.get("/web/s1/jupyterlab/?x=1",
                                    cookies={"bigdft_panel_token": cookie or ""})
        async with websockets.connect(
            f"ws://{address}/web/s1/jupyterlab/api/kernels/k/channels",
            additional_headers={"Cookie": f"bigdft_panel_token={cookie}"},
        ) as ws:
            kernel = await ws.recv()
        return first, cookie, page, kernel

    first, cookie, page, kernel = await _with_daemon(address, _echo_app({}), body)
    assert first.status_code == 302
    assert first.headers["location"] == "./?x=1"          # relative: any prefix survives
    assert cookie == token
    assert page.status_code == 200 and page.json() == {"query": "x=1"}
    assert kernel == "kernel ready"


# ── The whole path: the platform's app, on to a gateway ──────────────────────


SECRET = "s3cret-shared-with-the-gateway"


def _gateway(seen: list) -> FastAPI:
    """Stands in for gateway-node: records what reached it, and who vouched."""
    app = FastAPI()

    def note(kind: str, path: str, query: str, headers) -> None:
        seen.append({"kind": kind, "path": path, "query": query,
                     "user": headers.get("x-exanum-user"),
                     "secret": headers.get("x-exanum-local-secret"),
                     "cookie": headers.get("cookie")})

    @app.websocket("/pty/{rest:path}")
    async def pty(socket: WebSocket, rest: str):
        note("pty", socket.url.path, socket.url.query, socket.headers)
        await socket.accept()
        await socket.send_text(f"$ shell for {socket.headers.get('x-exanum-user')}")
        text = await socket.receive_text()
        await socket.send_text(f"ran {text}")
        await socket.close(code=1000)

    @app.api_route("/web/{rest:path}", methods=["GET", "POST"])
    async def web(request: Request, rest: str):
        note("web", request.url.path, request.url.query, request.headers)
        response = JSONResponse({"path": request.url.path, "body": (await request.body()).decode()})
        response.set_cookie("_xsrf", "a")
        response.set_cookie("username", "b")
        return response

    @app.websocket("/web/{rest:path}")
    async def web_socket(socket: WebSocket, rest: str):
        note("web-ws", socket.url.path, socket.url.query, socket.headers)
        await socket.accept(subprotocol=(socket.scope["subprotocols"] or [None])[0])
        await socket.send_bytes(b"\x00kernel")
        await socket.close()

    return app


@pytest.mark.asyncio
async def test_terminals_and_web_sidecars_reach_the_local_gateway_as_the_owner(stack, monkeypatch):
    address, daemon_app = stack
    seen: list = []
    gw_address, gw, gw_thread = _serve(_gateway(seen))
    monkeypatch.setenv("PLATFORM_GATEWAY_NODE_URL", f"http://{gw_address}")
    monkeypatch.setenv("PLATFORM_GATEWAY_LOCAL_SECRET", SECRET)
    token = get_auth_backend().issue_dev_token()

    async def body():
        async with websockets.connect(
            f"ws://{address}/pty/s1/qe?token={token}",
            additional_headers={"X-Exanum-User": "alice"},
        ) as ws:
            banner = await ws.recv()
            await ws.send("ls")
            ran = await ws.recv()
        async with httpx.AsyncClient(base_url=f"http://{address}",
                                     cookies={"bigdft_panel_token": token}) as iframe:
            page = await iframe.post("/web/s1/jupyterlab/api/contents?type=file",
                                     content=b"{}", headers={"X-Exanum-User": "alice",
                                                             "X-Exanum-Local-Secret": "guess"})
        async with websockets.connect(
            f"ws://{address}/web/s1/jupyterlab/api/kernels/k/channels?session_id=x",
            subprotocols=["v1.kernel.websocket.jupyter.org"],
            additional_headers={"Cookie": f"bigdft_panel_token={token}"},
        ) as ws:
            kernel = await ws.recv()
            protocol = ws.subprotocol
        return banner, ran, page, kernel, protocol

    try:
        banner, ran, page, kernel, protocol = await _with_daemon(address, daemon_app, body)
    finally:
        gw.should_exit = True
        gw_thread.join(timeout=5)

    assert banner == "$ shell for devuser" and ran == "ran ls"
    assert page.status_code == 200, page.text
    assert page.json() == {"path": "/web/s1/jupyterlab/api/contents", "body": "{}"}
    assert sorted(page.headers.get_list("set-cookie"))[0].startswith("_xsrf=a")
    assert len(page.headers.get_list("set-cookie")) == 2  # repeated headers kept
    assert kernel == b"\x00kernel" and protocol == "v1.kernel.websocket.jupyter.org"

    assert [s["kind"] for s in seen] == ["pty", "web", "web-ws"]
    assert seen[0]["path"] == "/pty/s1/qe"
    for s in seen:
        # The daemon vouched for its owner, whatever the browser claimed, and the
        # browser's own credentials stopped at the server.
        assert (s["user"], s["secret"]) == ("devuser", SECRET)
        assert "token" not in s["query"] and token not in (s["cookie"] or "")
    assert seen[2]["query"] == "session_id=x"


@pytest.mark.asyncio
async def test_without_the_shared_secret_the_daemon_opens_nothing(stack, monkeypatch):
    address, daemon_app = stack
    monkeypatch.delenv("PLATFORM_GATEWAY_LOCAL_SECRET", raising=False)
    token = get_auth_backend().issue_dev_token()

    async def body():
        refused = None
        try:
            async with websockets.connect(f"ws://{address}/pty/s1?token={token}") as ws:
                await ws.recv()
        except (websockets.InvalidStatus, websockets.ConnectionClosed) as exc:
            refused = exc
        async with httpx.AsyncClient(base_url=f"http://{address}",
                                     cookies={"bigdft_panel_token": token}) as iframe:
            page = await iframe.get("/web/s1/jupyterlab/")
        return refused, page

    refused, page = await _with_daemon(address, daemon_app, body)
    assert refused is not None
    assert page.status_code == 503 and "PLATFORM_GATEWAY_LOCAL_SECRET" in page.text


def test_a_daemon_gives_terminals_an_address_on_the_page_s_origin(monkeypatch):
    monkeypatch.setenv("PLATFORM_ROLE", "daemon")
    assert _pty_url(get_settings(), "s1") == "/api/pty/s1"
    assert _pty_url(get_settings(), "s1", "qe") == "/api/pty/s1/qe"
    monkeypatch.setenv("PLATFORM_ROLE", "single")
    assert _pty_url(get_settings(), "s1").startswith("ws://")
