"""Another command-line agent as a worker: registered by command, run in its own worktree as a real process,
stopped like any worker, its changes returned as a branch."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from agx_env.agents import cli_agents, worktrees as W


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, check=True).stdout


class CliAgents(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.path.expanduser("~"), prefix=".agx-cli-")
        self.addCleanup(self.tmp.cleanup)
        old = os.environ.get("AGX_STATE_DIR")
        os.environ["AGX_STATE_DIR"] = os.path.join(self.tmp.name, "state")
        os.makedirs(os.environ["AGX_STATE_DIR"])
        self.addCleanup(lambda: os.environ.pop("AGX_STATE_DIR") if old is None else os.environ.__setitem__("AGX_STATE_DIR", old))
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        with open(os.path.join(self.repo, "a.txt"), "w") as fh:
            fh.write("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "first")
        self.prog = os.path.join(self.tmp.name, "fakeagent")      # a stand-in agent: writes a file named after its first word
        with open(self.prog, "w") as fh:
            fh.write("#!/bin/sh\n"
                     'case "$1" in\n'
                     '  *"Task: fail"*) echo "oops: could not do it" ; exit 4 ;;\n'
                     '  *"Task: sleep"*) echo started ; sleep 59 ;;\n'
                     "esac\n"
                     'echo "task was: $1" > made-by-agent.txt\n'
                     'echo "wrote made-by-agent.txt"\n')
        os.chmod(self.prog, os.stat(self.prog).st_mode | stat.S_IEXEC)

    def register(self, name="fake"):
        r = cli_agents.add(name, f"{self.prog} {{task}}")
        self.assertTrue(r["ok"] and r["found"], r)

    def test_registering_checks_the_name_and_the_task_place(self):
        for name, cmd in (("Bad Name", "x {task}"), ("ok", ""), ("ok", "x"), ("ok", "x {task} {task}"), ("ok", "{task} x"), ("ok", "x 'unclosed {task}")):
            self.assertFalse(cli_agents.add(name, cmd)["ok"], (name, cmd))
        self.assertEqual(cli_agents.listing(), [])

    def test_listing_says_whether_the_program_exists(self):
        cli_agents.add("ghost", "no-such-program-here {task}")
        self.register()
        found = {a["name"]: a["found"] for a in cli_agents.listing()}
        self.assertEqual(found, {"fake": True, "ghost": False})
        self.assertTrue(cli_agents.remove("ghost")["ok"])
        self.assertFalse(cli_agents.remove("ghost")["ok"])

    def test_a_worker_runs_the_command_in_its_own_copy_and_returns_a_branch(self):
        self.register()
        r = W.run_worker(self.repo, "do the thing", command=cli_agents.worker_command("fake"))
        self.assertEqual((r["status"], r["error"]), ("done", ""), r)
        self.assertEqual(r["files"], ["made-by-agent.txt"])
        self.assertIn("task was:", r["patch"])
        self.assertIn("wrote made-by-agent.txt", r["answer"])
        self.assertFalse(os.path.exists(os.path.join(self.repo, "made-by-agent.txt")))     # the original is untouched
        self.assertNotIn("made-by-agent", git(self.repo, "status", "--porcelain"))

    def test_the_task_is_one_argument_and_never_reaches_a_shell(self):
        self.register()
        evil = "x; touch " + os.path.join(self.tmp.name, "pwned") + " #"
        r = W.run_worker(self.repo, evil, command=cli_agents.worker_command("fake"))
        self.assertEqual(r["status"], "done", r)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "pwned")))

    def test_a_failing_agent_reports_its_exit_code_and_its_last_words(self):
        self.register()
        r = W.run_worker(self.repo, "fail now", command=cli_agents.worker_command("fake"))
        self.assertEqual(r["status"], "failed")
        self.assertIn("exit code 4", r["error"])
        self.assertIn("could not do it", r["answer"])

    def test_a_missing_program_is_a_clear_error(self):
        cli_agents.add("ghost", "no-such-program-here {task}")
        r = W.run_worker(self.repo, "anything", command=cli_agents.worker_command("ghost"))
        self.assertIn("was not found", r["error"])

    @unittest.skipUnless(shutil.which("pgrep"), "looks for the processes with pgrep")
    def test_stop_ends_the_agent_and_what_it_started(self):
        self.register()
        cancel = threading.Event()
        out = {}
        t = threading.Thread(target=lambda: out.update(W.run_worker(self.repo, "sleep please", command=cli_agents.worker_command("fake"), cancel=cancel)))
        t.start()
        time.sleep(2)
        self.assertGreaterEqual(int(subprocess.run(["pgrep", "-fc", self.prog], capture_output=True, text=True).stdout.strip() or 0), 1)
        cancel.set()
        t.join(30)
        self.assertEqual(out["status"], "cancelled")
        time.sleep(0.5)
        self.assertEqual(subprocess.run(["pgrep", "-fc", self.prog], capture_output=True, text=True).stdout.strip(), "0")
        self.assertEqual(subprocess.run(["pgrep", "-fc", "sleep 59"], capture_output=True, text=True).stdout.strip(), "0")   # and its child


if __name__ == "__main__":
    unittest.main()
