"""Every root in Settings is anchored on the directory the backend started in.

agent-slapsci chdirs the whole process into a pack's workspace while one of
the pack's tools runs (`PolicyToolRegistry.workdir_scope`), and `get_settings()`
builds a fresh Settings on every call. A root left relative then followed the
pack: `run_applications`, called by pybigdft, looked for the user's targets in
`<workspace>/<user>/pybigdft/execution_store` and answered "[NO TARGET]".
"""

from __future__ import annotations

from pathlib import Path

from platform_backend.core import config
from platform_backend.core.config import get_settings


def test_a_relative_root_does_not_follow_a_change_of_directory(tmp_path, monkeypatch):
    monkeypatch.delenv("PLATFORM_EXECUTION_ROOT", raising=False)
    before = get_settings().execution_root

    monkeypatch.chdir(tmp_path)
    after = get_settings().execution_root

    assert before.is_absolute()
    assert after == before == config._STARTUP_CWD / "execution_store"


def test_every_path_setting_is_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = get_settings()
    for name in type(settings).model_fields:
        value = getattr(settings, name)
        if isinstance(value, Path):
            assert value.is_absolute(), name


def test_an_absolute_root_is_kept_as_given(tmp_path, monkeypatch):
    monkeypatch.setenv("PLATFORM_EXECUTION_ROOT", str(tmp_path / "x"))
    assert get_settings().execution_root == tmp_path / "x"
