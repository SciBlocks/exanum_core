import hashlib
from pathlib import Path

import pytest

from provenance import (
    BadDigest,
    CorruptObject,
    ObjectNotFound,
    ObjectStore,
    digest_bytes,
    digest_text,
    is_digest,
)


def test_digest_matches_what_chat_py_has_always_written() -> None:
    """The compatibility constraint, pinned.

    `platform_backend.conversation.chat._sha256` was `"sha256:" + sha256(text.encode())`.
    Records written before the store exist on disk with those strings; if this
    ever diverges, every one of them stops resolving.
    """
    text = "atomization energy of H2"
    expected = "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert digest_text(text) == expected


def test_put_returns_the_digest_of_what_was_stored(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path)
    digest = store.put(b"pw.in contents")

    assert digest == digest_bytes(b"pw.in contents")
    assert store.has(digest)
    assert store.get(digest) == b"pw.in contents"


def test_text_roundtrip_is_utf8(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path)
    digest = store.put_text("énergie d'atomisation — 4.52 eV")

    assert store.get_text(digest) == "énergie d'atomisation — 4.52 eV"


def test_put_is_idempotent_and_deduplicates(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path)
    first = store.put(b"same bytes")
    second = store.put(b"same bytes")

    assert first == second
    assert len(store) == 1


def test_empty_content_is_storable(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path)
    digest = store.put(b"")

    assert store.has(digest)
    assert store.get(digest) == b""
    assert store.size_of(digest) == 0


def test_put_file_streams_to_the_same_digest(tmp_path: Path) -> None:
    """A file and its bytes must land on one object, not two.

    put_file hashes while copying; if it disagreed with put(), the same input
    would be stored twice under two names and neither would be canonical.
    """
    payload = b"x" * (3 * 1024 * 1024 + 17)  # spans several chunks, unaligned
    source = tmp_path / "big.dat"
    source.write_bytes(payload)

    store = ObjectStore(tmp_path / "store")
    assert store.put_file(source) == digest_bytes(payload)
    assert store.get(digest_bytes(payload)) == payload


def test_put_file_leaves_no_temporary_behind(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "store")
    source = tmp_path / "in.txt"
    source.write_text("hello")

    store.put_file(source)
    store.put_file(source)  # second one takes the already-present branch

    assert list((tmp_path / "store" / "tmp").iterdir()) == []


def test_an_object_is_read_only_on_disk(tmp_path: Path) -> None:
    """Immutability is a filesystem fact, not a convention."""
    store = ObjectStore(tmp_path)
    digest = store.put(b"frozen")

    assert store.path_for(digest).stat().st_mode & 0o222 == 0


def test_a_malformed_digest_cannot_name_a_path_outside_the_store(
    tmp_path: Path,
) -> None:
    """The shape is validated before the filesystem is touched.

    A digest arrives from a record, i.e. potentially from data. Traversal must
    fail as a bad digest, not resolve to somewhere interesting.
    """
    store = ObjectStore(tmp_path)
    for bad in (
        "sha256:../../etc/passwd",
        "sha256:" + "AB" * 32,  # uppercase is not the format written
        "sha256:abc",
        "md5:" + "a" * 64,
        "a" * 64,
        "",
    ):
        with pytest.raises(BadDigest):
            store.path_for(bad)


def test_missing_object_raises_object_not_found(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path)
    absent = digest_bytes(b"never stored")

    assert not store.has(absent)
    with pytest.raises(ObjectNotFound):
        store.get(absent)
    with pytest.raises(ObjectNotFound):
        store.size_of(absent)
    with pytest.raises(ObjectNotFound):
        store.open(absent)


def test_verify_catches_content_that_drifted(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path)
    digest = store.put(b"original")

    path = store.path_for(digest)
    path.chmod(0o644)
    path.write_bytes(b"tampered")

    with pytest.raises(CorruptObject):
        store.verify(digest)
    assert store.verify_all() == [digest]


def test_verify_all_is_clean_on_an_intact_store(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path)
    for i in range(5):
        store.put(f"object {i}".encode())

    assert len(store) == 5  # the count is what makes the empty list mean something
    assert store.verify_all() == []


def test_iter_digests_reconstructs_the_names_from_the_layout(
    tmp_path: Path,
) -> None:
    store = ObjectStore(tmp_path)
    stored = {store.put(f"payload {i}".encode()) for i in range(4)}

    assert set(store.iter_digests()) == stored
    assert all(is_digest(d) for d in stored)


def test_an_empty_store_iterates_without_existing(tmp_path: Path) -> None:
    store = ObjectStore(tmp_path / "not-created-yet")

    assert list(store.iter_digests()) == []
    assert len(store) == 0
    assert store.verify_all() == []
