from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import HTTPException


_HIDDEN_PREFIX = "."
_TEXT_EXT = {
    ".py", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg",
    ".md", ".txt", ".log", ".csv", ".tsv", ".xyz", ".cif", ".pdb",
    ".sh", ".bash", ".js", ".ts", ".tsx", ".jsx", ".html", ".css",
    ".xml", ".out", ".err",
}


def resolve_workspace_path(workspace_root: Path, user_id: str, rel_path: str) -> Path:
    """Resolve `rel_path` against the user's workspace and reject escapes.

    Returns the absolute path. Raises HTTPException(400) if the resolved path
    escapes the user's workspace root (symlinks, `..`, absolute paths).
    """
    user_root = (workspace_root / user_id).resolve()
    user_root.mkdir(parents=True, exist_ok=True)

    cleaned = (rel_path or "").lstrip("/")
    target = (user_root / cleaned).resolve()
    try:
        target.relative_to(user_root)
    except ValueError as exc:
        raise HTTPException(400, "path escapes workspace") from exc
    return target


def build_tree(
    user_root: Path,
    rel_path: str = "",
    max_depth: int = 4,
    max_entries: int = 2000,
) -> dict:
    """Return a nested tree dict starting at `user_root / rel_path`.

    Each node has: name, path (relative to user_root), is_dir, size, children?
    Hidden entries (starting with `.`) are skipped. `truncated=True` is set
    on directories that were cut off by `max_depth` or `max_entries`.
    """
    counter = {"n": 0}
    base = (user_root / rel_path).resolve() if rel_path else user_root

    def rel(p: Path) -> str:
        try:
            return str(p.relative_to(user_root))
        except ValueError:
            return p.name

    def walk(p: Path, depth: int) -> dict:
        is_dir = p.is_dir()
        node: dict = {
            "name": p.name if p != user_root else "",
            "path": rel(p) if p != user_root else "",
            "is_dir": is_dir,
        }
        if not is_dir:
            try:
                node["size"] = p.stat().st_size
            except OSError:
                node["size"] = 0
            return node
        if depth >= max_depth:
            node["children"] = []
            node["truncated"] = True
            return node
        children: list[dict] = []
        try:
            items = sorted(
                p.iterdir(),
                key=lambda x: (not x.is_dir(), x.name.lower()),
            )
        except OSError:
            node["children"] = []
            return node
        for child in items:
            if child.name.startswith(_HIDDEN_PREFIX):
                continue
            counter["n"] += 1
            if counter["n"] > max_entries:
                node["truncated"] = True
                break
            children.append(walk(child, depth + 1))
        node["children"] = children
        return node

    return walk(base, 0)


def guess_mime(path: Path) -> str:
    # Check known-text extensions first: mimetypes would label .xyz as
    # chemical/x-xyz, which browsers don't render; text/plain lets the
    # frontend feed it to either 3Dmol (parsed by ext) or Monaco.
    if path.suffix.lower() in _TEXT_EXT:
        return "text/plain"
    mime, _ = mimetypes.guess_type(path.name)
    if mime:
        return mime
    return "application/octet-stream"


def read_file_capped(path: Path, max_bytes: int) -> tuple[bytes, bool]:
    """Read up to `max_bytes+1` and return (bytes_read, truncated)."""
    with path.open("rb") as fh:
        data = fh.read(max_bytes + 1)
    if len(data) > max_bytes:
        return data[:max_bytes], True
    return data, False
