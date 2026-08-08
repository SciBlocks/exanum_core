"""The list of places a calculation can run, kept in step with what is mounted.

`packs/remote_execution` submits jobs through `hpc_remote`, which addresses a
target by **name** and resolves an unnamed call to `default:` in `machines.yaml`.
That file has exactly one writer, `hpc_add_machine` — and that tool is
deliberately NOT among the eight the pack exposes, because declaring a target and
choosing the default is the user's authority, not an agent's.

So the host writes it, and this module is the host's half of that bargain:

* a container is started  -> it becomes a machine, and the default
* a container is stopped  -> the machine goes away with it

Nothing else. A machine here always corresponds to something actually mounted;
the agent never sees a target it cannot reach, and cannot invent one — with
`hpc_list_machines` withheld it has no name to guess, so an invented `machine=`
comes back as `Unknown machine 'x'. Declared machines: …`, which is an error a
model corrects on its own.

**Which container, when several run.** The most recently started one, by
`make_default=True`. It is the rule the gesture already implies — mounting a
container is saying "this is what I am working with" — and it is what the
local/HPC control will override once it exists. Stopping the default hands the
default to another declared machine (`hpc_remove_machine` does that itself)
rather than leaving a dangling name.

**Single-tenant, and that is a known limit rather than an oversight.**
`hpc_remote` reads `$HPC_REMOTE_HOME`, else `~/.config/hpc_remote/`. Setting the
variable per user would not help: a native block's `env:` lands in `os.environ`
at load time while `_state_dir()` re-reads it per call, so in one process the
last session opened would win for everybody — the `MEMORY_*` trap. Writer and
reader are in this same process, so they agree today; the fix is `_state_dir()`
falling back to `<_root>/.hpc_remote/` upstream, and it moves both sides at once.
"""
from __future__ import annotations

import logging
from pathlib import Path

log = logging.getLogger(__name__)

#: How a container is addressed, per runtime. The wrapper takes the command as
#: its last argument — `hpc_remote` appends it in quotes — and the payload it
#: sends is base64 piped into `bash`, so the image must have one either way.
_EXEC_PREFIX = {
    "apptainer": "apptainer exec instance://{instance} bash -c",
    "docker": "docker exec {container_name} bash -c",
}


def machine_name(sidecar_name: str) -> str:
    """The machine label for a mounted container.

    The sidecar's own name, unchanged: it is what the user reads on the Packs
    page, so a message naming the machine names the thing they started.
    """
    return sidecar_name


def _exec_prefix(entry: dict) -> str | None:
    """How to run a command in this container, or None if we cannot say.

    None rather than a guess. A machine that cannot be addressed is worse than
    no machine: the agent would try, fail obscurely, and have no way to tell a
    misconfiguration from a container that is still starting.
    """
    runtime = entry.get("runtime") or "docker"
    template = _EXEC_PREFIX.get(runtime)
    if template is None:
        log.warning("no exec prefix known for runtime %r", runtime)
        return None
    if runtime == "apptainer" and not entry.get("instance"):
        return None
    return template.format(
        instance=entry.get("instance") or "",
        container_name=entry.get("container_name") or "",
    )


def register(entry: dict, workspace: Path) -> None:
    """Declare a mounted container as a machine, and make it the default.

    `entry` is the runner's sidecar record. Never raises: a container that
    started is a success, and failing to register it must degrade to "no target
    declared" — a state the agent already reports clearly — rather than turn a
    working container into an HTTP error.
    """
    prefix = _exec_prefix(entry)
    if prefix is None:
        return
    name = machine_name(entry.get("sidecar_name") or "")
    if not name:
        return
    try:
        from hpc_remote import hpc_add_machine
    except ImportError:  # remotemanager not installed in this deployment
        log.info("hpc_remote unavailable — '%s' not declared as a machine", name)
        return

    # The workspace and not a private directory: it is bind-mounted into the
    # container AT ITS OWN PATH, so one string means the same directory to the
    # job (which runs inside) and to the transfers (which are rsync on the host,
    # since rsync cannot address a container). It is also where the other packs
    # write, which is what lets a QE input prepared by one pack be submitted by
    # this one.
    #
    # Resolved absolute, because this string is handed to a shell inside a
    # container: `workspace_root` defaults to a RELATIVE path (`./.dev/workspace`)
    # and would resolve there against whatever directory the container starts in.
    try:
        result = hpc_add_machine(
            name,
            exec_prefix=prefix,
            workdir=str(Path(workspace).resolve()),
            description=f"{entry.get('image') or name} — container on this machine",
            make_default=True,
        )
    except OSError as exc:
        # hpc_remote returns its errors as text, but `_state_dir()` still does a
        # real mkdir and can fail on a read-only home or a file in the way. The
        # container is up either way, and that is the outcome the caller asked
        # for; the agent will say "no default set", which is true and readable.
        log.warning("could not declare machine '%s': %s", name, exc)
        return
    if result.startswith("ERROR"):
        log.warning("could not declare machine '%s': %s", name, result)
    else:
        log.info("machine '%s' declared: %s", name, prefix)


def unregister(sidecar_name: str) -> None:
    """Forget the machine a container stood for. Never raises.

    Called on stop and on session teardown. An unknown name is not an error to
    report: a container stopped twice, or one that was never registered because
    its runtime had no exec prefix, must not fail the stop.
    """
    name = machine_name(sidecar_name)
    try:
        from hpc_remote import hpc_remove_machine
    except ImportError:
        return
    try:
        result = hpc_remove_machine(name)
    except OSError as exc:
        log.warning("could not remove machine '%s': %s", name, exc)
        return
    log.info("machine '%s': %s", name, result)
