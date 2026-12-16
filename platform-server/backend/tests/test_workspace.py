"""The Workspace page's two routes, read by the backend itself since docker-ctrl
went: the user's own directory, and nothing past it."""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from platform_backend.main import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("PLATFORM_WORKSPACE_ROOT", str(tmp_path / "ws"))
    c = TestClient(create_app())
    token = c.get("/auth/dev-token").json()["token"]
    c.headers["Authorization"] = f"Bearer {token}"
    me = c.get("/me").json()
    root = tmp_path / "ws" / me["user_id"]
    root.mkdir(parents=True, exist_ok=True)
    (root / "run").mkdir()
    (root / "run" / "pw.out").write_text("total energy = -1.0\n")
    (root / ".hidden").write_text("no")
    (tmp_path / "outside.txt").write_text("secret")
    os.symlink(tmp_path / "outside.txt", root / "leak.txt")
    return c


def test_the_tree_lists_the_workspace_and_hides_what_it_must(client):
    tree = client.get("/workspace/tree").json()
    names = {c["name"] for c in tree["children"]}
    assert names == {"run"}                      # no .hidden, no link leading out
    (run,) = tree["children"]
    assert run["children"][0] == {"name": "pw.out", "path": "run/pw.out",
                                  "is_dir": False, "size": 20}


def test_a_file_is_served_with_its_size(client):
    r = client.get("/workspace/file", params={"path": "run/pw.out"})
    assert r.status_code == 200 and r.text.startswith("total energy")
    assert r.headers["x-file-size"] == "20" and r.headers["x-file-truncated"] == "0"


@pytest.mark.parametrize("path, code", [
    ("../outside.txt", 400),        # .. resolved before being compared
    ("/etc/passwd", 404),           # absolute: taken inside the workspace, absent there
    ("leak.txt", 400),              # a link leading out
    (".hidden", 404),               # hidden entries are not served
    ("run", 400),                   # a directory is not a file
])
def test_nothing_outside_the_workspace_is_read(client, path, code):
    assert client.get("/workspace/file", params={"path": path}).status_code == code


def test_without_a_token_nothing_is_read(client):
    client.headers.pop("Authorization")
    assert client.get("/workspace/tree").status_code == 401
