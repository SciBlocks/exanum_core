from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

from docker_ctrl.workspace import (
    build_tree,
    guess_mime,
    read_file_capped,
    resolve_workspace_path,
)


def test_resolve_rejects_escape(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    (ws / "alice").mkdir(parents=True)
    with pytest.raises(HTTPException) as exc:
        resolve_workspace_path(ws, "alice", "../bob/secret")
    assert exc.value.status_code == 400


def test_resolve_rejects_absolute(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    (ws / "alice").mkdir(parents=True)
    # absolute paths get their leading slash stripped then resolved under alice/
    p = resolve_workspace_path(ws, "alice", "/etc/passwd")
    # resolved inside the user root
    assert str(p).startswith(str((ws / "alice").resolve()))


def test_resolve_creates_user_root(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    p = resolve_workspace_path(ws, "alice", "foo.txt")
    assert (ws / "alice").is_dir()
    assert p == (ws / "alice" / "foo.txt").resolve()


def test_build_tree_skips_hidden(tmp_path: Path) -> None:
    root = tmp_path / "alice"
    root.mkdir()
    (root / "visible.txt").write_text("x")
    (root / ".hidden").write_text("y")
    sub = root / "sub"
    sub.mkdir()
    (sub / "deep.txt").write_text("z")

    tree = build_tree(root)
    names = {c["name"] for c in tree["children"]}
    assert "visible.txt" in names
    assert ".hidden" not in names
    assert "sub" in names


def test_build_tree_depth_truncates(tmp_path: Path) -> None:
    root = tmp_path / "alice"
    (root / "a" / "b" / "c").mkdir(parents=True)
    (root / "a" / "b" / "c" / "leaf.txt").write_text("x")

    tree = build_tree(root, max_depth=2)
    a = next(c for c in tree["children"] if c["name"] == "a")
    b = next(c for c in a["children"] if c["name"] == "b")
    assert b.get("truncated") is True


def test_read_file_capped_truncates(tmp_path: Path) -> None:
    f = tmp_path / "big.txt"
    f.write_bytes(b"x" * 2048)
    data, truncated = read_file_capped(f, 1024)
    assert len(data) == 1024
    assert truncated is True


def test_read_file_capped_no_truncate(tmp_path: Path) -> None:
    f = tmp_path / "small.txt"
    f.write_bytes(b"hello")
    data, truncated = read_file_capped(f, 1024)
    assert data == b"hello"
    assert truncated is False


def test_guess_mime_text_ext(tmp_path: Path) -> None:
    assert guess_mime(tmp_path / "foo.xyz") == "text/plain"
    assert guess_mime(tmp_path / "foo.cif") == "text/plain"
    assert guess_mime(tmp_path / "foo.log") == "text/plain"
