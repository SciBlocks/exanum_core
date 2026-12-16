import pytest
from pydantic import ValidationError

from exanum_relay import Body, Chunk, Hello, Renew, Renewed, Request, Waiting, decode, encode


def test_a_request_survives_the_trip_with_its_bytes():
    sent = Request(id="1", user="alice", method="POST", path="/chat/stream",
                   query="a=1", headers=[("content-type", "application/json")],
                   body=Body.of(b'{"message": "\xc3\xa9"}'))
    back = decode(encode(sent))
    assert back == sent
    assert back.body.raw() == b'{"message": "\xc3\xa9"}'


def test_the_type_field_selects_the_frame():
    assert isinstance(decode('{"type": "hello", "user": "bob"}'), Hello)
    assert isinstance(decode(encode(Chunk(id="2", body=Body.of(b"x")))), Chunk)


@pytest.mark.parametrize("text", [
    '{"type": "nonsense", "id": "1"}',
    '{"type": "end"}',                                   # no id
    '{"type": "end", "id": "1", "extra": true}',          # a field nobody reads
])
def test_a_malformed_frame_is_refused(text):
    with pytest.raises(ValidationError):
        decode(text)


def test_websocket_frames_survive_the_trip():
    from exanum_relay import WsAccept, WsClose, WsData, WsOpen

    for sent in (
        WsOpen(id="3", user="alice", path="/pty/s1", query="a=1",
               headers=[("origin", "http://localhost:5173")],
               subprotocols=["v1.kernel.websocket.jupyter.org"]),
        WsAccept(id="3", subprotocol="v1.kernel.websocket.jupyter.org"),
        WsData(id="3", text="ls\r"),
        WsData(id="3", data=Body.of(b"\x00\xff")),
        WsClose(id="3", code=1011, reason="gone"),
    ):
        assert decode(encode(sent)) == sent


def test_the_lease_frames_survive_the_trip():
    frames = [Hello(user="u", expires_in=300), Waiting(reason="another daemon", holder="h (1.2.3.4)"),
              Renew(token="t"), Renewed(expires_in=290), Hello(user="u")]
    for frame in frames:
        assert decode(encode(frame)) == frame
    assert Hello(user="u").expires_in is None       # a token that never expires
