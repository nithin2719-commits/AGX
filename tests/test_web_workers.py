"""The Workers page in a real browser, on a real dashboard and real git repositories: list the worker
branches, review a diff, Keep (two clicks, merges), Discard, start workers (no model here, so the honest
error path), refuse a repository outside the home folder, and fit a phone. Worker branches are made
beforehand with the scripted runner (no model needed). Skipped without Playwright and Chromium."""
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from webharness import NO_BROWSER, DashboardCase
from agx_env.agents import worktrees as W


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True, check=True).stdout


def scripted(files):
    def run(messages, tools=None, cwd=None, **kw):
        for rel, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(cwd, rel)), exist_ok=True)
            with open(os.path.join(cwd, rel), "w") as fh:
                fh.write(text)
        yield "delta", "done"
    return run


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WorkersBase(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        home = os.path.join(os.path.dirname(state_dir), "home")
        cls.repo = os.path.join(home, "proj")
        os.makedirs(cls.repo)
        git(cls.repo, "init", "-q", "-b", "main")
        git(cls.repo, "config", "user.email", "t@example.com")
        git(cls.repo, "config", "user.name", "t")
        with open(os.path.join(cls.repo, "app.py"), "w") as fh:
            fh.write("print('hello')\n")
        git(cls.repo, "add", "-A")
        git(cls.repo, "commit", "-q", "-m", "first")
        cls.state_dir = state_dir
        cls.first = git(cls.repo, "rev-parse", "HEAD").strip()

    def setUp(self):
        """Every test starts from the same repository and the same two workers."""
        old = os.environ.get("AGX_STATE_DIR")
        os.environ["AGX_STATE_DIR"] = self.state_dir      # the dashboard looks in the same place
        self.addCleanup(lambda: os.environ.pop("AGX_STATE_DIR") if old is None else os.environ.__setitem__("AGX_STATE_DIR", old))
        for w in W.listing(self.repo):
            W.remove(self.repo, w["path"])
        git(self.repo, "reset", "-q", "--hard", self.first)
        git(self.repo, "clean", "-qfd")
        W.run_worker(self.repo, "add docs", runner=scripted({"docs/guide.md": "# Guide\n", "app.py": "print('hi')\n"}))
        W.run_worker(self.repo, "add license", runner=scripted({"LICENSE": "MIT\n"}))

    def go(self, width=1440, height=900):
        pg = self.page(width=width, height=height, still=True)
        self.opened(pg, "#/workers")
        pg.wait_for_selector("#view-workers:not([hidden])")
        pg.fill("#wkrepo", self.repo)
        pg.press("#wkrepo", "Enter")
        return pg

    def items(self, pg):
        pg.wait_for_selector(".wk-item")
        return pg.locator(".wk-item")



class WorkersPage(WorkersBase):
    def test_the_page_is_in_the_rail_and_lists_the_workers(self):
        pg = self.go()
        self.assertEqual(pg.get_attribute('.nav[data-nav="workers"]', "aria-label"), "Workers")
        self.assertIn("on", pg.get_attribute('.nav[data-nav="workers"]', "class"))
        self.assertEqual(self.items(pg).count(), 2)
        text = pg.inner_text("#wklist")
        self.assertIn("add-docs", text)
        self.assertIn("2 files changed", text)
        self.assertIn("1 file changed", text)

    def test_review_shows_the_diff_with_colour_and_hides_again(self):
        pg = self.go()
        row = self.items(pg).filter(has_text="add-docs")
        row.get_by_role("button", name="Review changes").click()
        pg.wait_for_selector(".wk-diff")
        self.assertIn("+print('hi')", pg.inner_text(".wk-diff"))
        self.assertGreater(pg.locator(".wk-diff .wk-add").count(), 0)
        self.assertGreater(pg.locator(".wk-diff .wk-del").count(), 0)
        self.assertEqual(pg.get_attribute(".wk-diff", "tabindex"), "0")           # scrollable output is reachable
        row.get_by_role("button", name="Hide changes").click()
        self.assertEqual(pg.locator(".wk-diff").count(), 0)

    def test_keep_needs_a_second_click_then_merges_and_removes_the_copy(self):
        pg = self.go()
        row = self.items(pg).filter(has_text="add-license")
        before = git(self.repo, "rev-parse", "HEAD").strip()
        row.get_by_role("button", name="Keep").click()
        pg.wait_for_selector("text=Confirm merge")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), before)       # one click changes nothing
        self.assertFalse(os.path.exists(os.path.join(self.repo, "LICENSE")))
        row.get_by_role("button", name="Confirm merge").click()
        pg.wait_for_function("document.querySelectorAll('.wk-item').length === 1")
        self.assertTrue(os.path.isfile(os.path.join(self.repo, "LICENSE")))
        self.assertEqual(len(W.listing(self.repo)), 1)
        self.assertIn("Merge agx/", git(self.repo, "log", "-1", "--pretty=%s"))
        self.assertIn("Merged", pg.inner_text("#toast"))

    def test_discard_removes_a_worker_without_touching_the_repository(self):
        pg = self.go()
        row = self.items(pg).filter(has_text="add-docs")
        head = git(self.repo, "rev-parse", "HEAD").strip()
        row.get_by_role("button", name="Discard").click()
        pg.wait_for_function("document.querySelectorAll('.wk-item').length === 0 || !document.body.innerText.includes('add-docs')")
        self.assertFalse(os.path.exists(os.path.join(self.repo, "docs")))
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), head)
        self.assertEqual(git(self.repo, "branch", "--list", "agx/add-docs").strip(), "")

    def test_start_without_a_task_says_so_and_sends_nothing(self):
        pg = self.go()
        requests = []
        pg.on("request", lambda r: requests.append(r.post_data or "") if "/action" in r.url else None)
        pg.click("#wkgo")
        pg.wait_for_selector("#toast:has-text('at least one task')")
        self.assertFalse(any("ws_workers_start" in r for r in requests))

    def test_a_repository_outside_the_home_folder_is_refused_in_the_page(self):
        pg = self.go()
        pg.fill("#wkrepo", "/etc")
        pg.press("#wkrepo", "Enter")
        pg.wait_for_selector("#wkrepoerr:not([hidden]) :text('home folder')")      # said under the field it is about
        self.assertEqual(pg.get_attribute("#wkrepo", "aria-invalid"), "true")
        self.assertEqual(pg.locator(".wk-item").count(), 0)

    def test_the_page_fits_a_phone_and_every_control_has_a_name(self):
        pg = self.go(width=390, height=800)
        self.items(pg)
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)
        unnamed = pg.evaluate("""() => [...document.querySelectorAll('#view-workers button, #view-workers input, #view-workers textarea')]
            .filter(e => e.getClientRects().length && !(e.innerText || '').trim() && !e.getAttribute('aria-label')
                && !document.querySelector(`label[for="${e.id}"]`)).map(e => e.outerHTML.slice(0, 80))""")
        self.assertEqual(unnamed, [])


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WorkersFailure(WorkersBase):
    """A worker that reports an error, with the stand-in program so no real model is ever called."""
    DASHBOARD_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_fake_workers.py")

    def test_a_failing_worker_shows_its_error_and_leaves_no_copy(self):
        pg = self.go()
        existing = self.items(pg).count()
        pg.fill("#wktasks", "write a README MODE:error")
        pg.click("#wkgo")
        pg.wait_for_selector("#wkjob .wk-state.bad", timeout=30000)
        self.assertIn("the model refused", pg.inner_text("#wkjob").lower())
        self.assertEqual(pg.locator(".wk-item").count(), existing)               # the failed worker removed its copy
        pg.wait_for_function("!document.getElementById('wkgo').disabled", timeout=10000)


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WorkersStop(WorkersBase):
    """Stop, in the page, with workers that really run as processes (the stand-in program, on cue)."""
    DASHBOARD_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_fake_workers.py")
    FAKE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_worker.py")

    def running(self):
        r = subprocess.run(["pgrep", "-fc", self.FAKE], capture_output=True, text=True)
        return int(r.stdout.strip() or 0)

    def test_stop_ends_the_workers_and_the_page_says_so(self):
        pg = self.go()
        self.items(pg)
        existing = pg.locator(".wk-item").count()
        pg.fill("#wktasks", "slow one MODE:sleep\nslow two MODE:sleep")
        pg.click("#wkgo")
        pg.wait_for_selector("#wkjob button:has-text('Stop')", timeout=20000)
        pg.wait_for_function("document.querySelectorAll('#wkjob .xspin').length === 2", timeout=20000)
        self.assertTrue(pg.is_disabled("#wkgo"))                          # no second run while one is going
        deadline = __import__("time").time() + 15
        while self.running() < 2 and __import__("time").time() < deadline:
            __import__("time").sleep(0.2)
        self.assertEqual(self.running(), 2)                               # two real processes
        pg.click("#wkjob button:has-text('Stop')")
        pg.wait_for_selector("#wkjob :text('Last run')", timeout=30000)
        self.assertEqual(pg.locator("#wkjob .wk-state:has-text('stopped')").count(), 2)
        self.assertEqual(self.running(), 0)                               # and both are gone
        self.assertEqual(pg.locator(".wk-item").count(), existing)        # unchanged workers left no copies
        pg.wait_for_function("!document.getElementById('wkgo').disabled")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), self.first)

    def test_stop_keeps_work_a_worker_had_already_done(self):
        pg = self.go()
        pg.fill("#wktasks", "half way MODE:partial")
        pg.click("#wkgo")
        pg.wait_for_selector("#wkjob .xspin", timeout=20000)
        deadline = __import__("time").time() + 15
        while self.running() < 1 and __import__("time").time() < deadline:
            __import__("time").sleep(0.2)
        __import__("time").sleep(1)                                       # let it write its file
        pg.click("#wkjob button:has-text('Stop')")
        pg.wait_for_selector("#wkjob :text('Last run')", timeout=30000)
        self.assertIn("1 file kept", pg.inner_text("#wkjob"))
        self.assertIn("partial.txt", pg.inner_text("#wklist"))
        pg.locator(".wk-item").filter(has_text="half-way").get_by_role("button", name="Discard").click()
        pg.wait_for_function("!document.body.innerText.includes('half-way')")


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WorkersCliAgent(WorkersBase):
    """Another command-line agent, registered and run from the page."""

    def test_register_pick_run_and_remove(self):
        prog = os.path.join(os.path.dirname(self.state_dir), "home", "fakecli")
        with open(prog, "w") as fh:
            fh.write('#!/bin/sh\necho "from the other agent" > other.txt\necho done it\n')
        os.chmod(prog, 0o755)
        pg = self.go()
        self.items(pg)
        self.assertTrue(pg.locator("#wkagentrow").is_hidden())                 # nothing registered: no extra choice shown
        pg.click("#wkagents summary")
        pg.fill("#wkagname", "other")
        pg.fill("#wkagcmd", "no spaces {task} {task}")
        pg.click('[data-do="wkAgentAdd"]')
        pg.wait_for_selector("#toast:has-text('exactly once')")
        pg.fill("#wkagcmd", prog + " {task}")
        pg.click('[data-do="wkAgentAdd"]')
        pg.wait_for_selector("#wkaglist :text('other')")
        pg.wait_for_selector("#wkagentrow:not([hidden])")
        pg.select_option("#wkagent", "other")
        pg.fill("#wktasks", "make the file")
        pg.click("#wkgo")
        pg.wait_for_selector("#wkjob :text('1 file kept')", timeout=30000)
        pg.wait_for_selector(".wk-item:has-text('other.txt')")
        pg.click('[data-do="wkAgentRemove"]')
        pg.wait_for_selector("#wkagentrow", state="hidden")


if __name__ == "__main__":
    unittest.main()
