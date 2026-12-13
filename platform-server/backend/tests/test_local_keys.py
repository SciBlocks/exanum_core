"""Step 3 of thin-server.md: keys are set where the daemon runs, never over HTTP.

In role daemon the routes that took a key refuse it, whatever the page shows,
and the pages are told to show a command instead. `exanum-daemon key set`
writes the same store those routes used to, so the rest of the platform reads
a key the way it always did.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from platform_backend.core.config import Settings
from platform_backend.main import create_app
from platform_backend.stores import local_keys

TARGET = {"name": "aqmo", "ebservice_url": "https://eb.example.org/api/v1",
          "ebuffer_url": "https://buf.example.org/api/v1"}


@pytest.fixture
def roots(tmp_path: Path, monkeypatch) -> Path:
    for name in ("SECRETS", "EXECUTION", "WORKSPACE", "PREFERENCES", "PROVENANCE", "AUDIT"):
        monkeypatch.setenv(f"PLATFORM_{name}_ROOT", str(tmp_path / name.lower()))
    monkeypatch.setenv("PLATFORM_PACK_CATALOGUES", "[]")
    return tmp_path


def _client(monkeypatch, role: str) -> TestClient:
    monkeypatch.setenv("PLATFORM_ROLE", role)
    if role == "daemon":
        monkeypatch.setenv("PLATFORM_DAEMON_USER", "devuser")
    client = TestClient(create_app())
    token = client.get("/auth/dev-token").json()["token"]
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def test_a_daemon_refuses_a_key_sent_over_http(roots, monkeypatch):
    client = _client(monkeypatch, "daemon")
    assert client.put(f"/execution/targets/{TARGET['name']}", json=TARGET).status_code == 200

    r = client.put("/execution/targets/aqmo/key", json={"api_key": "s3cret"})
    assert r.status_code == 403
    assert "exanum-daemon key set" in r.json()["detail"]
    r = client.put("/me/tools/materials.materials_project/api-key",
                   json={"env_name": "MP_API_KEY", "value": "s3cret"})
    assert r.status_code == 403
    assert not list((roots / "secrets").rglob("*.json"))


def test_a_daemon_tells_the_pages_to_show_a_command(roots, monkeypatch):
    client = _client(monkeypatch, "daemon")
    listed = client.put(f"/execution/targets/{TARGET['name']}", json=TARGET).json()
    assert listed["key_entry"] == {"mode": "local", "command": "exanum-daemon key set"}
    assert listed["targets"][0]["key_command"] == "exanum-daemon key set haps:aqmo"
    assert client.get("/me/tools").json()["key_entry"]["mode"] == "local"


def test_a_single_host_platform_keeps_its_forms(roots, monkeypatch):
    client = _client(monkeypatch, "single")
    client.put(f"/execution/targets/{TARGET['name']}", json=TARGET)
    listed = client.put("/execution/targets/aqmo/key", json={"api_key": "s3cret"}).json()
    assert listed["key_entry"] == {"mode": "form"}
    assert listed["targets"][0]["has_key"] is True
    assert "key_command" not in listed["targets"][0]


def test_the_daemon_command_line_sets_what_the_pages_read(roots, monkeypatch, capsys):
    cli = pytest.importorskip("exanum_daemon.cli")
    client = _client(monkeypatch, "daemon")
    client.put(f"/execution/targets/{TARGET['name']}", json=TARGET)

    state = roots / "daemon.json"
    monkeypatch.setenv("EXANUM_DAEMON_STATE", str(state))
    state.write_text(json.dumps({"owner": "devuser",
                                 "secrets_root": str(roots / "secrets"),
                                 "execution_root": str(roots / "execution")}))

    def run(*argv, stdin=""):
        monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
        with pytest.raises(SystemExit) as exit_:
            cli.main(list(argv))
        return exit_.value.code

    assert run("key", "set", "haps:aqmo", "--stdin", stdin="s3cret\n") == 0
    assert client.get("/execution/targets").json()["targets"][0]["has_key"] is True

    assert run("key", "set", "tool:materials.materials_project:MP_API_KEY", "--stdin",
               stdin="mp-key\n") == 0
    assert run("key", "list") == 0
    out = capsys.readouterr().out
    assert "set     haps:aqmo" in out
    assert "set     tool:materials.materials_project:MP_API_KEY" in out
    assert "s3cret" not in out and "mp-key" not in out

    assert run("key", "unset", "haps:aqmo") == 0
    assert client.get("/execution/targets").json()["targets"][0]["has_key"] is False
    assert run("key", "set", "nonsense", "--stdin", stdin="x\n") == 2


def test_a_key_for_a_target_not_yet_declared_is_kept_with_a_note(roots):
    settings = Settings()
    warnings = local_keys.set_key(settings, "devuser", "haps:later", "k")
    assert warnings and "no target 'later'" in warnings[0]
    assert ("haps:later", True) not in local_keys.list_keys(settings, "devuser")


@pytest.mark.parametrize("spec", ["haps:", "haps:Bad Name", "tool:x", "tool::ENV", "ssh:foo"])
def test_a_malformed_spec_is_refused(spec):
    with pytest.raises(ValueError):
        local_keys.parse(spec)
