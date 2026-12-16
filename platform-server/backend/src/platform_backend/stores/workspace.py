"""The user's workspace, as the Workspace page browses it: a tree and a file.

It used to be read by docker-ctrl, which the platform no longer has
(documentation/security/remaining-work.md: JupyterLab, the terminals and
docker-ctrl removed). The daemon runs on the machine that holds the workspace,
so it reads it itself — with the same two rules: nothing outside the user's
directory (a path is resolved, symlinks and `..` included, before it is
compared), and nothing hidden.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from platform_backend.core.auth import AuthenticatedUser, require_user
from platform_backend.core.config import Settings, get_settings

router = APIRouter(prefix="/workspace", tags=["workspace"])

TREE_MAX_DEPTH = 6
TREE_MAX_ENTRIES = 2000
FILE_MAX_BYTES = 10 * 1024 * 1024

_HIDDEN_PREFIX = "."
#: Served as text/plain: mimetypes labels .xyz chemical/x-xyz, which a browser
#: will not render, and the page picks its viewer by extension anyway.
_TEXT_EXT = {
    ".py", ".yaml", ".yml", ".json", ".toml", ".ini", ".cfg",
    ".md", ".txt", ".log", ".csv", ".tsv", ".xyz", ".cif", ".pdb",
    ".sh", ".bash", ".js", ".ts", ".tsx", ".jsx", ".html", ".css",
    ".xml", ".out", ".err",
}


def user_root(settings: Settings, user_id: str) -> Path:
    root = (settings.workspace_root / user_id).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve(root: Path, rel_path: str) -> Path:
    """*rel_path* inside *root*, or HTTP 400: resolved first, then compared."""
    target = (root / (rel_path or "").lstrip("/")).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise HTTPException(400, "path escapes the workspace") from exc
    if any(part.startswith(_HIDDEN_PREFIX) for part in target.relative_to(root).parts):
        raise HTTPException(404, "not found")
    return target


def build_tree(root: Path, base: Path, max_depth: int, max_entries: int) -> dict:
    """A nested tree from *base*: name, path (relative to *root*), is_dir, size,
    children; `truncated` where `max_depth` or `max_entries` cut it off."""
    counter = 0

    def walk(p: Path, depth: int) -> dict:
        nonlocal counter
        node: dict = {"name": "" if p == root else p.name,
                      "path": "" if p == root else str(p.relative_to(root)),
                      "is_dir": p.is_dir()}
        if not node["is_dir"]:
            try:
                node["size"] = p.stat().st_size
            except OSError:
                node["size"] = 0
            return node
        if depth >= max_depth:
            node["children"], node["truncated"] = [], True
            return node
        try:
            items = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        except OSError:
            node["children"] = []
            return node
        children = []
        for child in items:
            if child.name.startswith(_HIDDEN_PREFIX):
                continue
            # A link leading out of the workspace is not followed, nor shown.
            try:
                child.resolve().relative_to(root)
            except ValueError:
                continue
            counter += 1
            if counter > max_entries:
                node["truncated"] = True
                break
            children.append(walk(child, depth + 1))
        node["children"] = children
        return node

    return walk(base, 0)


def guess_mime(path: Path) -> str:
    if path.suffix.lower() in _TEXT_EXT:
        return "text/plain"
    mime, _ = mimetypes.guess_type(path.name)
    return mime or "application/octet-stream"


@router.get("/tree")
async def workspace_tree(
    path: str = "",
    depth: int | None = None,
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    root = user_root(settings, user.user_id)
    base = resolve(root, path)
    if not base.is_dir():
        raise HTTPException(404, "not a directory")
    return build_tree(root, base, min(depth or TREE_MAX_DEPTH, TREE_MAX_DEPTH),
                      TREE_MAX_ENTRIES)


@router.get("/file")
async def workspace_file(
    path: str = Query(..., min_length=1),
    user: AuthenticatedUser = Depends(require_user),
    settings: Settings = Depends(get_settings),
) -> Response:
    target = resolve(user_root(settings, user.user_id), path)
    if not target.exists():
        raise HTTPException(404, "file not found")
    if target.is_dir():
        raise HTTPException(400, "path is a directory")
    with target.open("rb") as fh:
        data = fh.read(FILE_MAX_BYTES + 1)
    truncated = len(data) > FILE_MAX_BYTES
    return Response(content=data[:FILE_MAX_BYTES], media_type=guess_mime(target),
                    headers={"X-File-Size": str(target.stat().st_size),
                             "X-File-Truncated": "1" if truncated else "0"})
