"""The frames, as data. One JSON text message per frame, multiplexed by `id`.

A request travels server -> daemon as one `Request`; its answer comes back as
one `Response` (status and headers), any number of `Chunk`s, and exactly one
`End` or `Error`. `Cancel` goes server -> daemon when the browser went away.
`Hello` is the first frame of a connection, server -> daemon: it names the user
the server bound the socket to, so the daemon can refuse any request that names
somebody else (thin-server.md §6).

Bytes travel as base64 inside JSON. A binary framing would be smaller; this one
can be read in a log, and the volumes of step 1 do not argue otherwise.
"""

from __future__ import annotations

import base64
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

#: Bumped when a frame changes shape; both sides say which one they speak.
PROTOCOL_VERSION = 1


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


Frame = Annotated[
    Union[Hello, Request, Response, Chunk, End, Error, Cancel],
    Field(discriminator="type"),
]
_ADAPTER: TypeAdapter[Frame] = TypeAdapter(Frame)


def encode(frame: _Frame) -> str:
    return frame.model_dump_json()


def decode(text: str | bytes) -> Frame:
    """Parse one frame; raises pydantic.ValidationError on anything malformed."""
    return _ADAPTER.validate_json(text)
