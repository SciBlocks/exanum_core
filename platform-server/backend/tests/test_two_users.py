"""Step 4 of thin-server.md: two users, two daemons, neither reaches the other.

A real thin server, and each user's daemon as a real `exanum-daemon connect`
PROCESS — its own environment, its own stores — because that is what isolates
them: a daemon's owner and roots are read from its process, and two daemons in
one process would share both. Alice has a pack, a target, a key and a job;
every request Bob makes is checked to come back from Bob's daemon with none of
them, and Bob's daemon going away must answer Bob with 503, never with Alice's.

Mock sign-in: tokens are minted as the mock backend mints them. The Keycloak
path (`exanum-daemon login`, the page's PKCE flow) is checked by hand against
infra/keycloak, recorded in the note.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import uvicorn
from jose import jwt

pytest.importorskip("exanum_daemon")

from execution_kit import JobStore  # noqa: E402
from execution_kit.model import Application, JobRecord, Status  # noqa: E402

from platform_backend.core.auth import get_auth_backend  # noqa: E402
from platform_backend.core.config import get_settings  # noqa: E402
from platform_backend.relay import hub as relay  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
DAEMON = Path(sys.executable).with_name("exanum-daemon")


def _token(user: str, *, daemon: bool = False) -> str:
    """The page's token, or with *daemon* the one the relay accepts (azp)."""
    now = datetime.now(timezone.utc)
    claims = {"sub": user, "aud": "bigdft-platform-dev", "name": user,
              "iat": int(now.timestamp()),
              "exp": int((now + timedelta(hours=1)).timestamp())}
    if daemon:
        claims["azp"] = get_settings().keycloak_daemon_client_id
    return jwt.encode(claims, get_settings().mock_secret, algorithm="HS256")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _daemon_env(home: Path, user: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PLATFORM_")}
    env.update({
        "UV_NO_SYNC": "1", "EXANUM_DAEMON_TOKEN": _token(user, daemon=True),
        "EXANUM_DAEMON_STATE": str(home / "state.json"),
        "EXANUM_DAEMON_CREDENTIALS": str(home / "credentials.json"),
        "PLATFORM_PACK_CATALOGUES": "[]",
        "PLATFORM_SYSTEM_PACKS_ROOT": str(REPO / "system_packs"),
        "PLATFORM_METHODS_ROOT": str(REPO / "method_library"),
        "PLATFORM_SERVER_CONFIG_PATH": str(REPO / "platform-server/backend/server_config.example.yaml"),
    })
    for name in ("PACKS", "WORKSPACE", "EXECUTION", "SECRETS", "PROVENANCE",
                 "PREFERENCES", "AUDIT", "CAPSULE", "OBJECT"):
        env[f"PLATFORM_{name}_ROOT"] = str(home / name.lower())
    return env


@pytest.fixture
def two_daemons(tmp_path: Path, monkeypatch):
    if not DAEMON.is_file():
        pytest.skip("exanum-daemon is not installed in this environment")
    monkeypatch.setenv("PLATFORM_ROLE", "server")
    monkeypatch.setenv("PLATFORM_ALLOW_MOCK", "1")      # a test server, reachable by nobody
    monkeypatch.setenv("PLATFORM_PACK_CATALOGUES", "[]")
    get_auth_backend.cache_clear()
    monkeypatch.setattr(relay, "hub", relay.DaemonHub())
    from platform_backend import main

    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(main.create_app(), host="127.0.0.1", port=port,
                                        log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.05)

    # Alice already has things of her own before her daemon starts.
    alice, bob = tmp_path / "alice", tmp_path / "bob"
    (alice / "packs").mkdir(parents=True)
    (bob / "packs").mkdir(parents=True)
    shutil.copytree(REPO / "packs/diamond_catalog", alice / "packs/diamond_catalog",
                    symlinks=True)
    JobStore(alice / "execution" / "alice" / "jobs").save(JobRecord(
        handle="job-of-alice", backend="fake", target="aqmo", job_id="1",
        application=Application(name="bigdft", mime_type="application/x-bigdft"),
        arguments={}, argv=[], status=Status.FAILED, collection_error="test record"))

    procs, logs = {}, {}
    for name, home in (("alice", alice), ("bob", bob)):
        logs[name] = open(home / "daemon.log", "w")
        procs[name] = subprocess.Popen(
            [str(DAEMON), "connect", f"http://127.0.0.1:{port}"],
            cwd=home, env=_daemon_env(home, name), stdout=logs[name], stderr=subprocess.STDOUT)

    browser = {name: httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=30,
                                  headers={"Authorization": f"Bearer {_token(name)}"})
               for name in ("alice", "bob")}
    deadline = time.monotonic() + 60
    for name in ("alice", "bob"):
        while not browser[name].get("/daemon/status").json().get("connected"):
            assert procs[name].poll() is None, (home / "daemon.log").read_text()
            assert time.monotonic() < deadline, f"{name}'s daemon never connected"
            time.sleep(0.2)
    try:
        yield browser, procs, {"alice": alice, "bob": bob}
    finally:
        for p in procs.values():
            p.terminate()
        for p in procs.values():
            try:
                p.wait(timeout=20)
            except subprocess.TimeoutExpired:
                p.kill()
        for f in logs.values():
            f.close()
        for c in browser.values():
            c.close()
        srv.should_exit = True


def _key(home: Path, *argv: str, stdin: str = "") -> subprocess.CompletedProcess:
    env = _daemon_env(home, home.name)
    return subprocess.run([str(DAEMON), "key", *argv], env=env, input=stdin,
                          capture_output=True, text=True, timeout=60)


def test_neither_user_reaches_the_other(two_daemons):
    browser, procs, homes = two_daemons
    alice, bob = browser["alice"], browser["bob"]

    # Each is answered by their own daemon.
    assert alice.get("/daemon/ping").json()["user"] == "alice"
    assert bob.get("/daemon/ping").json()["user"] == "bob"

    # Packs: Alice's own pack is hers.
    assert "diamond_catalog" in {p["name"] for p in alice.get("/packs").json()["packs"]}
    assert "diamond_catalog" not in {p["name"] for p in bob.get("/packs").json()["packs"]}

    # Targets and keys: declared by Alice, set on Alice's machine.
    target = {"name": "aqmo", "ebservice_url": "https://eb.example.org/api/v1",
              "ebuffer_url": "https://buf.example.org/api/v1"}
    assert alice.put("/execution/targets/aqmo", json=target).status_code == 200
    done = _key(homes["alice"], "set", "haps:aqmo", "--stdin", stdin="alice-secret\n")
    assert done.returncode == 0, done.stderr
    assert alice.get("/execution/targets").json()["targets"][0]["has_key"] is True
    assert bob.get("/execution/targets").json()["targets"] == []
    listed = _key(homes["bob"], "list")
    assert "haps:aqmo" not in listed.stdout and "alice-secret" not in listed.stdout

    # Jobs.
    assert [j["handle"] for j in alice.get("/execution/jobs").json()["jobs"]] == ["job-of-alice"]
    assert bob.get("/execution/jobs").json()["jobs"] == []

    # Files: nothing of Alice's under Bob's roots, on disk.
    bob_files = "\n".join(str(p) for p in homes["bob"].rglob("*"))
    assert "alice-secret" not in bob_files and "job-of-alice" not in bob_files
    for path in homes["bob"].rglob("*"):
        if path.is_file() and path.suffix in (".json", ".yaml", ".log"):
            assert "alice-secret" not in path.read_text(errors="replace")

    # Bob's daemon gone: Bob is told so, and is never served by Alice's.
    procs["bob"].terminate()
    procs["bob"].wait(timeout=20)
    deadline = time.monotonic() + 10
    while bob.get("/daemon/status").json().get("connected"):
        assert time.monotonic() < deadline
        time.sleep(0.1)
    r = bob.get("/execution/targets")
    assert r.status_code == 503 and r.json()["error"] == "daemon_not_connected"
    assert alice.get("/daemon/ping").json()["user"] == "alice"


def test_a_daemon_cannot_be_reached_under_another_name(two_daemons):
    """A token decides whose daemon a request reaches — nothing in the request does."""
    browser, _, _ = two_daemons
    bob = browser["bob"]
    for attempt in ({"X-User": "alice"}, {"Cookie": "bigdft_panel_token=forged"}):
        r = bob.get("/daemon/ping", headers=attempt)
        assert r.json()["user"] == "bob"
    anonymous = httpx.get(str(bob.base_url) + "/execution/targets",
                          cookies={"bigdft_panel_token": "not-a-token"})
    assert anonymous.status_code == 401
