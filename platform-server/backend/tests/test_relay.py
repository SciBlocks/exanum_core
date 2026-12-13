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
from exanum_relay import Body, Cancel, Chunk, End, Hello, Request, Response, decode, encode
from fastapi import FastAPI
from jose import jwt

from platform_backend.core.auth import get_auth_backend
from platform_backend.core.config import get_settings
from platform_backend.relay import hub as relay


def _token(user: str) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user, "aud": "bigdft-platform-dev", "iat": int(now.timestamp()),
                       "exp": int((now + timedelta(hours=1)).timestamp())},
                      get_settings().mock_secret, algorithm="HS256")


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


async def _dial(server: str, user: str):
    ws = await websockets.connect(f"ws://{server}/daemon/connect",
                                  additional_headers={"Authorization": f"Bearer {_token(user)}"})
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
async def test_a_second_connection_replaces_the_first(server):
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
