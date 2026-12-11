from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

from docker_ctrl import apptainer
from docker_ctrl.config import RunnerSettings
from docker_ctrl.sidecars import SidecarSpec


def _settings(tmp_path: Path) -> RunnerSettings:
    return RunnerSettings(
        apptainer_images_root=tmp_path / "images",
        workspace_root=tmp_path / "workspace",
        provenance_root=tmp_path / "provenance",
    )


def _spec(**over) -> SidecarSpec:
    base = dict(
        name="qe",
        display_name="QE",
        runtime="apptainer",
        image="oras://example.test/qe.sif:latest",
    )
    base.update(over)
    return SidecarSpec(**base)


class _FakeCompleted:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _fake_pull_factory(payload: bytes, log: list | None = None):
    """A subprocess.run stub covering every apptainer call a start makes.

    `log`, when given, collects each argv — which is how the instance tests
    assert on a command that produces no observable output of its own.
    """

    def fake_run(argv, *args, **kwargs):
        if log is not None:
            log.append(list(argv))
        if argv[:2] == ["apptainer", "pull"]:
            target = Path(argv[-2])
            target.write_bytes(payload)
            return _FakeCompleted(0)
        if argv[:2] == ["apptainer", "exec"]:
            return _FakeCompleted(0, stdout="hello\n", stderr="")
        if argv[:3] == ["apptainer", "instance", "list"]:
            # Everything this stub ever started is reported as running: the
            # tests that care about the opposite say so themselves.
            started = [
                a[-1] for a in (log or [])
                if a[:3] == ["apptainer", "instance", "start"]
            ]
            payload_json = {"instances": [{"instance": n} for n in started]}
            return _FakeCompleted(0, stdout=json.dumps(payload_json))
        if argv[:3] in (
            ["apptainer", "instance", "start"],
            ["apptainer", "instance", "stop"],
        ):
            return _FakeCompleted(0)
        raise AssertionError(f"unexpected argv {argv!r}")

    return fake_run


# ---- ensure_image ----------------------------------------------------------


def test_ensure_image_pulls_when_missing(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    spec = _spec()
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF-CONTENT"))

    pulled = apptainer.ensure_image(spec, "alice", settings)

    assert pulled.path == settings.apptainer_images_root / "alice" / "qe.sif"
    assert pulled.path.read_bytes() == b"SIF-CONTENT"
    # Measured even though the spec declared no digest: this is what lets a pack
    # built around this image carry a real identity instead of a mutable tag.
    assert pulled.sha256 == hashlib.sha256(b"SIF-CONTENT").hexdigest()
    assert pulled.verified is False


def test_ensure_image_skips_when_cached(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    spec = _spec()
    cache_dir = settings.apptainer_images_root / "alice"
    cache_dir.mkdir(parents=True)
    (cache_dir / "qe.sif").write_bytes(b"CACHED")

    calls: list = []

    def never_called(argv, *a, **kw):
        calls.append(argv)
        raise AssertionError("subprocess.run should not be invoked on cache hit")

    monkeypatch.setattr(subprocess, "run", never_called)

    pulled = apptainer.ensure_image(spec, "alice", settings)
    assert pulled.path.read_bytes() == b"CACHED"
    assert calls == []
    # A cache hit is measured too — otherwise the digest would depend on whether
    # the image happened to be pulled by this process.
    assert pulled.sha256 == hashlib.sha256(b"CACHED").hexdigest()


def test_ensure_image_verifies_and_repulls_on_checksum_mismatch(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _settings(tmp_path)
    good = b"GOOD-SIF"
    good_sha = hashlib.sha256(good).hexdigest()
    spec = _spec(sif_sha256=good_sha)

    # Pre-seed the cache with wrong content.
    cache_dir = settings.apptainer_images_root / "alice"
    cache_dir.mkdir(parents=True)
    (cache_dir / "qe.sif").write_bytes(b"CORRUPTED")

    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(good))

    pulled = apptainer.ensure_image(spec, "alice", settings)
    assert pulled.path.read_bytes() == good
    assert pulled.sha256 == good_sha
    assert pulled.verified is True      # the caller's digest was checked, and held


def test_ensure_image_raises_on_checksum_mismatch_after_pull(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _settings(tmp_path)
    spec = _spec(sif_sha256="deadbeef" * 8)  # 64 hex chars, but wrong
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"REAL-CONTENT"))

    with pytest.raises(HTTPException) as exc:
        apptainer.ensure_image(spec, "alice", settings)
    assert exc.value.status_code == 502
    assert "sha256 mismatch" in exc.value.detail
    # No corrupted file left behind under the final name.
    assert not (settings.apptainer_images_root / "alice" / "qe.sif").exists()


def test_ensure_image_missing_apptainer_binary(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _settings(tmp_path)
    spec = _spec()

    def fake_run(*a, **kw):
        raise FileNotFoundError("apptainer")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(HTTPException) as exc:
        apptainer.ensure_image(spec, "alice", settings)
    assert exc.value.status_code == 500
    assert "apptainer binary" in exc.value.detail


def test_ensure_image_pull_failure(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    spec = _spec()

    def fake_run(argv, *a, **kw):
        return _FakeCompleted(1, stderr="registry unreachable")

    monkeypatch.setattr(subprocess, "run", fake_run)

    with pytest.raises(HTTPException) as exc:
        apptainer.ensure_image(spec, "alice", settings)
    assert exc.value.status_code == 502
    assert "registry unreachable" in exc.value.detail


# ---- run_job_apptainer -----------------------------------------------------


def test_run_job_apptainer_argv_and_shape(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _settings(tmp_path)
    spec = _spec()

    # Pre-seed the image so ensure_image skips the pull branch.
    cache_dir = settings.apptainer_images_root / "alice"
    cache_dir.mkdir(parents=True)
    sif = cache_dir / "qe.sif"
    sif.write_bytes(b"STUB")

    captured: dict = {}

    def fake_run(argv, *a, **kw):
        captured["argv"] = argv
        captured["timeout"] = kw.get("timeout")
        return _FakeCompleted(0, stdout="ok\n", stderr="warn\n")

    monkeypatch.setattr(subprocess, "run", fake_run)

    out = apptainer.run_job_apptainer(
        spec, "alice", "sess1", ["pw.x", "-in", "water.in"], settings, timeout_s=60
    )

    assert out == {
        "exit_code": 0,
        "stdout": "ok\n",
        "stderr": "warn\n",
        "image": spec.image,
    }
    argv = captured["argv"]
    workspace = settings.workspace_root / "alice"
    assert argv[:2] == ["apptainer", "exec"]
    assert "--cleanenv" in argv
    assert "--bind" in argv
    # Identity bind: one path, the same on the host and inside the container.
    # remotemanager's transfers depend on it — they mkdir through the container
    # and then rsync to the same string on the host.
    bind_arg = argv[argv.index("--bind") + 1]
    assert bind_arg == f"{workspace}:{workspace}"
    assert "--pwd" in argv and argv[argv.index("--pwd") + 1] == str(workspace)
    assert str(sif) in argv
    # User command comes after the .sif path.
    assert argv[-3:] == ["pw.x", "-in", "water.in"]
    assert captured["timeout"] == 60


def test_run_job_apptainer_timeout(tmp_path: Path, monkeypatch) -> None:
    settings = _settings(tmp_path)
    spec = _spec()
    cache_dir = settings.apptainer_images_root / "alice"
    cache_dir.mkdir(parents=True)
    (cache_dir / "qe.sif").write_bytes(b"STUB")

    def fake_run(argv, *a, **kw):
        raise subprocess.TimeoutExpired(cmd=argv, timeout=1, output="partial")

    monkeypatch.setattr(subprocess, "run", fake_run)

    out = apptainer.run_job_apptainer(
        spec, "alice", "sess1", ["sleep", "10"], settings, timeout_s=1
    )
    assert out["exit_code"] == -1
    assert "timeout" in out["stderr"].lower()


# ---- dispatcher via SidecarManager -----------------------------------------


def _apptainer_catalog_settings(tmp_path: Path) -> RunnerSettings:
    catalog_path = tmp_path / "sidecars.yaml"
    catalog_path.write_text(
        """
sidecars:
  - name: qe
    display_name: "QE"
    runtime: apptainer
    image: oras://example.test/qe.sif:latest
  - name: alpine
    display_name: "Alpine"
    image: alpine:latest
"""
    )
    return RunnerSettings(
        sidecars_catalog=catalog_path,
        apptainer_images_root=tmp_path / "images",
        workspace_root=tmp_path / "workspace",
        provenance_root=tmp_path / "provenance",
    )


def _stub_docker_client(monkeypatch) -> None:
    from docker_ctrl import sidecars as sidecars_mod

    class _Stub:
        class containers:  # noqa: N801
            @staticmethod
            def get(name):
                raise AssertionError(
                    f"docker client must not be queried in apptainer path (got {name!r})"
                )

    monkeypatch.setattr(sidecars_mod.docker, "from_env", lambda: _Stub())


def _force_sync_pull(monkeypatch) -> None:
    """Run the start work synchronously so tests can assert on the final state.

    It calls the REAL `_pull_and_start`; only the thread goes away. The earlier
    version reimplemented the body, which is why it kept passing after the real
    one gained the instance start and the reimplementation did not.
    """
    from docker_ctrl import sidecars as sidecars_mod

    monkeypatch.setattr(
        sidecars_mod.SidecarManager,
        "_launch_pull_thread",
        lambda self, handle, spec, user_id: self._pull_and_start(
            handle, spec, user_id
        ),
    )


def test_sidecar_manager_start_apptainer_registers_handle(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF"))

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    handle = mgr.start("alice", "sess1", "qe")

    assert handle.runtime == "apptainer"
    assert handle.status == "running"
    assert handle.sif_path is not None
    assert Path(handle.sif_path).read_bytes() == b"SIF"
    assert handle.container_name.startswith("bigdft-apptainer-")
    # Registered so list() finds it.
    assert [h.sidecar_name for h in mgr.list("alice", "sess1")] == ["qe"]


def test_sidecar_manager_start_apptainer_returns_pulling_then_ready(
    tmp_path: Path, monkeypatch
) -> None:
    """Without forcing sync, the initial state must be 'pulling'; once the
    thread finishes, the handle flips to 'running' with a sif_path."""
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF"))

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    handle = mgr.start("alice", "sess1", "qe")
    # Handle is returned immediately, pull happens in a daemon thread.
    assert handle.status in ("pulling", "running")
    # Wait for the thread to settle (fake pull is instant so this is quick).
    import time
    for _ in range(200):
        if handle.status != "pulling":
            break
        time.sleep(0.01)
    assert handle.status == "running"
    assert handle.sif_path is not None


def test_sidecar_manager_start_apptainer_marks_failed_on_pull_error(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)

    def fake_run(argv, *a, **kw):
        if argv[:2] == ["apptainer", "pull"]:
            return _FakeCompleted(1, stderr="registry unreachable")
        raise AssertionError(f"unexpected {argv!r}")

    monkeypatch.setattr(subprocess, "run", fake_run)

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    handle = mgr.start("alice", "sess1", "qe")
    import time
    for _ in range(200):
        if handle.status != "pulling":
            break
        time.sleep(0.01)
    assert handle.status == "failed"
    assert handle.sif_path is None


def test_sidecar_manager_start_apptainer_rejects_double_start(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF"))

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    mgr.start("alice", "sess1", "qe")
    with pytest.raises(HTTPException) as exc:
        mgr.start("alice", "sess1", "qe")
    assert exc.value.status_code == 409


def test_sidecar_manager_stop_apptainer_stops_the_instance(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    calls: list = []
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF", calls))

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    handle = mgr.start("alice", "sess1", "qe")
    calls.clear()

    mgr.stop("alice", "sess1", "qe")  # must NOT call docker (stub would raise)

    # There is something to stop now, and stopping it takes the jobs inside with
    # it. A sidecar left running after "stop" would keep a whole container alive
    # invisibly, which is the failure the previous version had.
    assert ["apptainer", "instance", "stop", handle.instance] in calls
    assert mgr.list("alice", "sess1") == []


def test_start_launches_an_instance_with_the_identity_bind(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    calls: list = []
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF", calls))

    from docker_ctrl import sidecars as sidecars_mod

    handle = sidecars_mod.SidecarManager(settings).start("alice", "sess1", "qe")

    start = next(a for a in calls if a[:3] == ["apptainer", "instance", "start"])
    workspace = settings.workspace_root / "alice"
    assert start[start.index("--bind") + 1] == f"{workspace}:{workspace}"
    assert start[-1] == handle.instance
    assert start[-2] == handle.sif_path
    assert handle.status == "running"
    # `instance start` rejects --pwd with "unknown flag", where `exec` requires
    # it. Measured against apptainer 1.5.2, and the reason bind_args and
    # pwd_args are two helpers instead of the one convenient helper.
    assert "--pwd" not in start


def test_start_marks_failed_when_the_instance_will_not_start(
    tmp_path: Path, monkeypatch
) -> None:
    """A pulled image is not yet a sidecar.

    Before the instance existed, a handle went to "running" as soon as the bytes
    were on disk — and a job submitted into it died with the exec that started
    it, with nothing anywhere saying why.
    """
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)

    pull = _fake_pull_factory(b"SIF")

    def fake_run(argv, *a, **kw):
        if argv[:3] == ["apptainer", "instance", "start"]:
            return _FakeCompleted(1, stderr="overlay not supported")
        return pull(argv, *a, **kw)

    monkeypatch.setattr(subprocess, "run", fake_run)

    from docker_ctrl import sidecars as sidecars_mod

    handle = sidecars_mod.SidecarManager(settings).start("alice", "sess1", "qe")

    assert handle.status == "failed"
    assert handle.sif_sha256 is not None   # the pull itself did succeed


def test_list_marks_failed_when_the_instance_is_gone(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF"))

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    mgr.start("alice", "sess1", "qe")

    # The host rebooted, or somebody ran `apptainer instance stop` by hand.
    monkeypatch.setattr(
        "docker_ctrl.apptainer.running_instances", lambda: set()
    )
    assert mgr.list("alice", "sess1")[0].status == "failed"


def test_list_leaves_the_handle_alone_when_it_cannot_ask(
    tmp_path: Path, monkeypatch
) -> None:
    """`None` is "I could not look", not "nothing is running".

    Reading the two the same way would mark every apptainer sidecar failed the
    moment `apptainer instance list` hiccups — on an endpoint the frontend polls
    every two seconds.
    """
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF"))

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    mgr.start("alice", "sess1", "qe")

    monkeypatch.setattr("docker_ctrl.apptainer.running_instances", lambda: None)
    assert mgr.list("alice", "sess1")[0].status == "running"


def test_instance_name_survives_an_email_as_a_user_id(tmp_path: Path) -> None:
    """Apptainer rejects most punctuation, and a user id is often an address.

    Unsanitised, the instance could not be started — and, worse, could not be
    stopped, since `stop` addresses it by the same name.
    """
    name = apptainer.instance_name("alice@example.org", "sess-1", "pack-quantum_espresso")

    assert name == "bigdft-alice-example.org-sess-1-pack-quantum_espresso"
    assert all(c.isalnum() or c in "-_." for c in name)


def test_sidecar_manager_pty_argv_apptainer(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"SIF"))

    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    handle = mgr.start("alice", "sess1", "qe")

    runtime, argv = mgr.pty_argv("alice", "sess1", "qe")

    assert runtime == "apptainer"
    assert argv[:2] == ["apptainer", "exec"]
    assert "--cleanenv" in argv
    # The terminal JOINS the running instance rather than starting a private
    # copy of the image: that is what lets a shell see the processes a submitted
    # job left behind.
    assert f"instance://{handle.instance}" in argv
    assert handle.sif_path not in argv
    # No --bind: the instance already carries its mounts. --pwd stays, because
    # an exec inherits the caller's directory, not the instance's.
    assert "--bind" not in argv
    assert argv[argv.index("--pwd") + 1] == str(settings.workspace_root / "alice")
    # Shell probe at the tail so bash is preferred but sh is the fallback.
    assert argv[-3] == "sh" and argv[-2] == "-c"
    assert "bash" in argv[-1] and "sh" in argv[-1]


def test_sidecar_manager_pty_argv_not_running_raises(
    tmp_path: Path, monkeypatch
) -> None:
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    from docker_ctrl import sidecars as sidecars_mod

    mgr = sidecars_mod.SidecarManager(settings)
    with pytest.raises(HTTPException) as exc:
        mgr.pty_argv("alice", "sess1", "qe")
    assert exc.value.status_code == 404


def test_sidecar_manager_pty_argv_rejects_while_pulling(
    tmp_path: Path, monkeypatch
) -> None:
    """With the real (async) pull path, the handle is 'pulling' immediately
    after start(). pty_argv must refuse with 409 until the pull flips it to
    'running'."""
    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)

    from docker_ctrl import sidecars as sidecars_mod

    # Neutralise the thread launcher so the handle stays in 'pulling' state
    # for the duration of this test — avoids race with the daemon thread.
    def no_op_launch(self, handle, spec, user_id):
        pass

    monkeypatch.setattr(
        sidecars_mod.SidecarManager, "_launch_pull_thread", no_op_launch
    )

    mgr = sidecars_mod.SidecarManager(settings)
    mgr.start("alice", "sess1", "qe")
    with pytest.raises(HTTPException) as exc:
        mgr.pty_argv("alice", "sess1", "qe")
    assert exc.value.status_code == 409
    assert "pulling" in exc.value.detail


def test_sidecar_manager_pty_argv_docker_runtime(
    tmp_path: Path, monkeypatch
) -> None:
    """Docker path must still build a classic `docker exec -it` argv."""
    settings = _apptainer_catalog_settings(tmp_path)

    # Stub a minimal docker client that lets start() create a container and
    # list() refresh it without real docker on the host.
    from docker_ctrl import sidecars as sidecars_mod

    class _FakeContainer:
        def __init__(self, name):
            self.name = name
            self.status = "running"
            self.attrs = {"NetworkSettings": {"Networks": {}}}

        def reload(self):  # noqa: D401 - mimic docker-py
            pass

    class _FakeContainers:
        def __init__(self):
            self._by_name = {}

        def run(self, **kwargs):
            c = _FakeContainer(kwargs["name"])
            self._by_name[c.name] = c
            return c

        def get(self, name):
            from docker.errors import NotFound

            if name not in self._by_name:
                raise NotFound(f"no container {name}")
            return self._by_name[name]

    class _FakeClient:
        def __init__(self):
            self.containers = _FakeContainers()

    monkeypatch.setattr(sidecars_mod.docker, "from_env", lambda: _FakeClient())

    mgr = sidecars_mod.SidecarManager(settings)
    handle = mgr.start("alice", "sess1", "alpine")
    assert handle.runtime == "docker"

    runtime, argv = mgr.pty_argv("alice", "sess1", "alpine")
    assert runtime == "docker"
    assert argv[:3] == ["docker", "exec", "-it"]
    assert argv[3] == handle.container_name


def test_sidecar_manager_run_job_routes_apptainer(
    tmp_path: Path, monkeypatch
) -> None:
    """SidecarManager.run_job should delegate to run_job_apptainer when the
    spec's runtime is 'apptainer', without touching the Docker client."""
    # Build a catalog file with a single apptainer entry.
    catalog_path = tmp_path / "sidecars.yaml"
    catalog_path.write_text(
        """
sidecars:
  - name: qe
    display_name: "QE"
    runtime: apptainer
    image: oras://example.test/qe.sif:latest
"""
    )
    settings = RunnerSettings(
        sidecars_catalog=catalog_path,
        apptainer_images_root=tmp_path / "images",
        workspace_root=tmp_path / "workspace",
        provenance_root=tmp_path / "provenance",
    )

    # Avoid constructing a real docker client.
    from docker_ctrl import sidecars as sidecars_mod

    class _StubDockerClient:
        pass

    monkeypatch.setattr(sidecars_mod.docker, "from_env", lambda: _StubDockerClient())

    called: dict = {}

    def fake_run_job_apptainer(spec, user_id, session_id, cmd, s, timeout_s):
        called["spec_name"] = spec.name
        called["user_id"] = user_id
        called["cmd"] = cmd
        called["timeout"] = timeout_s
        return {"exit_code": 0, "stdout": "x", "stderr": "", "image": spec.image}

    monkeypatch.setattr(
        "docker_ctrl.apptainer.run_job_apptainer", fake_run_job_apptainer
    )

    mgr = sidecars_mod.SidecarManager(settings)
    out = mgr.run_job("alice", "sess1", "qe", ["pw.x"], timeout_s=42)

    assert out["exit_code"] == 0
    assert called == {
        "spec_name": "qe",
        "user_id": "alice",
        "cmd": ["pw.x"],
        "timeout": 42,
    }


def test_a_pull_with_no_expected_digest_is_still_measured(
    tmp_path: Path, monkeypatch
) -> None:
    """The gap this closes: before, the hash was computed only to VERIFY a digest
    the caller already had. An image pulled without one went unmeasured, and the
    pack built around it carried a tag for an identity — which is mutable, so two
    pulls six months apart are not comparable and nothing says so."""
    settings = _settings(tmp_path)
    spec = _spec()                       # no sif_sha256
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"FRESH"))

    pulled = apptainer.ensure_image(spec, "alice", settings)

    assert pulled.sha256 == hashlib.sha256(b"FRESH").hexdigest()
    assert pulled.verified is False       # measured is not the same as vouched for


def test_the_measured_digest_reaches_the_handle(tmp_path: Path, monkeypatch) -> None:
    """What the caller reads over HTTP, and writes into the pack it is building."""
    from docker_ctrl import sidecars as sidecars_mod

    settings = _apptainer_catalog_settings(tmp_path)
    _stub_docker_client(monkeypatch)
    _force_sync_pull(monkeypatch)
    monkeypatch.setattr(subprocess, "run", _fake_pull_factory(b"IMAGE-BYTES"))

    handle = sidecars_mod.SidecarManager(settings).start("alice", "sess1", "qe")

    assert handle.status == "running"
    assert handle.sif_sha256 == hashlib.sha256(b"IMAGE-BYTES").hexdigest()
