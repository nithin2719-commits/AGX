"""Pause and Resume from the Command Center, end to end in a real browser: button, request, supervisor state,
what the workers did, and what the page shows. Only the agents are stand-ins (tests/pause_dashboard.py)."""
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from webharness import NO_BROWSER, DashboardCase


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WebPause(DashboardCase):
    DASHBOARD_SCRIPT = os.path.join(HERE, "pause_dashboard.py")

    @classmethod
    def prepare(cls, state_dir):
        cls.gate = os.path.join(state_dir, "gate")

    # -------------------------------------------------------------- helpers
    def center(self):
        pg = self.page(still=True)
        self.sent = []
        pg.on("request", lambda r: self.sent.append(r.post_data_json) if r.url.endswith("/action") and r.post_data else None)
        self.opened(pg, "#/os")
        pg.wait_for_selector("#os-sup-goal")
        return pg

    def start(self, pg, goal):
        pg.fill("#os-sup-goal", goal)
        pg.click('[data-os="supRun"]')

    def release(self, goal, step):
        os.makedirs(self.gate, exist_ok=True)
        open(os.path.join(self.gate, f"{goal.replace(' ', '-')}.{step}.go"), "w").close()

    def started(self, goal):
        try:
            with open(os.path.join(self.gate, "started.log")) as f:
                return [ln.rsplit(":", 1)[1] for ln in f.read().splitlines() if ln.startswith(goal + ":")]
        except FileNotFoundError:
            return []

    def wait_started(self, pg, goal, steps, timeout=10):
        end = time.time() + timeout
        while self.started(goal) != steps and time.time() < end:
            pg.wait_for_timeout(100)
        self.assertEqual(self.started(goal), steps)

    def row(self, pg, goal):
        return pg.locator("#osbody .os-item").filter(has_text=goal).first

    def button(self, pg, goal, act):
        return self.row(pg, goal).locator(f'[data-os="{act}"]')

    def status(self, pg, goal):
        return pg.evaluate("g => post({action: 'ws_os_supervisor', op: 'runs'}).then(j => (j.runs.find(r => r.goal === g) || {}).status)", goal)

    def wait_status(self, pg, goal, want, timeout=10):
        end = time.time() + timeout
        while self.status(pg, goal) != want and time.time() < end:
            pg.wait_for_timeout(100)
        self.assertEqual(self.status(pg, goal), want)

    def ops(self):
        return [p.get("op") for p in self.sent if p.get("action") == "ws_os_supervisor" and p.get("op") in ("pause", "resume")]

    # -------------------------------------------------------------- tests
    def test_pause_and_resume_twice_from_the_buttons(self):
        goal = "e2e twice"
        pg = self.center()
        self.start(pg, goal)
        self.wait_started(pg, goal, ["a"])
        self.button(pg, goal, "supPause").wait_for(timeout=6000)          # offered while step one is still running
        self.button(pg, goal, "supPause").click()
        pg.wait_for_function("document.querySelector('#toast').textContent.includes('Pausing after the current step')")
        self.assertEqual(self.ops(), ["pause"], "the button sent one pause request")
        pausing = self.button(pg, goal, "supPause")
        pausing.filter(has_text="Pausing").wait_for(timeout=5000)
        self.assertTrue(pausing.is_disabled(), "it cannot be asked twice, and says it is waiting")
        self.assertEqual(self.status(pg, goal), "running", "the step in progress is not cut off")
        self.release(goal, "a")
        self.wait_status(pg, goal, "paused")
        self.button(pg, goal, "supResume").wait_for(timeout=6000)          # the page catches up by itself
        self.assertEqual(self.button(pg, goal, "supPause").count(), 0)
        pg.wait_for_timeout(600)
        self.assertEqual(self.started(goal), ["a"], "no worker moved on while paused")
        agents = pg.evaluate("post({action: 'ws_os_agents', op: 'list'}).then(j => j.agents.map(a => [a.id, a.state]))")
        self.assertEqual([x for x in agents if x[1] in ("running", "retrying")], [], "no agent is left showing as busy")

        self.button(pg, goal, "supResume").click()
        self.wait_started(pg, goal, ["a", "b"])
        self.button(pg, goal, "supPause").wait_for(timeout=6000)
        self.button(pg, goal, "supPause").click()
        self.release(goal, "b")
        self.wait_status(pg, goal, "paused")
        self.button(pg, goal, "supResume").wait_for(timeout=6000)
        self.button(pg, goal, "supResume").click()
        self.wait_started(pg, goal, ["a", "b", "c"])
        self.release(goal, "c")
        self.wait_status(pg, goal, "completed")
        self.row(pg, goal).filter(has_text="completed").wait_for(timeout=6000)
        for act in ("supPause", "supResume", "supCancel"):
            self.assertEqual(self.button(pg, goal, act).count(), 0, f"{act} offered on a finished run")
        self.assertEqual(self.started(goal), ["a", "b", "c"], "each step ran exactly once")

    def test_a_second_resume_of_a_running_run_is_refused(self):
        goal = "e2e double"
        pg = self.center()
        self.start(pg, goal)
        self.wait_started(pg, goal, ["a"])
        rid = goal.replace(" ", "-")
        again = pg.evaluate("id => post({action: 'ws_os_supervisor', op: 'resume', run_id: id})", rid)
        self.assertFalse(again["ok"])
        self.assertIn("already running", again["error"])
        pg.wait_for_timeout(500)
        self.assertEqual(self.started(goal), ["a"], "no second copy of the step was started")
        for s in "abc":
            self.release(goal, s)
        self.wait_status(pg, goal, "completed")
        self.assertEqual(self.started(goal), ["a", "b", "c"])

    def test_pause_that_cannot_be_delivered_or_is_too_late_says_so(self):
        goal = "e2e errors"
        pg = self.center()
        self.start(pg, goal)
        self.wait_started(pg, goal, ["a"])
        self.button(pg, goal, "supPause").wait_for(timeout=6000)
        pg.route("**/action", lambda r: r.abort())
        self.button(pg, goal, "supPause").click()
        pg.wait_for_function("document.querySelector('#toast').textContent.includes('Could not pause')")
        pg.unroute("**/action")
        for s in "abc":
            self.release(goal, s)
        self.wait_status(pg, goal, "completed")
        late = pg.evaluate("id => post({action: 'ws_os_supervisor', op: 'pause', run_id: id})", goal.replace(" ", "-"))
        self.assertFalse(late["ok"])
        self.assertIn("only a running run", late["error"])


if __name__ == "__main__":
    unittest.main()
