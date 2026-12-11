"""Exercise every hpc_remote tool against a localhost 'machine'.

No HPC and no ssh needed: a URL pointed at localhost runs commands directly and
rsyncs locally, which covers every code path except scheduler submission.

    python3 packs/remote_execution/tools/hpc_remote/tests/check_local.py

Prints a transcript. Read it: the assertions that matter are stated inline, and
the only ERROR lines that should appear are the three deliberate ones (sandbox
escape, unknown handle, unknown machine).

`check_` and not `test_`: this file runs its work at import and prints for a
human to read. Under the `test_` name pytest collected it and executed the whole
transcript during collection — a script that looks like a suite and is not.
"""

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve()
# <pack>/tools/hpc_remote/tests/check_local.py -> <pack>/tools/, which is what
# has to be importable for `from hpc_remote import hpc_remote`. remotemanager
# itself is an ordinary installed dependency and needs no path of its own.
TOOLS = HERE.parents[2]

WORK = Path(tempfile.mkdtemp(prefix="hpc_remote_local_"))
STATE, SANDBOX, REMOTE = WORK / "state", WORK / "sandbox", WORK / "fake_remote"
for d in (STATE, SANDBOX, REMOTE):
    d.mkdir(parents=True)

os.environ["HPC_REMOTE_HOME"] = str(STATE)
sys.path.insert(0, str(TOOLS))

from hpc_remote import hpc_remote as H  # noqa: E402


def step(title):
    print("\n" + "=" * 70)
    print("### " + title)
    print("=" * 70)


def handle_of(submit_output):
    return [
        line.split(":", 1)[1].strip()
        for line in submit_output.splitlines()
        if "handle" in line
    ][0]


step("add machine")
print(H.hpc_add_machine("local", host="localhost", workdir=str(REMOTE)))

step("list machines")
print(H.hpc_list_machines())

step("check machine")
print(H.hpc_check_machine())

step("run command")
print(H.hpc_run("echo hello from $(uname -n); pwd"))

step("run command with quotes and pipes (must survive the ssh wrapper)")
print(H.hpc_run("""echo "double" && echo 'single' | tr a-z A-Z"""))

step("run command, failing (expect exit code 2 and stderr)")
print(H.hpc_run("ls /definitely/not/here"))

step("write remote file (quotes in the content must survive)")
print(H.hpc_write_file("inputs/deck.txt", "line1\nline2 with 'quotes' and \"more\"\n"))

step("read remote file")
print(H.hpc_read_file("inputs/deck.txt"))

step("list files")
print(H.hpc_list_files("inputs"))

step("upload a file and a directory")
(SANDBOX / "payload.dat").write_text("payload content\n")
(SANDBOX / "sub").mkdir()
(SANDBOX / "sub" / "nested.txt").write_text("nested\n")
print(H.hpc_upload([str(SANDBOX / "payload.dat"), str(SANDBOX / "sub")], "staged"))
print(H.hpc_list_files("staged"))

step("download")
print(H.hpc_download("staged/payload.dat", str(SANDBOX / "back"), _root=SANDBOX))

step("download outside the sandbox root is refused (deliberate ERROR)")
print(H.hpc_download("staged/payload.dat", "/etc/somewhere", _root=SANDBOX))

step("submit background job")
out = H.hpc_submit(
    "echo starting; sleep 4; echo done > result.txt; echo finished; echo oops >&2",
    name="sleeper",
    scheduler=False,
)
print(out)
handle = handle_of(out)

step("status while running (expect RUNNING)")
print(H.hpc_status())

step("output while running (expect the first line only)")
print(H.hpc_output(handle))

step("wait (expect DONE)")
print(H.hpc_wait(handle, timeout=30, poll=2))

step("status after")
print(H.hpc_status(handle))

step("fetch the run directory")
print(H.hpc_fetch(handle, local_dir="results", _root=SANDBOX))

step("submit failing job (expect FAILED (exit 3), NOT interrupted)")
# Regression guard: the command ends in `exit`, which would take the wrapper
# down with it if the job script grouped with { } instead of a ( ) subshell,
# and exit_code would never be written.
print(H.hpc_submit("echo before; exit 3", name="boom", scheduler=False, wait=20))

step("run python")
print(
    H.hpc_run_python(
        "import sys\nprint('python says hi', sys.version_info[:2])\n"
        "open('computed.json','w').write('{\"answer\": 42}')\n",
        name="pyjob",
        wait=25,
    )
)

step("cancel a long job (expect CANCELLED, and no orphan process)")
out = H.hpc_submit("sleep 300", name="long", scheduler=False)
print(out)
time.sleep(2)
print(H.hpc_cancel(handle_of(out)))

step("scheduler header generation (no submission)")
_, profile, url = H._url("local")
header = H._header(
    url,
    {"submitter": "sbatch"},
    "slurm",
    {"name": "demo", "time": "01:00:00", "nodes": 2, "ntasks": 64, "partition": "cpu"},
    ["#SBATCH --exclusive"],
)
print(header)
print(H._job_script(header, "/scratch/run", "srun ./a.out", ["python/3.11"]))

step("template-driven machine")
template = """#!/bin/bash
#SBATCH --job-name=#name#
#SBATCH --ntasks=#mpi#
#SBATCH --cpus-per-task=#omp#
#SBATCH --time=#time#
module load intel
"""
print(
    H.hpc_add_machine(
        "tmpl",
        host="localhost",
        workdir=str(REMOTE),
        template=template,
        submitter="sbatch",
        make_default=False,
    )
)
_, tprofile, turl = H._url("tmpl")
print(
    H._header(
        turl,
        tprofile,
        "slurm",
        {"name": "run1", "time": "00:30:00", "template_args": {"mpi": 128, "omp": 4}},
        None,
    )
)

step("errors on unknown things (two deliberate ERRORs)")
print(H.hpc_status("nope-handle"))
print(H.hpc_run("echo hi", machine="ghost"))
print(H.hpc_remove_machine("tmpl"))

step("final job registry")
print(H.hpc_status())

print(f"\nworking area: {WORK}")
if os.environ.get("HPC_REMOTE_KEEP") != "1":
    shutil.rmtree(WORK, ignore_errors=True)
    print("(removed; set HPC_REMOTE_KEEP=1 to inspect it)")
