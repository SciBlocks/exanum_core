from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger(__name__)


def setfacl_available() -> bool:
    return shutil.which("setfacl") is not None


def apply_default_acls(path: Path, uid: int, gid: int) -> bool:
    """Grant `uid` and `gid` rwx on `path` and make it the default for new entries.

    Returns True on success, False if ACLs are unavailable or the call failed.
    Callers should treat a False return as a soft warning — sidecars started
    with matching UID will still work, only images that hardcode a different
    user will lose write access to /workspace.
    """
    if not setfacl_available():
        log.warning("setfacl not found on host; skipping ACL setup for %s", path)
        return False

    spec = (
        f"u:{uid}:rwx,g:{gid}:rwx,"
        f"d:u:{uid}:rwx,d:g:{gid}:rwx,"
        f"d:o::rx"
    )
    try:
        subprocess.run(
            ["setfacl", "-R", "-m", spec, str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:
        log.warning(
            "setfacl failed on %s (uid=%s gid=%s): %s",
            path,
            uid,
            gid,
            exc.stderr.strip(),
        )
        return False
    return True
