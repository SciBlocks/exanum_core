"""Content-addressed object store — the referent of provenance's hashes.

`ProvenanceRecord` carries `script_hash`, `stdout_hash`, `code_artifact_hash`,
`arguments_hash`, `result_hash`. Until this module nothing kept the bytes those
names stand for, so a record said that something *existed* without saying what
it *was*: it could not be read back, and no run in this repository was
replayable from it. A hash with no referent is a promise, not evidence.

**The digest format is a compatibility constraint, not a style.**
`"sha256:<hex>"` over the UTF-8 encoding of the text is exactly what
`platform_backend.conversation.chat` has been writing into records all along. Records
produced before this store therefore index it unchanged. Change the format and
every hash already on disk stops resolving.

**The filesystem is the index.** No manifest, no sidecar database: a second
listing of what `objects/` already states would be a second source of truth, and
it is the one that drifts.

An object is immutable by construction — its name is the hash of its content —
and the store makes that a filesystem fact (mode `0o444`) rather than a
convention.

What belongs in here is what a capsule must carry to be replayable: inputs,
scripts, prompts, tool arguments and results. Large outputs stay outside and
travel as a hash plus an address — see `Architecture.md` §8, *inputs are
complete, outputs are referential*. The store enforces no size policy; the
caller decides what is worth keeping.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from pathlib import Path
from typing import BinaryIO, Iterator

ALGORITHM = "sha256"
PREFIX = f"{ALGORITHM}:"

# 64 lowercase hex characters, and nothing else. A digest reaching this module
# comes out of a record, i.e. potentially out of data: it is resolved to a path
# and must never be able to name one outside the store.
_DIGEST_RE = re.compile(rf"^{ALGORITHM}:([0-9a-f]{{64}})$")

# Streaming chunk for file ingestion. Large enough that the syscall overhead
# disappears, small enough that a big input never sits in memory whole.
_CHUNK = 1024 * 1024


class BadDigest(ValueError):
    """The string is not a digest this store can address."""


class ObjectNotFound(KeyError):
    """No object is stored under that digest."""

    def __str__(self) -> str:  # KeyError's repr quotes its argument
        return str(self.args[0]) if self.args else ""


class CorruptObject(RuntimeError):
    """The bytes on disk do not hash to the name they are stored under."""


def digest_bytes(data: bytes) -> str:
    """The store's name for these bytes, whether or not they are stored."""
    return PREFIX + hashlib.sha256(data).hexdigest()


def digest_text(text: str) -> str:
    """The store's name for this text.

    UTF-8, because that is what the existing records were hashed with.
    """
    return digest_bytes(text.encode("utf-8"))


def is_digest(value: str) -> bool:
    return bool(_DIGEST_RE.match(value))


class ObjectStore:
    """Blobs addressed by the hash of their content.

    The root is passed in rather than derived: whether the store is shared or
    one per user is a deployment decision, and it belongs to the caller that
    knows the user. The backend keeps one per user, matching `provenance_root`.
    """

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)
        self._objects = self.root / "objects"
        # Temporaries live under the same root so that `os.replace` is a rename
        # within one filesystem, which is the only case where it is atomic.
        self._tmp = self.root / "tmp"

    # ── addressing ───────────────────────────────────────────────────────

    def path_for(self, digest: str) -> Path:
        """Where that digest lives, whether or not anything is there yet.

        Raises `BadDigest` before touching the filesystem: validating the shape
        first is what keeps a malformed digest from naming a path outside the
        root.
        """
        match = _DIGEST_RE.match(digest)
        if match is None:
            raise BadDigest(f"not a {ALGORITHM} digest: {digest!r}")
        hex_digest = match.group(1)
        # Two characters of fan-out, as git does it: one directory per object
        # would put millions of entries in one place.
        return self._objects / hex_digest[:2] / hex_digest[2:]

    def has(self, digest: str) -> bool:
        return self.path_for(digest).is_file()

    def size_of(self, digest: str) -> int:
        path = self.path_for(digest)
        if not path.is_file():
            raise ObjectNotFound(digest)
        return path.stat().st_size

    # ── writing ──────────────────────────────────────────────────────────

    def put(self, data: bytes) -> str:
        """Store these bytes; return their digest. Idempotent."""
        digest = digest_bytes(data)
        target = self.path_for(digest)
        if target.is_file():
            return digest
        self._install(data, target)
        return digest

    def put_text(self, text: str) -> str:
        """Store this text as UTF-8; return its digest.

        The one to call from provenance writers: the digest it returns is the
        same string those writers used to compute by hand, so a call site
        gains a referent without changing what it records.
        """
        return self.put(text.encode("utf-8"))

    def put_file(self, path: Path | str) -> str:
        """Store a file's contents by streaming; return the digest.

        Hashes while copying, because the digest is not known until the last
        byte and reading the file twice would let it change in between.
        """
        source = Path(path)
        hasher = hashlib.sha256()
        self._tmp.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=self._tmp)
        tmp_path = Path(tmp_name)
        try:
            with open(fd, "wb") as out, source.open("rb") as src:
                while chunk := src.read(_CHUNK):
                    hasher.update(chunk)
                    out.write(chunk)
            digest = PREFIX + hasher.hexdigest()
            target = self.path_for(digest)
            if target.is_file():
                return digest
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.chmod(0o444)
            os.replace(tmp_path, target)
            tmp_path = None  # type: ignore[assignment]  # renamed, not ours
            return digest
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink()

    def _install(self, data: bytes, target: Path) -> None:
        """Write bytes atomically under `target`.

        Via a temporary and `os.replace`: a half-written file under a name that
        claims a digest is corruption that survives, which is worse than an
        object that is simply missing.
        """
        self._tmp.mkdir(parents=True, exist_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=self._tmp)
        tmp_path = Path(tmp_name)
        try:
            with open(fd, "wb") as out:
                out.write(data)
            tmp_path.chmod(0o444)
            os.replace(tmp_path, target)
        except BaseException:
            if tmp_path.exists():
                tmp_path.unlink()
            raise

    # ── reading ──────────────────────────────────────────────────────────

    def get(self, digest: str) -> bytes:
        """The bytes stored under this digest.

        Does **not** re-hash: the name was verified when the object was
        installed, and paying for a full re-read on every access would make
        callers avoid the store. Later corruption is a filesystem event —
        `verify` and `verify_all` are how you look for it, deliberately.
        """
        path = self.path_for(digest)
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise ObjectNotFound(digest) from None

    def get_text(self, digest: str) -> str:
        return self.get(digest).decode("utf-8")

    def open(self, digest: str) -> BinaryIO:
        """A binary stream over the object, for content too large to hold."""
        path = self.path_for(digest)
        try:
            return path.open("rb")
        except FileNotFoundError:
            raise ObjectNotFound(digest) from None

    # ── integrity ────────────────────────────────────────────────────────

    def verify(self, digest: str) -> None:
        """Re-hash one object; raise `CorruptObject` if it has drifted."""
        hasher = hashlib.sha256()
        with self.open(digest) as handle:
            while chunk := handle.read(_CHUNK):
                hasher.update(chunk)
        actual = PREFIX + hasher.hexdigest()
        if actual != digest:
            raise CorruptObject(f"{digest} contains {actual}")

    def iter_digests(self) -> Iterator[str]:
        """Every digest currently stored, in no particular order."""
        if not self._objects.is_dir():
            return
        for shard in sorted(self._objects.iterdir()):
            if not shard.is_dir():
                continue
            for entry in sorted(shard.iterdir()):
                if entry.is_file():
                    yield PREFIX + shard.name + entry.name

    def verify_all(self) -> list[str]:
        """Re-hash the whole store; return the digests that no longer match.

        An empty list is the answer only if the store is non-empty — the
        `dead_letters = 0` lesson: a check that inspected nothing reports the
        same thing as a check that found nothing wrong. Use `len(store)`.
        """
        corrupt = []
        for digest in self.iter_digests():
            try:
                self.verify(digest)
            except CorruptObject:
                corrupt.append(digest)
        return corrupt

    def __len__(self) -> int:
        return sum(1 for _ in self.iter_digests())

    def __repr__(self) -> str:
        return f"ObjectStore({str(self.root)!r})"
