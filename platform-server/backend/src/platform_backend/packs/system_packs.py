"""The packs the platform is made of, and how the rest of the backend reaches them.

`conversation` (the head agent) and `methods` (the method library's index) are
CODE, tracked in `system_packs/` beside the backend. `packs_root` is DATA: the
packs a deployment installs and a maintainer creates. Keeping the two apart is
what lets `packs/` be emptied, synced or replaced without taking the head agent
with it.

But `use_pack`, the Packs page and the catalogue all read ONE root
(`pack_kit.registry` has no notion of a second), so the system packs are
mounted into `packs_root` as symlinks at startup. A link, never a copy: a copy
would be a second source of truth, edited by nobody and silently winning.

What a system pack used to work out for itself by walking up from its own
directory — `{here}/../../method_library`, `{here}/..` as the packs root — no
longer holds once it lives elsewhere, and pack-kit and agent-slapsci both
resolve a config's REAL path, through the link. So the host hands those roots
over instead (`export_roots`): it is the one process that knows them.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

from platform_backend.core.config import Settings

log = logging.getLogger(__name__)


def system_packs(settings: Settings) -> list[Path]:
    """Every system pack directory, resolved, in name order."""
    root = settings.system_packs_root.resolve()
    if not root.is_dir():
        log.warning("no system packs at %s — the head agent will be built inline", root)
        return []
    return sorted(
        entry for entry in root.iterdir()
        if entry.is_dir() and (entry / "config.yaml").is_file()
    )


def mount(settings: Settings) -> list[str]:
    """Link each system pack into `packs_root`. Idempotent; returns what is mounted.

    A DIRECTORY of the same name already there is left alone and reported: it
    is somebody's pack, and deleting it to make room is not this function's
    call. A stale link — pointing at another checkout — is replaced.
    """
    packs = settings.packs_root.resolve()
    packs.mkdir(parents=True, exist_ok=True)
    mounted: list[str] = []
    for source in system_packs(settings):
        link = packs / source.name
        if link.is_symlink():
            if link.resolve() == source:
                mounted.append(source.name)
                continue
            link.unlink()
        elif link.exists():
            log.warning(
                "%s is a directory, not a link to the system pack %s: it shadows "
                "it for use_pack and the Packs page. Remove it to restore the "
                "platform's own.", link, source,
            )
            continue
        link.symlink_to(source, target_is_directory=True)
        mounted.append(source.name)
    return mounted


def export_roots(settings: Settings) -> None:
    """Give `method_tools` the library and the packs root, process-wide.

    `method_tools` reads METHODS_ROOT and METHODS_PACKS_ROOT at import. They are
    deployment constants — the same for every session and every pack — so the
    process environment is the right carrier, and no pack config sets them any
    more: a config `env:` entry writes `os.environ` too, and would overwrite
    these with a path guessed from its own location.
    """
    assert settings.methods_root is not None      # set by Settings.model_post_init
    os.environ["METHODS_ROOT"] = str(Path(settings.methods_root).resolve())
    os.environ["METHODS_PACKS_ROOT"] = str(settings.packs_root.resolve())
