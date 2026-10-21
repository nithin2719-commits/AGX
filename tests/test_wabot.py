"""Offline tests for the WhatsApp gateway (wabot.py): the commands gate, the
yes / always / no approval over text, who it answers, pairing, and the little
formatting helpers. WhatsApp itself (the Node bridge) is never started."""
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import providers
import wabot as W


def wait_for(cond, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class Base(unittest.TestCase):
    def setUp(self):
        W.CHATS.clear()
        self.texts = []
        self.images = []
        mock.patch.object(W, "send_text", lambda jid, md: self.texts.append((jid, md))).start()
        mock.patch.object(W, "send_image", lambda *a, **k: self.images.append(a)).start()
        mock.patch.object(W, "presence", lambda *a, **k: None).start()
        # isolate from the live config.env: default auto-run off (tests that want
        # it on patch it inside their own `with`).
        mock.patch.object(W, "autorun_on", lambda: False).start()
        # one owner: the "message yourself" chat
        self._state = {"allowed": {}, "chats": {}, "me": "15550001111@s.whatsapp.net"}
        mock.patch.object(W, "load", lambda: self._state).start()
        mock.patch.object(W, "save", lambda d: self._state.update(d)).start()

    def tearDown(self):
        mock.patch.stopall()
        W.CHATS.clear()


class CommandsGate(Base):
    """Running commands from WhatsApp: off by default, flipped in config.env,
    and reflected in the tool list the assistant is given."""

    def test_off_by_default_and_round_trip_through_config(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config.env")
            with mock.patch.object(providers, "CONFIG", cfg):
                os.environ.pop("WHATSAPP_COMMANDS", None)
                self.assertFalse(W.commands_on())
                self.assertNotIn("run_command", W.phone_tools())
                W.set_commands(True)
                self.assertTrue(W.commands_on())
                self.assertIn("run_command", W.phone_tools())
                self.assertEqual(os.stat(cfg).st_mode & 0o777, 0o600)
                W.set_commands(False)
                self.assertFalse(W.commands_on())
                self.assertNotIn("run_command", W.phone_tools())
                with open(cfg) as f:                 # written once, not appended each toggle
                    self.assertEqual(sum("WHATSAPP_COMMANDS" in l for l in f), 1)
        os.environ.pop("WHATSAPP_COMMANDS", None)


class Approval(Base):
    """Each command shows the exact text and waits for a reply; the risky ones
    are asked every time even after 'always'."""

    def reply_in_thread(self, chat, args):
        out = {}
        th = threading.Thread(target=lambda: out.setdefault("ok", chat.approve("run_command", args)))
        th.start()
        return out, th

    def answer(self, chat, text):
        self.assertTrue(wait_for(lambda: chat.awaiting is not None))
        chat.deliver_answer(text)

    def test_refused_when_off_even_if_asked(self):
        with mock.patch.object(W, "commands_on", lambda: False):
            c = W.Chat("x@s.whatsapp.net")
            self.assertFalse(c.approve("run_command", {"command": "ls"}))
            self.assertEqual(self.texts, [])         # nothing was even sent

    def test_shown_and_runs_on_yes(self):
        with mock.patch.object(W, "commands_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            out, th = self.reply_in_thread(c, {"command": "uptime"})
            self.answer(c, "yes")
            th.join(3)
            self.assertTrue(out["ok"])
            self.assertIn("uptime", self.texts[0][1])

    def test_no_refuses(self):
        with mock.patch.object(W, "commands_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            out, th = self.reply_in_thread(c, {"command": "uptime"})
            self.answer(c, "no")
            th.join(3)
            self.assertFalse(out["ok"])

    def test_unrecognised_reply_reprompts_then_takes_the_answer(self):
        with mock.patch.object(W, "commands_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            out, th = self.reply_in_thread(c, {"command": "uptime"})
            self.answer(c, "what?")                   # not yes/always/no -> re-ask
            self.assertTrue(wait_for(lambda: any("yes*, *always*, or *no" in t for _, t in self.texts)))
            self.answer(c, "y")
            th.join(3)
            self.assertTrue(out["ok"])

    def test_always_remembers_a_simple_program_only(self):
        with mock.patch.object(W, "commands_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            out, th = self.reply_in_thread(c, {"command": "ls -la /tmp"})
            self.answer(c, "always")
            th.join(3)
            self.assertTrue(out["ok"])
            self.assertIn("ls", c.cmds)
            self.assertTrue(c.approve("run_command", {"command": "ls /etc"}))   # no question now

    def test_autorun_skips_the_prompt_entirely(self):
        with mock.patch.object(W, "commands_on", lambda: True), mock.patch.object(W, "autorun_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            # even a dangerous command runs with no question when auto-run is on
            self.assertTrue(c.approve("run_command", {"command": "rm -rf build"}))
            self.assertTrue(c.approve("run_command", {"command": "systemctl poweroff"}))
            self.assertEqual(self.texts, [])              # nothing was asked

    def test_autorun_still_needs_commands_on(self):
        with mock.patch.object(W, "commands_on", lambda: False), mock.patch.object(W, "autorun_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            self.assertFalse(c.approve("run_command", {"command": "ls"}))

    def test_direct_bang_command_runs_without_the_model(self):
        import agent
        with mock.patch.object(W, "commands_on", lambda: True), \
                mock.patch.object(W, "autorun_on", lambda: True), \
                mock.patch.object(agent, "run_command", lambda cmd, cwd, *a, **k: {"stdout": "up 3 days", "exit": 0}):
            c = W.Chat("x@s.whatsapp.net")
            c.handle({"text": "!uptime"})                 # runs directly, output sent, no assistant
            self.assertTrue(any("up 3 days" in t for _, t in self.texts))

    def test_direct_command_refused_when_commands_off(self):
        with mock.patch.object(W, "commands_on", lambda: False):
            c = W.Chat("x@s.whatsapp.net")
            c.handle({"text": "!rm -rf /"})
            self.assertTrue(any("off" in t.lower() for _, t in self.texts))

    def test_dangerous_programs_asked_every_time(self):
        with mock.patch.object(W, "commands_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            for cmd in ("rm -rf build", "sudo pacman -Syu", "git push", "bash deploy.sh", "ls | grep x"):
                out, th = self.reply_in_thread(c, {"command": cmd})
                self.answer(c, "always")             # even "always" does not whitelist these
                th.join(3)
                self.assertTrue(out["ok"])
                self.assertEqual(c.cmds, set())      # nothing was remembered

    def test_stop_during_a_question_counts_as_no(self):
        with mock.patch.object(W, "commands_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            out, th = self.reply_in_thread(c, {"command": "uptime"})
            self.answer(c, "/stop")
            th.join(3)
            self.assertFalse(out["ok"])
            self.assertTrue(c.stop.is_set())


class WhoItAnswers(Base):
    """Only the owner is answered; strangers get silence; a correct code pairs
    an extra chat."""

    def test_self_chat_is_owner_without_pairing(self):
        self.assertTrue(W.is_owner({"from": "15550001111@s.whatsapp.net", "self": True}))

    def test_stranger_is_ignored_and_gets_no_reply(self):
        self.assertFalse(W.is_owner({"from": "999@s.whatsapp.net", "self": False}))
        W.dispatch({"from": "999@s.whatsapp.net", "self": False, "text": "hello?"})
        self.assertEqual(self.texts, [])             # never replies to other people's chats

    def test_code_pairs_an_extra_chat(self):
        self._state["code"] = "123456"
        self._state["until"] = time.time() + 600
        W.dispatch({"from": "777@s.whatsapp.net", "self": False, "text": "123456"})
        self.assertIn("777@s.whatsapp.net", self._state["allowed"])
        self.assertTrue(any("Paired" in t for _, t in self.texts))

    def test_wrong_code_does_nothing(self):
        self._state["code"] = "123456"
        self._state["until"] = time.time() + 600
        W.dispatch({"from": "777@s.whatsapp.net", "self": False, "text": "000000"})
        self.assertNotIn("777@s.whatsapp.net", self._state["allowed"])
        self.assertEqual(self.texts, [])


class Alerts(unittest.TestCase):
    """Proactive battery/disk alerts: fire once on crossing a threshold, and
    again only after recovering."""

    def test_disk_full_alerts_once_then_again_after_recovery(self):
        sent = []
        def full(p="/"): return 97
        def ok(p="/"): return 80
        with mock.patch.object(W, "notify_owner", lambda t: sent.append(t) or True), \
                mock.patch.object(W, "_battery", lambda: (None, None)):
            seen = {}
            with mock.patch.object(W, "_disk_used_pct", full):
                W._check_alerts(seen)
                W._check_alerts(seen)                 # still full -> no repeat
            self.assertEqual(len(sent), 1)
            self.assertIn("Disk", sent[0])
            with mock.patch.object(W, "_disk_used_pct", ok):
                W._check_alerts(seen)                 # recovered -> reset
            with mock.patch.object(W, "_disk_used_pct", full):
                W._check_alerts(seen)                 # crosses again -> alert
            self.assertEqual(len(sent), 2)

    def test_battery_low_only_while_discharging(self):
        sent = []
        with mock.patch.object(W, "notify_owner", lambda t: sent.append(t) or True), \
                mock.patch.object(W, "_disk_used_pct", lambda p="/": 50):
            seen = {}
            with mock.patch.object(W, "_battery", lambda: (10, "Charging")):
                W._check_alerts(seen)                 # low but charging -> no alert
            self.assertEqual(sent, [])
            with mock.patch.object(W, "_battery", lambda: (10, "Discharging")):
                W._check_alerts(seen)
            self.assertEqual(len(sent), 1)
            self.assertIn("Battery", sent[0])


class Helpers(unittest.TestCase):
    def test_answer_word(self):
        for yes in ("y", "yes", "YES", "ok", "👍", "run it now"):
            self.assertEqual(W.answer_word(yes), "y")
        for always in ("a", "always", "ALWAYS"):
            self.assertEqual(W.answer_word(always), "a")
        for no in ("n", "no", "cancel", "stop it"):
            self.assertEqual(W.answer_word(no), "n")
        self.assertEqual(W.answer_word("maybe later"), "")

    def test_wants_shot(self):
        for yes in ("screenshot", "take a screenshot", "send me a screenshot", "ss", "capture my screen",
                    "grab the screen", "snap screen"):
            self.assertTrue(W.wants_shot(yes), yes)
        for no in ("what's my uptime?", "get me the screen brightness", "kill chrome", "show my files",
                   "what resolution is my screen"):
            self.assertFalse(W.wants_shot(no), no)

    def test_wa_format_bold_and_headings(self):
        self.assertEqual(W.wa_format("**hi**"), "*hi*")
        self.assertEqual(W.wa_format("# Title"), "*Title*")

    def test_split_keeps_under_limit(self):
        chunks = W._split("\n".join(["x" * 50] * 300), 1000)
        self.assertTrue(all(len(c) <= 1000 for c in chunks))
        self.assertEqual("\n".join(chunks).count("x"), 50 * 300)


if __name__ == "__main__":
    unittest.main()
