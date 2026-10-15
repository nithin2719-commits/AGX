"""Offline tests for routines.py: schedules, the store and a run with a fake assistant."""
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent
import routines as R


def at(y, mo, d, h=0, mi=0):
    return dt.datetime(y, mo, d, h, mi).timestamp()


class TestSchedules(unittest.TestCase):
    def test_daily_forms(self):
        for text, want in (("every day at 8am", "08:00"), ("daily at 18:30", "18:30"), ("every evening", "18:00"),
                           ("every day at 8 pm", "20:00"), ("daily", "09:00"), ("every morning at 7", "07:00")):
            s = R.parse_schedule(text)
            self.assertEqual((s["kind"], s["time"], s["days"]), ("daily", want, list(range(7))), text)

    def test_days(self):
        self.assertEqual(R.parse_schedule("weekdays at 9:30")["days"], [0, 1, 2, 3, 4])
        self.assertEqual(R.parse_schedule("weekends at 10")["days"], [5, 6])
        self.assertEqual(R.parse_schedule("every monday at 18:00")["days"], [0])
        self.assertEqual(R.parse_schedule("mon, wed and fri at 7pm")["days"], [0, 2, 4])
        self.assertEqual(R.parse_schedule("on tuesdays at 6")["days"], [1])

    def test_intervals_and_manual(self):
        self.assertEqual(R.parse_schedule("every 2 hours"), {"kind": "every", "minutes": 120})
        self.assertEqual(R.parse_schedule("hourly"), {"kind": "every", "minutes": 60})
        self.assertEqual(R.parse_schedule("every 45 minutes"), {"kind": "every", "minutes": 45})
        self.assertEqual(R.parse_schedule("manual"), {"kind": "manual"})

    def test_refusals(self):
        for bad in ("every 5 minutes", "sometimes", "every funday at 9", "25:00", "at 9:75"):
            with self.assertRaises(ValueError, msg=bad):
                R.parse_schedule(bad)

    def test_describe(self):
        for text, want in (("every day at 8am", "every day at 08:00"), ("weekdays at 9:30", "weekdays at 09:30"),
                           ("every friday at 17:00", "every Friday at 17:00"), ("every 2 hours", "every 2 hours"),
                           ("hourly", "hourly"), ("manual", "manual"), ("mon and thu at 6", "Mon, Thu at 06:00")):
            self.assertEqual(R.describe(R.parse_schedule(text)), want)

    def test_next_run_daily(self):
        s = R.parse_schedule("every day at 08:00")
        self.assertEqual(R.next_run(s, after=at(2026, 10, 15, 7, 0)), at(2026, 10, 15, 8, 0))
        self.assertEqual(R.next_run(s, after=at(2026, 10, 15, 8, 0)), at(2026, 10, 16, 8, 0))

    def test_next_run_skips_to_the_right_weekday(self):
        s = R.parse_schedule("weekdays at 09:00")                 # 2026-10-17 is a Saturday
        self.assertEqual(R.next_run(s, after=at(2026, 10, 17, 12)), at(2026, 10, 19, 9, 0))

    def test_next_run_interval(self):
        s = R.parse_schedule("every 2 hours")
        self.assertEqual(R.next_run(s, after=1000.0, last=1000.0), 1000.0 + 7200)
        self.assertEqual(R.next_run(s, after=99999.0, last=1000.0), 99999.0 + 7200)   # long missed: from now
        self.assertIsNone(R.next_run(R.parse_schedule("manual")))


class TestStoreAndRuns(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = R.ROUTINES, agent.PROJECTS
        R.ROUTINES = os.path.join(self.tmp, "routines")
        agent.PROJECTS = os.path.join(self.tmp, "projects")
        self.notify = mock.patch.object(R, "_notify").start()

    def tearDown(self):
        mock.patch.stopall()
        R.ROUTINES, agent.PROJECTS = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake_run(self, messages, approve=None, cwd=None, project=None, max_steps=8, **k):
        self.seen = {"prompt": messages[0]["content"], "cwd": cwd, "project": project,
                     "approved": approve("write_file", {}) if approve else None}
        yield "model", "nvidia/test-model"
        yield "tool_done", {"name": "web_search", "summary": "searched for news", "args": {}, "result": {}}
        yield "delta", "Three things happened today.\n- one\n"
        yield "done", ""

    def test_add_list_toggle_remove(self):
        rec = R.add("Morning Brief", "every day at 8am", "summarise the news")
        self.assertEqual(rec["slug"], "morning-brief")
        self.assertTrue(rec["next_run"])
        self.assertTrue(os.path.isdir(rec["files"]))
        self.assertEqual([r["slug"] for r in R.list_all()], ["morning-brief"])
        R.set_enabled("morning-brief", False)
        self.assertIsNone(R.get("morning-brief")["next_run"])
        R.set_enabled("morning-brief", True)
        self.assertTrue(R.get("morning-brief")["next_run"])
        self.assertTrue(R.remove("morning-brief"))
        self.assertEqual(R.list_all(), [])

    def test_add_refuses_bad_input(self):
        for args in (("!!", "daily", "x"), ("a", "sometimes", "x"), ("a", "daily", "  "), ("a", "daily", "x", "nope")):
            with self.assertRaises(ValueError):
                R.add(*args)

    def test_a_run_saves_a_report_and_schedules_the_next(self):
        R.add("news", "every day at 8am", "summarise the news")
        with mock.patch.object(agent, "run", self.fake_run):
            events = list(R.stream("news"))
        self.assertIn(("delta", "Three things happened today.\n- one\n"), events)
        rec = R.get("news")
        self.assertEqual((rec["last_status"], rec["runs"]), ("ok", 1))
        self.assertGreater(rec["next_run"], time.time())
        with open(rec["last_report"]) as f:
            report = f.read()
        for part in ("# news", "every day at 08:00", "test-model via nvidia", "- searched for news", "Three things"):
            self.assertIn(part, report)
        self.assertTrue(self.seen["approved"])                        # nobody is there to say yes
        self.assertEqual(self.seen["cwd"], rec["files"])              # but files stay in its folder
        self.assertIn('routine "news"', self.seen["prompt"])
        self.notify.assert_called_once()
        self.assertFalse(R.running("news"))

    def test_a_project_routine_works_in_the_project_and_notes_it(self):
        agent.create_project("site")
        R.add("check", "manual", "check the site", project="site")
        with mock.patch.object(agent, "run", self.fake_run):
            R.run_now("check")
        self.assertEqual((self.seen["project"], self.seen["cwd"]), ("site", None))
        self.assertTrue(agent.project_notes("site")[0].startswith("routine check ran (ok): Three things"))

    def test_it_cannot_run_twice_at_once(self):
        rec = R.add("busy", "manual", "x")
        open(os.path.join(rec["dir"], "running"), "w").close()
        self.assertEqual(list(R.stream("busy")), [("error", "busy is already running")])
        self.assertEqual(R.due(time.time() + 10 ** 9), [])

    def test_a_stale_lock_is_cleared(self):
        rec = R.add("old", "manual", "x")
        lock = os.path.join(rec["dir"], "running")
        open(lock, "w").close()
        os.utime(lock, (time.time() - R.STALE_LOCK - 10,) * 2)
        with mock.patch.object(agent, "run", self.fake_run):
            R.run_now("old")
        self.assertEqual(R.get("old")["last_status"], "ok")

    def test_a_stopped_run_is_still_saved(self):
        R.add("long", "manual", "x")
        with mock.patch.object(agent, "run", self.fake_run):
            gen = R.stream("long")
            next(gen)
            gen.close()
        self.assertEqual(R.get("long")["last_status"], "stopped")
        self.assertFalse(R.running("long"))

    def test_due_and_old_reports_pruned(self):
        R.add("soon", "every 15 minutes", "x")
        self.assertEqual(R.due(), [])
        self.assertEqual([r["slug"] for r in R.due(time.time() + 3600)], ["soon"])
        with mock.patch.object(R, "KEEP_RUNS", 2), mock.patch.object(agent, "run", self.fake_run):
            for _ in range(3):
                R.run_now("soon")
                time.sleep(1.05)                                     # reports are named by the second
        self.assertEqual(len(R.reports("soon", 10)), 2)


if __name__ == "__main__":
    unittest.main()
