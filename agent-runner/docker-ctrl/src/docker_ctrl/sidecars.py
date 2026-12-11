from __future__ import annotations

import logging
import os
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
from pydantic import BaseModel, Field

from docker_ctrl.config import RunnerSettings, get_runner_settings

log = logging.getLogger(__name__)

UserMode = Literal["host", "image"]
Runtime = Literal["docker", "apptainer"]
CapabilityKind = Literal["terminal", "web", "native"]


class TerminalCap(BaseModel):
    # Empty today — presence = capability. Kept as a model so future shell
    # preferences can slot in without a schema break.
    model_config = {"extra": "forbid"}


class WebCap(BaseModel):
    model_config = {"extra": "forbid"}
    port: int
    # Placeholders: {session_id} {sidecar_name} {user_id} substituted at start.
    command_template: list[str] | None = None


class NativeCap(BaseModel):
    model_config = {"extra": "forbid"}
    # Optional override of the container's startup command — the GUI binary.
    # When None, falls back to SidecarSpec.command (e.g. a keep-alive loop).
    command: list[str] | None = None
    # Mount /tmp/.X11-unix into the container (Unix X socket path).
    x11_socket: bool = True
    # --ipc=host (needed by Qt/GTK apps that use shared memory).
    ipc_host: bool = True
    # --net=host (rare; most X11 apps don't need it when /tmp/.X11-unix is mounted).
    net_host: bool = False


class Capabilities(BaseModel):
    model_config = {"extra": "forbid"}
    terminal: TerminalCap | None = None
    web: WebCap | None = None
    native: NativeCap | None = None

    def as_list(self) -> list[str]:
        """Return capability names in a stable order for labels and API."""
        return [
            k for k in ("terminal", "web", "native")
            if getattr(self, k) is not None
        ]


def _default_capabilities() -> Capabilities:
    return Capabilities(terminal=TerminalCap())


class SidecarSpec(BaseModel):
    name: str
    display_name: str
    image: str  # OCI ref (docker) or pullable URL (apptainer: oras://, library://, docker://)
    description: str = ""
    runtime: Runtime = "docker"
    user_mode: UserMode = "host"
    # Fallback command when no capability provides one (e.g. `sleep infinity`
    # for a terminal-only sidecar that would otherwise exit immediately).
    command: list[str] | None = None
    capabilities: Capabilities = Field(default_factory=_default_capabilities)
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
    capabilities: list[str] = field(default_factory=lambda: ["terminal"])
    runtime: str = "docker"
    ip_address: str | None = None
    web_port: int | None = None
    # Apptainer-only: resolved local .sif path, used to build the pty argv.
    # Not exposed to the frontend response.
    sif_path: str | None = None
    # Apptainer-only: the running instance this handle stands for. Kept beside
    # `container_name` rather than reusing it, because the two obey different
    # naming rules — Apptainer rejects punctuation Docker accepts — and one
    # string quietly serving both is how a user id with an "@" in it becomes an
    # instance that cannot be stopped.
    instance: str | None = None
    # Apptainer-only: the digest of the bytes that were actually received,
    # measured at pull. Exposed, unlike sif_path: it is what lets the caller
    # write a real identity into a pack built around this image, and what tells
    # a second caller that the cached .sif is the same one.
    sif_sha256: str | None = None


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
        # Asked once for the whole listing rather than per handle: it is a
        # subprocess, and this endpoint is polled every two seconds while a pull
        # is in flight. None means the question could not be asked, which is not
        # the same answer as "nothing is running" — see `running_instances`.
        live: set[str] | None = None
        if any(h.runtime == "apptainer" for h in handles):
            from docker_ctrl.apptainer import running_instances

            live = running_instances()

        refreshed: list[SidecarHandle] = []
        for h in handles:
            if h.runtime == "apptainer":
                # A handle still pulling has no instance yet, and must not be
                # judged against a list it cannot be in.
                if h.status == "running" and live is not None and h.instance:
                    if h.instance not in live:
                        # The instance died under us — the host rebooted, or
                        # somebody ran `apptainer instance stop`. Say so rather
                        # than keep reporting "running": a terminal opened on it
                        # would fail with a message about nothing in particular.
                        h.status = "failed"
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
        spec: SidecarSpec | None = None,
    ) -> SidecarHandle:
        """Start *name*, either from this runner's catalog or from a carried spec.

        Two sources, deliberately. ``sidecars.yaml`` holds the generic
        environments — a shell, a Python, a JupyterLab — which belong to the
        platform and know nothing about any particular code. A *specialist*
        container belongs to the pack that wraps it, and its identity lives in
        that pack's own ``container:`` block: image, measured digest, code
        version. Declaring it here as well would be a second copy of a fact that
        already exists, with a mutable tag where the pack has a digest.

        So the caller may carry the spec instead of naming one. This runner is
        the user's own machine under the BYOC model, and running the image its
        own backend points at is what it is there for.
        """
        if spec is None:
            spec = next((s for s in self._catalog if s.name == name), None)
        if spec is None:
            raise HTTPException(404, f"sidecar '{name}' not in catalog")
        if spec.name != name:
            raise HTTPException(400, f"carried spec names '{spec.name}', not '{name}'")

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

        run_kwargs = self._build_docker_run_kwargs(spec, user_id, session_id, name)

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
        if spec.capabilities.web is not None:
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
            capabilities=spec.capabilities.as_list(),
            ip_address=ip_address,
            web_port=spec.capabilities.web.port if spec.capabilities.web else None,
        )
        self._registry.add(handle)

        # Fire the native GUI command in the background, with readiness probe
        # and retry: if the image is still initialising (apk add, etc.) the
        # binary may not be on PATH yet. The thread polls `command -v <bin>`
        # until it resolves, then fires the real exec detached. Users can
        # always click « Relancer » manually from the native tab.
        if spec.capabilities.native is not None and spec.capabilities.native.command is not None:
            self._launch_native_with_retry(
                container, spec.capabilities.native.command, name,
            )

        return handle

    def _launch_native_with_retry(
        self,
        container: Container,
        cmd: list[str],
        sidecar_name: str,
        *,
        max_attempts: int = 20,
        delay_s: float = 1.5,
    ) -> None:
        """Poll until `cmd[0]` resolves on PATH, then exec it detached."""
        import shlex
        import time

        def worker() -> None:
            probe_cmd = ["sh", "-c", f"command -v {shlex.quote(cmd[0])}"]
            for attempt in range(max_attempts):
                try:
                    probe = container.exec_run(probe_cmd)
                except APIError as exc:
                    log.warning(
                        "native probe failed for %s (container gone?): %s",
                        sidecar_name, exc,
                    )
                    return
                if probe.exit_code == 0:
                    try:
                        container.exec_run(cmd, detach=True)
                        log.info(
                            "native command launched for %s after %d probe(s)",
                            sidecar_name, attempt + 1,
                        )
                    except APIError as exc:
                        log.warning(
                            "native exec failed for %s: %s (user can retry)",
                            sidecar_name, exc,
                        )
                    return
                time.sleep(delay_s)
            log.warning(
                "native command '%s' never appeared on PATH in %s after %ds — "
                "check image install script and docker logs",
                cmd[0], sidecar_name, int(max_attempts * delay_s),
            )

        threading.Thread(
            target=worker, daemon=True, name=f"native-launch-{sidecar_name}",
        ).start()

    # ---- native re-launch -----------------------------------------------

    def launch_native(self, user_id: str, session_id: str, name: str) -> dict:
        """Re-exec the native GUI command into an already-running sidecar.

        Used when the user closed the X11 window and wants it back without
        restarting the whole container.
        """
        handle = self._registry.get(user_id, session_id, name)
        if handle is None:
            raise HTTPException(404, f"sidecar '{name}' not running")
        if "native" not in handle.capabilities:
            raise HTTPException(400, f"sidecar '{name}' has no native capability")
        spec = next((s for s in self._catalog if s.name == name), None)
        if (
            spec is None
            or spec.capabilities.native is None
            or spec.capabilities.native.command is None
        ):
            raise HTTPException(
                400,
                f"sidecar '{name}' has no native.command to launch — "
                "set one in the catalog to enable relaunch",
            )
        try:
            container = self._client.containers.get(handle.container_name)
        except NotFound as exc:
            raise HTTPException(404, f"container for '{name}' is gone") from exc

        import shlex
        cmd = spec.capabilities.native.command
        # Probe first: a manual « Relancer » clicked before the image finished
        # its setup (apk add, pip install, …) would otherwise bubble up an
        # opaque 400 from docker's exec engine. 503 with a clear message
        # signals "try again in a moment" rather than "permanent failure".
        try:
            probe = container.exec_run(
                ["sh", "-c", f"command -v {shlex.quote(cmd[0])}"],
            )
        except APIError as exc:
            raise HTTPException(
                500, f"container probe failed: {exc.explanation or exc}"
            ) from exc
        if probe.exit_code != 0:
            raise HTTPException(
                503,
                f"'{cmd[0]}' n'est pas encore disponible dans le conteneur — "
                "l'image termine probablement son installation ; "
                "réessayez dans quelques secondes",
            )

        try:
            container.exec_run(cmd, detach=True)
        except APIError as exc:
            raise HTTPException(
                500, f"native launch failed: {exc.explanation or exc}"
            ) from exc
        return {"status": "launched", "command": cmd}

    def _build_docker_run_kwargs(
        self, spec: SidecarSpec, user_id: str, session_id: str, name: str
    ) -> dict:
        workspace_dir = self._settings.workspace_root / user_id
        workspace_dir.mkdir(parents=True, exist_ok=True)
        provenance_dir = self._settings.provenance_root / user_id
        provenance_dir.mkdir(parents=True, exist_ok=True)

        volumes: dict = {
            # THE IDENTITY BIND. The workspace is mounted at its own path, not
            # renamed to /workspace — the rule `apptainer.py` states and docker
            # used to break.
            #
            # A renaming bind gives one directory two names, and anything
            # crossing the boundary then has to know which one it holds. Two
            # things do. `platform_backend.execution.machines` declares this directory as
            # the machine's workdir, and it can only know the HOST path — under
            # the old bind a job then tried `mkdir /home/<user>/…` inside the
            # container and got "Permission denied", which reads as a rights
            # problem and is a naming one. And `hpc_fetch` rsyncs on the host,
            # because rsync cannot address a container: it would pull from a
            # host /workspace that does not exist.
            str(workspace_dir): {"bind": str(workspace_dir), "mode": "rw"},
            str(provenance_dir): {"bind": str(provenance_dir), "mode": "rw"},
        }
        environment: dict[str, str] = {
            "USER_ID": user_id,
            "SESSION_ID": session_id,
            "SIDECAR_NAME": name,
            # Running as host UID means no passwd entry and HOME defaults to /
            # (not writable). Point it at the workspace for pip --user etc.
            **({"HOME": str(workspace_dir)} if spec.user_mode == "host" else {}),
        }
        labels: dict[str, str] = {
            "bigdft.user_id": user_id,
            "bigdft.session_id": session_id,
            "bigdft.sidecar_name": name,
            "bigdft.kind": "sidecar",
            "bigdft.capabilities": ",".join(spec.capabilities.as_list()),
        }

        run_kwargs: dict = dict(
            image=spec.image,
            name=_sidecar_container_name(user_id, session_id, name),
            detach=True,
            tty=True,
            stdin_open=True,
            volumes=volumes,
            environment=environment,
            working_dir=str(workspace_dir),
            mem_limit=self._settings.container_memory,
            nano_cpus=int(self._settings.container_cpus * 1_000_000_000),
            network_mode="bridge",
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            labels=labels,
        )
        if spec.user_mode == "host":
            run_kwargs["user"] = f"{self._settings.host_uid}:{self._settings.host_gid}"

        # Web capability: expose the listen port in a label so gateway-node can
        # route without re-reading the catalog.
        web_cap = spec.capabilities.web
        if web_cap is not None:
            labels["bigdft.web_port"] = str(web_cap.port)

        # Native capability: inject X11 env + mounts + ipc/net toggles. The
        # container's process renders on the host's $DISPLAY; no browser pane.
        native_cap = spec.capabilities.native
        if native_cap is not None:
            host_display = os.environ.get("DISPLAY") or ""
            host_wayland = os.environ.get("WAYLAND_DISPLAY") or ""
            if not host_display and not host_wayland:
                log.warning(
                    "native sidecar '%s' starting with no DISPLAY/WAYLAND_DISPLAY "
                    "in docker-ctrl's environment — the window won't appear",
                    spec.name,
                )
            environment["DISPLAY"] = host_display
            # Defensive for Qt apps; harmless for others.
            environment["QT_X11_NO_MITSHM"] = "1"
            if native_cap.x11_socket:
                volumes["/tmp/.X11-unix"] = {"bind": "/tmp/.X11-unix", "mode": "rw"}
            xauth = os.environ.get("XAUTHORITY") or os.path.expanduser("~/.Xauthority")
            if os.path.exists(xauth):
                volumes[xauth] = {"bind": "/tmp/.Xauthority", "mode": "ro"}
                environment["XAUTHORITY"] = "/tmp/.Xauthority"
            if native_cap.ipc_host:
                run_kwargs["ipc_mode"] = "host"
            if native_cap.net_host:
                run_kwargs["network_mode"] = "host"

        # Main-command precedence: web template > spec.command. `native.command`
        # is NOT the main command — it's `docker exec -d`'d after the container
        # is up (so closing the GUI window doesn't tear down the sidecar and
        # the user can relaunch it from the native tab).
        cmd: list[str] | None = None
        if web_cap is not None and web_cap.command_template is not None:
            cmd = [
                _substitute_placeholders(
                    arg, session_id=session_id, sidecar_name=name, user_id=user_id,
                )
                for arg in web_cap.command_template
            ]
        elif spec.command is not None:
            cmd = spec.command
        if cmd is not None:
            run_kwargs["command"] = cmd

        return run_kwargs

    def stop(self, user_id: str, session_id: str, name: str) -> None:
        handle = self._registry.get(user_id, session_id, name)
        # An apptainer sidecar is now a running instance, so there is something
        # to stop — and stopping it takes everything inside with it, submitted
        # jobs included. That is the correct reading of "stop this container",
        # and it is why the frontend asks before doing it.
        if handle is not None and handle.runtime == "apptainer":
            if handle.instance:
                from docker_ctrl.apptainer import stop_instance

                stop_instance(handle.instance)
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

        # Register the handle as "pulling" immediately, then do the pull AND the
        # instance start in a background thread so the POST returns in ms. First
        # pulls of a large .sif can take minutes (hundreds of MB over ORAS) —
        # keeping that off the request path avoids timeouts in the
        # platform-server proxy and gives the frontend a meaningful intermediate
        # state to display. The instance start joins the same thread because the
        # frontend already polls for the pull, and "pulling" -> "running" keeps
        # meaning "ready to be used" with nothing new to teach it.
        if spec.capabilities.web is not None or spec.capabilities.native is not None:
            raise HTTPException(
                400,
                f"sidecar '{spec.name}': web/native capabilities are not yet "
                "supported with runtime=apptainer (terminal only for now)",
            )

        from docker_ctrl.apptainer import instance_name

        handle = SidecarHandle(
            user_id=user_id,
            session_id=session_id,
            sidecar_name=spec.name,
            container_name=f"bigdft-apptainer-{user_id}-{session_id}-{spec.name}",
            image=spec.image,
            status="pulling",
            capabilities=spec.capabilities.as_list(),
            runtime="apptainer",
            sif_path=None,
            instance=instance_name(user_id, session_id, spec.name),
        )
        self._registry.add(handle)
        self._launch_pull_thread(handle, spec, user_id)
        return handle

    def _launch_pull_thread(
        self, handle: SidecarHandle, spec: SidecarSpec, user_id: str
    ) -> None:
        """Run :meth:`_pull_and_start` off the request path.

        Split from the work it runs so a test can call that work synchronously
        — assertions on `handle.status` otherwise race the thread. The split is
        the whole point: the previous version inlined the body here, so the test
        helper had to reimplement it, and the reimplementation went on passing
        after the real one grew a step it did not have.
        """
        threading.Thread(
            target=self._pull_and_start,
            args=(handle, spec, user_id),
            daemon=True,
            name=f"apptainer-start-{spec.name}",
        ).start()

    def _pull_and_start(
        self, handle: SidecarHandle, spec: SidecarSpec, user_id: str
    ) -> None:
        """Pull the .sif, start the instance, and flip the handle to 'running'.

        Every failure lands on `status = "failed"` and a log line: this runs with
        nobody to raise to, and a handle stuck on "pulling" forever is the one
        outcome the frontend cannot explain to anyone.
        """
        from docker_ctrl.apptainer import ensure_image, start_instance, workspace_dir

        try:
            pulled = ensure_image(spec, user_id, self._settings)
        except Exception as exc:  # noqa: BLE001 - we want to log every failure
            log.error(
                "apptainer pull failed for %s/%s: %s", user_id, spec.name, exc
            )
            handle.status = "failed"
            return
        handle.sif_path = str(pulled.path)
        # Carried back so the caller can write a MEASURED digest into the pack it
        # is building around this image. A pack whose digest was never measured
        # has a tag for an identity, and a tag is mutable.
        handle.sif_sha256 = pulled.sha256

        # The .sif on disk is not yet a sidecar. Only once the instance runs can
        # a job be started inside it and outlive the call that started it —
        # which is the whole reason this step exists.
        try:
            start_instance(
                pulled.path,
                handle.instance or "",
                workspace_dir(user_id, self._settings),
            )
        except Exception as exc:  # noqa: BLE001 - same reason as above
            log.error(
                "apptainer instance start failed for %s/%s: %s",
                user_id, spec.name, exc,
            )
            handle.status = "failed"
            return
        handle.status = "running"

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
        if "terminal" not in handle.capabilities:
            raise HTTPException(
                400,
                f"sidecar '{name}' has no terminal capability "
                f"(declared: {', '.join(handle.capabilities) or 'none'})",
            )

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
            if not handle.instance:  # defensive
                raise HTTPException(500, "apptainer handle missing an instance")
            # `instance://`, not the .sif: the terminal joins the sidecar that
            # is already running instead of starting a private copy of the
            # image. It is what makes a shell see the processes a submitted job
            # left behind — two `apptainer exec <sif>` invocations share a
            # filesystem and nothing else.
            #
            # No --bind: the instance carries the mounts it was started with,
            # and repeating them here would be a second place to keep right.
            # --pwd is not in that category — an exec inherits the caller's
            # directory, never the instance's. See `apptainer.pwd_args`.
            from docker_ctrl.apptainer import pwd_args, workspace_dir

            argv = [
                "apptainer", "exec",
                "--cleanenv",
                *pwd_args(workspace_dir(user_id, self._settings)),
                f"instance://{handle.instance}",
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

    # ---- detach to native terminal -------------------------------------

    def detach_terminal(self, user_id: str, session_id: str, name: str) -> dict:
        """Spawn this sidecar's PTY in a native terminal emulator on the host.

        Reuses `pty_argv` so shell detection (bash vs sh) and runtime specifics
        (apptainer bind mounts) stay in one place.
        """
        from docker_ctrl.terminal_spawn import DetachError, spawn_terminal

        _, argv = self.pty_argv(user_id, session_id, name)
        try:
            return spawn_terminal(argv)
        except DetachError as exc:
            raise HTTPException(503, str(exc)) from exc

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
                # The identity bind, as above and for the same reasons.
                str(workspace_dir): {"bind": str(workspace_dir), "mode": "rw"},
            },
            environment={
                "USER_ID": user_id,
                "SESSION_ID": session_id,
                **({"HOME": str(workspace_dir)} if spec.user_mode == "host" else {}),
            },
            working_dir=str(workspace_dir),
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
