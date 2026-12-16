"""Each user's daemon dials in here; the browser's requests are carried to it.

A user's machine sits behind a NAT, a lab firewall, a laptop's sleep: nothing
can dial in to it. So the daemon opens ONE WebSocket to `/daemon/connect`,
authenticated as its user, and the server tunnels HTTP down it: a request
becomes a `Request` frame, the answer comes back as `Response`, `Chunk`s and
`End` (exanum_relay). Streams are streamed — the chat's SSE goes through as it
is produced, never buffered whole. A browser's WebSocket (a terminal, a
JupyterLab kernel) is carried the same way, as `ws-*` frames (§9).

What the server checks and what the daemon checks are deliberately the same
thing twice: the server forwards a browser request only to the daemon its user
connected, and every frame names that user so the daemon can refuse a frame
for anybody else (§6).

Who may hold a user's link (documentation/security/architecture.md, R11):

- only a token issued to the daemon's client opens it, and a daemon's token
  opens nothing else (`auth.is_daemon_token`);
- it lasts as long as that token: `Hello` gives its remaining life, the daemon
  sends a fresh one before the end (`Renew`), or the link is closed;
- one active daemon per user (§11, Q3), but a link is no longer taken by
  whoever connects last. A restart of the SAME installation (the id the daemon
  sends in `x-exanum-daemon-id`) replaces its previous link at once; another
  installation WAITS until the user accepts it from the page, which shows both.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections import deque
from urllib.parse import urlencode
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
    Renew,
    Renewed,
    Request,
    Response,
    Waiting,
    WsAccept,
    WsClose,
    WsData,
    WsOpen,
    decode,
    encode,
)
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from fastapi import Request as HttpRequest
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from pydantic import ValidationError

from platform_backend.core.auth import (
    PANEL_COOKIE,
    AuthBackend,
    AuthenticatedUser,
    get_auth_backend,
    is_daemon_token,
    refuse_daemon_token,
    require_user,
)

log = logging.getLogger(__name__)

router = APIRouter(tags=["relay"])

#: WebSocket close code sent to a daemon another connection of its user replaced.
REPLACED = 4000
#: Its token expired and no fresh one came: the daemon reconnects with a new one.
EXPIRED = 4001
#: The user refused this daemon from the page: it must not come back by itself.
REFUSED = 4003
#: It was waiting, and another installation now waits in its place.
SUPERSEDED = 4004
#: Seconds a link outlives its token, for a renewal already on its way.
RENEW_GRACE_S = 15
#: The longest a daemon may call itself in the page.
_LABEL_MAX = 80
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
#: The daemon's own proof to its gateway travels under this prefix; a browser
#: sending one is trying to name somebody, so it never crosses.
_LOCAL_PREFIX = "x-exanum-"
#: Where a browser puts its token when it cannot set a header: a terminal's
#: WebSocket (`token`), a web sidecar's first iframe load (`bigdft_token`, the
#: gateway's own name for it). Both are taken here and never forwarded.
_QUERY_TOKENS = ("token", "bigdft_token")
#: How long a daemon may take to accept or refuse a WebSocket.
SOCKET_OPEN_TIMEOUT_S = 60.0
#: Close codes an endpoint may not send (RFC 6455 §7.4.1): they describe what
#: a closed connection looked like, and are replaced by a plain one.
_UNSENDABLE = {1004, 1005, 1006, 1015}


def _forwarded(headers) -> list[tuple[str, str]]:
    return [(k, v) for k, v in headers.items()
            if k.lower() not in _NOT_FORWARDED and not k.lower().startswith(_LOCAL_PREFIX)
            and not k.lower().startswith("sec-websocket-")]


def _sendable(code: int | None, fallback: int = 1000) -> int:
    if code is None or code in _UNSENDABLE or not 1000 <= code <= 4999:
        return fallback
    return code


@dataclass
class _Link:
    """One connected daemon, and the requests waiting on it."""

    user: str
    socket: WebSocket
    #: The installation's id, chosen by the daemon once and kept (0600) — "is
    #: this a restart or another machine?", not a proof of anything.
    installation: str = ""
    #: What the daemon calls its machine, and the address the server saw.
    host: str = ""
    address: str = ""
    #: When its token expires, on the SERVER's clock (epoch seconds).
    expires_at: float | None = None
    since: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    pending: dict[str, asyncio.Queue] = field(default_factory=dict)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def describe(self) -> dict:
        return {"host": self.host or "unknown host", "address": self.address,
                "since": self.since.isoformat(),
                "installation": self.installation[:8]}

    def label(self) -> str:
        return f"{self.host or 'unknown host'} ({self.address or '?'})"

    def expires_in(self) -> int | None:
        if self.expires_at is None:
            return None
        return max(0, int(self.expires_at - time.time()))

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
        #: Per user, the one daemon waiting for the user's decision.
        self._waiting: dict[str, _Link] = {}
        #: Per user, what happened to their link lately — shown in the page, so
        #: a daemon that took over is something the user SEES.
        self._events: dict[str, deque] = {}

    def link(self, user: str) -> _Link | None:
        return self._links.get(user)

    def waiting(self, user: str) -> _Link | None:
        return self._waiting.get(user)

    def events(self, user: str) -> list[dict]:
        return list(self._events.get(user, ()))

    def note(self, user: str, what: str) -> None:
        log.info("daemon of %s: %s", user, what)
        self._events.setdefault(user, deque(maxlen=8)).appendleft(
            {"at": datetime.now(timezone.utc).isoformat(), "what": what})

    async def attach(self, link: _Link) -> bool:
        """Admit *link*, or make it wait. True when it holds the user's link now."""
        user = link.user
        previous = self._links.get(user)
        if previous is None:
            self._links[user] = link
            self.note(user, f"connected: {link.label()}")
            return True
        if link.installation and link.installation == previous.installation:
            # The same installation coming back (a restart, a dropped network the
            # server had not noticed yet): nothing for the user to decide.
            self._links[user] = link
            self.note(user, f"reconnected: {link.label()}")
            await self.end(previous, REPLACED, "replaced by a newer connection "
                              "of the same installation")
            return True
        older = self._waiting.get(user)
        self._waiting[user] = link
        self.note(user, f"waiting for your decision: {link.label()}")
        if older is not None:
            await self.end(older, SUPERSEDED, "another daemon now waits in your place")
        return False

    async def approve(self, user: str) -> bool:
        """The user accepted the waiting daemon: it takes the link over."""
        link = self._waiting.pop(user, None)
        if link is None:
            return False
        previous = self._links.get(user)
        self._links[user] = link
        self.note(user, f"accepted by you: {link.label()}")
        if previous is not None:
            await self.end(previous, REPLACED,
                              f"replaced: the user accepted the daemon on {link.label()}")
        await _quiet_send(link, Hello(user=user, expires_in=link.expires_in()))
        return True

    async def refuse(self, user: str) -> bool:
        link = self._waiting.pop(user, None)
        if link is None:
            return False
        self.note(user, f"refused by you: {link.label()}")
        await self.end(link, REFUSED, "refused by the user")
        return True

    async def end(self, link: _Link, code: int, reason: str) -> None:
        link.fail_all(f"this daemon's link ended: {reason}")
        try:
            # A close reason is at most 123 BYTES; a host name may not be ASCII.
            await link.socket.close(
                code=code, reason=reason.encode()[:120].decode("utf-8", "ignore"))
        except Exception:
            pass

    def detach(self, link: _Link) -> None:
        if self._links.get(link.user) is link:
            del self._links[link.user]
            self.note(link.user, f"disconnected: {link.label()}")
        if self._waiting.get(link.user) is link:
            del self._waiting[link.user]
        link.fail_all("the daemon disconnected")

    def route(self, link: _Link, text: str):
        """A frame from the daemon, handed to the request it answers.

        Returns the frames that are not answers (a `Renew`), for the caller."""
        try:
            frame = decode(text)
        except ValidationError as exc:
            log.warning("daemon of %s sent a malformed frame: %s", link.user, exc)
            return None
        if isinstance(frame, Renew):
            return frame
        if self._links.get(link.user) is not link:
            return None                         # a waiting daemon answers nothing
        queue = link.pending.get(getattr(frame, "id", ""))
        if queue is None:
            return None                         # answer to a request nobody waits for
        queue.put_nowait(frame)
        return None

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
            headers=_forwarded(request.headers),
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

    async def carry_socket(self, user: str, browser: WebSocket, path: str) -> None:
        """Carry *browser*'s WebSocket to *user*'s daemon, both ways, until one end closes."""
        link = self._links.get(user)
        if link is None:
            await browser.close(code=1013, reason="your daemon is not connected")
            return
        rid = uuid.uuid4().hex
        queue: asyncio.Queue = asyncio.Queue()
        link.pending[rid] = queue
        try:
            await link.send(WsOpen(
                id=rid, user=user, path=path,
                query=urlencode([(k, v) for k, v in browser.query_params.multi_items()
                                 if k not in _QUERY_TOKENS]),
                headers=_forwarded(browser.headers),
                subprotocols=list(browser.scope.get("subprotocols") or []),
            ))
            try:
                first = await asyncio.wait_for(queue.get(), SOCKET_OPEN_TIMEOUT_S)
            except asyncio.TimeoutError:
                await _quiet_send(link, WsClose(id=rid, code=1001, reason="timed out"))
                await browser.close(code=1011, reason="your daemon did not answer in time")
                return
            if not isinstance(first, WsAccept):
                reason = getattr(first, "reason", "") or f"daemon answered {first.type}"
                code = first.code if isinstance(first, WsClose) else 1011
                await browser.close(code=_sendable(code, 1011), reason=reason[:120])
                return
            await browser.accept(subprotocol=first.subprotocol)
            await _pump(link, rid, browser, queue)
        finally:
            link.pending.pop(rid, None)


async def _pump(link: _Link, rid: str, browser: WebSocket, queue: asyncio.Queue) -> None:
    """Both directions of an accepted socket; whichever side closes first closes both."""

    async def up() -> None:                     # browser -> daemon
        while True:
            message = await browser.receive()
            if message["type"] == "websocket.disconnect":
                await _quiet_send(link, WsClose(id=rid, code=_sendable(message.get("code"))))
                return
            if message.get("text") is not None:
                await link.send(WsData(id=rid, text=message["text"]))
            elif message.get("bytes") is not None:
                await link.send(WsData(id=rid, data=Body.of(message["bytes"])))

    async def down() -> None:                   # daemon -> browser
        while True:
            frame = await queue.get()
            if isinstance(frame, WsData):
                if frame.text is not None:
                    await browser.send_text(frame.text)
                elif frame.data is not None:
                    await browser.send_bytes(frame.data.raw())
            elif isinstance(frame, WsClose):
                await _quiet_close(browser, _sendable(frame.code), frame.reason)
                return
            elif isinstance(frame, Error):      # the daemon went away
                await _quiet_close(browser, 1011, frame.reason[:120])
                return

    tasks = [asyncio.create_task(up()), asyncio.create_task(down())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            if task.exception() is not None and not isinstance(task.exception(),
                                                                WebSocketDisconnect):
                log.warning("socket %s of %s ended on %r", rid, link.user, task.exception())
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        # Harmless when the daemon closed first: it no longer knows the id.
        await _quiet_send(link, WsClose(id=rid, code=1001, reason="relay closed"))


async def _quiet_close(socket: WebSocket, code: int, reason: str = "") -> None:
    try:
        await socket.close(code=code, reason=reason)
    except Exception:
        pass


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


def _daemon_label(value: str) -> str:
    """What a daemon says about itself, made safe to show: printable, bounded."""
    return "".join(c for c in value if c.isprintable())[:_LABEL_MAX]


async def _daemon_identity(token: str) -> AuthenticatedUser:
    """A token a daemon may hold the relay with: valid, and issued to a daemon."""
    user = await get_auth_backend().verify(token)
    if not is_daemon_token(user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "this token was not issued to a daemon "
                            "(sign the daemon in with `exanum-daemon login`)")
    return user


async def _lease(link: _Link) -> None:
    """Close *link* when its token has expired and no fresh one replaced it."""
    while link.expires_at is not None:
        left = link.expires_at + RENEW_GRACE_S - time.time()
        if left <= 0:
            hub.note(link.user, f"token expired, link closed: {link.label()}")
            await hub.end(link, EXPIRED, "the daemon's token expired: "
                             "reconnect with a fresh one")
            return
        await asyncio.sleep(left)               # a renewal may have moved the end


async def _renew(link: _Link, frame: Renew) -> None:
    try:
        user = await _daemon_identity(frame.token)
    except HTTPException as exc:
        await hub.end(link, EXPIRED, f"renewal refused: {exc.detail}")
        return
    if user.user_id != link.user:
        log.error("daemon of %s renewed with a token of %s: closed", link.user, user.user_id)
        await hub.end(link, status.WS_1008_POLICY_VIOLATION,
                         "renewal refused: a token of another user")
        return
    link.expires_at = user.expires_at
    await _quiet_send(link, Renewed(expires_in=link.expires_in()))


@router.websocket("/daemon/connect")
async def daemon_connect(socket: WebSocket) -> None:
    """Where a daemon dials in, with a token issued to it."""
    header = socket.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        await socket.close(code=status.WS_1008_POLICY_VIOLATION, reason="missing bearer token")
        return
    try:
        user = await _daemon_identity(header[7:])
    except HTTPException as exc:
        await socket.close(code=status.WS_1008_POLICY_VIOLATION, reason=str(exc.detail)[:120])
        return
    await socket.accept()
    link = _Link(user=user.user_id, socket=socket,
                 installation=_daemon_label(socket.headers.get("x-exanum-daemon-id", "")),
                 host=_daemon_label(socket.headers.get("x-exanum-daemon-host", "")),
                 address=socket.client.host if socket.client else "",
                 expires_at=user.expires_at)
    lease = asyncio.create_task(_lease(link))
    try:
        if await hub.attach(link):
            await link.send(Hello(user=user.user_id, expires_in=link.expires_in()))
        else:
            holder = hub.link(user.user_id)
            await link.send(Waiting(
                reason="another daemon of yours is connected: accept this one from the page",
                holder=holder.label() if holder else ""))
        while True:
            frame = hub.route(link, await socket.receive_text())
            if isinstance(frame, Renew):
                await _renew(link, frame)
    except (WebSocketDisconnect, RuntimeError):
        pass                                    # RuntimeError: closed from our side
    finally:
        lease.cancel()
        hub.detach(link)


@router.get("/daemon/status")
async def daemon_status(user: AuthenticatedUser = Depends(require_user)) -> dict:
    link = hub.link(user.user_id)
    waiting = hub.waiting(user.user_id)
    return {
        "connected": link is not None,
        "since": link.since.isoformat() if link else None,
        "daemon": link.describe() if link else None,
        "waiting": waiting.describe() if waiting else None,
        "events": hub.events(user.user_id),
        "protocol": PROTOCOL_VERSION,
    }


@router.post("/daemon/approve")
async def daemon_approve(user: AuthenticatedUser = Depends(require_user)) -> dict:
    """The user accepts the waiting daemon. Bearer only: never the panel cookie."""
    if not await hub.approve(user.user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no daemon is waiting")
    return {"accepted": True}


@router.post("/daemon/refuse")
async def daemon_refuse(user: AuthenticatedUser = Depends(require_user)) -> dict:
    if not await hub.refuse(user.user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no daemon is waiting")
    return {"refused": True}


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
    return refuse_daemon_token(await backend.verify(token))


async def _trade_query_token(request: HttpRequest, backend: AuthBackend) -> RedirectResponse:
    """A web sidecar's first iframe load: its token, traded for the cookie.

    An iframe cannot send a header, so `WebPane` puts the token in the query,
    as the gateway expects. Here the SERVER checks it and sets the cookie the
    iframe's later requests — its scripts, its kernels' WebSockets — carry,
    then sends the browser back to the same address without the token. The
    redirect is relative so it lands on whatever prefix the browser used.
    """
    token = request.query_params["bigdft_token"]
    refuse_daemon_token(await backend.verify(token))
    query = urlencode([(k, v) for k, v in request.query_params.multi_items()
                       if k not in _QUERY_TOKENS])
    last = request.url.path.rsplit("/", 1)[-1] or "./"
    response = RedirectResponse(last + (f"?{query}" if query else ""), status_code=302)
    response.set_cookie(PANEL_COOKIE, token, httponly=True, samesite="lax", path="/",
                        secure=request.url.scheme == "https")
    return response


#: Mounted LAST by the server app: whatever the server does not answer itself
#: belongs to the user's daemon (thin-server.md §5 — anything that reads or
#: writes something of the user's).
forward_router = APIRouter(tags=["relay"])


@forward_router.api_route(
    "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
)
async def forward_to_daemon(path: str, request: HttpRequest,
                            backend: AuthBackend = Depends(get_auth_backend)):
    if path.startswith("web/") and "bigdft_token" in request.query_params:
        return await _trade_query_token(request, backend)
    user = await require_browser_user(request, backend)
    return await hub.forward(user.user_id, request, "/" + path)


@forward_router.websocket("/{path:path}")
async def forward_socket(socket: WebSocket, path: str) -> None:
    """A browser's WebSocket — a terminal, a web sidecar's — carried to its daemon.

    A browser cannot put a header on a WebSocket, so the token comes in the
    query (the terminal) or as the cookie (an iframe's own sockets).
    """
    token = (next((socket.query_params[k] for k in _QUERY_TOKENS if k in socket.query_params),
                  None)
             or socket.cookies.get(PANEL_COOKIE))
    header = socket.headers.get("authorization", "")
    if not token and header.lower().startswith("bearer "):
        token = header[7:]
    if not token:
        await socket.close(code=status.WS_1008_POLICY_VIOLATION, reason="missing token")
        return
    try:
        user = refuse_daemon_token(await get_auth_backend().verify(token))
    except HTTPException:
        await socket.close(code=status.WS_1008_POLICY_VIOLATION, reason="invalid token")
        return
    await hub.carry_socket(user.user_id, socket, "/" + path)
