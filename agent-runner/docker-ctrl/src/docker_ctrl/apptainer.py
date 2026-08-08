"""Apptainer runtime backend for sidecars.

Apptainer diverges from Docker in one way that shapes this module: images are
`.sif` files pulled lazily from the catalog's `image` URL (typically `oras://…`)
into a per-user cache under `RunnerSettings.apptainer_images_root`.

Two decisions here are load-bearing for anything that submits work into a
sidecar, and both were bought by `packs/remote_execution`:

**A sidecar is a running instance, not a series of `exec`s.** This module used
to spawn a fresh `apptainer exec` per terminal, with nothing alive in between —
which is fine for a shell and fatal for a job. A detached process started inside
a one-shot `exec` dies with the `exec` that started it, so "submit and poll" had
nothing to poll. `apptainer instance start` gives the sidecar the lifetime the
word already promised, and `stop` something to stop.

`run_job` stays one-shot on purpose: it is the ephemeral path, it waits for its
own command, and it must work whether or not a sidecar was ever started.

**The workspace is bound at its own path, not renamed to `/workspace`.** A
renaming bind makes the same directory two different strings depending on which
side is looking, and anything crossing the boundary then has to know which one
it is holding. remotemanager's transfers are exactly that case: they `mkdir -p`
through the container and then rsync to *the same string* on the host, because
rsync cannot address a container. Under `--bind <dir>:/workspace` the second
half writes to a host `/workspace` that does not exist. One path, both sides,
and the class of bug goes away.

Image paths stay read-only, which is Apptainer's default and not an oversight:
`--writable-tmpfs` would trade a clear "Read-only file system" for an overlay
requirement the host kernel may not meet. Work belongs in the bound workspace;
`/tmp` is bound from the host and writable already.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException

from docker_ctrl.config import RunnerSettings
from docker_ctrl.sidecars import SidecarSpec

log = logging.getLogger(__name__)

_PULL_TIMEOUT_S = 1800  # 30 min — .sif images can be several GB over ORAS
_INSTANCE_TIMEOUT_S = 120  # starting an instance is cheap; a hang is not
_NAME_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class PulledImage:
    """A local .sif, and the digest of the bytes that were actually received."""

    path: Path
    #: Always measured — this is the point. Before, the hash was computed only to
    #: VERIFY a digest the caller already knew, so an image pulled without one
    #: went unmeasured and the pack built around it carried "digest: to be
    #: written one day". The pull is the only moment the bytes are in hand.
    sha256: str
    #: True when the caller declared a digest and it matched. False means "here
    #: is what arrived", which is a fact, not a guarantee — nobody vouched for
    #: this image before it was pulled.
    verified: bool


def workspace_dir(user_id: str, settings: RunnerSettings) -> Path:
    """The user's workspace on the host, created if needed.

    The one place this path is computed. It is also the path it carries *inside*
    the container — see `bind_args` — so a caller that has it has the whole
    story, and there is no second name to keep in step.
    """
    path = settings.workspace_root / user_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def bind_args(directory: Path) -> list[str]:
    """Mount *directory* at its own path.

    Identity bind (`<dir>:<dir>`), not a rename. See the module docstring: a
    renamed mount gives one directory two names, and every tool that crosses the
    container boundary — remotemanager's rsync above all — then has to know
    which of the two it is holding.

    The working directory is deliberately NOT set here, though every caller
    wants it: `apptainer instance start` rejects `--pwd` outright ("unknown
    flag"), while `exec` requires it. One helper covering both would fail at the
    only step that has no fallback. `pwd_args` is the other half.
    """
    return ["--bind", f"{directory}:{directory}"]


def pwd_args(directory: Path) -> list[str]:
    """Start inside *directory*. For `exec`/`run` only — never `instance start`.

    Not redundant with the instance's own mounts: an `exec` inherits the
    CALLER's working directory, which for docker-ctrl is wherever the server was
    launched. Without this, a terminal opens in an arbitrary place — or in `/`
    when that path does not exist inside the container.
    """
    return ["--pwd", str(directory)]


def instance_name(user_id: str, session_id: str, sidecar_name: str) -> str:
    """The Apptainer instance name for a sidecar.

    Instance names live in a flat per-uid namespace, and docker-ctrl runs every
    user's containers under one uid — so the user id has to be in the name or
    two users would collide on one instance. Sanitised because an id may be an
    email address, and Apptainer rejects most punctuation.
    """
    parts = (user_id, session_id, sidecar_name)
    return "bigdft-" + "-".join(_NAME_SAFE.sub("-", p).strip("-") for p in parts)


def _sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_apptainer_pull(target: Path, image_url: str) -> None:
    argv = ["apptainer", "pull", "--force", str(target), image_url]
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=_PULL_TIMEOUT_S
        )
    except FileNotFoundError as exc:
        raise HTTPException(500, "apptainer binary not found on host") from exc
    if result.returncode != 0:
        msg = (result.stderr or result.stdout or "").strip()
        raise HTTPException(502, f"apptainer pull failed: {msg}")


def ensure_image(
    spec: SidecarSpec, user_id: str, settings: RunnerSettings
) -> PulledImage:
    """Return a local .sif path for `spec`, pulling it lazily if needed.

    The cache lives at `<apptainer_images_root>/<user_id>/<spec.name>.sif`.
    If `spec.sif_sha256` is set, the cached file is verified and re-pulled on
    mismatch. Pulls go through a temp file + atomic rename so concurrent
    readers never see a partial .sif.
    """
    if spec.runtime != "apptainer":
        raise ValueError(f"ensure_image called for runtime={spec.runtime!r}")

    cache_dir = settings.apptainer_images_root / user_id
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / f"{spec.name}.sif"

    if target.exists():
        cached = _sha256_of(target)
        if spec.sif_sha256 is None:
            return PulledImage(target, cached, verified=False)
        if cached == spec.sif_sha256:
            return PulledImage(target, cached, verified=True)
        log.warning(
            "sif %s has unexpected sha256 — re-pulling from %s",
            target, spec.image,
        )

    tmp = cache_dir / f"{spec.name}.sif.tmp.{os.getpid()}"
    try:
        _run_apptainer_pull(tmp, spec.image)
        got = _sha256_of(tmp)
        if spec.sif_sha256 is not None and got != spec.sif_sha256:
            raise HTTPException(
                502,
                f"sha256 mismatch after pull: expected {spec.sif_sha256}, "
                f"got {got}",
            )
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)

    return PulledImage(target, got, verified=spec.sif_sha256 is not None)


# ---- instance lifecycle ---------------------------------------------------


def start_instance(sif: Path, name: str, directory: Path) -> None:
    """Start a long-lived Apptainer instance for a sidecar.

    Raises HTTPException on failure, with what Apptainer said — an instance that
    will not start is almost always a mount or a permission problem, and the
    message is the whole diagnosis.

    Starting one that already runs is an error to Apptainer and a no-op to us:
    the caller's own registry is the authority on whether a sidecar exists, and
    an instance left behind by a crashed process should not block a restart. So
    a pre-existing instance of the same name is stopped first.
    """
    stop_instance(name)  # best effort; nothing to stop is the normal case
    argv = [
        "apptainer", "instance", "start",
        "--cleanenv",
        *bind_args(directory),
        str(sif),
        name,
    ]
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=_INSTANCE_TIMEOUT_S
        )
    except FileNotFoundError as exc:
        raise HTTPException(500, "apptainer binary not found on host") from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(
            504, f"apptainer instance start timed out after {_INSTANCE_TIMEOUT_S}s"
        ) from exc
    if result.returncode != 0:
        msg = (result.stderr or result.stdout or "").strip()
        raise HTTPException(502, f"apptainer instance start failed: {msg}")


def stop_instance(name: str) -> None:
    """Stop an instance if it is running. Never raises.

    Called from `stop`, from `start_instance`, and from session teardown — none
    of which has anything useful to do about a failure, and all of which have
    something worse to do about an exception: leave the registry inconsistent
    with reality.
    """
    try:
        subprocess.run(
            ["apptainer", "instance", "stop", name],
            capture_output=True, text=True, timeout=_INSTANCE_TIMEOUT_S,
        )
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        log.warning("could not stop apptainer instance %s: %s", name, exc)


def running_instances() -> set[str] | None:
    """Names of the Apptainer instances currently running.

    ``None`` when the question could not be asked — apptainer missing, the call
    failed, the output unparseable. A caller must not read that as "none are
    running": the difference between "I looked and found nothing" and "I could
    not look" is the difference between dropping a live sidecar from the
    registry and leaving it alone.
    """
    try:
        result = subprocess.run(
            ["apptainer", "instance", "list", "--json"],
            capture_output=True, text=True, timeout=_INSTANCE_TIMEOUT_S,
        )
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        log.warning("could not list apptainer instances: %s", exc)
        return None
    if result.returncode != 0:
        log.warning("apptainer instance list failed: %s", result.stderr.strip())
        return None
    try:
        payload = json.loads(result.stdout or "{}")
    except json.JSONDecodeError:
        log.warning("apptainer instance list returned no JSON")
        return None
    return {
        entry.get("instance", "")
        for entry in (payload.get("instances") or [])
        if entry.get("instance")
    }


def run_job_apptainer(
    spec: SidecarSpec,
    user_id: str,
    session_id: str,
    command: list[str],
    settings: RunnerSettings,
    timeout_s: int = 300,
) -> dict:
    """Run `command` inside the .sif for `spec`, capture stdout/stderr/exit.

    Mirrors the shape returned by `SidecarManager.run_job` for Docker so the
    caller can be runtime-agnostic.
    """
    if spec.runtime != "apptainer":
        raise ValueError(f"run_job_apptainer called for runtime={spec.runtime!r}")

    sif = ensure_image(spec, user_id, settings).path

    work = workspace_dir(user_id, settings)
    argv = [
        "apptainer", "exec",
        "--cleanenv",
        *bind_args(work),
        *pwd_args(work),
        str(sif),
        *command,
    ]
    try:
        result = subprocess.run(
            argv, capture_output=True, text=True, timeout=timeout_s
        )
    except FileNotFoundError as exc:
        raise HTTPException(500, "apptainer binary not found on host") from exc
    except subprocess.TimeoutExpired as exc:
        return {
            "exit_code": -1,
            "stdout": exc.stdout or "",
            "stderr": (exc.stderr or "") + f"\n[timeout after {timeout_s}s]",
            "image": spec.image,
        }

    return {
        "exit_code": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
        "image": spec.image,
    }
