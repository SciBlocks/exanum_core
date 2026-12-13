"""Each user's daemon dials in here; the browser's requests are carried to it.

A user's machine sits behind a NAT, a lab firewall, a laptop's sleep: nothing
can dial in to it. So the daemon opens ONE WebSocket to `/daemon/connect`,
authenticated as its user, and the server tunnels HTTP down it: a request
becomes a `Request` frame, the answer comes back as `Response`, `Chunk`s and
`End` (exanum_relay). Streams are streamed — the chat's SSE goes through as it
is produced, never buffered whole.

What the server checks and what the daemon checks are deliberately the same
thing twice: the server forwards a browser request only to the daemon its user
connected, and every frame names that user so the daemon can refuse a frame
for anybody else (§6). One active daemon per user (§11, Q3): a second
connection replaces the first, and the first is told why.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import AsyncIterator

from exanum_relay import (
    PROTOCOL_VERSION,
    Body,
    Cancel,
    Chunk,
    End,
    Error,
    Hello,
    Request,
    Response,
    decode,
    encode,
)
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi import Request as HttpRequest
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError

from platform_backend.core.auth import (
    PANEL_COOKIE,
    AuthBackend,
    AuthenticatedUser,
    get_auth_backend,
    require_user,
)

log = logging.getLogger(__name__)

router = APIRouter(tags=["relay"])

#: WebSocket close code sent to a daemon another connection of its user replaced.
REPLACED = 4000
#: How long the first answer frame may take. A stream may then last as long as
#: it lasts; it is the start of an answer that must not hang a browser forever.
#: Generous, because some routes work before answering at all: installing a
#: pack downloads its archive, replaying a capsule runs the calculation.
FIRST_FRAME_TIMEOUT_S = 600.0

#: The route that opens a pack's panel. Its answer carries the cookie the
#: panel's iframe then authenticates with; the browser's token never reaches the
#: daemon, so the SERVER sets it, as the daemon's app used to.
_PANEL_OPEN = re.compile(r"^/packs/[^/]+/panels/[^/]+/open$")

#: Hop-by-hop and transport headers, which describe a connection and not a
#: message: the relay is two connections, and each sets its own.
_HOP = {"connection", "keep-alive", "transfer-encoding", "upgrade", "host",
        "content-length", "te", "trailer", "proxy-authorization", "proxy-connection"}
#: The browser's credentials stay on the server. The daemon serves one user and
#: learns who from the frame; a token it never needed is a token it cannot leak.
_NOT_FORWARDED = _HOP | {"authorization", "cookie"}


@dataclass
class _Link:
    """One connected daemon, and the requests waiting on it."""

    user: str
    socket: WebSocket
    since: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    pending: dict[str, asyncio.Queue] = field(default_factory=dict)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def send(self, frame) -> None:
        async with self.send_lock:              # one writer at a time on a socket
            await self.socket.send_text(encode(frame))

    def fail_all(self, reason: str) -> None:
        for queue in self.pending.values():
            queue.put_nowait(Error(id="", reason=reason))


class DaemonHub:
    """Who is connected, and the plumbing between a request and its frames."""

    def __init__(self) -> None:
        self._links: dict[str, _Link] = {}

    def link(self, user: str) -> _Link | None:
        return self._links.get(user)

    async def attach(self, user: str, socket: WebSocket) -> _Link:
        previous = self._links.get(user)
        link = _Link(user=user, socket=socket)
        self._links[user] = link
        if previous is not None:
            previous.fail_all("this daemon was replaced by a newer connection of the same user")
            try:
                await previous.socket.close(code=REPLACED, reason="replaced by a newer connection")
            except Exception:
                pass
        return link

    def detach(self, link: _Link) -> None:
        if self._links.get(link.user) is link:
            del self._links[link.user]
        link.fail_all("the daemon disconnected")

    def route(self, link: _Link, text: str) -> None:
        """A frame from the daemon, handed to the request it answers."""
        try:
            frame = decode(text)
        except ValidationError as exc:
            log.warning("daemon of %s sent a malformed frame: %s", link.user, exc)
            return
        queue = link.pending.get(getattr(frame, "id", ""))
        if queue is None:
            return                              # answer to a request nobody waits for
        queue.put_nowait(frame)

    async def forward(self, user: str, request: HttpRequest, path: str):
        """Carry *request* to *user*'s daemon and return its answer as it streams."""
        link = self._links.get(user)
        if link is None:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"error": "daemon_not_connected",
                         "message": "Your daemon is not connected. Start it on your "
                                    "machine with `exanum-daemon connect <this server>`."},
            )
        rid = uuid.uuid4().hex
        queue: asyncio.Queue = asyncio.Queue()
        link.pending[rid] = queue
        frame = Request(
            id=rid, user=user, method=request.method, path=path,
            query=request.url.query,
            headers=[(k, v) for k, v in request.headers.items()
                     if k.lower() not in _NOT_FORWARDED],
            body=Body.of(await request.body()),
        )
        try:
            await link.send(frame)
            first = await asyncio.wait_for(queue.get(), FIRST_FRAME_TIMEOUT_S)
        except asyncio.TimeoutError:
            link.pending.pop(rid, None)
            await _quiet_send(link, Cancel(id=rid))
            raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT,
                                "your daemon did not answer in time") from None
        except Exception:
            link.pending.pop(rid, None)
            raise
        if isinstance(first, Error):
            link.pending.pop(rid, None)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"daemon: {first.reason}")
        if not isinstance(first, Response):
            link.pending.pop(rid, None)
            raise HTTPException(status.HTTP_502_BAD_GATEWAY,
                                f"daemon answered with a {first.type} frame first")

        async def body() -> AsyncIterator[bytes]:
            finished = False
            try:
                while True:
                    frame = await queue.get()
                    if isinstance(frame, Chunk):
                        yield frame.body.raw()
                    elif isinstance(frame, End):
                        finished = True
                        return
                    elif isinstance(frame, Error):
                        finished = True
                        log.warning("daemon of %s failed request %s: %s", user, rid, frame.reason)
                        return
            finally:
                link.pending.pop(rid, None)
                if not finished:                # the browser went away first
                    await _quiet_send(link, Cancel(id=rid))

        response = StreamingResponse(body(), status_code=first.status)
        for k, v in first.headers:              # repeated headers (set-cookie) kept
            if k.lower() not in _HOP:
                response.headers.append(k, v)
        token = _bearer(request)
        if token and first.status < 400 and _PANEL_OPEN.match(path):
            response.set_cookie(PANEL_COOKIE, token, httponly=True, samesite="lax", path="/",
                                secure=request.url.scheme == "https")
        return response


def _bearer(request: HttpRequest) -> str | None:
    header = request.headers.get("authorization", "")
    return header[7:] if header.lower().startswith("bearer ") else None


async def _quiet_send(link: _Link, frame) -> None:
    try:
        await link.send(frame)
    except Exception:
        pass


hub = DaemonHub()


# ── Routes ───────────────────────────────────────────────────────────────────


@router.websocket("/daemon/connect")
async def daemon_connect(socket: WebSocket) -> None:
    """Where a daemon dials in, with its user's bearer token."""
    header = socket.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        await socket.close(code=status.WS_1008_POLICY_VIOLATION, reason="missing bearer token")
        return
    try:
        user = await get_auth_backend().verify(header[7:])
    except HTTPException:
        await socket.close(code=status.WS_1008_POLICY_VIOLATION, reason="invalid token")
        return
    await socket.accept()
    link = await hub.attach(user.user_id, socket)
    await link.send(Hello(user=user.user_id))
    log.info("daemon of %s connected", user.user_id)
    try:
        while True:
            hub.route(link, await socket.receive_text())
    except WebSocketDisconnect:
        pass
    finally:
        hub.detach(link)
        log.info("daemon of %s disconnected", user.user_id)


@router.get("/daemon/status")
async def daemon_status(user: AuthenticatedUser = Depends(require_user)) -> dict:
    link = hub.link(user.user_id)
    return {
        "connected": link is not None,
        "since": link.since.isoformat() if link else None,
        "protocol": PROTOCOL_VERSION,
    }


@router.api_route("/daemon/ping", methods=["GET"])
async def daemon_ping(request: HttpRequest, user: AuthenticatedUser = Depends(require_user)):
    """Step 1's one forwarded route: proves a request reaches the daemon and back."""
    return await hub.forward(user.user_id, request, "/daemon/ping")


# ── The thin server's catch-all ──────────────────────────────────────────────


async def require_browser_user(
    request: HttpRequest,
    backend: AuthBackend = Depends(get_auth_backend),
) -> AuthenticatedUser:
    """The browser's user: a bearer token, or the panel cookie an iframe carries."""
    token = _bearer(request) or request.cookies.get(PANEL_COOKIE)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token or panel cookie")
    return await backend.verify(token)


#: Mounted LAST by the server app: whatever the server does not answer itself
#: belongs to the user's daemon (thin-server.md §5 — anything that reads or
#: writes something of the user's).
forward_router = APIRouter(tags=["relay"])


@forward_router.api_route(
    "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
)
async def forward_to_daemon(path: str, request: HttpRequest,
                            user: AuthenticatedUser = Depends(require_browser_user)):
    return await hub.forward(user.user_id, request, "/" + path)
