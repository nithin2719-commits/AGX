"""Starts the dashboard with the stand-in worker program (tests/fake_worker.py) in place of the real one, so a
browser test can start workers that sleep, crash or finish on cue. Test use only."""
import os
import runpy
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "src"))

from agx_env.agents import worktrees  # noqa: E402

worktrees.WORKER_MAIN = os.path.join(HERE, "fake_worker.py")
# How many run at once depends on which models the machine has; these tests are about processes, not scheduling.
worktrees.parallelism = lambda command, runner: worktrees.MAX_WORKERS
sys.argv = [os.path.join(ROOT, "src", "dashboard.py")]
runpy.run_path(os.path.join(ROOT, "src", "dashboard.py"), run_name="__main__")
