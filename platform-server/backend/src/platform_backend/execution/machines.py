"""The list of places a calculation can run, as `hpc_remote` keeps it.

`packs/remote_execution` submits jobs through `hpc_remote` — which ships inside
that pack, `tools/hpc_remote/`, and is loaded from there by both the pack and
this module. It addresses a target by **name** and resolves an unnamed call to
`default:` in `machines.yaml`.

The host used to write that file: a container started from the Terminal page
or the Packs page became a machine, and the default. Those containers went with
docker-ctrl (documentation/security/remaining-work.md), so nothing declares a
machine any more and `remote_execution` answers "no default set" — honestly —
until HAPS execution replaces it. What is left here is what the provenance and
capsule code still reads: where `hpc_remote` is, and how a machine is named.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path
from types import ModuleType

from platform_backend.core.config import get_settings

log = logging.getLogger(__name__)

#: Where the tools live: inside the pack whose machinery they are.
HPC_RELPATH = Path("remote_execution") / "tools" / "hpc_remote" / "hpc_remote.py"

#: Loaded once. The pack's own `native:` entry gets a *different* module object,
#: which is harmless here and would not be for the memory wrapper: hpc_remote
#: keeps nothing in the module — machines.yaml and jobs.json are read from disk
#: at call time — so two objects agree on one state.
_hpc: ModuleType | None = None


def hpc_remote_module() -> ModuleType | None:
    """The pack's `hpc_remote`, or None with a reason logged.

    Loaded by path rather than imported by name. These tools used to be
    installed as a distribution purely because this module needs them too, while
    their source sat untracked in a sibling checkout of remotemanager. They now
    ship with the pack — one copy, versioned with the config that declares them —
    and the only consumer that has to reach for them is this one.

    Never raises. A deployment without remotemanager, or with the pack removed,
    must degrade to "no target declared" — a state the agent already reports
    clearly — rather than turn a container that started into an HTTP error.
    """
    global _hpc
    if _hpc is not None:
        return _hpc
    # Resolved, and the result cached above: `packs_root` defaults to a RELATIVE
    # path, so it is read against the process's current directory. As an
    # installed distribution these tools were immune to that; loaded by path
    # they are not, and a later `chdir` would otherwise turn a working loader
    # into a silent None — no machine declared, no run recorded, one log line.
    path = (get_settings().packs_root / HPC_RELPATH).resolve()
    if not path.is_file():
        # Warning, not info: nothing downstream works without this module, and
        # the symptom — "no default set" — points nowhere near the cause.
        log.warning(
            "hpc_remote not found at %s (packs_root is relative and resolved "
            "against %s) — no machine will be declared and no run recorded",
            path,
            Path.cwd(),
        )
        return None
    # A private name: the pack's loader may register its own object, and this one
    # must not shadow it or be shadowed by it.
    name = "platform_backend._hpc_remote"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        log.warning("hpc_remote at %s could not be loaded", path)
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except ImportError as exc:  # remotemanager not installed in this deployment
        sys.modules.pop(name, None)
        log.info("hpc_remote unavailable (%s) — no machine will be declared", exc)
        return None
    _hpc = module
    return module


def machine_name(sidecar_name: str) -> str:
    """The machine label for a mounted container.

    The sidecar's own name, unchanged: it is what the user reads on the Packs
    page, so a message naming the machine names the thing they started.
    """
    return sidecar_name
