from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from docker_ctrl.acl import apply_default_acls, setfacl_available


def test_setfacl_available_type() -> None:
    assert isinstance(setfacl_available(), bool)


@pytest.mark.skipif(
    not shutil.which("setfacl"), reason="setfacl not installed on host"
)
def test_apply_default_acls_succeeds(tmp_path: Path) -> None:
    d = tmp_path / "ws"
    d.mkdir()
    ok = apply_default_acls(d, os.getuid(), os.getgid())
    # With the current user's own uid/gid the call must succeed.
    assert ok is True


def test_apply_returns_false_when_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("docker_ctrl.acl.setfacl_available", lambda: False)
    d = tmp_path / "ws"
    d.mkdir()
    assert apply_default_acls(d, 1000, 1000) is False
