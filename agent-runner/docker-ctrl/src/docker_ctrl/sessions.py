from __future__ import annotations

import secrets
from dataclasses import dataclass

import docker
from docker.errors import NotFound
from docker.models.containers import Container
from fastapi import HTTPException

from docker_ctrl.acl import apply_default_acls
from docker_ctrl.config import RunnerSettings


@dataclass
class SessionHandle:
    user_id: str
    session_id: str
    container_name: str
    status: str


def _container_name(user_id: str, session_id: str) -> str:
    return f"bigdft-user-{user_id}-{session_id}"


def _ensure_user_dirs(settings: RunnerSettings, user_id: str) -> None:
    ws = settings.workspace_root / user_id
    pv = settings.provenance_root / user_id
    ws.mkdir(parents=True, exist_ok=True)
    pv.mkdir(parents=True, exist_ok=True)
    if settings.acl_enabled:
        # Default ACLs grant host_uid/gid rwx on every new file, so sidecars
        # running under a different internal UID still produce files we can
        # read/write from the shell container (which runs as host_uid).
        apply_default_acls(ws, settings.host_uid, settings.host_gid)
        apply_default_acls(pv, settings.host_uid, settings.host_gid)


class SessionManager:
    def __init__(self, settings: RunnerSettings) -> None:
        self._settings = settings
        self._client = docker.from_env()

    def create(self, user_id: str) -> SessionHandle:
        session_id = secrets.token_hex(6)
        name = _container_name(user_id, session_id)
        _ensure_user_dirs(self._settings, user_id)

        volumes = {
            str(self._settings.data_dir): {"bind": "/data", "mode": "ro"},
            # The identity bind — see sidecars.py and apptainer.py. One
            # directory, one name, on both sides of the boundary.
            str(self._settings.workspace_root / user_id): {
                "bind": str(self._settings.workspace_root / user_id),
                "mode": "rw",
            },
            str(self._settings.provenance_root / user_id): {
                "bind": str(self._settings.provenance_root / user_id),
                "mode": "rw",
            },
        }
        ssh_key = self._settings.ssh_keys_root / user_id
        if ssh_key.exists():
            volumes[str(ssh_key)] = {"bind": "/home/user/.ssh", "mode": "ro"}

        environment = {
            "USER_ID": user_id,
            "SESSION_ID": session_id,
        }
        if self._settings.anthropic_api_key:
            environment["ANTHROPIC_API_KEY"] = self._settings.anthropic_api_key

        container: Container = self._client.containers.run(
            self._settings.container_image,
            name=name,
            hostname=f"exanum-{user_id}",
            detach=True,
            tty=True,
            stdin_open=True,
            volumes=volumes,
            environment=environment,
            mem_limit=self._settings.container_memory,
            nano_cpus=int(self._settings.container_cpus * 1_000_000_000),
            network_mode="bridge",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            labels={
                "bigdft.user_id": user_id,
                "bigdft.session_id": session_id,
            },
        )

        return SessionHandle(
            user_id=user_id,
            session_id=session_id,
            container_name=container.name,
            status=container.status,
        )

    def stop(self, user_id: str, session_id: str) -> None:
        name = _container_name(user_id, session_id)
        try:
            container = self._client.containers.get(name)
        except NotFound:
            return
        container.stop(timeout=5)
        container.remove(force=True)

    def detach_terminal(self, user_id: str, session_id: str) -> dict:
        """Spawn the session's main shell in a native terminal emulator."""
        from docker_ctrl.terminal_spawn import DetachError, spawn_terminal

        name = _container_name(user_id, session_id)
        try:
            self._client.containers.get(name)
        except NotFound as exc:
            raise HTTPException(404, f"session '{session_id}' not found") from exc

        shell_probe = (
            "command -v bash >/dev/null 2>&1 && exec bash -l || exec sh"
        )
        argv = ["docker", "exec", "-it", name, "sh", "-c", shell_probe]
        try:
            return spawn_terminal(argv)
        except DetachError as exc:
            raise HTTPException(503, str(exc)) from exc
