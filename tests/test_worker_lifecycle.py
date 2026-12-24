"""Worker processes from start to finish: the normal run, stopping one, a time limit, a crash, output that is not
protocol, being left behind when the parent dies, stopping a whole run, and what is left in the repository and on
disk afterwards. Real processes and real git; a stand-in worker (tests/fake_worker.py) decides how each one
behaves, so no model is needed."""
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from agx_env.agents import worker_main
from agx_env.agents import worktrees as W

FAKE = [sys.executable, os.path.join(HERE, "fake_worker.py")]


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, check=True).stdout


def gone(pid, wait=5.0):
    """True once the process has ended (a zombie waiting to be collected counts as ended)."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        try:
            with open(f"/proc/{pid}/stat") as fh:
                if fh.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except OSError:
            return True
        time.sleep(0.05)
    return False


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"AGX_STATE_DIR": os.path.join(self.tmp.name, "state")})
        patch.start()
        self.addCleanup(patch.stop)
        self.repo = os.path.join(self.tmp.name, "proj")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        with open(os.path.join(self.repo, "app.py"), "w") as fh:
            fh.write("print('hello')\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "first")
        self.head = git(self.repo, "rev-parse", "HEAD").strip()
        self.steps = []

    def run_worker(self, mode, cancel=None, timeout=30, stop_on=None):
        """Run one worker in `mode`; `stop_on` is a word in a step that makes this test cancel it."""
        cancel = cancel or threading.Event()

        def seen(step):
            self.steps.append(step)
            if stop_on and stop_on in step:
                cancel.set()
        return W.run_worker(self.repo, f"do something MODE:{mode}", command=FAKE, cancel=cancel, timeout=timeout, on_step=seen)

    def pid(self, key="pid="):
        return int([s for s in self.steps if s.startswith(key)][0].split("=")[1])

    def assertRepoUntouched(self):
        self.assertEqual(git(self.repo, "rev-parse", "main").strip(), self.head)
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")


class NormalRun(Base):
    def test_a_worker_process_does_its_task_and_returns_a_diff(self):
        r = self.run_worker("ok")
        self.assertEqual((r["status"], r["error"]), ("done", ""))
        self.assertEqual(r["files"], ["made.txt"])
        self.assertEqual(r["answer"], "all done")
        self.assertIn("wrote made.txt", r["steps"])
        self.assertTrue(gone(self.pid()))
        self.assertRepoUntouched()

    def test_lines_that_are_not_protocol_are_ignored(self):
        r = self.run_worker("garbage")
        self.assertEqual((r["status"], r["files"], r["answer"]), ("done", ["g.txt"], "fine"))

    def test_an_error_the_worker_reports_is_a_failed_run(self):
        r = self.run_worker("error")
        self.assertEqual(r["status"], "failed")
        self.assertIn("refused", r["error"])
        self.assertTrue(r["removed"])                      # nothing changed: nothing kept


class Stopping(Base):
    def test_stop_ends_the_process_and_an_unchanged_worktree_is_removed(self):
        t0 = time.monotonic()
        r = self.run_worker("sleep", stop_on="started")
        self.assertEqual(r["status"], "cancelled")
        self.assertLess(time.monotonic() - t0, 15)
        self.assertTrue(gone(self.pid()))
        self.assertTrue(r["removed"])
        self.assertEqual((W.listing(self.repo), git(self.repo, "branch", "--list", "agx/*").strip()), ([], ""))
        self.assertRepoUntouched()

    def test_stop_also_ends_what_the_worker_started(self):
        t0 = time.monotonic()
        r = self.run_worker("child", stop_on="child=")
        self.assertLess(time.monotonic() - t0, 15, "stopping waited for the worker's helper process")
        self.assertEqual(r["status"], "cancelled")
        self.assertTrue(gone(self.pid()), "worker still running")
        self.assertTrue(gone(self.pid("child=")), "its helper process is still running")

    def test_stop_keeps_work_already_done_and_marks_it_partial(self):
        r = self.run_worker("partial", stop_on="wrote partial")
        self.assertEqual(r["status"], "cancelled")
        self.assertEqual(r["files"], ["partial.txt"])
        self.assertNotIn("removed", r)
        self.assertTrue(os.path.isdir(r["path"]))
        self.assertIn("(partial)", git(self.repo, "log", "-1", "--pretty=%s", r["branch"]))
        self.assertRepoUntouched()

    def test_a_stale_git_lock_from_a_killed_worker_does_not_block_the_cleanup(self):
        r = self.run_worker("lock", stop_on="wrote locked")
        self.assertEqual(r["status"], "cancelled")
        self.assertEqual(r["files"], ["locked.txt"])       # committed in spite of the lock
        gitdir = git(r["path"], "rev-parse", "--absolute-git-dir").strip()
        self.assertFalse(os.path.exists(os.path.join(gitdir, "index.lock")))

    def test_stop_is_prompt_even_if_a_helper_escapes_the_kill(self):
        """A helper that left the process group still holds the pipes; stopping must not wait for it."""
        t0 = time.monotonic()
        r = self.run_worker("escape", stop_on="escaper=")
        self.addCleanup(lambda: os.kill(self.pid("escaper="), signal.SIGKILL) if not gone(self.pid("escaper="), 0) else None)
        self.assertLess(time.monotonic() - t0, 15)
        self.assertEqual(r["status"], "cancelled")
        self.assertTrue(gone(self.pid()))

    def test_stopping_before_a_worker_starts_makes_nothing(self):
        cancel = threading.Event()
        cancel.set()
        r = W.run_worker(self.repo, "never starts MODE:ok", command=FAKE, cancel=cancel)
        self.assertEqual(r["status"], "cancelled")
        self.assertEqual(W.listing(self.repo), [])

    def test_a_kept_partial_worker_can_be_discarded_cleanly(self):
        r = self.run_worker("partial", stop_on="wrote partial")
        W.remove(self.repo, r["path"])
        self.assertEqual((W.listing(self.repo), git(self.repo, "branch", "--list", "agx/*").strip()), ([], ""))
        self.assertFalse(os.path.exists(r["path"]))


class TimeLimit(Base):
    def test_a_worker_that_runs_too_long_is_ended(self):
        t0 = time.monotonic()
        r = self.run_worker("sleep", timeout=1.5)
        self.assertEqual(r["status"], "timeout")
        self.assertIn("longer than", r["error"])
        self.assertLess(time.monotonic() - t0, 15)
        self.assertTrue(gone(self.pid()))
        self.assertTrue(r["removed"])

    def test_a_timed_out_worker_keeps_what_it_changed(self):
        r = self.run_worker("partial", timeout=1.5)
        self.assertEqual((r["status"], r["files"]), ("timeout", ["partial.txt"]))


class Crashes(Base):
    def test_a_crash_is_reported_with_its_exit_code_and_no_secret(self):
        r = self.run_worker("crash")
        self.assertEqual(r["status"], "crashed")
        self.assertIn("exit code 3", r["error"])
        self.assertIn("boom", r["error"])
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz123456", r["error"])
        self.assertTrue(r["removed"])
        self.assertRepoUntouched()

    def test_leaving_without_saying_it_finished_is_a_crash(self):
        r = self.run_worker("exit0")
        self.assertEqual(r["status"], "crashed")

    def test_a_missing_worker_program_is_a_clear_failure(self):
        with self.assertRaises((FileNotFoundError, OSError)):
            W._run_process(["/no/such/program"], {"cwd": self.tmp.name, "task": "x", "steps": 1, "tools": []},
                           cancel=None, timeout=5)

    def test_a_crashing_worker_does_not_stop_the_others(self):
        job = W.start_job(self.repo, ["a MODE:ok", "b MODE:crash", "c MODE:ok"], command=FAKE, timeout=30)
        self.wait(job)
        self.assertEqual(sorted(r["status"] for r in job["results"]), ["crashed", "done", "done"])

    def wait(self, job, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if job["state"] == "done":
                return
            time.sleep(0.05)
        self.fail("run did not finish")


class StoppingARun(Base):
    def wait(self, job, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if job["state"] == "done":
                return
            time.sleep(0.05)
        self.fail("run did not finish")

    def test_stop_ends_every_worker_and_cleans_up(self):
        job = W.start_job(self.repo, ["one MODE:sleep", "two MODE:partial", "three MODE:sleep"], command=FAKE, timeout=60)
        end = time.monotonic() + 20
        while time.monotonic() < end and sum(1 for x in job["live"] if x) < 3:
            time.sleep(0.05)
        self.assertEqual(sum(1 for x in job["live"] if x), 3)            # all three are running
        pids = [int(x.split("=")[1]) for x in job["live"] if x.startswith("pid=")]
        self.assertEqual(W.cancel_job(job["id"]), {"state": "stopping"})
        self.assertEqual(W.jobs(self.repo)[0]["state"], "stopping")
        self.wait(job)
        self.assertEqual(sorted(r["status"] for r in job["results"]), ["cancelled"] * 3)
        for pid in pids:
            self.assertTrue(gone(pid), f"worker {pid} still running")
        self.assertEqual(len(W.listing(self.repo)), 1)                   # only the worker that had changed something
        self.assertRepoUntouched()
        self.wait(W.start_job(self.repo, ["again MODE:ok"], command=FAKE))         # and a new run may start

    def test_stop_with_an_unknown_or_finished_run(self):
        with self.assertRaises(W.WorktreeError):
            W.cancel_job("nope")
        job = W.start_job(self.repo, ["quick MODE:ok"], command=FAKE)
        self.wait(job)
        self.assertEqual(W.cancel_job(job["id"]), {"state": "done"})

    def test_stopping_a_run_twice_is_harmless(self):
        job = W.start_job(self.repo, ["x MODE:sleep"], command=FAKE, timeout=60)
        while not job["live"][0]:
            time.sleep(0.05)
        W.cancel_job(job["id"])
        W.cancel_job(job["id"])
        self.wait(job)
        self.assertEqual(job["results"][0]["status"], "cancelled")


class LeftBehind(Base):
    def test_workers_are_ended_when_the_program_exits_normally(self):
        out = {}

        def go():
            out["r"] = W._run_process(FAKE, {"task": "x MODE:sleep", "cwd": self.tmp.name, "steps": 1, "tools": []},
                                      cancel=None, timeout=60, on_step=lambda s: out.setdefault("pid", s))
        t = threading.Thread(target=go, daemon=True)
        t.start()
        while "pid" not in out:
            time.sleep(0.05)
        pid = int(out["pid"].split("=")[1])
        W._end_live_workers()                               # what the exit hook does
        t.join(20)
        self.assertTrue(gone(pid))

    def test_a_worker_whose_parent_is_killed_ends_by_itself(self):
        marker = os.path.join(self.tmp.name, "pid.txt")
        parent = textwrap.dedent(f"""
            import os, sys
            sys.path.insert(0, {os.path.join(os.path.dirname(HERE), "src")!r})
            from agx_env.agents import worktrees as W
            def step(s):
                if s.startswith("pid="):
                    open({marker!r} + ".part", "w").write(s)
                    os.replace({marker!r} + ".part", {marker!r})            # whole or not there at all
            W._run_process({FAKE!r}, {{"task": "x MODE:sleep", "cwd": {self.tmp.name!r}, "steps": 1, "tools": []}},
                           cancel=None, timeout=120, on_step=step)
        """)
        p = subprocess.Popen([sys.executable, "-c", parent])
        self.addCleanup(p.wait)
        end = time.monotonic() + 20
        while time.monotonic() < end and not os.path.exists(marker):
            time.sleep(0.05)
        with open(marker) as fh:
            pid = int(fh.read().split("=")[1])
        os.kill(p.pid, signal.SIGKILL)                       # no exit hooks run: the worker is on its own
        p.wait()
        self.assertTrue(gone(pid, wait=10), "the orphaned worker kept running")

    def test_the_parent_watch(self):
        exits = []
        worker_main.watch_parent(100, exit_fn=exits.append, interval=0, getppid=lambda: 100, sleep=lambda s: None, rounds=5)
        self.assertEqual(exits, [])
        worker_main.watch_parent(100, exit_fn=exits.append, interval=0, getppid=lambda: 1, sleep=lambda s: None, rounds=5)
        self.assertEqual(exits, [3])


class WorkerProgram(Base):
    def test_the_real_worker_program_starts_and_reports_a_clear_error_without_a_model(self):
        """worker_main itself (not the stand-in): with no model it must end cleanly and say why."""
        # cloud-only and offline: no model can be found, whatever is running on this machine
        env = dict(os.environ, AGX_OFFLINE="1", AGX_WORKER_MODELS="cloud", HOME=self.tmp.name)
        with mock.patch.dict(os.environ, env):
            r = W.run_worker(self.repo, "add a file", timeout=60)
        self.assertEqual(r["status"], "failed")
        self.assertTrue(r["error"])
        self.assertTrue(r["removed"])
        self.assertRepoUntouched()


class ModelChoice(unittest.TestCase):
    META = {"llama3.2": {"caps": ["completion", "tools"], "size_mb": 1926},
            "agx-coder-fast": {"caps": ["completion", "tools"], "size_mb": 4466},
            "qwen2.5-coder:7b": {"caps": ["completion", "tools"], "size_mb": 4466},
            "agx-vision": {"caps": ["completion", "tools"], "size_mb": 5856},
            "plain": {"caps": ["completion"], "size_mb": 3000},
            "agx-coder": {"caps": ["completion", "tools"], "size_mb": 17697}}

    def setUp(self):
        import agent
        self.agent = agent
        patch = mock.patch.object(agent.providers, "ollama_model_meta", lambda *a, **k: dict(self.META))
        patch.start()
        self.addCleanup(patch.stop)

    def test_local_models_that_fit_come_first_coders_before_others_vision_last(self):
        order = [m for _, m in self.agent.local_tool_models()]
        self.assertEqual(order[:2], ["agx-coder-fast", "qwen2.5-coder:7b"])
        self.assertEqual(order[2:4], ["llama3.2", "agx-vision"])
        self.assertEqual(order[-1], "agx-coder")                    # too big for the GPU: last

    def test_a_model_without_tool_support_is_never_offered(self):
        self.assertNotIn("plain", [m for _, m in self.agent.local_tool_models()])

    def test_modes(self):
        cloud = [("groq", "openai/gpt-oss-120b")]
        with mock.patch.object(self.agent, "tool_models", lambda quick=False: list(cloud)):
            with mock.patch.dict(os.environ, {"AGX_WORKER_MODELS": "auto"}):
                auto = self.agent.worker_models()
            with mock.patch.dict(os.environ, {"AGX_WORKER_MODELS": "local"}):
                local = self.agent.worker_models()
            with mock.patch.dict(os.environ, {"AGX_WORKER_MODELS": "cloud"}):
                only_cloud = self.agent.worker_models()
        self.assertEqual(auto[0], cloud[0])                         # cloud first where it exists
        self.assertIn(("ollama", "agx-coder-fast"), auto)           # local as the fallback
        self.assertNotIn(cloud[0], local)                           # local: nothing leaves this machine
        self.assertTrue(all(p == "ollama" for p, _ in local))
        self.assertEqual(only_cloud, cloud)

    def test_a_named_model_goes_first(self):
        with mock.patch.dict(os.environ, {"AGX_WORKER_MODELS": "local", "AGX_WORKER_MODEL": "ollama/llama3.2"}):
            self.assertEqual(self.agent.worker_models()[0], ("ollama", "llama3.2"))

    def test_without_ollama_there_is_just_nothing(self):
        with mock.patch.object(self.agent.providers, "ollama_model_meta", side_effect=OSError("down")):
            self.assertEqual(self.agent.local_tool_models(), [])


class Turns(Base):
    def test_workers_take_turns_when_every_model_is_local(self):
        import agent
        with mock.patch.object(agent, "worker_models", lambda: [("ollama", "agx-coder-fast")]):
            self.assertEqual(W.parallelism(None, None), 1)
        with mock.patch.object(agent, "worker_models", lambda: [("groq", "x"), ("ollama", "y")]):
            self.assertEqual(W.parallelism(None, None), W.MAX_WORKERS)
        with mock.patch.object(agent, "worker_models", lambda: []):
            self.assertEqual(W.parallelism(None, None), W.MAX_WORKERS)
        self.assertEqual(W.parallelism(FAKE, None), W.MAX_WORKERS)          # a test's own program runs freely

    def test_one_at_a_time_really_is_one_at_a_time_and_stop_still_works(self):
        running, peak, lock = [0], [0], threading.Lock()
        gate = threading.Event()

        def run(messages, tools=None, cwd=None, **kw):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            gate.wait(5)
            with lock:
                running[0] -= 1
            yield "delta", "ok"
        with mock.patch.object(W, "parallelism", lambda c, r: 1):
            cancel = threading.Event()
            results = []
            t = threading.Thread(target=lambda: results.extend(W.run_workers(self.repo, ["a", "b", "c"], runner=run, cancel=cancel)))
            t.start()
            time.sleep(0.6)
            self.assertEqual(running[0], 1)                                 # the others are waiting their turn
            cancel.set()                                                    # stop while two are still waiting
            gate.set()
            t.join(20)
        self.assertEqual(peak[0], 1)
        self.assertEqual(sorted(r["status"] for r in results).count("cancelled"), 2)


if __name__ == "__main__":
    unittest.main()
