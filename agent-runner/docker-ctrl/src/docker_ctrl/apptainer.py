"""Apptainer runtime backend for sidecars.

Apptainer diverges from Docker in two ways that shape this module:

- No long-lived container lifecycle by default — each `apptainer exec` is a
  fresh invocation. We don't try to emulate Docker's `start`/`stop`; the
  ephemeral `run_job` path just spawns `apptainer exec --bind … <sif> <cmd>`.
- Images are `.sif` files pulled lazily from the catalog's `image` URL
  (typically `oras://…`) into a per-user cache under
  `RunnerSettings.apptainer_images_root`.
"""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException

from docker_ctrl.config import RunnerSettings
from docker_ctrl.sidecars import SidecarSpec

log = logging.getLogger(__name__)

_PULL_TIMEOUT_S = 1800  # 30 min — .sif images can be several GB over ORAS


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

    workspace_dir = settings.workspace_root / user_id
    workspace_dir.mkdir(parents=True, exist_ok=True)

    argv = [
        "apptainer", "exec",
        "--cleanenv",
        "--bind", f"{workspace_dir}:/workspace",
        "--pwd", "/workspace",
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
