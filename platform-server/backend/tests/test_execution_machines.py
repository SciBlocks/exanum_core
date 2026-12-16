"""No container is mounted any more, so no machine is declared.

`hpc_add_machine` is deliberately withheld from `packs/remote_execution`: the
host was the only writer of `machines.yaml`, from the containers docker-ctrl
started. With docker-ctrl gone, the agent must say "no default set" rather than
guess a target.
"""
from __future__ import annotations

from pathlib import Path

import pytest

@pytest.fixture()
def state(tmp_path, monkeypatch) -> Path:
    """Point hpc_remote's state at a temp directory for the whole test."""
    home = tmp_path / "hpc_remote_home"
    monkeypatch.setenv("HPC_REMOTE_HOME", str(home))
    return home / "machines.yaml"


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
