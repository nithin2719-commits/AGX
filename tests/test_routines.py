"""Offline tests for routines.py: schedules, the store and a run with a fake assistant."""
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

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


NOW = dt.datetime(2026, 12, 22, 19, 30)            # a Tuesday


class TestOneTimeAndMonthly(unittest.TestCase):
    def says(self, text, **kw):
        try:
            return R.describe(R.parse_schedule(text, now=NOW, **kw))
        except ValueError as e:
            return f"no: {e}"

    def test_one_moment(self):
        for text, want in (
                ("tomorrow at 7pm", "Wed 23 Dec at 19:00"), ("at 7pm tomorrow", "Wed 23 Dec at 19:00"), ("tomorrow", "Wed 23 Dec at 09:00"),
                ("tomorrow evening at 7", "Wed 23 Dec at 19:00"), ("day after tomorrow at noon", "Thu 24 Dec at 12:00"),
                ("tonight", "Tue 22 Dec at 21:00"), ("tonight at 10", "Tue 22 Dec at 22:00"), ("today at 9pm", "Tue 22 Dec at 21:00"),
                ("in 2 hours", "Tue 22 Dec at 21:30"), ("in half an hour", "Tue 22 Dec at 20:00"), ("in an hour and a half", "Tue 22 Dec at 21:00"),
                ("in 1 hour and 15 minutes", "Tue 22 Dec at 20:45"), ("in 1h30m", "Tue 22 Dec at 21:00"), ("in twenty minutes", "Tue 22 Dec at 19:50"),
                ("20 minutes from now", "Tue 22 Dec at 19:50"), ("in 3 days at 9am", "Fri 25 Dec at 09:00"), ("next week", "Tue 29 Dec at 19:30"),
                ("next friday at 5pm", "Fri 25 Dec at 17:00"), ("next tuesday", "Tue 29 Dec at 09:00"), ("this friday", "Fri 25 Dec at 09:00"),
                ("on 25 december at 9am", "Fri 25 Dec at 09:00"), ("dec 25th at 18:30", "Fri 25 Dec at 18:30"),
                ("the 25th of december 2027 at 7", "Sat 25 Dec 2027 at 07:00"), ("1 january", "Fri 1 Jan 2027 at 09:00"),
                ("22 december at 9am", "Wed 22 Dec 2027 at 09:00"), ("29 february", "Tue 29 Feb 2028 at 09:00"),
                ("2026-12-31 at 23:59", "Thu 31 Dec at 23:59"), ("2026-12-25T09:00:00", "Fri 25 Dec at 09:00"),
                ("once friday at 18:00", "Fri 25 Dec at 18:00"), ("one-time tomorrow 8am", "Wed 23 Dec at 08:00")):
            self.assertEqual(self.says(text), "once, " + want, text)

    def test_what_repeats_still_repeats(self):
        for text, want in (("friday at 5pm", "every Friday at 17:00"), ("at 7pm", "every day at 19:00"), ("every evening at 7", "every day at 19:00"),
                           ("every day at 8 p.m.", "every day at 20:00"), ("weekends", "weekends at 09:00")):
            self.assertEqual(self.says(text), want, text)

    def test_a_reminder_means_the_next_one(self):
        for text, want in (("friday at 5pm", "once, Fri 25 Dec at 17:00"), ("at 7pm", "once, Wed 23 Dec at 19:00"), ("9pm", "once, Tue 22 Dec at 21:00"),
                           ("at 8", "once, Tue 22 Dec at 20:00"), ("at 5", "once, Wed 23 Dec at 17:00"), ("tomorrow at 7", "once, Wed 23 Dec at 07:00"),
                           ("tomorrow at five", "once, Wed 23 Dec at 17:00"), ("tuesday at 6pm", "once, Tue 29 Dec at 18:00"),
                           ("on the 1st", "once, Fri 1 Jan 2027 at 09:00"), ("in 10 seconds", "once, Tue 22 Dec at 19:30"),
                           ("every friday at 5pm", "every Friday at 17:00"), ("every 10 minutes", "every 10 minutes")):
            self.assertEqual(self.says(text, once=True, least=5), want, text)

    def test_monthly(self):
        for text, want in (("on the 1st at 10am", "1st at 10:00"), ("every month on the 15th at 9am", "15th at 09:00"), ("monthly", "1st at 09:00"),
                           ("on the 22nd of every month at 6pm", "22nd at 18:00"), ("the last day of every month at 18:00", "last day at 18:00"),
                           ("on the 11th", "11th at 09:00")):
            self.assertEqual(self.says(text), "every month on the " + want, text)
        s = {"kind": "monthly", "day": 31, "time": "10:00"}                       # a month without a 31st: its last day
        self.assertEqual(R.next_run(s, after=at(2027, 1, 31, 10)), at(2027, 2, 28, 10))
        self.assertEqual(R.next_run(s, after=at(2027, 2, 28, 10)), at(2027, 3, 31, 10))
        self.assertEqual(R.next_run({**s, "day": R.LAST}, after=at(2028, 2, 1)), at(2028, 2, 29, 10))
        self.assertEqual(R.next_run({**s, "day": 5}, after=at(2026, 12, 22)), at(2027, 1, 5, 10))

    def test_what_makes_no_sense_is_refused_with_a_reason(self):
        for text, why in (("today at 5pm", "already passed"), ("today", "say when today"), ("30 february", "no day 30"), ("on the 32nd", "no month has a day 32"),
                          ("2026-13-45", "could not read"), ("2020-01-01 at 9am", "already passed"), ("in a bit", "could not read"),
                          ("every 25 december", "could not read"), ("every 5 minutes", "at most every 15 minutes")):
            got = self.says(text)
            self.assertTrue(got.startswith("no: ") and why in got, (text, got))

    def test_what_is_shown_can_be_typed_back(self):
        for text in ("tomorrow at 7pm", "25 december 2027 at 9am", "on the 31st at 10am", "last day of the month", "mon and thu at 6", "every 45 minutes", "manual"):
            s = R.parse_schedule(text, now=NOW)
            self.assertEqual(R.parse_schedule(R.describe(s), now=NOW), s, text)


class Store(unittest.TestCase):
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


class TestStoreAndRuns(Store):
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


class TestReminders(Store):
    """A reminder only says its text: no model, no report, and a one-time one is gone once said."""

    def setUp(self):
        super().setUp()
        self.phone = {n: mock.patch.object(__import__(n), "notify_owner", return_value=False).start() for n in ("wabot", "tgbot")}
        mock.patch.object(agent, "run", side_effect=AssertionError("a reminder asks no model")).start()
        mock.patch("voice.notify_spoken", return_value=False).start()

    def due(self, rec, ago=1):
        rec["schedule"] = {**rec["schedule"], **({"at": time.time() - ago} if rec["schedule"]["kind"] == "once" else {})}
        rec["next_run"] = time.time() - ago
        R._save(rec)

    def test_it_is_said_once_and_gone(self):
        rec = R.remind("call the dentist", "tomorrow at 7pm")
        self.assertEqual((rec["name"], rec["slug"], rec["say"]), ("call the dentist", "call-the-dentist", True))
        self.due(rec)
        self.phone["wabot"].return_value = True
        R.run_now("call-the-dentist", idempotency_key="k1")
        self.notify.assert_called_once_with("Reminder", "call the dentist", stay=True)
        self.phone["wabot"].assert_called_once_with("\u23f0 call the dentist")
        self.phone["tgbot"].assert_not_called()                                 # one buzz, not two
        self.assertEqual(R.list_all(), [])

    def test_a_repeating_one_stays_and_a_late_one_says_so(self):
        rec = R.remind("water the plants", "every friday at 5pm")
        self.due(rec, ago=7200)
        R.run_now(rec["slug"], idempotency_key="k2")
        self.assertIn("water the plants (it was due ", self.notify.call_args[0][1])
        self.phone["tgbot"].assert_called_once()
        now = R.get(rec["slug"])
        self.assertGreater(now["next_run"], time.time())
        self.assertEqual((now["runs"], R.reports(rec["slug"])), (1, []))

    def test_names_never_collide(self):
        R.add("call mum", "every day at 8am", "a routine, not a reminder")
        a = R.remind("Call mum!", "tomorrow at 7pm")
        b = R.remind("Call mum!", "tomorrow at 8pm")                            # the same one, moved
        c = R.remind("\u0b85\u0bae\u0bcd\u0bae\u0bbe", "tomorrow at 9pm")                # no latin letters
        self.assertEqual((a["slug"], b["slug"], c["slug"]), ("call-mum-2", "call-mum-2", "reminder"))
        self.assertEqual((len(R.reminders()), R.get("call mum")["say"]), (2, False))

    def test_refusals(self):
        for text, when in (("", "tomorrow"), ("x", ""), ("x", "manual"), ("x", "every 2 minutes"), ("x", "whenever")):
            with self.assertRaises(ValueError, msg=(text, when)):
                R.remind(text, when)

    def test_the_scheduler_says_a_new_one_on_time(self):
        import threading
        said = threading.Event()
        self.notify.side_effect = lambda *a, **k: said.set()
        loop = threading.Thread(target=R.scheduler, args=(30,), daemon=True)        # it looks every 30 s, but not only then
        loop.start()
        for _ in range(200):
            if R.scheduler_running():
                break
            time.sleep(.01)
        R.remind("stretch", "in 1 second")
        self.assertTrue(said.wait(10), "the scheduler slept through it")
        for _ in range(200):
            if not R.list_all():
                break
            time.sleep(.01)
        self.assertEqual(R.list_all(), [])
        with mock.patch.object(R, "due", side_effect=SystemExit):
            R._NEW.set()
            loop.join(5)
        self.assertFalse(loop.is_alive() or R.scheduler_running())

    def test_the_assistant_sets_lists_and_cancels(self):
        with mock.patch.object(R, "scheduler_running", return_value=True):
            got = agent.run_tool("remind", {"action": "set", "text": "call the dentist", "when": "tomorrow at 7pm"})
        self.assertEqual(got["set"]["text"], "call the dentist")
        self.assertNotIn("note", got)
        with mock.patch.object(R, "scheduler_running", return_value=False):
            self.assertIn("agx up", agent.remind("set", "call the bank", "friday at 5pm")["note"])
        self.assertEqual(len(agent.remind("list")["reminders"]), 2)
        self.assertIn("say which", agent.remind("cancel", "call")["error"])
        self.assertEqual(agent.remind("cancel", "the dentist reminder")["cancelled"][0]["text"], "call the dentist")
        self.assertIn("no such reminder", agent.remind("cancel", "the vet")["error"])
        self.assertEqual(len(agent.remind("cancel", "all")["cancelled"]), 1)
        self.assertIn("already passed", agent.remind("set", "x", "2020-01-01 at 9am")["error"])
        self.assertEqual(agent.summary("remind", {}, {"set": {"text": "x", "when": "once, Fri 25 Dec at 17:00"}}), "will remind you once, Fri 25 Dec at 17:00: x")

    def test_only_a_person_can_set_one(self):
        self.assertNotIn("remind", agent.UNATTENDED)
        self.assertNotIn("remind", agent.PLAN_TOOLS)
        self.assertNotIn("remind", agent.HELPER_TOOLS)


class TestOneTimeRoutines(Store):
    def test_it_runs_once_and_keeps_its_report(self):
        rec = R.add("trip", "tomorrow at 7pm", "plan the trip")
        rec["schedule"]["at"] = rec["next_run"] = time.time() - 1
        R._save(rec)
        self.assertEqual([r["slug"] for r in R.due()], ["trip"])
        with mock.patch.object(agent, "run", self.fake_run):
            R.run_now("trip")
        rec = R.get("trip")
        self.assertEqual((rec["enabled"], rec["next_run"], rec["runs"], len(R.reports("trip"))), (False, None, 1, 1))
        with self.assertRaises(ValueError):
            R.set_enabled("trip", True)                                         # its time has passed
        R.add("trip", R.describe(rec["schedule"]), "plan it better")            # edited, the time left as it was
        self.assertEqual((R.get("trip")["enabled"], R.get("trip")["schedule"]), (False, rec["schedule"]))
        self.assertTrue(R.add("trip", "tomorrow at 8pm", "plan it better")["enabled"])

    def test_running_it_early_does_not_use_it_up(self):
        R.add("trip", "tomorrow at 7pm", "plan the trip")
        with mock.patch.object(agent, "run", self.fake_run):
            R.run_now("trip")
        self.assertTrue(R.get("trip")["enabled"] and R.get("trip")["next_run"])


if __name__ == "__main__":
    unittest.main()
