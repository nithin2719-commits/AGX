"""The supervisor's run lifecycle beyond the happy path (tests/test_agx3_os.py and test_agx2_os.py cover
planning, pause/approve/resume, adaptive replanning, one cancel and the crash scan): a failed step and
its resume, cancel when a run is paused / finished / has steps in flight, real parallelism, step
timeouts, resuming an interrupted checkpoint, and several runs at once. A fake runner stands in for the
agents; state is a throwaway directory."""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import security
import supervisor

step = supervisor._make_step


def plan(pid, *steps, goal="lifecycle test"):
    return {"plan_id": pid, "goal": goal, "steps": list(steps)}


def ok(step_, prompt, **kw):
    return {"answer": f"done {step_['id']} with enough words to count as a real answer", "error": ""}


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agx-sup-")
        self.env = os.environ.get("AGX_STATE_DIR")
        os.environ["AGX_STATE_DIR"] = self.tmp

    def tearDown(self):
        if self.env is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.env
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------ failure and recovery
    def test_a_failed_step_stops_the_run_and_resume_retries_only_what_is_left(self):
        p = plan("life_fail", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"),
                 step("c", "C", "code_review", ["b"], "g3"))
        calls, broken = [], [True]

        def runner(s, prompt, **kw):
            calls.append(s["id"])
            if s["id"] == "b" and broken[0]:
                return {"answer": "", "error": "the model fell over"}
            return ok(s, prompt)

        r1 = supervisor.execute_plan(p, runner=runner, run_id="life_fail")
        self.assertEqual(r1["status"], "failed")
        self.assertEqual(supervisor.load_checkpoint("life_fail")["status"], "failed")
        self.assertIn("a", r1["done_ids"])
        self.assertNotIn("c", calls, "nothing after the failed step ran")
        before = list(calls)
        broken[0] = False
        r2 = supervisor.resume_run("life_fail", runner=runner)
        self.assertEqual(r2["status"], "completed", r2)
        self.assertEqual(calls[len(before):].count("a"), 0, "finished work is not redone")
        self.assertIn("c", r2["done_ids"])

    # ------------------------------------------------------------ pause
    def test_pausing_a_running_run_stops_before_the_next_step_and_resume_finishes_it(self):
        p = plan("life_pause", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"))
        inside, release = threading.Event(), threading.Event()
        calls = []

        def runner(s, prompt, **kw):
            calls.append(s["id"])
            if s["id"] == "a":
                inside.set()
                release.wait(5)
            return ok(s, prompt)

        out = {}
        th = threading.Thread(target=lambda: out.update(r=supervisor.execute_plan(p, runner=runner, run_id="life_pause")))
        th.start()
        self.assertTrue(inside.wait(5))
        self.assertEqual(supervisor.load_checkpoint("life_pause")["status"], "running", "tracked before step one ends")
        self.assertTrue(supervisor.pause_run("life_pause")["ok"])
        release.set()
        th.join(10)
        self.assertEqual(out["r"]["status"], "paused")
        self.assertEqual(calls, ["a"], "the next step did not start")
        r = supervisor.resume_run("life_pause", runner=runner)
        self.assertEqual(r["status"], "completed", r)
        self.assertEqual(calls, ["a", "b"])

    def test_a_run_that_is_running_cannot_be_started_a_second_time(self):
        p = plan("life_twice", step("a", "A", "research", [], "g1"))
        inside, release, calls = threading.Event(), threading.Event(), []

        def runner(s, prompt, **kw):
            calls.append(s["id"])
            inside.set()
            release.wait(5)
            return ok(s, prompt)

        th = threading.Thread(target=lambda: supervisor.execute_plan(p, runner=runner, run_id="life_twice"))
        th.start()
        self.assertTrue(inside.wait(5))
        again = supervisor.resume_run("life_twice", runner=runner)
        self.assertFalse(again["ok"])
        self.assertIn("already running", again["error"])
        release.set()
        th.join(10)
        self.assertEqual(calls, ["a"])
        self.assertTrue(supervisor.resume_run("life_twice", runner=runner)["ok"], "once it has ended it can be asked again")

    def test_only_a_running_run_can_be_paused(self):
        supervisor.execute_plan(plan("life_np", step("a", "A", "research", [], "g1")), runner=ok, run_id="life_np")
        self.assertFalse(supervisor.pause_run("life_np")["ok"])
        self.assertFalse(supervisor.pause_run("no_such_run")["ok"])

    # ------------------------------------------------------------ cancel
    def test_cancelling_a_paused_run_keeps_it_cancelled_and_it_does_not_resume(self):
        p = plan("life_cp", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"))
        r = supervisor.execute_plan(p, runner=ok, run_id="life_cp", pause_after="a")
        self.assertEqual(r["status"], "paused")
        supervisor.cancel_run("life_cp", "changed my mind")
        self.assertEqual(supervisor.load_checkpoint("life_cp")["status"], "cancelled")
        calls = []
        again = supervisor.resume_run("life_cp", runner=lambda s, pr, **k: calls.append(s["id"]) or ok(s, pr))
        self.assertEqual(calls, [], "a cancelled run must not start running again")
        self.assertNotEqual(again.get("status"), "completed")
        self.assertEqual(supervisor.load_checkpoint("life_cp")["status"], "cancelled")

    def test_a_cancelled_run_can_be_run_again_only_on_purpose(self):
        p = plan("life_re", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"))
        supervisor.execute_plan(p, runner=ok, run_id="life_re", pause_after="a")
        supervisor.cancel_run("life_re")
        refused = supervisor.resume_run("life_re", runner=ok)
        self.assertFalse(refused["ok"])
        self.assertEqual(supervisor.resume_run("life_re", runner=ok)["ok"], False, "asking twice does not slip it through")
        calls = []
        again = supervisor.resume_run("life_re", runner=lambda s, pr, **k: calls.append(s["id"]) or ok(s, pr), restart=True)
        self.assertEqual(again["status"], "completed", again)
        self.assertEqual(calls, ["b"])

    def test_cancelling_a_finished_run_changes_nothing(self):
        p = plan("life_done", step("a", "A", "research", [], "g1"))
        self.assertEqual(supervisor.execute_plan(p, runner=ok, run_id="life_done")["status"], "completed")
        supervisor.cancel_run("life_done")
        self.assertEqual(supervisor.load_checkpoint("life_done")["status"], "completed")
        security.clear_cancel("life_done")

    def test_a_completed_run_resumed_does_no_work_and_stays_completed(self):
        p = plan("life_again", step("a", "A", "research", [], "g1"))
        supervisor.execute_plan(p, runner=ok, run_id="life_again")
        calls = []
        r = supervisor.resume_run("life_again", runner=lambda s, pr, **k: calls.append(s["id"]) or ok(s, pr))
        self.assertEqual(calls, [])
        self.assertEqual(r["status"], "completed")

    def test_cancel_reaches_steps_running_at_the_same_time_and_nothing_after(self):
        p = plan("life_par", step("a", "A", "research", [], "g1"), step("b", "B", "linux_admin", [], "g1"),
                 step("c", "C", "code_review", ["a", "b"], "g2"))
        started, release = threading.Barrier(2, timeout=5), threading.Event()
        seen = []

        def runner(s, prompt, **kw):
            seen.append(s["id"])
            if s["id"] in ("a", "b"):
                started.wait()                       # both are running together
                if s["id"] == "a":
                    supervisor.cancel_run("life_par", "stop")
                release.wait(2)
            return ok(s, prompt)

        threading.Timer(0.5, release.set).start()
        r = supervisor.execute_plan(p, runner=runner, max_workers=2, run_id="life_par")
        self.assertEqual(r["status"], "cancelled", r)
        self.assertNotIn("c", seen)
        self.assertEqual(supervisor.load_checkpoint("life_par")["status"], "cancelled")

    # ------------------------------------------------------------ concurrency
    def test_independent_steps_really_run_at_once(self):
        p = plan("life_conc", step("a", "A", "research", [], "g1"), step("b", "B", "linux_admin", [], "g1"),
                 step("c", "C", "docs", [], "g1"))

        def slow(s, prompt, **kw):
            time.sleep(0.4)
            return ok(s, prompt)

        t0 = time.monotonic()
        r = supervisor.execute_plan(p, runner=slow, max_workers=3, run_id="life_conc")
        took = time.monotonic() - t0
        self.assertEqual(r["status"], "completed")
        self.assertLess(took, 1.0, f"three 0.4 s steps took {took:.2f} s: they ran one after another")

    def test_several_runs_at_once_keep_separate_state(self):
        results, errors = {}, []

        def go(n):
            try:
                p = plan(f"life_multi_{n}", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"),
                         goal=f"goal {n}")
                results[n] = supervisor.execute_plan(p, runner=lambda s, pr, **k: (time.sleep(0.05), ok(s, pr))[1],
                                                     run_id=f"life_multi_{n}")
            except Exception as e:                       # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=go, args=(n,)) for n in range(6)]
        [t.start() for t in threads]
        [t.join(20) for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual({n: r["status"] for n, r in results.items()}, {n: "completed" for n in range(6)})
        runs = {r["run_id"]: r for r in supervisor.list_runs(50)}
        for n in range(6):
            self.assertEqual(runs[f"life_multi_{n}"]["goal"], f"goal {n}")
            self.assertEqual(runs[f"life_multi_{n}"]["completed_steps"], 2)

    def test_a_full_team_makes_the_next_step_wait_not_fail(self):
        # One seat and three runs of two steps. The first step sits longer than the two seconds the others used to wait before
        # giving up, and the second step of a run passes notes on, which used to ask for a seat while sitting on the only one.
        from agx_env.intelligence.workforce import AgentCallLedger
        ledger = AgentCallLedger(max_concurrent=1, path=os.path.join(self.tmp, "ledger.json"))
        busy, most, lock, first, out = [0], [0], threading.Lock(), [2.3], {}

        def work(s, pr, **k):
            with lock:
                busy[0] += 1
                most[0] = max(most[0], busy[0])
                nap = first.pop() if first else 0.05
            time.sleep(nap)
            with lock:
                busy[0] -= 1
            return ok(s, pr)

        def go(n):
            p = plan(f"life_full_{n}", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"))
            try:
                r = supervisor.execute_plan(p, runner=work, run_id=f"life_full_{n}")
                out[n] = r["status"] if r["status"] == "completed" else str(r.get("error") or r)[:200]
            except Exception as e:                       # noqa: BLE001
                out[n] = str(e)

        with mock.patch("agx_env.intelligence.workforce.DEFAULT_LEDGER", ledger):
            threads = [threading.Thread(target=go, args=(n,)) for n in range(3)]
            [t.start() for t in threads]
            [t.join(30) for t in threads]
        self.assertEqual(out, {n: "completed" for n in range(3)})
        self.assertEqual(most[0], 1)
        self.assertEqual(ledger.usage_today(), {"research": 3, "coding": 6})
        self.assertTrue(ledger._sem.acquire(timeout=0), "every seat was given back")

    def test_waiting_for_a_seat_ends_when_the_run_is_stopped(self):
        from agx_env.intelligence.workforce import AgentCallLedger
        ledger = AgentCallLedger(max_concurrent=1, path=os.path.join(self.tmp, "ledger.json"))
        self.assertTrue(ledger.acquire_turn("a")[0])
        t0, stop = time.time(), threading.Event()
        threading.Timer(0.3, stop.set).start()
        got, why = ledger.acquire_turn("b", wait=30, cancelled=stop.is_set)
        self.assertEqual((got, "cancelled" in why), (False, True))
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(ledger.acquire_turn("b", wait=0), (False, "team concurrency ceiling busy"))
        self.assertEqual(ledger.acquire_turn("notes", place=False), (True, "ok"))
        self.assertEqual(ledger.usage_today(), {"a": 1, "notes": 1}, "a turn that never began is not counted")

    def test_cancelling_one_run_does_not_touch_another(self):
        a = plan("life_x", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"))
        b = plan("life_y", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"))
        out = {}

        def run_x():
            out["x"] = supervisor.execute_plan(a, runner=lambda s, pr, **k: (supervisor.cancel_run("life_x"), ok(s, pr))[1],
                                               run_id="life_x")
        th = threading.Thread(target=run_x)
        th.start()
        out["y"] = supervisor.execute_plan(b, runner=ok, run_id="life_y")
        th.join(10)
        self.assertEqual(out["x"]["status"], "cancelled")
        self.assertEqual(out["y"]["status"], "completed")

    # ------------------------------------------------------------ timeouts and checkpoints
    def test_a_step_that_hangs_times_out_and_fails_the_run_instead_of_hanging_it(self):
        p = plan("life_hang", dict(step("a", "A", "research", [], "g1"), timeout_s=0.4, retry_max=0))
        gate = threading.Event()

        def hang(s, prompt, **kw):
            gate.wait(5)
            return ok(s, prompt)

        t0 = time.monotonic()
        r = supervisor.execute_plan(p, runner=hang, run_id="life_hang")
        gate.set()
        self.assertLess(time.monotonic() - t0, 4.0, "the run waited for the hung step")
        self.assertEqual(r["status"], "failed", r)

    def test_an_interrupted_run_is_found_and_resumes_from_its_checkpoint(self):
        p = plan("life_crash", step("a", "A", "research", [], "g1"), step("b", "B", "coding", ["a"], "g2"))
        supervisor.execute_plan(p, runner=ok, run_id="life_crash", pause_after="a")
        ck = supervisor.load_checkpoint("life_crash")
        ck["status"], ck["updated_at"] = "running", time.time() - 300          # the process died mid-run
        supervisor._save_checkpoint("life_crash", ck)
        found = supervisor.recover_interrupted_runs(stale_after_s=10)
        self.assertEqual([f["run_id"] for f in found], ["life_crash"])
        calls = []
        r = supervisor.resume_run("life_crash", runner=lambda s, pr, **k: calls.append(s["id"]) or ok(s, pr))
        self.assertEqual(r["status"], "completed", r)
        self.assertEqual(calls, ["b"], "only the unfinished step ran")

    def test_a_checkpoint_survives_a_half_written_file(self):
        p = plan("life_torn", step("a", "A", "research", [], "g1"))
        supervisor.execute_plan(p, runner=ok, run_id="life_torn")
        with open(supervisor._checkpoint_path("life_torn") + ".tmp", "w") as f:
            f.write('{"status": "runn')                                          # a write that never finished
        self.assertEqual(supervisor.load_checkpoint("life_torn")["status"], "completed")
        self.assertIn("life_torn", [r["run_id"] for r in supervisor.list_runs(50)])

    def test_a_corrupt_checkpoint_is_skipped_not_fatal(self):
        supervisor.execute_plan(plan("life_ok", step("a", "A", "research", [], "g1")), runner=ok, run_id="life_ok")
        with open(os.path.join(supervisor._state_dir(), "broken.json"), "w") as f:
            f.write("not json")
        self.assertIsNone(supervisor.load_checkpoint("broken"))
        self.assertEqual([r["run_id"] for r in supervisor.list_runs(50)], ["life_ok"])
        supervisor.recover_interrupted_runs()


if __name__ == "__main__":
    unittest.main()
