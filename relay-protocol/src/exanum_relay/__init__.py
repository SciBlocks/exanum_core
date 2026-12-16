"""The frames a thin exanum server and a user's daemon exchange.

The daemon dials OUT to the server and keeps one WebSocket open; the server
tunnels the browser's HTTP requests down it, and the daemon answers them from
the FastAPI app it runs; WebSockets travel the same way. See documentation/design/thin-server.md, §4.
"""

from .frames import (
    PROTOCOL_VERSION,
    Body,
    Cancel,
    Chunk,
    End,
    Error,
    Frame,
    Hello,
    Renew,
    Renewed,
    Request,
    Response,
    WsAccept,
    WsClose,
    WsData,
    WsOpen,
    Waiting,
    decode,
    encode,
)

__all__ = [
    "PROTOCOL_VERSION",
    "Body",
    "Cancel",
    "Chunk",
    "End",
    "Error",
    "Frame",
    "Hello",
    "Renew",
    "Renewed",
    "Request",
    "Response",
    "WsAccept",
    "WsClose",
    "WsData",
    "WsOpen",
    "Waiting",
    "decode",
    "encode",
]
