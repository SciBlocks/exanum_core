"""The relay, end to end over real sockets: browser -> server -> daemon -> back.

A real uvicorn serves the relay routes; the daemon is a websockets client
written here against the frames, so these tests hold the server to the
protocol rather than to the daemon's implementation of it.
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import uvicorn
import websockets
from exanum_relay import (Body, Cancel, Chunk, End, Hello, Renew, Renewed, Request, Response,
                          Waiting, decode, encode)
from fastapi import FastAPI
from jose import jwt

from platform_backend.core.auth import get_auth_backend
from platform_backend.core.config import get_settings
from platform_backend.relay import hub as relay


def _token(user: str, *, daemon: bool = False, lifetime: float = 3600) -> str:
    """A browser's token, or with *daemon* one issued to the daemon's client."""
    now = datetime.now(timezone.utc)
    claims = {"sub": user, "aud": "bigdft-platform-dev", "iat": int(now.timestamp()),
              "exp": int((now + timedelta(seconds=lifetime)).timestamp())}
    if daemon:
        claims["azp"] = get_settings().keycloak_daemon_client_id
    return jwt.encode(claims, get_settings().mock_secret, algorithm="HS256")


@pytest.fixture(scope="module")
def server():
    get_auth_backend.cache_clear()
    app = FastAPI()
    app.include_router(relay.router)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not srv.started:
        assert time.monotonic() < deadline, "uvicorn did not start"
        time.sleep(0.05)
    yield f"127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(autouse=True)
def fresh_hub(monkeypatch):
    monkeypatch.setattr(relay, "hub", relay.DaemonHub())


def _browser(server: str, user: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=f"http://{server}", timeout=10,
                             headers={"Authorization": f"Bearer {_token(user)}"})


async def _connect(server: str, user: str, *, installation: str = "install-a",
                   host: str = "laptop", lifetime: float = 3600):
    return await websockets.connect(
        f"ws://{server}/daemon/connect",
        additional_headers={"Authorization": f"Bearer {_token(user, daemon=True, lifetime=lifetime)}",
                            "X-Exanum-Daemon-Id": installation,
                            "X-Exanum-Daemon-Host": host})


async def _dial(server: str, user: str, **kwargs):
    ws = await _connect(server, user, **kwargs)
    hello = decode(await ws.recv())
    assert isinstance(hello, Hello) and hello.user == user
    return ws


async def _answer(ws, *, status=200, chunks=(b"pong",), delay=0.0, seen=None):
    """A minimal daemon: answer the next request frame."""
    frame = decode(await ws.recv())
    assert isinstance(frame, Request)
    if seen is not None:
        seen.append(frame)
    await ws.send(encode(Response(id=frame.id, status=status,
                                  headers=[("content-type", "text/plain")])))
    for data in chunks:
        await asyncio.sleep(delay)
        await ws.send(encode(Chunk(id=frame.id, body=Body.of(data))))
    await ws.send(encode(End(id=frame.id)))


@pytest.mark.asyncio
async def test_without_a_daemon_the_browser_is_told_to_start_one(server):
    async with _browser(server, "alice") as browser:
        r = await browser.get("/daemon/ping")
        status = (await browser.get("/daemon/status")).json()
    assert r.status_code == 503
    assert r.json()["error"] == "daemon_not_connected"
    assert "exanum-daemon connect" in r.json()["message"]
    assert status["connected"] is False


@pytest.mark.asyncio
async def test_a_request_reaches_the_daemon_and_comes_back(server):
    ws = await _dial(server, "alice")
    seen: list[Request] = []
    async with _browser(server, "alice") as browser:
        answering = asyncio.create_task(_answer(ws, seen=seen))
        r = await browser.get("/daemon/ping?x=1")
        await answering
        status = (await browser.get("/daemon/status")).json()
    await ws.close()

    assert r.status_code == 200 and r.text == "pong"
    (frame,) = seen
    assert frame.user == "alice" and frame.path == "/daemon/ping" and frame.query == "x=1"
    # The browser's credentials stay on the server.
    assert not any(k.lower() in ("authorization", "cookie") for k, _ in frame.headers)
    assert status["connected"] is True


@pytest.mark.asyncio
async def test_a_stream_is_relayed_as_it_is_produced(server):
    """The chat is SSE: the first event must reach the browser before the last
    one is written, or a turn looks frozen until it ends."""
    ws = await _dial(server, "alice")
    async with _browser(server, "alice") as browser:
        answering = asyncio.create_task(
            _answer(ws, chunks=(b"data: 1\n\n", b"data: 2\n\n"), delay=0.5))
        started = time.monotonic()
        async with browser.stream("GET", "/daemon/ping") as r:
            first_at = None
            parts = []
            async for part in r.aiter_bytes():
                first_at = first_at or time.monotonic() - started
                parts.append(part)
        total = time.monotonic() - started
        await answering
    await ws.close()
    assert b"".join(parts) == b"data: 1\n\ndata: 2\n\n"
    assert first_at < total - 0.3, "the first chunk waited for the end of the stream"


@pytest.mark.asyncio
async def test_requests_go_only_to_the_daemon_of_the_same_user(server):
    bob = await _dial(server, "bob")
    async with _browser(server, "alice") as browser:
        r = await browser.get("/daemon/ping")
    assert r.status_code == 503, "alice has no daemon: bob's must not answer for her"
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(bob.recv(), 0.3)
    await bob.close()


@pytest.mark.asyncio
async def test_the_same_installation_coming_back_replaces_its_link(server):
    first = await _dial(server, "alice")
    second = await _dial(server, "alice")
    with pytest.raises(websockets.ConnectionClosed) as closed:
        await asyncio.wait_for(first.recv(), 2)
    assert closed.value.rcvd.code == relay.REPLACED
    async with _browser(server, "alice") as browser:
        answering = asyncio.create_task(_answer(second))
        assert (await browser.get("/daemon/ping")).text == "pong"
        await answering
    await second.close()


@pytest.mark.asyncio
async def test_a_daemon_without_a_valid_token_is_refused(server):
    with pytest.raises(websockets.InvalidStatus):
        await websockets.connect(f"ws://{server}/daemon/connect",
                                 additional_headers={"Authorization": "Bearer forged"})


@pytest.mark.asyncio
async def test_a_browser_that_leaves_cancels_the_request_on_the_daemon(server):
    ws = await _dial(server, "alice")
    async with _browser(server, "alice") as browser:
        async def daemon():
            frame = decode(await ws.recv())
            await ws.send(encode(Response(id=frame.id, status=200)))
            await ws.send(encode(Chunk(id=frame.id, body=Body.of(b"first"))))
            return frame.id, decode(await asyncio.wait_for(ws.recv(), 5))

        task = asyncio.create_task(daemon())
        async with browser.stream("GET", "/daemon/ping") as r:
            async for _ in r.aiter_bytes():
                break                           # read one chunk, then hang up
        rid, after = await task
    await ws.close()
    assert isinstance(after, Cancel) and after.id == rid


# ── Who may hold a user's link (documentation/security/architecture.md, R11) ──


@pytest.mark.asyncio
async def test_a_browser_token_cannot_hold_the_relay(server):
    """A token lifted from a tab must not let anybody be served that user's requests."""
    with pytest.raises(websockets.InvalidStatus):
        await websockets.connect(f"ws://{server}/daemon/connect",
                                 additional_headers={"Authorization": f"Bearer {_token('alice')}"})


@pytest.mark.asyncio
async def test_a_daemon_token_opens_no_route_of_the_page(server):
    async with httpx.AsyncClient(base_url=f"http://{server}", timeout=10) as client:
        r = await client.get("/daemon/status",
                             headers={"Authorization": f"Bearer {_token('alice', daemon=True)}"})
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_another_installation_waits_until_the_user_accepts_it(server):
    first = await _dial(server, "alice", installation="install-a", host="laptop")
    second = await _connect(server, "alice", installation="install-b", host="intruder")
    waiting = decode(await second.recv())
    assert isinstance(waiting, Waiting) and "laptop" in waiting.holder

    async with _browser(server, "alice") as browser:
        # The link is still the first one's: the newcomer is served nothing.
        answering = asyncio.create_task(_answer(first))
        assert (await browser.get("/daemon/ping")).text == "pong"
        await answering
        status = (await browser.get("/daemon/status")).json()
        assert status["daemon"]["host"] == "laptop"
        assert status["waiting"]["host"] == "intruder"
        assert any("waiting" in e["what"] for e in status["events"])

        assert (await browser.post("/daemon/approve")).json() == {"accepted": True}
        hello = decode(await second.recv())
        assert isinstance(hello, Hello) and hello.user == "alice"
        with pytest.raises(websockets.ConnectionClosed) as closed:
            await asyncio.wait_for(first.recv(), 2)
        assert closed.value.rcvd.code == relay.REPLACED

        answering = asyncio.create_task(_answer(second))
        assert (await browser.get("/daemon/ping")).text == "pong"
        await answering
    await second.close()


@pytest.mark.asyncio
async def test_a_refused_daemon_is_closed_and_told_so(server):
    first = await _dial(server, "alice", installation="install-a")
    second = await _connect(server, "alice", installation="install-b", host="intruder")
    assert isinstance(decode(await second.recv()), Waiting)
    async with _browser(server, "alice") as browser:
        assert (await browser.post("/daemon/refuse")).status_code == 200
        with pytest.raises(websockets.ConnectionClosed) as closed:
            await asyncio.wait_for(second.recv(), 2)
        assert closed.value.rcvd.code == relay.REFUSED
        status = (await browser.get("/daemon/status")).json()
        assert status["waiting"] is None and status["daemon"]["host"] == "laptop"
        assert (await browser.post("/daemon/refuse")).status_code == 404
    await first.close()


@pytest.mark.asyncio
async def test_a_link_ends_with_its_token(server, monkeypatch):
    monkeypatch.setattr(relay, "RENEW_GRACE_S", 0)
    ws = await _connect(server, "alice", lifetime=2)
    hello = decode(await ws.recv())
    assert isinstance(hello, Hello) and 0 < hello.expires_in <= 2
    with pytest.raises(websockets.ConnectionClosed) as closed:
        await asyncio.wait_for(ws.recv(), 5)
    assert closed.value.rcvd.code == relay.EXPIRED


@pytest.mark.asyncio
async def test_a_fresh_token_keeps_the_link(server, monkeypatch):
    monkeypatch.setattr(relay, "RENEW_GRACE_S", 0)
    ws = await _connect(server, "alice", lifetime=2)
    assert isinstance(decode(await ws.recv()), Hello)
    await ws.send(encode(Renew(token=_token("alice", daemon=True, lifetime=3600))))
    renewed = decode(await ws.recv())
    assert isinstance(renewed, Renewed) and renewed.expires_in > 3000
    await asyncio.sleep(3)                      # past the first token's end
    async with _browser(server, "alice") as browser:
        answering = asyncio.create_task(_answer(ws))
        assert (await browser.get("/daemon/ping")).text == "pong"
        await answering
    await ws.close()


@pytest.mark.asyncio
async def test_a_renewal_must_be_a_daemon_token_of_the_same_user(server):
    ws = await _dial(server, "alice")
    await ws.send(encode(Renew(token=_token("bob", daemon=True))))
    with pytest.raises(websockets.ConnectionClosed):
        await asyncio.wait_for(ws.recv(), 2)
    ws = await _dial(server, "alice")
    await ws.send(encode(Renew(token=_token("alice"))))     # the page's token
    with pytest.raises(websockets.ConnectionClosed) as closed:
        await asyncio.wait_for(ws.recv(), 2)
    assert closed.value.rcvd.code == relay.EXPIRED
