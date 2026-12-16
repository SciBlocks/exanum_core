"""Terminals and web sidecars, in a daemon: carried from the relay to the local gateway.

On a single host the browser reaches gateway-node itself (`ws://…:9000/pty/…`,
`/web/…` through the page's proxy). Behind the thin server it cannot: the
gateway is on the daemon's machine, which nothing dials into. So the server
carries the browser's socket down the relay (`ws-*` frames), the daemon hands
it to this app like any request, and these routes open the real connection to
the gateway, on this machine (thin-server.md §9).

The gateway used to check the BROWSER's token. That token stays on the server —
the relay forwards no credentials — so the daemon proves itself instead: a
secret it shares with its own gateway (`gateway_local_secret`), and the owner's
id beside it. The gateway still checks that every container it opens belongs
to that id; what changed is only who vouches for the id.
"""

from __future__ import annotations

import asyncio
import logging

import httpx
import websockets
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from platform_backend.core.auth import daemon_owner
from platform_backend.core.config import Settings, get_settings

log = logging.getLogger(__name__)

router = APIRouter(tags=["gateway"])

#: The two headers the gateway trusts in place of a token. Set here, always
#: overwriting: a browser sending its own would be naming somebody.
SECRET_HEADER = "x-exanum-local-secret"
USER_HEADER = "x-exanum-user"

_HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade", "host",
        "content-length", "te", "trailer", "proxy-authorization", "proxy-connection"}
_UNSENDABLE = {1004, 1005, 1006, 1015}


def _trust(settings: Settings) -> dict[str, str]:
    owner = daemon_owner()
    if owner is None or not settings.gateway_local_secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "no gateway secret (PLATFORM_GATEWAY_LOCAL_SECRET): this "
                            "daemon cannot open terminals or web sidecars")
    return {SECRET_HEADER: settings.gateway_local_secret, USER_HEADER: owner.user_id}


def _upstream_headers(headers, trust: dict[str, str]) -> list[tuple[str, str]]:
    kept = [(k, v) for k, v in headers.items()
            if k.lower() not in _HOP and not k.lower().startswith(("x-exanum-", "sec-websocket-"))]
    return kept + list(trust.items())


def _ws_base(settings: Settings) -> str:
    base = settings.gateway_node_url.rstrip("/")
    return "wss://" + base[8:] if base.startswith("https://") else "ws://" + base.removeprefix("http://")


# ── WebSockets: a terminal, a web sidecar's kernels ──────────────────────────


@router.websocket("/pty/{rest:path}")
async def pty_socket(socket: WebSocket, rest: str) -> None:
    await _carry(socket, f"/pty/{rest}")


@router.websocket("/web/{rest:path}")
async def web_socket(socket: WebSocket, rest: str) -> None:
    await _carry(socket, f"/web/{rest}")


async def _carry(socket: WebSocket, path: str) -> None:
    settings = get_settings()
    try:
        trust = _trust(settings)
    except HTTPException as exc:
        await socket.close(code=1011, reason=str(exc.detail)[:120])
        return
    url = _ws_base(settings) + path + (f"?{socket.url.query}" if socket.url.query else "")
    headers = [(k, v) for k, v in _upstream_headers(socket.headers, trust) if k.lower() != "origin"]
    try:
        upstream = await websockets.connect(
            url, additional_headers=headers, origin=socket.headers.get("origin"),
            subprotocols=list(socket.scope.get("subprotocols") or []) or None,
            max_size=None, open_timeout=30,
        )
    except websockets.InvalidStatus as exc:
        code = exc.response.status_code
        await socket.close(code=1008 if code in (401, 403) else 1011,
                           reason=f"gateway refused the socket: HTTP {code}")
        return
    except (OSError, websockets.WebSocketException, asyncio.TimeoutError) as exc:
        await socket.close(code=1011, reason=f"gateway unreachable: {exc}"[:120])
        return

    await socket.accept(subprotocol=upstream.subprotocol)

    async def down() -> None:                   # gateway -> relay
        try:
            async for message in upstream:
                if isinstance(message, str):
                    await socket.send_text(message)
                else:
                    await socket.send_bytes(message)
        except websockets.ConnectionClosed:
            pass
        code = upstream.close_code
        await socket.close(code=1000 if code is None or code in _UNSENDABLE else code,
                           reason=(upstream.close_reason or "")[:120])

    async def up() -> None:                     # relay -> gateway
        while True:
            message = await socket.receive()
            if message["type"] == "websocket.disconnect":
                return
            if message.get("text") is not None:
                await upstream.send(message["text"])
            elif message.get("bytes") is not None:
                await upstream.send(message["bytes"])

    tasks = [asyncio.create_task(down()), asyncio.create_task(up())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await upstream.close()
        try:
            await socket.close()
        except (RuntimeError, WebSocketDisconnect):
            pass                                # already closed


# ── HTTP: a web sidecar's pages ──────────────────────────────────────────────


@router.api_route("/web/{rest:path}",
                  methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
async def web_http(request: Request, rest: str):
    settings = get_settings()
    trust = _trust(settings)
    client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=None))
    upstream = client.build_request(
        request.method,
        settings.gateway_node_url.rstrip("/") + f"/web/{rest}"
        + (f"?{request.url.query}" if request.url.query else ""),
        headers=_upstream_headers(request.headers, trust),
        content=await request.body(),
    )
    try:
        answer = await client.send(upstream, stream=True)
    except httpx.HTTPError as exc:
        await client.aclose()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"gateway unreachable: {exc}") from None

    async def close() -> None:
        await answer.aclose()
        await client.aclose()

    # Raw bytes, so a compressed answer stays compressed with its own
    # content-encoding; redirects are passed on, never followed here.
    response = StreamingResponse(answer.aiter_raw(), status_code=answer.status_code,
                                 background=BackgroundTask(close))
    for k, v in answer.headers.multi_items():
        if k.lower() not in _HOP:
            response.headers.append(k, v)
    return response
