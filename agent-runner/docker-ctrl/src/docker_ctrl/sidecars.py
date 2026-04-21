from __future__ import annotations

import logging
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


class SidecarSpec(BaseModel):
    name: str
    display_name: str
    image: str
    description: str = ""
    user_mode: UserMode = "host"
    command: list[str] | None = None


@dataclass
class SidecarHandle:
    user_id: str
    session_id: str
    sidecar_name: str
    container_name: str
    image: str
    status: str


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
            },
        )
        if spec.command is not None:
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

        handle = SidecarHandle(
            user_id=user_id,
            session_id=session_id,
            sidecar_name=name,
            container_name=container.name,
            image=spec.image,
            status=container.status,
        )
        self._registry.add(handle)
        return handle

    def stop(self, user_id: str, session_id: str, name: str) -> None:
        handle = self._registry.get(user_id, session_id, name)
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
