"""Offline tests for the WhatsApp gateway (wabot.py): the commands gate, the
yes / always / no approval over text, who it answers, pairing, and the little
formatting helpers. WhatsApp itself (the Node bridge) is never started."""
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import providers
import wabot as W
import workspace
from agx_env.platforms import session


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
        self._dir = tempfile.TemporaryDirectory()         # the activity log lands here, never in the live state
        mock.patch.object(W, "STATE", self._dir.name).start()
        # one owner: the "message yourself" chat
        self._state = {"allowed": {}, "chats": {}, "me": "15550001111@s.whatsapp.net"}
        mock.patch.object(W, "load", lambda: self._state).start()
        mock.patch.object(W, "save", lambda d: self._state.update(d)).start()
        self.controls, self.fails = [], ""                # what the computer was told to do: here it only gets written down
        mock.patch.object(workspace, "_computer_do", self.control).start()
        mock.patch.object(session, "planned", lambda: []).start()

    def control(self, body):
        self.controls.append(body)
        if self.fails:
            return {"ok": False, "msg": self.fails}
        return {"ok": True, "msg": "Called off: shutting down at 21:10" if body["op"] == "cancel" else
                f"Shutting down at {session.clock(body['after'])}" if body.get("after") else ""}

    def said(self):
        return [t for _, t in self.texts]

    def tearDown(self):
        mock.patch.stopall()
        W.CHATS.clear()
        self._dir.cleanup()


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
            self.assertEqual(self.texts, [])              # nothing was asked

    def test_power_commands_ask_even_with_autorun(self):
        import agent
        with mock.patch.object(W, "commands_on", lambda: True), mock.patch.object(W, "autorun_on", lambda: True), \
                mock.patch.object(agent, "run_command", side_effect=AssertionError("must not run")):
            c = W.Chat("x@s.whatsapp.net")
            for cmd, q in (("systemctl poweroff", "Shut the computer down"), ("loginctl reboot", "Restart"),
                           ("systemctl suspend", "sleep"), ("shutdown now", "Shut the computer down")):
                with mock.patch.object(c, "ask", return_value="") as ask:     # no answer (a replayed message)
                    self.assertFalse(c.approve("run_command", {"command": cmd}), cmd)
                self.assertIn(q, ask.call_args.args[0], cmd)
            for text in ("!systemctl poweroff", "shutdown", "turn off my laptop", "reboot", "restart in 5 min"):
                with mock.patch.object(c, "ask", return_value="n"):
                    c.handle({"text": text})              # asked, refused: nothing ran
            with mock.patch.object(c, "ask", return_value="a"):   # "always" is only this once for power
                self.assertTrue(c.approve("run_command", {"command": "systemctl poweroff"}))
            self.assertNotIn("systemctl", c.cmds)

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
        for yes in ("y", "yes", "YES", "ok", "👍", "👍🏽", "run it now", "yes please da", "ok bro do it"):
            self.assertEqual(W.answer_word(yes), "y")
        for always in ("a", "always", "ALWAYS"):
            self.assertEqual(W.answer_word(always), "a")
        for no in ("n", "no", "cancel", "stop it", "don't", "Don\u2019t do it", "no wait yes", "ok no"):
            self.assertEqual(W.answer_word(no), "n", no)
        for other in ("maybe later", "ok now show me the weather", "run the tests in agx", ""):
            self.assertEqual(W.answer_word(other), "", other)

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

    def test_wa_format_leaves_code_alone(self):
        self.assertEqual(W.wa_format("a **b**\n```python\n# not a **title**\nx = a[1](https://x.y)\n```\nand `**p**`"),
                         "a *b*\n```\n# not a **title**\nx = a[1](https://x.y)\n```\nand `**p**`")

    def test_wa_format_links_and_tables(self):
        self.assertEqual(W.wa_format("see [the docs](https://a.b/c) or [https://a.b](https://a.b)"), "see the docs: https://a.b/c or https://a.b")
        self.assertEqual(W.wa_format("| | Java | Python |\n|---|:--|--:|\n| Typing | Static | Dynamic |\n| Speed | Fast | |\n"),
                         "• *Typing*: Java: Static · Python: Dynamic\n• *Speed*: Java: Fast\n")
        self.assertEqual(W.wa_format("| | Java | Python |\n|--|--|--|\n| **Names** | `int x` | `x: int \\| None` |\n"),
                         "• *Names*: Java: `int x` · Python: `x: int | None`\n")
        self.assertEqual(W.wa_format("| Name | Size |\n|--|--|\n| a.pdf | 2 MB |\n"), "• *a.pdf*: 2 MB\n")

    def test_a_code_block_cut_in_two_is_closed_and_opened_again(self):
        chunks = W._split("Here:\n```\n" + "\n".join(f"line {i}" for i in range(400)) + "\n```\nDone.", 1000)
        self.assertGreater(len(chunks), 2)
        for c in chunks:
            self.assertLessEqual(len(c), 1000)
            self.assertEqual(c.count("```") % 2, 0, c[:40])
        self.assertEqual(sum(c.count("line ") for c in chunks), 400)

    def test_split_keeps_under_limit(self):
        chunks = W._split("\n".join(["x" * 50] * 300), 1000)
        self.assertTrue(all(len(c) <= 1000 for c in chunks))
        self.assertEqual("\n".join(chunks).count("x"), 50 * 300)


class CodeFromThePhone(Base):
    """Code sent from the phone runs in the sandbox straight away, with no model
    and no permission (the sandbox cannot touch the computer)."""

    def test_what_counts_as_code_to_run(self):
        self.assertEqual(W.code_request("```python\nprint(1)\n```"), ("python", "print(1)", ""))
        self.assertEqual(W.code_request("/py print(2)"), ("python", "print(2)", ""))
        self.assertEqual(W.code_request("```\nx=input()\n```\ninput:\n5\n6"), ("python", "x=input()", "5\n6\n"))
        lang, code, _ = W.code_request("public class A { public static void main(String[] a) { } }")
        self.assertEqual(lang, "java")
        self.assertEqual(W.code_request("#include <iostream>\nint main(){ std::cout << 1; }")[0], "cpp")
        self.assertEqual(W.code_request("#include <stdio.h>\nint main(){ return 0; }")[0], "c")
        self.assertEqual(W.code_request("“smart” ‘quotes’\n```py\nprint(“hi”)\n```"), None)   # words first: a question
        self.assertEqual(W.code_request("```py\nprint(“hi”)\n```")[1], 'print("hi")')       # phone quotes made plain

    def test_words_around_code_go_to_the_assistant(self):
        for t in ("why does this fail ```py\nprint(1)\n```", "```py\nprint(1)\n```\nwhat does it print?",
                  "what is java", "print hello world in python"):
            self.assertIsNone(W.code_request(t), t)

    def test_fenced_code_runs_without_the_model(self):
        import agent
        ran = []
        with mock.patch.object(agent, "run_code",
                               lambda lang, code, stdin="": ran.append((lang, code, stdin)) or
                               {"language": lang, "stage": "run", "exit": 0, "stdout": "1024\n", "stderr": ""}), \
                mock.patch.object(agent, "run", side_effect=AssertionError("the model must not be asked")):
            c = W.Chat("x@s.whatsapp.net")
            c.handle({"text": "```python\nprint(2**10)\n```"})
        self.assertEqual(ran, [("python", "print(2**10)", "")])
        self.assertTrue(any("1024" in t and "Python" in t for _, t in self.texts))

    def test_compile_error_and_missing_input_are_explained(self):
        self.assertIn("compile error", W.format_run({"stage": "compile", "exit": 1, "stderr": "boom"}, "c", 0.1))
        msg = W.format_run({"stage": "run", "exit": 1, "stdout": "", "stderr": "EOFError: EOF"}, "python", 0.1)
        self.assertIn("input:", msg)


class QuickWords(Base):
    """Plain words for common actions are done at once, by the computer's own controls and without a model."""

    def handle(self, *texts, commands=True, answers=()):
        self.log = []
        chat, answers = W.Chat("x@s.whatsapp.net"), list(answers)
        chat._record, chat._keep = (lambda: {"id": "c", "log": self.log}), (lambda c: None)
        with mock.patch.object(W, "commands_on", lambda: commands), \
                mock.patch.object(chat, "ask", lambda q, **k: self.texts.append((chat.jid, q)) or answers.pop(0)), \
                mock.patch.object(chat, "reply", side_effect=AssertionError("no model for this")), \
                mock.patch.object(W, "send_first", lambda jid, t, **k: self.texts.append((jid, f"{t} (before {len(self.controls)} controls)"))):
            for t in texts:
                chat.handle({"text": t})
        return self.said()

    def test_done_at_once(self):
        self.assertEqual(self.handle("Lock my laptop please", "vol 40", "mute", "unmute", "next song"),
                         ["🔒 Locked.", "🔊 Volume 40%.", "🔇 Muted.", "🔊 Sound is on.", "⏭ Next."])
        self.assertEqual(self.controls, [{"op": "lock"}, {"op": "volume", "value": 40}, {"op": "mute", "value": 1},
                                         {"op": "mute", "value": 0}, {"op": "next"}])
        self.assertEqual([r["what"] for r in W.activity()], ["next", "mute 0", "mute 1", "volume 40", "lock"])
        self.assertEqual([(m["content"], m.get("tools")) for m in self.log[:4]],        # so that "undo that" means something later
                         [("Lock my laptop please", None), ("🔒 Locked.", ["computer: 🔒 Locked."]),
                          ("vol 40", None), ("🔊 Volume 40%.", ["computer: 🔊 Volume 40%."])])

    def test_locking_works_with_commands_off_and_power_does_not(self):
        said = self.handle("lock", "shutdown", commands=False)
        self.assertEqual(self.controls, [{"op": "lock"}])
        self.assertIn("Commands are off", said[1])

    def test_a_control_that_failed_is_said(self):
        self.fails = "hyprlock did not come up, so the screen is not locked"
        self.assertEqual(self.handle("lock"), ["⚠️ That didn't work: hyprlock did not come up, so the screen is not locked"])
        self.assertFalse(W.activity()[0]["ok"])

    def test_the_goodbye_leaves_before_the_computer_does(self):
        said = self.handle("shutdown", answers=["y"])
        self.assertIn("*Shut the computer down?*", said[0])
        self.assertEqual(said[1:], ["⏻ Shutting down. Bye! (before 0 controls)"])
        self.assertEqual(self.controls, [{"op": "poweroff"}])

    def test_no_means_no(self):
        self.assertEqual(self.handle("reboot", answers=["n"])[1:], ["Okay, didn't do it."])
        self.assertEqual(self.controls, [])

    def test_shut_down_later_and_change_your_mind(self):
        at = session.clock(10)
        said = self.handle("shutdown in 10 mins", "cancel the shutdown", answers=["y"])
        if session.clock(10) == at:                       # the minute did not turn while this ran
            self.assertIn(f"*Shut the computer down at {at}?*", said[0])
            self.assertEqual(said[1], f"⏻ Shutting down at {at}. Say *cancel* to stop it.")
        self.assertEqual(said[2], "👌 Called off: shutting down at 21:10.")
        self.assertEqual(self.controls, [{"op": "poweroff", "after": 10}, {"op": "cancel"}])
        self.assertIn("shut down at", W.activity()[1]["what"])

    def test_a_lock_or_power_command_goes_to_the_controls_too(self):
        """As a command, a lock screen crashes or dies with the command, and power is refused."""
        import agent
        with mock.patch.object(agent, "run_command", side_effect=AssertionError("must not run")):
            self.handle("!hyprlock", "!shutdown +5", answers=["y"])
        self.assertEqual(self.controls, [{"op": "lock"}, {"op": "poweroff", "after": 5}])


class Dispatch(Base):
    """What a message means depends on what is going on: a question waits, or an answer is being written."""

    def send(self, text):
        W.dispatch({"from": "me@s.whatsapp.net", "self": True, "text": text})

    def chat(self, **attrs):
        c = W.Chat.__new__(W.Chat)
        c.jid, c.inbox, c.stop, c.busy = "me@s.whatsapp.net", queue.Queue(), threading.Event(), False
        c.awaiting, c.alock, c.sites, c.cmds = None, threading.Lock(), set(), set()
        for k, v in attrs.items():
            setattr(c, k, v)
        W.CHATS[c.jid] = c
        return c

    def test_an_answer_reaches_the_question(self):
        for text in ("yes", "Yes please!", "ok do it", "no", "hmm"):
            c = self.chat(awaiting={"ev": threading.Event(), "text": None})
            self.send(text)
            self.assertEqual(c.awaiting["text"], text)
            self.assertTrue(c.inbox.empty(), text)

    def test_asking_for_something_else_is_a_no_and_gets_done(self):
        for text in ("ok now show me the weather in chennai", "/shot", "lock"):
            c = self.chat(awaiting={"ev": threading.Event(), "text": None})
            self.send(text)
            self.assertEqual(c.awaiting["text"], "no", text)
            self.assertEqual(c.inbox.get(timeout=1)["text"], text)

    def test_quick_words_do_not_wait_for_a_long_answer(self):
        c = self.chat(busy=True)
        self.send("lock")
        self.assertTrue(wait_for(lambda: self.controls))
        self.assertTrue(c.inbox.empty())
        self.send("shutdown")                              # but turning it off waits its turn, and asks
        self.assertEqual(c.inbox.get(timeout=1)["text"], "shutdown")
        self.assertIn("Still on your last message", self.said()[-1])

    def test_stop_and_cancel_stop_what_is_going_on(self):
        for text in ("stop", "Cancel.", "/stop"):
            c = self.chat(busy=True)
            self.send(text)
            self.assertTrue(c.stop.is_set(), text)
            self.assertEqual(self.said()[-1], "Stopped.")


class Answers(Base):
    """What reaches the phone of a reply that was written between tool calls."""

    def reply(self, *events, chat=None, saved=None):
        import agent
        self.seen, kept = {}, []

        def run(msgs, **kw):
            self.seen = dict(kw, msgs=msgs)
            yield from events
        chat = chat or W.Chat("me@s.whatsapp.net")
        with mock.patch.object(agent, "run", run), mock.patch.object(agent, "get_chat", lambda i: saved), \
                mock.patch.object(agent, "save_chat", lambda c: kept.append(c) or {"id": c["id"]}), \
                mock.patch.object(session, "screen_locked", lambda *a: False), \
                mock.patch.object(W, "commands_on", lambda: True):
            chat.reply("is it charging")
        self.kept = kept[-1]
        return self.said()

    @staticmethod
    def tool(name, args, result, summary="did it"):
        return [("tool", {"name": name, "args": args}),
                ("tool_done", {"name": name, "args": args, "result": result, "summary": summary, "error": result.get("error", "")})]

    def test_only_the_answer_is_sent_with_the_command_that_ran(self):
        said = self.reply(("model", "groq/x"), ("delta", "Let me check that for you."),
                          *self.tool("run_command", {"command": "acpi"}, {"exit": 0, "stdout": "74%"}, "ran `acpi` · exit 0 · 0.1 s"),
                          ("delta", "Yes, 74%."), ("done", ""))
        self.assertEqual(said, ["Yes, 74%.\n\n_ran `acpi`_"])
        self.assertEqual(self.kept["log"][-1]["tools"], ["ran `acpi` · exit 0 · 0.1 s"])

    def test_what_was_looked_up_is_not_listed(self):
        said = self.reply(*self.tool("web_search", {"query": "x"}, {"results": []}), ("delta", "32 °C."), ("done", ""))
        self.assertEqual(said, ["32 °C."])

    def test_a_picture_is_sent_and_a_note_added(self):
        said = self.reply(*self.tool("draw", {"prompt": "a fox"}, {"picture": "/tmp/fox.png"}), ("delta", "Here."), ("note", "Slow today."), ("done", ""))
        self.assertEqual((self.images[0][1], said), ("/tmp/fox.png", ["Here.\n\n_Slow today._"]))

    def test_nothing_is_said_after_a_stop(self):
        chat = W.Chat("me@s.whatsapp.net")
        chat.stop.set()
        self.assertEqual(self.reply(("delta", "On it"), ("done", ""), chat=chat), [])

    def test_no_answer_says_why(self):
        self.assertIn("every model that can use tools is busy", self.reply(("error", "every model that can use tools is busy"))[0])

    def test_short_instructions_and_a_new_chat_after_a_while(self):
        self._state["chats"] = {"me@s.whatsapp.net": {"id": "old"}}
        old = {"id": "old", "log": [{"role": "user", "content": "about the exam", "kind": "text"}], "at": (time.time() - 7 * 3600) * 1000}
        self.reply(("delta", "Hi"), ("done", ""), saved=old)
        self.assertEqual([m["content"] for m in self.seen["msgs"]], ["is it charging"])
        self.assertNotEqual(self.kept["id"], "old")
        self._state["chats"] = {"me@s.whatsapp.net": {"id": "old"}}
        self.reply(("delta", "Hi"), ("done", ""), saved=dict(old, log=list(old["log"]), at=time.time() * 1000))
        self.assertEqual([m["content"] for m in self.seen["msgs"]], ["about the exam", "is it charging"])
        self.assertIn("texting you from their phone, on WhatsApp", self.seen["system"])
        self.assertLess(len(self.seen["system"]), 6000)


class BridgeFaults(unittest.TestCase):
    """The Node helper's own safety net, tried without WhatsApp: its first lines are run, then a fault is thrown at them."""
    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_a_refused_request_is_survived_a_real_fault_is_not_and_keys_are_never_logged(self):
        with open(W.BRIDGE_JS, encoding="utf-8") as f:
            src = f.read()
        head = src[src.index("const clock = "):src.index("// Baileys wants a pino-shaped logger")]
        with tempfile.TemporaryDirectory() as d:
            def run(js):
                p = os.path.join(d, "t.mjs")
                with open(p, "w", encoding="utf-8") as f:
                    f.write(head + js)
                return subprocess.run(["node", p], capture_output=True, text=True, timeout=20)
            r = run("""for (let i = 0; i < 9; i++) Promise.reject(Object.assign(new Error('bad-request'), { isBoom: true }));
                console.error('Session error:Error: Bad MAC', 'stack'); console.error('Session error:again');
                console.info('Closing session:', { privKey: 'SECRET' }); setTimeout(() => emit({ alive: 1 }), 50);""")
            self.assertEqual((r.returncode, r.stdout.strip()), (0, '{"alive":1}'))
            self.assertEqual(r.stderr.count("carried on after: bad-request"), 3)
            self.assertEqual(r.stderr.count("could not be decrypted"), 1)
            self.assertNotIn("SECRET", r.stderr + r.stdout)
            self.assertEqual(run("setTimeout(() => { undefined.x; }, 5); setTimeout(() => {}, 2000);").returncode, 1)

    def test_a_long_log_keeps_its_end(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "bridge.log")
            with open(p, "w") as f:
                f.write("".join(f"line {i}\n" for i in range(3000)))
            W._trim_log(p, limit=5000, keep=300)
            with open(p) as f:
                kept = f.read().splitlines()
        self.assertEqual(kept[-1], "line 2999")
        self.assertLess(len(kept), 40)
        self.assertTrue(all(k.startswith("line ") for k in kept))


class BridgeEvents(Base):
    """What the gateway makes of the helper's events, and how it lets the helper go."""

    def read(self, *events):
        b = W.Bridge()
        b.proc = mock.Mock(stdout=[json.dumps(e) + "\n" for e in events] + ["not json\n"])
        b._read()
        return b

    def test_the_page_never_says_online_while_it_is_not(self):
        with mock.patch.dict(W.STATE_INFO, {"state": "off", "note": "", "qr": None}):
            b = self.read({"type": "ready", "me": "1@s.whatsapp.net"})
            self.assertEqual((W.STATE_INFO["state"], b.ready.is_set()), ("online", True))
            for code, words in ((428, "dropped"), (440, "Something else uses this WhatsApp link")):
                b = self.read({"type": "ready"}, {"type": "closed", "code": code})
                self.assertEqual((W.STATE_INFO["state"], b.ready.is_set()), ("connecting", False))
                self.assertIn(words, W.STATE_INFO["note"])

    def test_a_qr_that_ran_out_is_taken_away(self):
        with mock.patch.dict(W.STATE_INFO, {"state": "pairing", "note": "", "qr": None}):
            self.read({"type": "qr", "matrix": ["101"]})
            self.assertEqual(W.STATE_INFO["qr"], ["101"])
            self.read({"type": "closed", "code": 408})
            self.assertEqual((W.STATE_INFO["state"], W.STATE_INFO["qr"]), ("pairing", None))

    def test_a_message_that_left_is_known(self):
        self.assertTrue(self.read({"type": "sent"}).sent.is_set())

    def test_the_helper_gets_time_to_save_its_keys(self):
        slow = subprocess.TimeoutExpired("node", 5)
        for waits, did in (([0], []), ([slow, 0], ["terminate"]), ([slow, slow, 0], ["terminate", "kill"])):
            proc = mock.Mock()
            proc.wait.side_effect = waits
            W._leave(proc)
            self.assertEqual([c[0] for c in proc.method_calls if c[0] != "wait"], did)
        W._leave(None)                                     # it never started


class FakeBridge:
    """Stands in for the Node helper: says it was logged out, then exits."""
    started = 0

    def __init__(self, on_message=None, logfile=None):
        self.alive, self.ready = threading.Event(), threading.Event()
        self.loggedout = False

    def start(self):
        FakeBridge.started += 1
        self.loggedout = True                     # WhatsApp: "this device was unlinked"

    def op(self, obj):
        return True

    def stop(self):
        pass


class GatewayUnlinked(unittest.TestCase):
    """A dead login must not be retried forever (it was, 8,800 times)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.patches = [mock.patch.object(W, "STATE", self.tmp),
                        mock.patch.object(W, "AUTH_DIR", os.path.join(self.tmp, "auth")),
                        mock.patch.object(W, "deps_ready", lambda: True),
                        mock.patch.object(W, "Bridge", FakeBridge),
                        mock.patch.object(W, "_tell_unlinked", lambda: self.told.append(1))]
        self.told = []
        for p in self.patches:
            p.start()
        os.makedirs(W.AUTH_DIR)
        with open(os.path.join(W.AUTH_DIR, "creds.json"), "w") as f:
            f.write('{"me": {"id": "1@s.whatsapp.net"}}')
        FakeBridge.started = 0

    def tearDown(self):
        mock.patch.stopall()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unlink_stops_retrying_and_waits_for_a_new_qr(self):
        self.assertTrue(W.linked())
        stop = threading.Event()
        th = threading.Thread(target=W.serve, args=(stop,), daemon=True)
        th.start()
        self.assertTrue(wait_for(lambda: W.STATE_INFO["state"] == "unlinked"))
        time.sleep(1.0)
        stop.set()
        th.join(3)
        self.assertEqual(FakeBridge.started, 1)               # tried once, then stopped
        self.assertFalse(W.linked())
        self.assertTrue(os.path.isdir(W.AUTH_DIR + ".unlinked"))  # the dead login was moved aside
        self.assertEqual(self.told, [1])                      # and the user was told

    def test_unscanned_creds_do_not_count_as_linked(self):
        with open(os.path.join(W.AUTH_DIR, "creds.json"), "w") as f:
            f.write('{"noiseKey": {}}')
        self.assertFalse(W.linked())


class PhonePowerActions(Base):
    """The computer tool's sleep / restart / shut down from the phone follow the
    commands switch, and always wait for a yes (auto-run does not skip it)."""

    def test_refused_when_commands_off(self):
        with mock.patch.object(W, "commands_on", lambda: False):
            self.assertFalse(W.Chat("x@s.whatsapp.net").approve("computer", {"action": "poweroff"}))

    def test_autorun_still_asks(self):
        with mock.patch.object(W, "commands_on", lambda: True), mock.patch.object(W, "autorun_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            with mock.patch.object(c, "ask", return_value="") as ask:
                self.assertFalse(c.approve("computer", {"action": "reboot"}))
            self.assertIn("Restart the computer", ask.call_args.args[0])

    def test_asked_otherwise(self):
        with mock.patch.object(W, "commands_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            with mock.patch.object(c, "ask", return_value="n") as ask:
                self.assertFalse(c.approve("computer", {"action": "poweroff"}))
            self.assertIn("Shut the computer down", ask.call_args.args[0])

    def test_what_is_opened_on_the_desktop_is_shown(self):
        with mock.patch.object(W, "commands_on", lambda: True), mock.patch.object(W, "autorun_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            with mock.patch.object(c, "ask", return_value="y") as ask:
                self.assertTrue(c.approve("computer", {"action": "launch firefox", "text": "firefox", "shown": "Command: firefox"}))
                self.assertIn("Open *firefox* on your laptop?", ask.call_args.args[0])
                c.approve("computer", {"action": "launch sh -c 'rm x'", "text": "sh -c 'rm x'", "shown": "Command: sh -c 'rm x'"})
                self.assertIn("```Command: sh -c 'rm x'```", ask.call_args.args[0])


class Late(Base):
    """Messages that come hours later, or that cannot be read, are talked about and never acted on."""

    def setUp(self):
        super().setUp()
        self.timers = []
        mock.patch.object(W.threading, "Timer", lambda secs, f: self.timers.append(f) or mock.Mock()).start()
        for d in (W._late, W._told):
            d.clear()

    def late(self, text, age=1500):
        W.on_late({"from": "x@s.whatsapp.net", "self": True, "age": age, "text": text})

    def test_a_late_message_is_explained_not_run(self):
        self.late("shutdown")
        self.assertIn("“shutdown” (25 min late)", self.said()[0])
        self.assertEqual(self.controls, [])

    def test_a_night_of_them_is_mentioned_in_one_go(self):
        for i in range(8):
            self.late(f"message {i}", age=4 * 3600)
        self.assertEqual(len(self.said()), 1)
        self.timers[0]()
        self.assertIn("7 messages reached me late", self.said()[1])
        self.assertIn("“message 1” (4 h late)", self.said()[1])
        self.late("another day")                           # and it starts over
        self.assertEqual(len(self.said()), 3)

    def test_strangers_hear_nothing(self):
        W.on_late({"from": "x@s.whatsapp.net", "self": False, "age": 1500, "text": "hello"})
        W.on_unreadable({"from": "x@s.whatsapp.net", "self": False})
        self.assertEqual(self.said(), [])

    def test_an_unreadable_message_is_told_now_and_then_and_counted(self):
        with mock.patch.dict(W.STATE_INFO, {"unread": 0, "unread_at": 0}):
            for _ in range(3):
                W.on_unreadable({"from": "x@s.whatsapp.net", "self": True})
            self.assertEqual(W.status()["unread"], 3)
            W.STATE_INFO["unread_at"] -= 2 * 86400         # days ago: no longer worth a word
            self.assertEqual(W.status()["unread"], 0)
        self.assertEqual(len(self.said()), 1)
        self.assertIn("couldn't read", self.said()[0])


class ActivityLog(Base):
    """Every command and power action the phone asks for is logged with why it
    was or wasn't allowed; /log and the Phone page read it back."""

    def test_logs_each_decision_newest_first(self):
        with mock.patch.object(W, "commands_on", lambda: True), mock.patch.object(W, "autorun_on", lambda: True):
            c = W.Chat("x@s.whatsapp.net")
            self.assertTrue(c.approve("run_command", {"command": "uptime"}))
            with mock.patch.object(c, "ask", return_value=""):
                self.assertFalse(c.approve("run_command", {"command": "systemctl poweroff"}))
            with mock.patch.object(c, "ask", return_value="y"):
                self.assertTrue(c.approve("computer", {"action": "reboot"}))
        rows = W.activity()
        self.assertEqual([(r["what"], r["ok"], r["how"], r["kind"]) for r in rows],
                         [("restart", True, "you said yes", "power"),
                          ("systemctl poweroff", False, "no answer", "power"),
                          ("uptime", True, "auto-run", "command")])

    def test_commands_off_is_logged_and_log_command_replies(self):
        with mock.patch.object(W, "commands_on", lambda: False):
            self.assertFalse(W.Chat("x@s.whatsapp.net").approve("run_command", {"command": "ls"}))
        self.assertEqual(W.activity()[0]["how"], "commands off")
        W.Chat("x@s.whatsapp.net").handle({"text": "/log"})
        self.assertIn("`ls` · commands off", self.texts[-1][1])

    def test_empty_log(self):
        self.assertEqual(W.activity(), [])
        self.assertIn("Nothing has run", W.activity_text())


if __name__ == "__main__":
    unittest.main()
