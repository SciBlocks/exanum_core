"""This pack's run_in_container: its own software image, fixed when the pack loads.

Loaded by path (`file:`), so every pack that declares it gets its own copy of
this module and its own image. Two packs in one session never share one, which
is what makes a comparison between their results mean something.
"""

from pathlib import Path

from pack_kit.container_exec import bound_runner

SUPPORTS_EXPLICIT_ROOT = True

run_in_container = bound_runner(Path(__file__).resolve().parents[1])
