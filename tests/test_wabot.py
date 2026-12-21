"""Offline tests for the WhatsApp gateway (wabot.py): the commands gate, the
yes / always / no approval over text, who it answers, pairing, and the little
formatting helpers. WhatsApp itself (the Node bridge) is never started."""
import os
import shutil
import subprocess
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
        self._dir = tempfile.TemporaryDirectory()         # the activity log lands here, never in the live state
        mock.patch.object(W, "STATE", self._dir.name).start()
        # one owner: the "message yourself" chat
        self._state = {"allowed": {}, "chats": {}, "me": "15550001111@s.whatsapp.net"}
        mock.patch.object(W, "load", lambda: self._state).start()
        mock.patch.object(W, "save", lambda d: self._state.update(d)).start()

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
            for text in ("!systemctl poweroff", "shutdown", "turn off my laptop", "reboot"):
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
    """Plain words for common actions skip the model but keep the commands gate."""

    def test_matches_whole_messages_only(self):
        self.assertEqual(W.quick_intent("Lock my laptop please")[0], "loginctl lock-session")
        self.assertEqual(W.quick_intent("vol 40")[0], "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 40%")
        self.assertEqual(W.quick_intent("vol 400")[0], "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 100%")
        self.assertEqual(W.quick_intent("battery"), ("status",))
        for t in ("lock it after the download finishes", "turn off the wifi", "what's the volume", "next week"):
            self.assertIsNone(W.quick_intent(t), t)

    def test_refused_when_commands_are_off(self):
        import agent
        with mock.patch.object(W, "commands_on", lambda: False), \
                mock.patch.object(agent, "run_command", side_effect=AssertionError("must not run")):
            W.Chat("x@s.whatsapp.net").handle({"text": "shutdown"})
        self.assertTrue(any("off" in t.lower() for _, t in self.texts))

    def test_runs_with_autorun(self):
        import agent
        ran = []
        with mock.patch.object(W, "commands_on", lambda: True), mock.patch.object(W, "autorun_on", lambda: True), \
                mock.patch.object(agent, "run_command", lambda cmd, cwd, *a, **k: ran.append(cmd) or
                                  {"stdout": "", "exit": 0}):
            W.Chat("x@s.whatsapp.net").handle({"text": "lock"})
        self.assertEqual(ran, ["loginctl lock-session"])
        self.assertTrue(any("Locked" in t for _, t in self.texts))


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

    def test_late_message_is_explained_not_run(self):
        W.on_late({"from": "x@s.whatsapp.net", "self": True, "age": 1500, "text": "shutdown"})
        self.assertTrue(any("25 min late" in t and "shutdown" in t for _, t in self.texts))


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
