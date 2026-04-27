from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
from typing import Callable

log = logging.getLogger(__name__)

# Environment override: a full command line, parsed with shlex. The literal
# `{cmd}` placeholder is replaced by the shell-quoted inner command. Useful
# for exotic emulators or when the user wants to tunnel through tmux/tabbed.
ENV_OVERRIDE = "BIGDFT_DETACH_TERMINAL_CMD"

# Ordered emulator fallbacks. Each entry yields the argv to Popen given the
# inner shell command. Covers the common Linux desktop set; docker-ctrl is a
# Linux-only process anyway (docker-py is fine on Mac/Windows but the PTY
# gateway path assumes a Linux host).
_EMULATORS: list[tuple[str, Callable[[str], list[str]]]] = [
    ("gnome-terminal", lambda cmd: ["gnome-terminal", "--", "bash", "-lc", cmd]),
    ("konsole",        lambda cmd: ["konsole", "-e", "bash", "-lc", cmd]),
    ("xfce4-terminal", lambda cmd: ["xfce4-terminal", "--command", f"bash -lc {shlex.quote(cmd)}"]),
    ("tilix",          lambda cmd: ["tilix", "-e", "bash", "-lc", cmd]),
    ("alacritty",      lambda cmd: ["alacritty", "-e", "bash", "-lc", cmd]),
    ("wezterm",        lambda cmd: ["wezterm", "start", "--", "bash", "-lc", cmd]),
    ("kitty",          lambda cmd: ["kitty", "bash", "-lc", cmd]),
    ("xterm",          lambda cmd: ["xterm", "-e", "bash", "-lc", cmd]),
]


class DetachError(Exception):
    """Raised when we can't spawn a native terminal on the host."""


def spawn_terminal(inner_argv: list[str]) -> dict:
    """Spawn a native terminal emulator running `inner_argv`.

    Returns {emulator, pid} on success, raises DetachError otherwise. The
    spawned window stays open after the inner process exits (waits for a
    keypress) so the user can read errors instead of the window vanishing.
    """
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        raise DetachError(
            "no DISPLAY/WAYLAND_DISPLAY in docker-ctrl's environment — "
            "detach needs docker-ctrl to run in a graphical session"
        )

    inner = shlex.join(inner_argv)
    wrapped = (
        f'{inner}; rc=$?; echo; '
        f'read -n1 -r -p "[session fermée (code $rc) — appuyer sur une touche]" _'
    )

    override = os.environ.get(ENV_OVERRIDE)
    if override:
        tmpl = shlex.split(override)
        argv = [arg.replace("{cmd}", wrapped) for arg in tmpl]
        return _popen_detached(argv, label=f"env:{tmpl[0]}")

    for binary, build in _EMULATORS:
        if shutil.which(binary) is None:
            continue
        return _popen_detached(build(wrapped), label=binary)

    tried = ", ".join(b for b, _ in _EMULATORS)
    raise DetachError(
        f"no terminal emulator found on host (tried {tried}); "
        f"set {ENV_OVERRIDE} to override"
    )


def _popen_detached(argv: list[str], *, label: str) -> dict:
    try:
        p = subprocess.Popen(
            argv,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except OSError as exc:
        raise DetachError(f"failed to spawn {label}: {exc}") from exc
    log.info("detached terminal spawned (emulator=%s pid=%s)", label, p.pid)
    return {"emulator": label, "pid": p.pid}
