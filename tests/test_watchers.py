"""Offline tests for watchers.py: the store, change detection (new/change/any,
settling, home-only), and a fire that runs the assistant and saves a report.
agent.run and notify-send are faked, so nothing hits the network or the desktop."""
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import watchers as W


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        self.watched = os.path.join(self.home, "Downloads")
        os.makedirs(self.watched)
        mock.patch.object(W, "WATCHERS", os.path.join(self.tmp, "watchers")).start()
        mock.patch.object(agent, "PROJECTS", os.path.join(self.tmp, "projects")).start()
        mock.patch.object(os.path, "expanduser",
                          lambda p: p.replace("~", self.home, 1) if p.startswith("~") else p).start()
        mock.patch.object(W, "_notify").start()
        mock.patch.object(W, "SETTLE", 0).start()

    def tearDown(self):
        mock.patch.stopall()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def touch(self, name, body="x", age=0):
        p = os.path.join(self.watched, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(body)
        if age:
            t = time.time() - age
            os.utime(p, (t, t))
        return p


class Store(Base):
    def test_add_baselines_existing_files_so_only_later_changes_fire(self):
        self.touch("old.pdf")
        rec = W.add("dl", self.watched, "summarise", event="new")
        self.assertIn("old.pdf", rec["index"])
        hits, _ = W.changed(rec)
        self.assertEqual(hits, [])                        # old.pdf was already there

    def test_a_folder_outside_home_is_refused(self):
        with self.assertRaises(ValueError):
            W.add("etc", "/etc", "x")

    def test_the_whole_home_is_refused(self):
        with self.assertRaises(ValueError):
            W.add("home", self.home, "x")

    def test_missing_prompt_or_event_is_refused(self):
        self.assertRaises(ValueError, W.add, "x", self.watched, "  ")
        self.assertRaises(ValueError, W.add, "x", self.watched, "do", "weird-event")

    def test_toggle_and_remove(self):
        W.add("dl", self.watched, "x")
        self.assertTrue(W.set_enabled("dl", False))
        self.assertFalse(W.get("dl")["enabled"])
        self.assertTrue(W.remove("dl"))
        self.assertIsNone(W.get("dl"))


class Changes(Base):
    def test_new_file_fires_for_new_event(self):
        rec = W.add("dl", self.watched, "x", event="new")
        self.touch("report.pdf")
        hits, index = W.changed(rec)
        self.assertEqual(hits, ["report.pdf"])
        self.assertIn("report.pdf", index)

    def test_glob_limits_which_files_count(self):
        rec = W.add("dl", self.watched, "x", event="new", pattern="*.pdf")
        self.touch("a.pdf"); self.touch("b.txt")
        hits, _ = W.changed(rec)
        self.assertEqual(hits, ["a.pdf"])

    def test_change_event_ignores_new_files_and_sees_edits(self):
        self.touch("doc.md", "v1", age=10)
        rec = W.add("dl", self.watched, "x", event="change")
        self.touch("fresh.md", "new")                     # a new file: not a change
        self.assertEqual(W.changed(rec)[0], [])
        self.touch("doc.md", "v2 longer")                 # edit the baselined file
        self.assertEqual(W.changed(rec)[0], ["doc.md"])

    def test_any_event_sees_both(self):
        self.touch("old.md", "v1", age=10)
        rec = W.add("dl", self.watched, "x", event="any")
        self.touch("old.md", "v2")
        self.touch("new.md", "v1")
        self.assertEqual(set(W.changed(rec)[0]), {"old.md", "new.md"})

    def test_an_unsettled_file_waits(self):
        with mock.patch.object(W, "SETTLE", 60):
            rec = W.add("dl", self.watched, "x", event="new")
            self.touch("downloading.iso")                 # just now, younger than SETTLE
            hits, index = W.changed(rec)
            self.assertEqual(hits, [])
            self.assertNotIn("downloading.iso", {k: v for k, v in index.items() if v})

    def test_partial_download_extensions_are_skipped(self):
        rec = W.add("dl", self.watched, "x", event="new")
        self.touch("movie.mp4.part")
        self.assertEqual(W.changed(rec)[0], [])


class Firing(Base):
    def fake_run(self, messages, tools=None, approve=None, cwd=None, project=None, max_steps=8):
        self.seen = {"tools": tools, "cwd": cwd, "prompt": messages[0]["content"],
                     "approves_write": approve("write_file", {}) if approve else None}
        yield "model", "nvidia/nemotron"
        yield "tool_done", {"summary": "read report.pdf"}
        yield "delta", "The invoice totals $42, due next Friday."

    def test_fire_runs_read_only_and_writes_a_report(self):
        rec = W.add("dl", self.watched, "Tell me the key number", event="new")
        self.touch("report.pdf")
        with mock.patch.object(agent, "run", self.fake_run):
            path = W.fire(W.get("dl"), ["report.pdf"])
        self.assertTrue(os.path.isfile(path))
        with open(path) as _f:
            text = _f.read()
        self.assertIn("invoice totals $42", text)
        self.assertIn("report.pdf", text)
        self.assertEqual(self.seen["cwd"], self.watched)
        self.assertFalse(self.seen["approves_write"])     # never writes files
        self.assertNotIn("run_command", self.seen["tools"])
        self.assertNotIn("write_file", self.seen["tools"])
        self.assertEqual(W.get("dl")["last_status"], "ok")
        self.assertEqual(W.get("dl")["runs"], 1)

    def test_poll_once_fires_on_a_change_then_advances_the_baseline(self):
        W.add("dl", self.watched, "x", event="new")
        self.touch("one.pdf")
        started = []
        with mock.patch.object(W.threading, "Thread") as thread:
            thread.side_effect = lambda target, args, daemon: started.append(args[1]) or mock.MagicMock()
            fired = W.poll_once()
        self.assertEqual(fired, ["dl"])
        self.assertEqual(started, [["one.pdf"]])
        self.assertIn("one.pdf", W.get("dl")["index"])     # baseline advanced
        with mock.patch.object(W.threading, "Thread") as thread:
            self.assertEqual(W.poll_once(), [])            # nothing new now
            thread.assert_not_called()

    def test_cooldown_blocks_a_second_fire_too_soon(self):
        rec = W.add("dl", self.watched, "x", event="new")
        rec["last_run"] = time.time()
        W._save(rec)
        self.touch("two.pdf")
        with mock.patch.object(W.threading, "Thread") as thread:
            self.assertEqual(W.poll_once(), [])
            thread.assert_not_called()


if __name__ == "__main__":
    unittest.main()
