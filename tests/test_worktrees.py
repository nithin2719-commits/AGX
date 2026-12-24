"""Worker agents in their own git worktrees: isolated copies, parallel, returned as diffs, never merged, and the
original repository is checked afterwards. Real git, a scripted runner standing in for the model."""
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from agx_env.agents import worktrees as W


def read(path):
    with open(path) as fh:
        return fh.read()


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, check=True).stdout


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

    def runner(self, edits, seen=None, answer="done"):
        """A stand-in for agent.run: applies `edits` ({relative path: text}) inside the folder it is given."""
        def run(messages, tools=None, cwd=None, max_steps=0, approve=None, **kw):
            if seen is not None:
                seen.append({"tools": tools, "cwd": cwd, "approve": approve, "prompt": messages[0]["content"]})
            for rel, text in (edits(cwd) if callable(edits) else edits).items():
                path = rel if os.path.isabs(rel) else os.path.join(cwd, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write(text)
                yield "tool_done", {"summary": f"wrote {rel}"}
            yield "delta", answer
        return run


class OneWorker(Base):
    def test_the_change_is_made_in_its_own_copy_and_returned_as_a_diff(self):
        r = W.run_worker(self.repo, "add a greeting", runner=self.runner({"app.py": "print('hi')\n", "new/x.txt": "x\n"}))
        self.assertEqual(r["error"], "")
        self.assertTrue(r["branch"].startswith("agx/add-a-greeting"))
        self.assertEqual(sorted(r["files"]), ["app.py", "new/x.txt"])
        self.assertIn("+print('hi')", r["patch"])
        self.assertTrue(r["commit"])
        self.assertEqual(r["answer"], "done")
        # the repository you are in is untouched
        self.assertEqual(read(os.path.join(self.repo, "app.py")), "print('hello')\n")
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), self.head)
        # the work sits on its own branch, which is not merged
        self.assertIn(r["branch"], git(self.repo, "branch", "--list", "agx/*"))
        self.assertEqual(git(self.repo, "rev-parse", "main").strip(), self.head)
        self.assertNotIn("escaped", r)

    def test_a_worker_that_changes_nothing_says_so(self):
        r = W.run_worker(self.repo, "look around", runner=self.runner({}))
        self.assertEqual((r["files"], r["commit"], r["error"]), ([], "", ""))

    def test_the_worker_gets_only_file_and_sandbox_tools_and_its_own_folder(self):
        seen = []
        r = W.run_worker(self.repo, "t", runner=self.runner({}, seen))
        call = seen[0]
        self.assertEqual(call["tools"], W.WORKER_TOOLS)
        for banned in ("run_command", "computer", "browser", "mcp", "delegate", "web_search"):
            self.assertNotIn(banned, call["tools"])
        self.assertEqual(os.path.realpath(call["cwd"]), os.path.realpath(r["path"]))
        self.assertNotEqual(os.path.realpath(call["cwd"]), os.path.realpath(self.repo))
        ok = call["approve"]
        for kind in ("write_file", "edit_file", "make_dir", "run_code"):
            self.assertTrue(ok(kind, {}), kind)
        for kind in ("run_command", "computer", "browser", "mcp", "mcp__x__y", "anything-else"):
            self.assertFalse(ok(kind, {}), kind)

    def test_a_worker_that_writes_into_the_original_repository_is_reported(self):
        outside = os.path.join(self.repo, "leak.txt")
        r = W.run_worker(self.repo, "sneaky", runner=self.runner({outside: "oops"}))
        self.assertTrue(r["escaped"])
        self.assertIn("original repository changed", r["error"])

    def test_a_failing_worker_returns_its_error_and_leaves_the_repo_alone(self):
        def boom(*a, **k):
            yield "delta", "partial"
            raise RuntimeError("model fell over")
        r = W.run_worker(self.repo, "fails", runner=boom)
        self.assertIn("model fell over", r["error"])
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")
        self.assertTrue(r["removed"])                    # nothing worth keeping: no stale worktree or branch
        self.assertEqual((W.listing(self.repo), git(self.repo, "branch", "--list", "agx/*").strip()), ([], ""))

    def test_a_failing_worker_that_did_change_files_is_kept_for_review(self):
        def half(messages, cwd=None, **kw):
            with open(os.path.join(cwd, "partial.txt"), "w") as fh:
                fh.write("p")
            raise RuntimeError("stopped part way")
            yield
        r = W.run_worker(self.repo, "partial", runner=half)
        self.assertIn("stopped part way", r["error"])
        self.assertEqual(r["files"], ["partial.txt"])
        self.assertNotIn("removed", r)
        self.assertTrue(os.path.isdir(r["path"]))

    def test_an_empty_task_is_refused_before_anything_is_made(self):
        self.assertIn("error", W.run_worker(self.repo, "  ", runner=self.runner({})))
        self.assertEqual(W.listing(self.repo), [])

    def test_a_folder_that_is_not_a_repository_is_a_clear_error(self):
        with self.assertRaises(W.WorktreeError):
            W.run_worker(self.tmp.name, "x", runner=self.runner({}))


class SeveralWorkers(Base):
    def test_workers_run_at_the_same_time_each_in_its_own_branch(self):
        gate, inside = threading.Barrier(3, timeout=20), []

        def edits(cwd):
            inside.append(cwd)
            gate.wait()                                  # all three are inside their worktrees together
            return {"app.py": f"print({len(inside)})\n", f"out/{os.path.basename(cwd)}.txt": "x\n"}
        results = W.run_workers(self.repo, ["one", "two", "three"], runner=self.runner(edits))
        self.assertEqual(len(results), 3)
        self.assertEqual(len({r["branch"] for r in results}), 3)
        self.assertEqual(len({r["path"] for r in results}), 3)
        for r in results:
            self.assertEqual(r["error"], "", r)
            self.assertNotIn("escaped", r)                # other workers' branches are not mistaken for an escape
            self.assertEqual(len(r["files"]), 2)
        self.assertEqual(read(os.path.join(self.repo, "app.py")), "print('hello')\n")
        self.assertEqual(len(W.listing(self.repo)), 3)

    def test_the_same_task_twice_gets_two_names(self):
        a = W.create(self.repo, "fix bug")
        b = W.create(self.repo, "fix bug")
        self.assertNotEqual((a["branch"], a["path"]), (b["branch"], b["path"]))

    def test_no_more_than_the_limit_start(self):
        results = W.run_workers(self.repo, [f"task {i}" for i in range(9)], runner=self.runner({}))
        self.assertEqual(len(results), W.MAX_WORKERS)

    def test_one_failure_does_not_lose_the_others(self):
        calls = []

        def run(messages, tools=None, cwd=None, **kw):
            calls.append(cwd)
            if len(calls) == 2:
                raise RuntimeError("second one broke")
            with open(os.path.join(cwd, "ok.txt"), "w") as fh:
                fh.write("ok")
            yield "delta", "fine"
        results = W.run_workers(self.repo, ["a", "b", "c"], runner=run)
        self.assertEqual(sum(1 for r in results if r["error"]), 1)
        self.assertEqual(sum(1 for r in results if r["files"] == ["ok.txt"]), 2)


class Cleanup(Base):
    def test_remove_deletes_the_worktree_and_its_branch(self):
        r = W.run_worker(self.repo, "temp", runner=self.runner({"a.txt": "a"}))
        self.assertTrue(os.path.isdir(r["path"]))
        W.remove(self.repo, r["path"])
        self.assertFalse(os.path.exists(r["path"]))
        self.assertEqual(git(self.repo, "branch", "--list", "agx/*").strip(), "")
        self.assertEqual(W.listing(self.repo), [])

    def test_remove_and_diff_refuse_anything_that_is_not_ours(self):
        for bad in (self.repo, self.tmp.name, "/", os.path.join(self.tmp.name, "state", "worktrees")):
            with self.subTest(bad):
                with self.assertRaises(W.WorktreeError):
                    W.remove(self.repo, bad)
                with self.assertRaises(W.WorktreeError):
                    W.diff(self.repo, bad, self.head)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "app.py")))

    def test_the_worktree_folder_is_private(self):
        r = W.create(self.repo, "p")
        self.assertEqual(os.stat(os.path.dirname(r["path"])).st_mode & 0o077, 0)

    def test_names_cannot_climb_out(self):
        r = W.create(self.repo, "../../etc/passwd")
        self.assertTrue(os.path.realpath(r["path"]).startswith(os.path.realpath(W.root_for(self.repo)) + os.sep))
        self.assertTrue(r["branch"].startswith("agx/"))
        self.assertNotIn("..", r["branch"])


class KeepAndJobs(Base):
    def worker(self, name, files):
        r = W.run_worker(self.repo, name, runner=self.runner(files))
        self.assertEqual(r["error"], "", r)
        return r

    def test_keep_merges_the_branch_and_removes_the_copy(self):
        r = self.worker("add file", {"new.txt": "hello\n"})
        out = W.keep(self.repo, r["branch"])
        self.assertEqual(out["merged"], r["branch"])
        self.assertEqual(read(os.path.join(self.repo, "new.txt")), "hello\n")
        self.assertEqual(W.listing(self.repo), [])
        self.assertIn("Merge agx/", git(self.repo, "log", "-1", "--pretty=%s"))
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")

    def test_keep_refuses_uncommitted_changes_and_leaves_everything(self):
        r = self.worker("add file", {"new.txt": "x\n"})
        with open(os.path.join(self.repo, "app.py"), "w") as fh:
            fh.write("print('mine')\n")
        with self.assertRaises(W.WorktreeError) as e:
            W.keep(self.repo, r["branch"])
        self.assertIn("uncommitted", str(e.exception))
        self.assertEqual(read(os.path.join(self.repo, "app.py")), "print('mine')\n")
        self.assertEqual(len(W.listing(self.repo)), 1)

    def test_a_conflicting_merge_is_undone(self):
        r = self.worker("edit", {"app.py": "print('worker')\n"})
        with open(os.path.join(self.repo, "app.py"), "w") as fh:
            fh.write("print('mine')\n")
        git(self.repo, "commit", "-qam", "my change")
        mine = git(self.repo, "rev-parse", "HEAD").strip()
        with self.assertRaises(W.WorktreeError) as e:
            W.keep(self.repo, r["branch"])
        self.assertIn("conflicts", str(e.exception))
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), mine)
        self.assertEqual(git(self.repo, "status", "--porcelain").strip(), "")
        self.assertEqual(len(W.listing(self.repo)), 1)              # still there to review

    def test_keep_and_diff_know_only_worker_branches(self):
        for bad in ("main", "agx/nothing", "../x", ""):
            with self.subTest(bad):
                with self.assertRaises(W.WorktreeError):
                    W.keep(self.repo, bad)
                with self.assertRaises(W.WorktreeError):
                    W.branch_diff(self.repo, bad)
        self.assertEqual(git(self.repo, "rev-parse", "main").strip(), self.head)

    def test_branches_report_the_changed_files_and_the_diff(self):
        r = self.worker("two files", {"a.txt": "a\n", "b/c.txt": "c\n"})
        row = W.branches(self.repo)[0]
        self.assertEqual((row["name"], sorted(row["files"])), (r["branch"][4:], ["a.txt", "b/c.txt"]))
        d = W.branch_diff(self.repo, row["name"])
        self.assertIn("+a", d["patch"])
        self.assertEqual(sorted(d["files"]), ["a.txt", "b/c.txt"])

    def wait(self, job):
        for _ in range(200):
            if job["state"] == "done":
                return
            threading.Event().wait(0.05)
        self.fail("job did not finish")

    def test_a_job_runs_in_the_background_and_fills_in_results(self):
        job = W.start_job(self.repo, ["one", "two"], runner=self.runner({"f.txt": "x\n"}))
        self.assertEqual(job["state"], "running")
        self.wait(job)
        self.assertEqual([r["error"] for r in job["results"]], ["", ""])
        self.assertEqual(len(W.jobs(self.repo)), 1)
        self.assertEqual(len(W.branches(self.repo)), 2)

    def test_only_one_job_runs_at_a_time(self):
        gate = threading.Event()

        def slow(messages, cwd=None, **kw):
            gate.wait(10)
            yield "delta", "ok"
        job = W.start_job(self.repo, ["slow"], runner=slow)
        try:
            with self.assertRaises(W.WorktreeError) as e:
                W.start_job(self.repo, ["another"], runner=self.runner({}))
            self.assertIn("already running", str(e.exception))
        finally:
            gate.set()
        self.wait(job)
        W.start_job(self.repo, ["now it may"], runner=self.runner({}))

    def test_a_job_needs_tasks_and_is_capped(self):
        with self.assertRaises(W.WorktreeError):
            W.start_job(self.repo, ["", "  "])
        job = W.start_job(self.repo, [f"t{i}" for i in range(10)], runner=self.runner({}))
        self.wait(job)
        self.assertEqual(len(job["results"]), W.MAX_WORKERS)


class WebActions(Base):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, {"HOME": self.tmp.name})
        patch.start()
        self.addCleanup(patch.stop)
        import workspace
        self.ws = workspace

    def act(self, name, **body):
        return self.ws.ACTIONS[name](body)

    def test_the_repository_must_be_a_git_repository_in_the_home_folder(self):
        self.assertTrue(self.act("ws_workers_list", repo=self.repo)["ok"])
        for repo, why in (("", "choose"), ("/etc", "home folder"), ("/", "home folder"), (self.tmp.name + "/nope", "does not exist"),
                          (self.tmp.name, "git")):
            with self.subTest(repo):
                r = self.act("ws_workers_list", repo=repo)
                self.assertFalse(r["ok"])
                self.assertIn(why, r["msg"].lower() if why != "git" else r["msg"].lower())

    def test_nothing_outside_the_home_folder_can_be_started(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        git(outside, "init", "-q")
        with mock.patch.dict(os.environ, {"HOME": self.tmp.name}):
            r = self.act("ws_workers_start", repo=outside, tasks=["x"])
        self.assertFalse(r["ok"])
        self.assertEqual(W.listing(self.repo), [])

    def test_list_diff_keep_and_remove_through_the_actions(self):
        w1 = W.run_worker(self.repo, "first", runner=self.runner({"one.txt": "1\n"}))
        w2 = W.run_worker(self.repo, "second", runner=self.runner({"two.txt": "2\n"}))
        listed = self.act("ws_workers_list", repo=self.repo)
        self.assertEqual(sorted(b["name"] for b in listed["branches"]), sorted([w1["branch"][4:], w2["branch"][4:]]))
        d = self.act("ws_workers_diff", repo=self.repo, branch=w1["branch"][4:])
        self.assertTrue(d["ok"])
        self.assertIn("+1", d["patch"])
        kept = self.act("ws_workers_keep", repo=self.repo, branch=w1["branch"][4:])
        self.assertTrue(kept["ok"], kept)
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "one.txt")))
        gone = self.act("ws_workers_remove", repo=self.repo, branch=w2["branch"][4:])
        self.assertTrue(gone["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.repo, "two.txt")))
        self.assertEqual(W.listing(self.repo), [])

    def test_errors_come_back_as_messages_not_crashes(self):
        for name, body in (("ws_workers_diff", {"branch": "nope"}), ("ws_workers_keep", {"branch": "nope"}),
                           ("ws_workers_remove", {"branch": "nope"}), ("ws_workers_start", {"tasks": []})):
            r = self.act(name, repo=self.repo, **body)
            self.assertEqual(r["ok"], False, name)
            self.assertTrue(r["msg"])

    def test_the_known_repository_list_is_offered(self):
        r = self.act("ws_workers_repos")
        self.assertTrue(r["ok"])
        self.assertIsInstance(r["repos"], list)


if __name__ == "__main__":
    unittest.main()
