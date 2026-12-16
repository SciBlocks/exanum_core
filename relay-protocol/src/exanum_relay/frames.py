"""The frames, as data. One JSON text message per frame, multiplexed by `id`.

A request travels server -> daemon as one `Request`; its answer comes back as
one `Response` (status and headers), any number of `Chunk`s, and exactly one
`End` or `Error`. `Cancel` goes server -> daemon when the browser went away.
`Hello` is the first frame of a connection, server -> daemon: it names the user
the server bound the socket to, so the daemon can refuse any request that names
somebody else (thin-server.md §6).

A WebSocket travels the same way (a terminal, a JupyterLab kernel, §9).
`WsOpen` goes server -> daemon; the daemon answers `WsAccept` or `WsClose`;
then `WsData` flows both ways under the same id until either side sends
`WsClose`.

A link lives as long as the daemon's token, not as long as the socket
(documentation/security/architecture.md, R11): `Hello` says in how many seconds
that token expires, the daemon sends `Renew` with a fresh one before then, the
server answers `Renewed` — or closes the link. A daemon the server does not
admit at once (another installation is connected) is told so by `Waiting`, and
gets its `Hello` only if the user accepts it from the page.

Bytes travel as base64 inside JSON. A binary framing would be smaller; this one
can be read in a log, and the volumes of step 1 do not argue otherwise.
"""

from __future__ import annotations

import base64
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

#: Bumped when a frame changes shape; both sides say which one they speak.
PROTOCOL_VERSION = 3


class _Frame(BaseModel):
    # A frame with a field nobody reads is a frame one side misunderstood.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Body(_Frame):
    """Bytes, carried as base64."""

    data: str = ""

    @classmethod
    def of(cls, raw: bytes) -> "Body":
        return cls(data=base64.b64encode(raw).decode("ascii"))

    def raw(self) -> bytes:
        return base64.b64decode(self.data)


class Hello(_Frame):
    type: Literal["hello"] = "hello"
    protocol: int = PROTOCOL_VERSION
    user: str
    #: Seconds until the token this link was opened with expires, counted when
    #: the frame was sent (relative, so the two clocks need not agree). None:
    #: the token does not expire, and nothing needs renewing.
    expires_in: int | None = None


class Waiting(_Frame):
    """Server -> daemon: connected, not admitted. Another installation of the
    same user holds the link; this one waits for the user to accept it."""

    type: Literal["waiting"] = "waiting"
    reason: str
    #: The daemon that holds the link: its host and address, as the server saw them.
    holder: str = ""


class Renew(_Frame):
    """Daemon -> server: a fresh token, before the current one expires."""

    type: Literal["renew"] = "renew"
    token: str


class Renewed(_Frame):
    """Server -> daemon: the fresh token was accepted; it expires in `expires_in` s."""

    type: Literal["renewed"] = "renewed"
    expires_in: int | None = None


class Request(_Frame):
    type: Literal["request"] = "request"
    id: str
    #: The user the server authenticated the browser as. The daemon serves its
    #: owner only, and refuses a frame naming anybody else.
    user: str
    method: str
    path: str
    query: str = ""
    headers: list[tuple[str, str]] = []
    body: Body = Body()


class Response(_Frame):
    type: Literal["response"] = "response"
    id: str
    status: int
    headers: list[tuple[str, str]] = []


class Chunk(_Frame):
    type: Literal["chunk"] = "chunk"
    id: str
    body: Body


class End(_Frame):
    type: Literal["end"] = "end"
    id: str


class Error(_Frame):
    type: Literal["error"] = "error"
    id: str
    reason: str


class Cancel(_Frame):
    type: Literal["cancel"] = "cancel"
    id: str


class WsOpen(_Frame):
    """A browser opened a WebSocket; the daemon's app decides whether to accept."""

    type: Literal["ws-open"] = "ws-open"
    id: str
    #: As on `Request`: the user the server authenticated, checked again there.
    user: str
    path: str
    query: str = ""
    headers: list[tuple[str, str]] = []
    subprotocols: list[str] = []


class WsAccept(_Frame):
    type: Literal["ws-accept"] = "ws-accept"
    id: str
    subprotocol: str | None = None


class WsData(_Frame):
    """One WebSocket message: `text`, or bytes in `data`, never both."""

    type: Literal["ws-data"] = "ws-data"
    id: str
    text: str | None = None
    data: Body | None = None


class WsClose(_Frame):
    """Either side closed; before a `WsAccept`, the daemon refused the socket."""

    type: Literal["ws-close"] = "ws-close"
    id: str
    code: int = 1000
    reason: str = ""


Frame = Annotated[
    Union[Hello, Waiting, Renew, Renewed, Request, Response, Chunk, End, Error, Cancel,
          WsOpen, WsAccept, WsData, WsClose],
    Field(discriminator="type"),
]
_ADAPTER: TypeAdapter[Frame] = TypeAdapter(Frame)


def encode(frame: _Frame) -> str:
    return frame.model_dump_json()


def decode(text: str | bytes) -> Frame:
    """Parse one frame; raises pydantic.ValidationError on anything malformed."""
    return _ADAPTER.validate_json(text)
