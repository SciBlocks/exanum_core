import pytest
from pydantic import ValidationError

from exanum_relay import Body, Chunk, Hello, Request, decode, encode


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
