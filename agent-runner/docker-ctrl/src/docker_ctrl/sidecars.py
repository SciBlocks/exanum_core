from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

import docker
import yaml
from docker.errors import APIError, ImageNotFound, NotFound
from docker.models.containers import Container
from fastapi import HTTPException
from pydantic import BaseModel

from docker_ctrl.config import RunnerSettings, get_runner_settings

log = logging.getLogger(__name__)

UserMode = Literal["host", "image"]
SidecarType = Literal["terminal", "web"]
Runtime = Literal["docker", "apptainer"]


class SidecarSpec(BaseModel):
    name: str
    display_name: str
    image: str  # OCI ref (docker) or pullable URL (apptainer: oras://, library://, docker://)
    description: str = ""
    runtime: Runtime = "docker"
    type: SidecarType = "terminal"
    user_mode: UserMode = "host"
    command: list[str] | None = None
    # Web-type only: port the container listens on and command template with
    # {session_id}/{sidecar_name}/{user_id} placeholders (substituted at start).
    web_port: int | None = None
    web_command_template: list[str] | None = None
    # Apptainer-only: optional checksum for the pulled .sif (best-effort verify).
    sif_sha256: str | None = None


@dataclass
class SidecarHandle:
    user_id: str
    session_id: str
    sidecar_name: str
    container_name: str
    image: str
    status: str
    type: str = "terminal"
    runtime: str = "docker"
    ip_address: str | None = None
    web_port: int | None = None
    # Apptainer-only: resolved local .sif path, used to build the pty argv.
    # Not exposed to the frontend response.
    sif_path: str | None = None


@dataclass
class _Registry:
    # keyed by (user_id, session_id) -> sidecar_name -> handle
    data: dict[tuple[str, str], dict[str, SidecarHandle]] = field(default_factory=dict)

    def add(self, h: SidecarHandle) -> None:
        self.data.setdefault((h.user_id, h.session_id), {})[h.sidecar_name] = h

    def remove(self, user_id: str, session_id: str, name: str) -> None:
        bucket = self.data.get((user_id, session_id))
        if bucket is not None:
            bucket.pop(name, None)

    def list(self, user_id: str, session_id: str) -> list[SidecarHandle]:
        return list(self.data.get((user_id, session_id), {}).values())

    def get(self, user_id: str, session_id: str, name: str) -> SidecarHandle | None:
        return self.data.get((user_id, session_id), {}).get(name)


def _load_catalog(path: Path) -> list[SidecarSpec]:
    if not path.exists():
        log.warning("sidecars catalog missing at %s — empty catalog", path)
        return []
    with path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    entries = raw.get("sidecars") or []
    return [SidecarSpec(**e) for e in entries]


def _sidecar_container_name(user_id: str, session_id: str, sidecar: str) -> str:
    return f"bigdft-sidecar-{user_id}-{session_id}-{sidecar}"


def _substitute_placeholders(
    arg: str,
    *,
    session_id: str,
    sidecar_name: str,
    user_id: str,
) -> str:
    # Literal replace only — avoids collisions with JSON braces in other args
    # (e.g. --ServerApp.tornado_settings={"headers":{...}}).
    return (
        arg
        .replace("{session_id}", session_id)
        .replace("{sidecar_name}", sidecar_name)
        .replace("{user_id}", user_id)
    )


class SidecarManager:
    def __init__(self, settings: RunnerSettings) -> None:
        self._settings = settings
        self._client = docker.from_env()
        self._registry = _Registry()
        self._catalog = _load_catalog(settings.sidecars_catalog)

    # ---- catalog / listing ---------------------------------------------

    def catalog(self) -> list[SidecarSpec]:
        return list(self._catalog)

    def list(self, user_id: str, session_id: str) -> list[SidecarHandle]:
        # Refresh status from Docker for active handles.
        handles = self._registry.list(user_id, session_id)
        refreshed: list[SidecarHandle] = []
        for h in handles:
            if h.runtime == "apptainer":
                # No long-lived process to inspect — handle is "running" until
                # the user stops it or the session ends.
                refreshed.append(h)
                continue
            try:
                c = self._client.containers.get(h.container_name)
                h.status = c.status
                refreshed.append(h)
            except NotFound:
                # Container disappeared (manual removal) — drop it.
                self._registry.remove(user_id, session_id, h.sidecar_name)
        return refreshed

    # ---- start / stop ---------------------------------------------------

    def start(
        self,
        user_id: str,
        session_id: str,
        name: str,
    ) -> SidecarHandle:
        spec = next((s for s in self._catalog if s.name == name), None)
        if spec is None:
            raise HTTPException(404, f"sidecar '{name}' not in catalog")

        if spec.runtime == "apptainer":
            return self._start_apptainer(user_id, session_id, spec)

        existing = self._registry.get(user_id, session_id, name)
        if existing is not None:
            try:
                c = self._client.containers.get(existing.container_name)
                if c.status in ("running", "created", "restarting"):
                    raise HTTPException(409, f"sidecar '{name}' already running")
            except NotFound:
                self._registry.remove(user_id, session_id, name)

        workspace_dir = self._settings.workspace_root / user_id
        workspace_dir.mkdir(parents=True, exist_ok=True)
        provenance_dir = self._settings.provenance_root / user_id
        provenance_dir.mkdir(parents=True, exist_ok=True)

        volumes = {
            str(workspace_dir): {"bind": "/workspace", "mode": "rw"},
            str(provenance_dir): {"bind": "/provenance", "mode": "rw"},
        }

        run_kwargs: dict = dict(
            image=spec.image,
            name=_sidecar_container_name(user_id, session_id, name),
            detach=True,
            tty=True,
            stdin_open=True,
            volumes=volumes,
            environment={
                "USER_ID": user_id,
                "SESSION_ID": session_id,
                "SIDECAR_NAME": name,
                # When running as the host UID the image has no passwd entry,
                # so HOME defaults to / (not writable). Point it at /workspace
                # so pip --user installs land somewhere accessible.
                **({"HOME": "/workspace"} if spec.user_mode == "host" else {}),
            },
            working_dir="/workspace",
            mem_limit=self._settings.container_memory,
            nano_cpus=int(self._settings.container_cpus * 1_000_000_000),
            network_mode="bridge",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            labels={
                "bigdft.user_id": user_id,
                "bigdft.session_id": session_id,
                "bigdft.sidecar_name": name,
                "bigdft.kind": "sidecar",
                "bigdft.type": spec.type,
                **(
                    {"bigdft.web_port": str(spec.web_port)}
                    if spec.type == "web" and spec.web_port is not None
                    else {}
                ),
            },
        )
        if spec.type == "web" and spec.web_command_template is not None:
            run_kwargs["command"] = [
                _substitute_placeholders(
                    arg,
                    session_id=session_id,
                    sidecar_name=name,
                    user_id=user_id,
                )
                for arg in spec.web_command_template
            ]
        elif spec.command is not None:
            run_kwargs["command"] = spec.command
        if spec.user_mode == "host":
            run_kwargs["user"] = f"{self._settings.host_uid}:{self._settings.host_gid}"

        try:
            container: Container = self._client.containers.run(**run_kwargs)
        except ImageNotFound as exc:
            raise HTTPException(
                404, f"image '{spec.image}' not available on host"
            ) from exc
        except APIError as exc:
            raise HTTPException(500, f"docker API error: {exc.explanation or exc}") from exc

        # Refresh attrs so status + network addresses reflect the running state.
        try:
            container.reload()
        except APIError:
            pass

        ip_address: str | None = None
        if spec.type == "web":
            networks = container.attrs.get("NetworkSettings", {}).get("Networks", {})
            net = networks.get("bridge") or next(iter(networks.values()), None)
            if net:
                ip_address = net.get("IPAddress") or None

        handle = SidecarHandle(
            user_id=user_id,
            session_id=session_id,
            sidecar_name=name,
            container_name=container.name,
            image=spec.image,
            status=container.status,
            type=spec.type,
            ip_address=ip_address,
            web_port=spec.web_port,
        )
        self._registry.add(handle)
        return handle

    def stop(self, user_id: str, session_id: str, name: str) -> None:
        handle = self._registry.get(user_id, session_id, name)
        # Apptainer handles have no long-lived Docker container: just drop
        # the registry entry. Any in-flight `apptainer exec` PTY has its own
        # process tree and keeps running until the user closes the terminal —
        # that's OK, it's effectively a standalone invocation.
        if handle is not None and handle.runtime == "apptainer":
            self._registry.remove(user_id, session_id, name)
            return
        container_name = handle.container_name if handle else _sidecar_container_name(
            user_id, session_id, name
        )
        try:
            c = self._client.containers.get(container_name)
            c.stop(timeout=5)
            c.remove(force=True)
        except NotFound:
            pass
        self._registry.remove(user_id, session_id, name)

    def stop_all(self, user_id: str, session_id: str) -> None:
        for h in list(self._registry.list(user_id, session_id)):
            self.stop(user_id, session_id, h.sidecar_name)

    # ---- apptainer -----------------------------------------------------

    def _start_apptainer(
        self, user_id: str, session_id: str, spec: SidecarSpec
    ) -> SidecarHandle:
        existing = self._registry.get(user_id, session_id, spec.name)
        if existing is not None and existing.status in ("pulling", "running"):
            raise HTTPException(
                409, f"sidecar '{spec.name}' already {existing.status}"
            )

        # Register the handle as "pulling" immediately, then do the pull in a
        # background thread so the POST returns in ms. First pulls of a large
        # .sif can take minutes (hundreds of MB over ORAS) — keeping that off
        # the request path avoids timeouts in the platform-server proxy and
        # gives the frontend a meaningful intermediate state to display.
        handle = SidecarHandle(
            user_id=user_id,
            session_id=session_id,
            sidecar_name=spec.name,
            container_name=f"bigdft-apptainer-{user_id}-{session_id}-{spec.name}",
            image=spec.image,
            status="pulling",
            type=spec.type,
            runtime="apptainer",
            sif_path=None,
        )
        self._registry.add(handle)
        self._launch_pull_thread(handle, spec, user_id)
        return handle

    def _launch_pull_thread(
        self, handle: SidecarHandle, spec: SidecarSpec, user_id: str
    ) -> None:
        """Pull the .sif asynchronously and flip the handle to 'running'.

        Factored out as a method so tests can monkeypatch it with a
        synchronous variant (otherwise assertions on `handle.status` race
        with the thread).
        """
        def worker() -> None:
            try:
                from docker_ctrl.apptainer import ensure_image
                sif = ensure_image(spec, user_id, self._settings)
            except Exception as exc:  # noqa: BLE001 - we want to log every failure
                log.error(
                    "apptainer pull failed for %s/%s: %s",
                    user_id, spec.name, exc,
                )
                handle.status = "failed"
                return
            handle.sif_path = str(sif)
            handle.status = "running"

        threading.Thread(
            target=worker, daemon=True, name=f"apptainer-pull-{spec.name}"
        ).start()

    # ---- pty argv resolution -------------------------------------------

    def pty_argv(
        self, user_id: str, session_id: str, name: str
    ) -> tuple[str, list[str]]:
        """Return `(runtime, argv)` for spawning a PTY into the sidecar.

        The caller (gateway-node over HTTP) spawns argv as-is; we're the
        single source of truth for how to exec into a given sidecar, so the
        gateway doesn't need to know about runtime specifics.
        """
        handle = self._registry.get(user_id, session_id, name)
        if handle is None:
            raise HTTPException(404, f"sidecar '{name}' not running")

        # Most sidecar images ship `sh` but not always `bash`; pick the best
        # available at exec time.
        shell_probe = (
            "command -v bash >/dev/null 2>&1 && exec bash -l || exec sh"
        )

        if handle.runtime == "apptainer":
            if handle.status == "pulling":
                raise HTTPException(
                    409, f"sidecar '{name}' still pulling — wait for it to finish"
                )
            if handle.status == "failed":
                raise HTTPException(
                    500,
                    f"sidecar '{name}' pull failed — stop and relaunch to retry",
                )
            if handle.sif_path is None:  # defensive
                raise HTTPException(500, "apptainer handle missing sif_path")
            workspace_dir = self._settings.workspace_root / user_id
            argv = [
                "apptainer", "exec",
                "--cleanenv",
                "--bind", f"{workspace_dir}:/workspace",
                "--pwd", "/workspace",
                handle.sif_path,
                "sh", "-c", shell_probe,
            ]
            return "apptainer", argv

        # Docker path — keep the existing docker exec behaviour.
        argv = [
            "docker", "exec", "-it",
            handle.container_name,
            "sh", "-c", shell_probe,
        ]
        return "docker", argv

    # ---- ephemeral jobs ------------------------------------------------

    def run_job(
        self,
        user_id: str,
        session_id: str,
        name: str,
        command: list[str],
        timeout_s: int = 300,
    ) -> dict:
        spec = next((s for s in self._catalog if s.name == name), None)
        if spec is None:
            raise HTTPException(404, f"sidecar '{name}' not in catalog")
        if spec.runtime == "apptainer":
            from docker_ctrl.apptainer import run_job_apptainer
            return run_job_apptainer(
                spec, user_id, session_id, command, self._settings, timeout_s
            )

        workspace_dir = self._settings.workspace_root / user_id
        workspace_dir.mkdir(parents=True, exist_ok=True)

        run_kwargs: dict = dict(
            image=spec.image,
            command=command,
            detach=True,
            volumes={
                str(workspace_dir): {"bind": "/workspace", "mode": "rw"},
            },
            environment={
                "USER_ID": user_id,
                "SESSION_ID": session_id,
                **({"HOME": "/workspace"} if spec.user_mode == "host" else {}),
            },
            working_dir="/workspace",
            mem_limit=self._settings.container_memory,
            nano_cpus=int(self._settings.container_cpus * 1_000_000_000),
            network_mode="bridge",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            labels={
                "bigdft.user_id": user_id,
                "bigdft.session_id": session_id,
                "bigdft.sidecar_name": name,
                "bigdft.kind": "job",
            },
        )
        if spec.user_mode == "host":
            run_kwargs["user"] = f"{self._settings.host_uid}:{self._settings.host_gid}"

        try:
            container: Container = self._client.containers.run(**run_kwargs)
        except ImageNotFound as exc:
            raise HTTPException(
                404, f"image '{spec.image}' not available on host"
            ) from exc

        try:
            result = container.wait(timeout=timeout_s)
            exit_code = int(result.get("StatusCode", -1))
            stdout = container.logs(stdout=True, stderr=False).decode("utf-8", "replace")
            stderr = container.logs(stdout=False, stderr=True).decode("utf-8", "replace")
        finally:
            try:
                container.remove(force=True)
            except APIError:
                pass

        return {
            "exit_code": exit_code,
            "stdout": stdout,
            "stderr": stderr,
            "image": spec.image,
        }


@lru_cache
def get_sidecar_manager() -> SidecarManager:
    return SidecarManager(get_runner_settings())
