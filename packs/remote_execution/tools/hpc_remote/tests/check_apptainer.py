"""Drive hpc_remote against a running Apptainer instance instead of an HPC.

This is how you test an agent's HPC tooling with no HPC: the target is a
container running next to the agent, reached through `exec_prefix` instead of
ssh.

    python3 tools_for_agent/hpc_remote/tests/test_apptainer.py [image.sif]

Starts its own instance with --writable-tmpfs, runs the transcript, stops it.
--writable-tmpfs is what makes writes to image paths (e.g. /var) succeed; it is
also what makes them ephemeral.

The interesting assertion is the pair in the middle: a write to /var is visible
inside the container and absent from the host, while a write to the bind-mounted
workdir is visible from both. That is the whole container story in two checks.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
# <pack>/tools/hpc_remote/tests/check_apptainer.py -> <pack>/tools/, the one path
# that has to be importable. remotemanager is an ordinary installed dependency.
TOOLS = HERE.parents[2]

IMAGE = Path(sys.argv[1]).expanduser() if len(sys.argv) > 1 else None
INSTANCE = "hpc_remote_testbox"

if shutil.which("apptainer") is None:
    sys.exit("apptainer not installed — skipping")
if IMAGE is None or not IMAGE.is_file():
    sys.exit(f"usage: {HERE.name} <image.sif>   (any small image will do)")

WORK = Path(tempfile.mkdtemp(prefix="hpc_remote_box_"))
STATE, SANDBOX, SHARED = WORK / "state", WORK / "sandbox", WORK / "shared"
for d in (STATE, SANDBOX, SHARED):
    d.mkdir(parents=True)

os.environ["HPC_REMOTE_HOME"] = str(STATE)
sys.path.insert(0, str(TOOLS))

from hpc_remote import hpc_remote as H  # noqa: E402


def step(title):
    print("\n" + "=" * 70)
    print("### " + title)
    print("=" * 70)


def run(*args):
    return subprocess.run(args, capture_output=True, text=True)


run("apptainer", "instance", "stop", INSTANCE)  # in case a previous run died
started = run(
    "apptainer", "instance", "start", "--writable-tmpfs", str(IMAGE), INSTANCE
)
if started.returncode != 0:
    sys.exit(f"could not start the instance:\n{started.stderr}")

try:
    step("declare the container as a machine — no host, no ssh")
    print(
        H.hpc_add_machine(
            "box",
            exec_prefix=f"apptainer exec instance://{INSTANCE} bash -c",
            workdir=str(SHARED),
            description="apptainer instance for agent testing",
        )
    )

    step("check")
    print(H.hpc_check_machine())

    step("run a command inside the container")
    print(H.hpc_run("echo running as $(whoami) on $(uname -n); ls / | head -5"))

    step("write into the CONTAINER filesystem — the host must NOT see it")
    print(H.hpc_write_file("/var/agent_wrote_here.txt", "written by the agent\n"))
    print(H.hpc_read_file("/var/agent_wrote_here.txt"))
    print("host sees it:", Path("/var/agent_wrote_here.txt").exists(), "(expect False)")

    step("write into the SHARED workdir — the host MUST see it")
    print(H.hpc_write_file("from_agent.txt", "shared content\n"))
    print("host sees:", (SHARED / "from_agent.txt").read_text().strip())

    step("upload (rsync into the bind-mounted workdir)")
    (SANDBOX / "input.dat").write_text("some input\n")
    print(H.hpc_upload([str(SANDBOX / "input.dat")], "inputs"))
    print(H.hpc_run("cat inputs/input.dat"))

    step("submit a background job inside the container")
    out = H.hpc_submit(
        "echo job starting; sleep 3; echo 42 > answer.txt; echo job done",
        name="incontainer",
        scheduler=False,
        wait=30,
    )
    print(out)
    handle = [
        ln.split(":", 1)[1].strip() for ln in out.splitlines() if "handle" in ln
    ][0]

    step("fetch results back to the host")
    print(H.hpc_fetch(handle, local_dir="results", _root=SANDBOX))
    print("answer.txt:", (SANDBOX / "results" / "answer.txt").read_text().strip())

    step("run python inside the container")
    # An image without python reports FAILED (exit 127) with
    # "python3: command not found" — that is correct behaviour, not a bug.
    # Point the machine at the right interpreter with python="/path/to/python".
    print(
        H.hpc_run_python(
            "import sys, platform\n"
            "print('python', sys.version.split()[0], 'on', platform.node())\n",
            name="pybox",
            wait=30,
        )
    )

    step("status overview")
    print(H.hpc_status())
finally:
    run("apptainer", "instance", "stop", INSTANCE)
    print(f"\nworking area: {WORK}")
    if os.environ.get("HPC_REMOTE_KEEP") != "1":
        shutil.rmtree(WORK, ignore_errors=True)
        print("(removed; set HPC_REMOTE_KEEP=1 to inspect it)")
