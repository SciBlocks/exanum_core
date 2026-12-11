"""The list of run targets follows what is mounted, and nothing else declares it.

What these tests are really guarding is an authority: `hpc_add_machine` is
deliberately withheld from `packs/remote_execution`, so if the host does not
write `machines.yaml` nobody does — and the agent answers "no default set",
which is exactly what a user saw before this existed.
"""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from platform_backend import execution


@pytest.fixture()
def state(tmp_path, monkeypatch) -> Path:
    """Point hpc_remote's state at a temp directory for the whole test."""
    home = tmp_path / "hpc_remote_home"
    monkeypatch.setenv("HPC_REMOTE_HOME", str(home))
    return home / "machines.yaml"


def _read(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}


def _apptainer(name="pack-quantum_espresso", **over) -> dict:
    entry = {
        "sidecar_name": name,
        "container_name": f"bigdft-apptainer-alice-s1-{name}",
        "image": "oras://example.test/qe.sif:latest",
        "status": "pulling",
        "runtime": "apptainer",
        "instance": f"bigdft-alice-s1-{name}",
    }
    entry.update(over)
    return entry


# ---- registering -----------------------------------------------------------


def test_mounting_a_container_declares_it_and_makes_it_the_default(state, tmp_path):
    execution.register(_apptainer(), tmp_path / "workspace" / "alice")

    data = _read(state)
    assert data["default"] == "pack-quantum_espresso"
    machine = data["machines"]["pack-quantum_espresso"]
    assert machine["exec_prefix"] == (
        "apptainer exec instance://bigdft-alice-s1-pack-quantum_espresso bash -c"
    )


def test_the_workdir_is_absolute(state, tmp_path, monkeypatch):
    """It is handed to a shell INSIDE a container.

    `workspace_root` defaults to `./.dev/workspace`; left relative it would
    resolve against whatever directory the container happens to start in, and
    the job would write somewhere nobody looks.
    """
    monkeypatch.chdir(tmp_path)
    execution.register(_apptainer(), Path("./relative/workspace"))

    workdir = _read(state)["machines"]["pack-quantum_espresso"]["workdir"]
    assert Path(workdir).is_absolute()
    assert workdir == str((tmp_path / "relative" / "workspace").resolve())


def test_a_docker_container_is_addressed_by_its_container_name(state, tmp_path):
    """Any mounted container, not only apptainer, is a place work can run."""
    execution.register(
        _apptainer(name="jupyterlab", runtime="docker", instance=None),
        tmp_path / "ws",
    )

    machine = _read(state)["machines"]["jupyterlab"]
    assert machine["exec_prefix"] == (
        "docker exec bigdft-apptainer-alice-s1-jupyterlab bash -c"
    )


def test_the_latest_container_mounted_becomes_the_default(state, tmp_path):
    execution.register(_apptainer(name="pack-quantum_espresso"), tmp_path / "ws")
    execution.register(_apptainer(name="pack-bigdft"), tmp_path / "ws")

    data = _read(state)
    assert data["default"] == "pack-bigdft"
    assert set(data["machines"]) == {"pack-quantum_espresso", "pack-bigdft"}


def test_an_apptainer_without_an_instance_is_not_declared(state, tmp_path):
    """A machine that cannot be addressed is worse than no machine.

    The agent would try, fail obscurely, and have no way to tell a broken
    declaration from a container that is still starting.
    """
    execution.register(_apptainer(instance=None), tmp_path / "ws")

    assert _read(state).get("machines", {}) == {}


def test_an_unknown_runtime_is_not_declared(state, tmp_path):
    execution.register(_apptainer(runtime="podman"), tmp_path / "ws")

    assert _read(state).get("machines", {}) == {}


# ---- unregistering ---------------------------------------------------------


def test_stopping_a_container_removes_its_machine(state, tmp_path):
    execution.register(_apptainer(), tmp_path / "ws")
    execution.unregister("pack-quantum_espresso")

    data = _read(state)
    assert data["machines"] == {}
    assert data["default"] is None


def test_stopping_the_default_hands_the_default_to_what_is_left(state, tmp_path):
    """Otherwise `default:` names a container that is gone, and every unnamed
    call — which is every call the agent makes — goes to it."""
    execution.register(_apptainer(name="pack-quantum_espresso"), tmp_path / "ws")
    execution.register(_apptainer(name="pack-bigdft"), tmp_path / "ws")

    execution.unregister("pack-bigdft")          # the default

    data = _read(state)
    assert data["default"] == "pack-quantum_espresso"


def test_unregistering_twice_is_not_an_error(state, tmp_path):
    """A stop must not fail because the machine was already gone — nor must a
    container whose runtime had no exec prefix make its own stop fail."""
    execution.register(_apptainer(), tmp_path / "ws")
    execution.unregister("pack-quantum_espresso")
    execution.unregister("pack-quantum_espresso")


def test_registering_never_raises_on_a_broken_state_dir(tmp_path, monkeypatch):
    """A container that started is a success.

    Failing to declare it must degrade to "no target declared" — which the agent
    reports clearly — not turn a working container into an HTTP 500.
    """
    monkeypatch.setenv("HPC_REMOTE_HOME", str(tmp_path / "file-not-a-dir"))
    (tmp_path / "file-not-a-dir").write_text("in the way")

    execution.register(_apptainer(), tmp_path / "ws")      # must not raise
    execution.unregister("pack-quantum_espresso")          # nor must this


# ---------------------------------------------------------------------------
# What the head agent can see
# ---------------------------------------------------------------------------


def test_the_head_agent_reads_the_machine_the_host_declared(state, tmp_path) -> None:
    """Mounting already made it the default; the head agent could not see it.

    It had to attach `remote_execution` and delegate just to find out whether
    anything could run — so it planned against a target it could not name, and
    could not tell the user to mount one because it did not know none was there.
    `hpc_check_machine` is wired into `system_packs/conversation` for exactly this, and
    this test is that the two sides read the same file: the host writes
    machines.yaml, the agent's module object reads it.
    """
    import importlib.util
    import sys

    execution.register(_apptainer(name="pack-python", status="running"), tmp_path)
    assert _read(state).get("default") == "pack-python"

    # Loaded the way the conversation pack loads it — its own module object,
    # `file:` at the same source, as agent-slapsci gives every native entry.
    source = (
        Path(__file__).resolve().parents[3]
        / "packs"
        / "remote_execution"
        / "tools"
        / "hpc_remote"
        / "hpc_remote.py"
    )
    name = "hpc_remote_as_the_head_agent_sees_it"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    try:
        answer = module.hpc_check_machine()
    finally:
        sys.modules.pop(name, None)

    # It names the target rather than shrugging. Whether the container answers
    # is another matter — nothing is running here — but the DECLARATION is what
    # the head agent needs before it plans anything.
    assert "pack-python" in answer


def test_with_nothing_mounted_the_answer_is_no_default(state) -> None:
    """The sentence the head agent is told to relay, and the state it relays it
    from. Guessing a machine name instead is how a calculation quietly runs
    somewhere the user did not choose."""
    import importlib.util
    import sys

    source = (
        Path(__file__).resolve().parents[3]
        / "packs"
        / "remote_execution"
        / "tools"
        / "hpc_remote"
        / "hpc_remote.py"
    )
    name = "hpc_remote_empty_registry"
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    try:
        answer = module.hpc_check_machine()
    finally:
        sys.modules.pop(name, None)

    assert "no default" in answer.lower() or "ERROR" in answer
