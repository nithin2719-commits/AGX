"""Offline tests for the auto cycle: cycle.sh's task count (an empty backlog
must start a planning meeting) and the dashboard's reading of its last run."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import dashboard

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CycleCount(unittest.TestCase):
    """cycle.sh once counted an empty backlog as "0\\n0" (grep -c prints 0 and
    exits 1, then '|| echo 0' added another), the -lt test errored, and no
    meeting was ever held. Run its real count line on a few backlogs."""

    def count(self, text):
        with open(os.path.join(HERE, "crew", "cycle.sh"), encoding="utf-8") as cf:
            line = next(l.strip() for l in cf if l.strip().startswith("LEFT="))
        line = line.split("   #")[0]                     # its trailing comment would swallow the rest
        with tempfile.TemporaryDirectory() as d:
            bl = os.path.join(d, "backlog.md")
            if text is not None:
                with open(bl, "w", encoding="utf-8") as f:
                    f.write(text)
            out = subprocess.run(["bash", "-c", f'BL="{bl}"; {line}; [ "$LEFT" -lt 2 ] && echo "$LEFT meet" || echo "$LEFT work"'],
                                 capture_output=True, text=True)
        self.assertEqual(out.stderr, "")
        return out.stdout.strip()

    def test_empty_backlog_meets(self):
        self.assertEqual(self.count("- [x] done\n"), "0 meet")

    def test_missing_backlog_meets(self):
        self.assertEqual(self.count(None), "0 meet")

    def test_waiting_tasks_work(self):
        self.assertEqual(self.count("- [ ] one\n- [ ] two\n- [x] done\n"), "2 work")


class LastCycle(unittest.TestCase):
    LOG = """=== dotfiles: 0 task(s) waiting ===
  backlog low - holding a planning meeting
    Claude produced nothing (see logs/dotfiles-meet.err)
  meeting produced 0 task(s)
  nothing to do - the meeting agreed no new work
=== SignFlow: 1 task(s) waiting ===
  backlog low - holding a planning meeting
  meeting produced 4 task(s)
    [claude] working
=== mailflow: 3 task(s) waiting ===
    [claude] working
=== cycle complete ===
"""

    def test_reads_each_project_and_its_problem(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "cycle-last.log"), "w", encoding="utf-8") as f:
                f.write(self.LOG)
            with mock.patch.object(dashboard, "LOGDIR", d):
                c = dashboard.last_cycle()
        self.assertTrue(c["done"])
        got = {p["name"]: (p["waiting"], p["did"], p.get("made"), bool(p["problem"])) for p in c["projects"]}
        self.assertEqual(got, {"dotfiles": (0, "nothing", 0, True), "SignFlow": (1, "meeting", 4, False),
                               "mailflow": (3, "work", None, False)})

    def test_none_before_the_first_logged_cycle(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(dashboard, "LOGDIR", d):
            self.assertIsNone(dashboard.last_cycle())


if __name__ == "__main__":
    unittest.main()
