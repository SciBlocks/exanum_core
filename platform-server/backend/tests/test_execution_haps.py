"""Execution on HAPS, through execution-kit: targets, the run_* tools, collection.

On execution-kit's FakeBackend: what is worth testing here is the bridge — who
is asking, where the key comes from, where outputs land, what provenance gets —
not HAPS, which execution-kit tests against a real one.
"""

from __future__ import annotations

import os

import pytest
import execution_kit.tools as run_tools
from execution_kit import Application, FakeBackend, Status, set_backend_factory
from fastapi.testclient import TestClient
from provenance import ObjectStore

from platform_backend.core.config import get_settings
from platform_backend.execution import jobs, runs, targets
from platform_backend.main import create_app

KEY = "haps-key-that-must-never-be-shown"

ECHO = Application(
    name="echo", mime_type="application/x-echo", code="echo --published",
    arguments=["name", "timeout"], inputs=["inputs.tar.gz"], outputs=["outputs.tar.gz"],
    results=["exit_code"], accepts={"inputs.tar.gz": ["{name}.yaml", "*.xyz"]},
)


def _echo(arguments, given, made):
    for path in given.rglob("*"):
        if path.is_file():
            (made / f"out-{path.name}").write_bytes(path.read_bytes())
    (made / f"log-{arguments['name']}.yaml").write_text(f"timeout: {arguments['timeout']}\n")
    return {"exit_code": "0"}


@pytest.fixture()
def env(tmp_path, monkeypatch):
    for name, sub in (("WORKSPACE_ROOT", "workspace"), ("EXECUTION_ROOT", "execution"),
                      ("SECRETS_ROOT", "secrets"), ("OBJECT_ROOT", "objects"),
                      ("METHODS_ROOT", "library")):
        monkeypatch.setenv(f"PLATFORM_{name}", str(tmp_path / sub))
    monkeypatch.setenv("PLATFORM_EXECUTION_COLLECT_INTERVAL_S", "0")
    monkeypatch.setenv("PLATFORM_PACKS_ROOT", os.environ["PLATFORM_PACKS_ROOT"])
    fakes: dict[str, FakeBackend] = {}

    def factory(target):
        fake = fakes.setdefault(target.name, FakeBackend(target=target.name))
        if not fake.applications():
            fake.publish(ECHO, _echo)
        fake.seen_target = target            # what the platform handed the transport
        return fake

    set_backend_factory(factory)
    jobs.install_resolver()          # create_app does it too; some tests call the tools alone
    yield fakes
    set_backend_factory(None)


@pytest.fixture()
def client(env):
    return TestClient(create_app())


@pytest.fixture()
def auth(client):
    return {"Authorization": f"Bearer {client.get('/auth/dev-token').json()['token']}"}


def _declare(client, auth, name="local", key=KEY):
    body = {"name": name, "ebservice_url": "http://127.0.0.1:8100/api/v1",
            "ebuffer_url": "http://127.0.0.1:8101/api/v1"}
    assert client.put(f"/execution/targets/{name}", json=body, headers=auth).status_code == 200
    if key:
        r = client.put(f"/execution/targets/{name}/key", json={"api_key": key}, headers=auth)
        assert r.status_code == 200
        return r.json()
    return client.get("/execution/targets", headers=auth).json()


def _workdir(user="devuser", sub=""):
    root = get_settings().workspace_root / user / sub
    root.mkdir(parents=True, exist_ok=True)
    return root


def _inputs(directory):
    (directory / "h2.yaml").write_text("dft: {hgrids: 0.4}\n")
    (directory / "posinp.xyz").write_text("2\n\nH 0 0 0\nH 0 0 0.74\n")
    (directory / "notes.txt").write_text("not an input\n")


# ── the targets: the user's control ────────────────────────────────────────


def test_the_key_is_stored_and_never_served_back(client, auth):
    listed = _declare(client, auth)
    (target,) = listed["targets"]
    assert target["has_key"] is True
    assert KEY not in client.get("/execution/targets", headers=auth).text
    assert listed["default"] == "local", "the first target is the default"


def test_the_backend_gets_the_key_from_the_secrets_store(client, auth, env):
    _declare(client, auth)
    backend = jobs.backend(get_settings(), "devuser")
    assert backend.seen_target.api_key.get_secret_value() == KEY


def test_deleting_a_target_deletes_its_key(client, auth):
    _declare(client, auth)
    assert client.delete("/execution/targets/local", headers=auth).status_code == 200
    assert targets.credential(get_settings(), "devuser", "local") is None


@pytest.mark.parametrize("name, url", [("Bad Name", "http://x"), ("ok", "file:///etc/passwd")])
def test_a_target_is_refused_on_a_bad_name_or_url(client, auth, name, url):
    body = {"name": name, "ebservice_url": url, "ebuffer_url": url}
    assert client.put(f"/execution/targets/{name}", json=body, headers=auth).status_code == 400


# ── the tools: who is asking comes from _root ──────────────────────────────


def test_without_a_target_the_agent_is_told_to_ask_the_user(env):
    out = run_tools.run_applications(_root=str(_workdir()))
    assert out.startswith("[NO TARGET]")


def test_without_a_key_the_agent_is_told_so(client, auth):
    _declare(client, auth, key=None)
    assert run_tools.run_applications(_root=str(_workdir())).startswith("[NO KEY]")


def test_applications_are_listed_with_their_signature(client, auth):
    _declare(client, auth)
    out = run_tools.run_applications(_root=str(_workdir()))
    assert "echo" in out and "['name', 'timeout']" in out and "served" in out
    assert KEY not in out


def test_a_job_goes_out_and_its_outputs_come_back_into_its_directory(client, auth, env):
    _declare(client, auth)
    root = _workdir(sub="pybigdft")                  # a pack's compartment
    run = root / "h2"
    run.mkdir()
    _inputs(run)

    out = run_tools.run_submit("echo", {"timeout": "60", "name": "h2"}, directory="h2",
                               _root=str(root))
    assert out.startswith("[SUBMITTED]"), out
    (record,) = list(jobs.store(get_settings(), "devuser"))
    assert record.argv == ["h2", "60"]
    assert set(record.inputs["inputs.tar.gz"]) == {"h2.yaml", "posinp.xyz"}, \
        "only what the application accepts is sent"
    assert record.destination == str(run.resolve())

    env["local"].run_pending()
    report = run_tools.run_result(record.handle, wait_s=0, _root=str(root))

    assert report.startswith("[COMPLETED]"), report
    assert "exit_code=0" in report
    assert (run / "log-h2.yaml").read_text() == "timeout: 60\n"
    assert (run / "out-posinp.xyz").exists()


def test_the_collector_brings_outputs_home_without_being_asked(client, auth, env):
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    run_tools.run_submit("echo", {"name": "h2", "timeout": "1"}, _root=str(root))
    env["local"].run_pending()

    jobs.collect_all(get_settings())

    (record,) = list(jobs.store(get_settings(), "devuser"))
    assert record.status is Status.COMPLETED and record.collected
    assert (root / "log-h2.yaml").exists()


def test_a_destination_edited_outside_the_workspace_is_not_written(client, auth, env, tmp_path):
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    run_tools.run_submit("echo", {"name": "h2", "timeout": "1"}, _root=str(root))
    store = jobs.store(get_settings(), "devuser")
    (record,) = list(store)
    store.save(record.model_copy(update={"destination": str(tmp_path / "elsewhere")}))
    env["local"].run_pending()

    jobs.collect_all(get_settings())

    assert not store.get(record.handle).collected
    assert not (tmp_path / "elsewhere").exists()


def test_one_user_cannot_read_another_users_job(client, auth):
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    run_tools.run_submit("echo", {"name": "h2", "timeout": "1"}, _root=str(root))
    (record,) = list(jobs.store(get_settings(), "devuser"))

    other = run_tools.run_result(record.handle, wait_s=0, _root=str(_workdir("mallory")))
    assert other.startswith("[ERROR] no job")


def test_a_working_directory_outside_the_workspaces_is_refused(env, tmp_path):
    out = run_tools.run_applications(_root=str(tmp_path / "somewhere"))
    assert "outside the platform's workspaces" in out


def test_a_directory_leaving_the_working_directory_is_refused(client, auth):
    _declare(client, auth)
    out = run_tools.run_submit("echo", {"name": "h2", "timeout": "1"}, directory="../..",
                               _root=str(_workdir(sub="pack")))
    assert out.startswith("[ERROR]") and "relative" in out


def test_arguments_sent_as_json_text_are_accepted(client, auth):
    """Models send an object as a JSON string about as often as as an object."""
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    out = run_tools.run_submit("echo", '{"name": "h2", "timeout": "5"}', _root=str(root))
    assert out.startswith("[SUBMITTED]"), out


def test_a_missing_argument_is_reported_not_sent(client, auth):
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    out = run_tools.run_submit("echo", {"name": "h2"}, _root=str(root))
    assert out.startswith("[ERROR]") and "missing ['timeout']" in out
    assert list(jobs.store(get_settings(), "devuser")) == []


def test_a_cancelled_job_says_so(client, auth):
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    run_tools.run_submit("echo", {"name": "h2", "timeout": "1"}, _root=str(root))
    (record,) = list(jobs.store(get_settings(), "devuser"))
    assert run_tools.run_cancel(record.handle, _root=str(root)).startswith("cancellation")
    assert run_tools.run_result(record.handle, wait_s=0, _root=str(root)).startswith("[CANCELLED]")


# ── provenance ─────────────────────────────────────────────────────────────


def test_a_turns_haps_jobs_reach_its_provenance_record(client, auth, tmp_path):
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    store = jobs.store(get_settings(), "devuser")
    before = store.handles()
    run_tools.run_submit("echo", {"name": "h2", "timeout": "1"}, _root=str(root))
    objects = ObjectStore(tmp_path / "objects")

    (execution,) = runs.haps_records(store, before, objects)

    (record,) = list(store)
    assert execution.backend == "fake" and execution.dataset_id == record.handle
    assert execution.url == "fake://local"
    assert execution.job_id == record.job_id
    assert objects.get_text(execution.script_hash) == "echo --published", \
        "the published command is kept, not just named"


def test_the_execution_page_reads_jobs_and_applications(client, auth, env):
    _declare(client, auth)
    root = _workdir()
    _inputs(root)
    run_tools.run_submit("echo", {"name": "h2", "timeout": "1"}, _root=str(root))

    apps = client.get("/execution/targets/local/applications", headers=auth).json()
    (listed,) = client.get("/execution/jobs", headers=auth).json()["jobs"]

    assert [a["name"] for a in apps["applications"]] == ["echo"]
    assert listed["application"].startswith("echo") and listed["status"] == "pending"
    assert listed["argv"] == ["h2", "1"]


def test_the_app_makes_execution_kits_tools_serve_its_users(env):
    import execution_kit.context as kit

    kit.set_resolver(None)
    create_app()
    assert kit._resolver is jobs.resolve


def test_a_password_account_and_a_smaller_output_buffer_are_declared_from_the_form(client, auth):
    # What the Execution page sends: every field a string, empty ones left out.
    body = {"name": "shared", "ebservice_url": "https://s.example.org/api/v1",
            "ebuffer_url": "https://b.example.org/api/v1", "publisher": "m@example.org",
            "instance": "lab", "username": "alice", "output_reserve_mb": "256"}
    assert client.put("/execution/targets/shared", json=body, headers=auth).status_code == 200
    assert client.put("/execution/targets/shared/key", json={"api_key": "pw"},
                      headers=auth).status_code == 200

    target = targets.target(get_settings(), "devuser", "shared")

    assert target.username == "alice" and target.password.get_secret_value() == "pw"
    assert target.output_reserve_mb == 256 and target.instance == "lab"
