"""What a turn executed reaches the provenance record, script included.

`remote_executions` was declared in the schema from the start and written by
nobody: a record could say a conversation had submitted a job without saying
which script went to which machine. These tests are about closing that, and
about the two decisions that make the record trustworthy — the machine comes
from the registry rather than from the call (an unnamed call resolves to the
default, and the default moves), and the *script* is kept rather than the
command (the command is what was asked for; the script is what ran).
"""

from __future__ import annotations

import pytest

from provenance import ObjectStore

from platform_backend.execution import runs
# The settings harness — tmp roots for provenance, objects and the server config.
# Imported rather than moved to conftest.py: it is `autouse`, and in conftest it
# would apply to every backend test module, several of which read the real
# settings on purpose. Importing it activates it here and nowhere else.
from .test_auth_mock import _env  # noqa: F401


@pytest.fixture()
def registry(tmp_path, monkeypatch):
    """A real hpc_remote state directory, empty."""
    monkeypatch.setenv("HPC_REMOTE_HOME", str(tmp_path / "hpc_remote_home"))
    return tmp_path


def _submit(handle: str, **over) -> None:
    """Write a job the way hpc_submit writes one."""
    hpc = runs.hpc_remote_module()
    assert hpc is not None, "hpc_remote must load from the pack"
    jobs = hpc._load_jobs()
    entry = {
        "machine": "pack-quantum_espresso",
        "rundir": "/workspace/alice/.hpc_runs/" + handle,
        "command": "pw.x -in pw.in > pw.out",
        "script": "#!/bin/bash\ncd /workspace/alice\n(\npw.x -in pw.in\n) > stdout.log",
        "label": "pw.x -in pw.in",
        "scheduler": "slurm",
        "batch": True,
        "jobid": "8412901",
        "submitted": "2026-08-08T12:00:00+00:00",
        "submit_output": "Submitted batch job 8412901",
    }
    entry.update(over)
    jobs[handle] = entry
    hpc._save_jobs(jobs)


def test_no_jobs_means_no_records(registry, tmp_path) -> None:
    store = ObjectStore(tmp_path / "objects")
    assert runs.known_handles() == set()
    assert runs.records_for_new_jobs(set(), store) == []


def test_a_submitted_job_lands_in_the_record(registry, tmp_path) -> None:
    before = runs.known_handles()
    _submit("qe-20260808-120000")

    store = ObjectStore(tmp_path / "objects")
    records = runs.records_for_new_jobs(before, store)

    assert len(records) == 1
    run = records[0]
    assert run.backend == "hpc_remote"
    assert run.url == "pack-quantum_espresso"
    assert run.scheduler == "slurm"
    assert run.job_id == "8412901"
    assert run.dataset_id == "qe-20260808-120000"


def test_the_script_resolves_to_what_ran(registry, tmp_path) -> None:
    """The point of the whole thing: the record leads back to the jobscript.

    Not to `command` — that is what was asked for. The script carries the
    header, the directives, the modules and the redirections, and it is what a
    replay has to reproduce.
    """
    before = runs.known_handles()
    _submit("qe-1")

    store = ObjectStore(tmp_path / "objects")
    run = runs.records_for_new_jobs(before, store)[0]

    assert run.script_hash is not None
    recovered = store.get_text(run.script_hash)
    assert recovered.startswith("#!/bin/bash")
    assert "pw.x -in pw.in" in recovered
    assert store.verify_all() == []


def test_only_the_jobs_of_this_turn_are_recorded(registry, tmp_path) -> None:
    """A turn owns what it submitted, not what an earlier turn left behind."""
    _submit("older-job")
    before = runs.known_handles()
    _submit("this-turn")

    store = ObjectStore(tmp_path / "objects")
    records = runs.records_for_new_jobs(before, store)

    assert [r.dataset_id for r in records] == ["this-turn"]


def test_a_login_node_job_reports_no_scheduler(registry, tmp_path) -> None:
    """None is a real distinction, not a missing value: the job ran detached."""
    before = runs.known_handles()
    _submit("bg-1", scheduler=None, batch=False, jobid=None)

    store = ObjectStore(tmp_path / "objects")
    run = runs.records_for_new_jobs(before, store)[0]

    assert run.scheduler is None
    assert run.job_id is None


def test_a_job_without_a_script_gets_no_hash(registry, tmp_path) -> None:
    """Rather than a digest over `command`.

    Substituting the command for the script would let a replay reconstruct
    something that was never submitted, and nothing would say so.
    """
    before = runs.known_handles()
    _submit("legacy", script=None)

    store = ObjectStore(tmp_path / "objects")
    run = runs.records_for_new_jobs(before, store)[0]

    assert run.script_hash is None
    assert len(store) == 0


def test_hpc_submit_records_the_script_it_built(registry, tmp_path) -> None:
    """The upstream half: hpc_submit must put the script in the registry.

    Without this the field above is always None. Exercised against a real
    localhost machine, because the script is assembled inside hpc_submit and a
    fixture that wrote one would be testing itself.
    """
    hpc = runs.hpc_remote_module()
    assert hpc is not None
    remote = tmp_path / "fake_remote"
    remote.mkdir()
    assert not hpc.hpc_add_machine(
        "local", host="localhost", workdir=str(remote)
    ).startswith("ERROR")

    before = runs.known_handles()
    out = hpc.hpc_submit("echo hello from the job", machine="local", name="probe")
    assert not out.startswith("ERROR"), out

    store = ObjectStore(tmp_path / "objects")
    records = runs.records_for_new_jobs(before, store)
    assert len(records) == 1

    script = store.get_text(records[0].script_hash)
    assert "echo hello from the job" in script
    # The redirections hpc_remote adds are part of what ran and are exactly what
    # `command` would not have carried.
    assert "stdout.log" in script


def test_a_job_submitted_during_a_turn_reaches_the_record_on_disk(
    registry, tmp_path, monkeypatch
) -> None:
    """End to end, through the streaming route.

    The unit tests above call `runs` directly. This one checks the thing that
    actually has to hold: a turn that submits lands a `remote_executions` entry
    in the YAML the route writes, with a script that resolves. It is the
    assertion that would catch `handles_before` being captured in the wrong
    place — after the turn instead of before, which would silently record
    nothing and look identical from the outside.
    """
    import yaml
    from pathlib import Path

    from platform_backend.conversation import agent_session
    from . import _fake_agent as fake
    from .test_auth_mock import _client

    hpc = runs.hpc_remote_module()
    remote = tmp_path / "fake_remote"
    remote.mkdir()
    hpc.hpc_add_machine("local", host="localhost", workdir=str(remote))

    class _SubmittingController(fake.FakeController):
        """Submits while the turn runs, which is when a real agent would.

        The moment matters more than the mechanism: `send` is awaited after the
        route has taken its snapshot and before the record is written, so a
        snapshot taken anywhere else stops seeing this job.
        """

        async def send(self, text: str) -> str:
            out = hpc.hpc_submit("echo from the turn", machine="local", name="turn")
            assert not out.startswith("ERROR"), out
            return await super().send(text)

    async def _fake_controller(key, generated):
        return _SubmittingController(fake.scripted_tool_turn(), session_id=key)

    monkeypatch.setattr(agent_session, "controller_for", _fake_controller)

    client = _client()
    token = client.get("/auth/dev-token").json()["token"]
    with client.stream(
        "POST",
        "/chat/stream",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": "lance le calcul"},
    ) as resp:
        assert resp.status_code == 200
        for _ in resp.iter_lines():
            pass

    yamls = list(Path(str(tmp_path / "provenance" / "devuser")).glob("*.yaml"))
    assert len(yamls) == 1
    record = yaml.safe_load(yamls[0].read_text())

    assert len(record["remote_executions"]) == 1
    run = record["remote_executions"][0]
    assert run["backend"] == "hpc_remote"
    assert run["url"] == "local"

    store = ObjectStore(tmp_path / "objects" / "devuser")
    assert "echo from the turn" in store.get_text(run["script_hash"])
