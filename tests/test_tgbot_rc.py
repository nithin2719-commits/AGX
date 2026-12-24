"""Offline tests for the phone side of remote control and the buttons in
tgbot.py: following an agx session, its questions with Yes / Always / No,
taps, and the phone assistant's own questions. Telegram itself is faked."""
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import providers
import rc
import tgbot as T


def wait_for(cond, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class Base(unittest.TestCase):
    def setUp(self):
        rc.SESSIONS.clear()
        T.VIEWS.clear()
        T.ASKS.clear()
        self.calls, self.texts, self.n = [], [], [100]
        self.lock = threading.Lock()

        def call(method, payload=None, timeout=40, tok=None):
            with self.lock:
                self.calls.append((method, payload or {}))
                if method == "sendMessage":
                    self.n[0] += 1
                    return {"message_id": self.n[0]}
            return True
        mock.patch.object(T, "call", call).start()
        mock.patch.object(T, "send_text", lambda cid, md: self.texts.append((cid, md))).start()
        mock.patch.object(T, "send_photo", lambda *a, **k: None).start()
        mock.patch.object(T, "load", lambda: {"allowed": {"111": {"name": "me"}}, "chats": {}}).start()
        mock.patch.object(T, "token", lambda: "x").start()

    def tearDown(self):
        for v in list(T.VIEWS.values()):
            v.gone = True
            v.q.put({"type": "noop"})
        mock.patch.stopall()
        T.VIEWS.clear()
        rc.SESSIONS.clear()

    def sent(self, method="sendMessage"):
        with self.lock:
            return [p for m, p in self.calls if m == method]

    def session(self):
        sid = rc.handle({"op": "open", "name": "fix-bug", "cwd": "~/shop"})["id"]
        pub = rc.SESSIONS[sid].public()
        T.on_rc(pub, {"type": "opened"})
        return sid, pub


class FollowSession(Base):
    def test_opened_attaches_paired_chats(self):
        sid, _ = self.session()
        self.assertEqual(T.VIEWS[111].sid, sid)
        self.assertTrue(wait_for(lambda: any("fix-bug" in p["text"] for p in self.sent())))

    def test_attaching_never_waits_on_telegram(self):
        # it runs on rc's delivery thread: a slow Telegram must not hold up other sessions
        slow = threading.Event()
        with mock.patch.object(T, "call", lambda *a, **k: slow.wait(2) or {"message_id": 1}):
            t0 = time.time()
            sid = rc.handle({"op": "open", "name": "x"})["id"]
            T.on_rc(rc.SESSIONS[sid].public(), {"type": "opened"})
            self.assertLess(time.time() - t0, 0.5)
            slow.set()

    def test_one_view_per_chat_under_races(self):
        sid = rc.handle({"op": "open", "name": "x"})["id"]
        pub = rc.SESSIONS[sid].public()
        made = []
        real = T.RCView

        class Counting(real):
            def __init__(self, *a):
                made.append(1)
                super().__init__(*a)
        with mock.patch.object(T, "RCView", Counting):
            threads = [threading.Thread(target=T.attach, args=(111, pub, False)) for _ in range(20)]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
        self.assertEqual(len(made), 1)

    def test_steps_then_reply(self):
        sid, pub = self.session()
        T.on_rc(pub, {"type": "tool", "summary": "read app/forms.py"})
        T.on_rc(pub, {"type": "reply", "text": "Fixed it.", "model": "nvidia/nemotron"})
        self.assertTrue(wait_for(lambda: self.texts))
        progress = [p["text"] for p in self.sent() if "read app/forms.py" in p.get("text", "")]
        progress += [p["text"] for p in self.sent("editMessageText") if "read app/forms.py" in p.get("text", "")]
        self.assertTrue(progress and progress[-1][0] in "⏳✓")
        self.assertEqual(self.texts[-1][0], 111)
        self.assertIn("Fixed it.", self.texts[-1][1])

    def test_ask_has_buttons_and_asked_edits(self):
        sid, pub = self.session()
        T.on_rc(pub, {"type": "ask", "aid": "a1", "question": "Run this command?", "preview": "pytest -q"})
        self.assertTrue(wait_for(lambda: any(p.get("reply_markup") for p in self.sent())))
        ask = [p for p in self.sent() if p.get("reply_markup")][-1]
        data = [b["callback_data"] for b in ask["reply_markup"]["inline_keyboard"][0]]
        self.assertEqual(data, [f"r:{sid}:a1:y", f"r:{sid}:a1:a", f"r:{sid}:a1:n"])
        self.assertIn("pytest -q", ask["text"])
        T.on_rc(pub, {"type": "asked", "aid": "a1", "answer": "y", "from": "terminal"})
        self.assertTrue(wait_for(lambda: any("Yes" in p.get("text", "") for p in self.sent("editMessageText"))))

    def test_closed_detaches(self):
        sid, pub = self.session()
        T.on_rc(pub, {"type": "closed", "why": "closed in the terminal"})
        self.assertTrue(wait_for(lambda: 111 not in T.VIEWS))


class Buttons(Base):
    def test_tap_answers_the_terminal(self):
        sid, _ = self.session()
        rc.handle({"op": "push", "id": sid, "events": [{"type": "ask", "aid": "a1", "question": "Run it?"}]})
        T.on_button({"id": "cq1", "data": f"r:{sid}:a1:y", "message": {"chat": {"id": 111}}})
        self.assertEqual(rc.handle({"op": "poll", "id": sid})["commands"],
                         [{"type": "answer", "aid": "a1", "answer": "y"}])
        self.assertEqual(self.sent("answerCallbackQuery")[-1]["callback_query_id"], "cq1")

    def test_tap_from_a_stranger(self):
        sid, _ = self.session()
        rc.handle({"op": "push", "id": sid, "events": [{"type": "ask", "aid": "a1"}]})
        T.on_button({"id": "cq2", "data": f"r:{sid}:a1:y", "message": {"chat": {"id": 999}}})
        self.assertEqual(rc.handle({"op": "poll", "id": sid})["commands"], [])
        self.assertIn("private", self.sent("answerCallbackQuery")[-1]["text"])

    def test_phone_question_waits_for_tap(self):
        out = {}
        th = threading.Thread(target=lambda: out.setdefault("ans", T.ask(111, "May I click?")))
        th.start()
        self.assertTrue(wait_for(lambda: T.ASKS))
        token = next(iter(T.ASKS))
        self.assertTrue(token.startswith("p:"))
        T.on_button({"id": "cq3", "data": f"{token}:a", "message": {"chat": {"id": 111}}})
        th.join(3)
        self.assertEqual(out["ans"], "a")
        self.assertTrue(any("Always" in p["text"] for p in self.sent("editMessageText")))

    def test_phone_question_stops(self):
        stop = threading.Event()
        stop.set()
        t0 = time.time()
        self.assertEqual(T.ask(111, "May I click?", stop=stop), "")
        self.assertLess(time.time() - t0, 2.5)

    def test_browser_question_words(self):
        q = T.browser_question({"action": "type", "element": "the search box “Search”", "site": "github.com",
                                "text": "agx", "submit": True})
        self.assertIn("github.com", q)
        self.assertIn("the search box “Search”", q)
        self.assertIn("agx", q)


class Dispatch(Base):
    def msg(self, text):
        return {"message": {"chat": {"id": 111}, "text": text, "from": {"first_name": "me"}}}

    def test_text_goes_to_the_followed_session(self):
        sid, _ = self.session()
        T.dispatch(self.msg("run the tests"))
        self.assertEqual(rc.handle({"op": "poll", "id": sid})["commands"],
                         [{"type": "message", "text": "run the tests", "from": "telegram"}])

    def test_detach(self):
        self.session()
        T.dispatch(self.msg("/detach"))
        self.assertNotIn(111, T.VIEWS)
        self.assertIn("phone assistant", self.texts[-1][1])

    def test_rc_menu_without_sessions(self):
        T.dispatch(self.msg("/rc"))
        self.assertIn("/rc", self.texts[-1][1])

    def test_rc_menu_lists_sessions(self):
        sid, _ = self.session()
        T.dispatch(self.msg("/rc"))
        rows = [p for p in self.sent() if p.get("reply_markup")][-1]["reply_markup"]["inline_keyboard"]
        self.assertEqual(rows[0][0]["callback_data"], f"attach:{sid}")

    def test_stop_while_following(self):
        sid, _ = self.session()
        T.dispatch(self.msg("/stop"))
        self.assertEqual(rc.handle({"op": "poll", "id": sid})["commands"], [{"type": "stop"}])


class Robust(Base):
    def test_a_bad_event_does_not_stop_the_follower(self):
        sid, pub = self.session()
        logged = []
        with mock.patch.object(T, "log", logged.append):
            with mock.patch.object(T, "send_text", mock.Mock(side_effect=[ValueError("boom"), None])):
                T.on_rc(pub, {"type": "reply", "text": "first"})
                time.sleep(1)
                T.on_rc(pub, {"type": "reply", "text": "second"})
                self.assertTrue(wait_for(lambda: T.send_text.call_count == 2))
        self.assertTrue(any("boom" in l for l in logged))

    def test_question_with_a_diff_is_kept_exact(self):
        sid, pub = self.session()
        T.on_rc(pub, {"type": "ask", "aid": "a1", "question": "Apply this edit to a.py (+1 −1)?",
                      "preview": "-    return sum(p for _, p, q in items)\n+    return sum(p * q for _, p, q in items)"})
        self.assertTrue(wait_for(lambda: any(p.get("reply_markup") for p in self.sent())))
        ask = [p for p in self.sent() if p.get("reply_markup")][-1]
        self.assertEqual(ask["parse_mode"], "HTML")
        self.assertIn("<pre>-    return sum(p for _, p, q in items)", ask["text"])


class SlowDown(unittest.TestCase):
    """Telegram's 429: wait as long as it says, then send."""

    def test_waits_and_retries(self):
        import io, json as J
        answers = [{"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 2",
                    "parameters": {"retry_after": 2}}, {"ok": True, "result": {"message_id": 7}}]

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        slept = []
        with mock.patch.object(T.urllib.request, "urlopen", lambda req, timeout=0: R(J.dumps(answers.pop(0)).encode())), \
                mock.patch.object(T.time, "sleep", slept.append):
            self.assertEqual(T.call("sendMessage", {"chat_id": 1, "text": "hi"}, tok="x"), {"message_id": 7})
        self.assertEqual(len(slept), 1)
        self.assertGreaterEqual(slept[0], 2)


class Commands(Base):
    """Running commands on the computer from the phone: off by default, turned
    on in config.env, and each command tapped Yes / Always / No, with the ones
    that can do a lot (shells, rm, sudo, git, a pipe...) asked every time."""

    def test_off_by_default_and_round_trip_through_config(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = os.path.join(d, "config.env")
            with mock.patch.object(providers, "CONFIG", cfg):
                os.environ.pop("TELEGRAM_COMMANDS", None)
                self.assertFalse(T.commands_on())                 # off until he turns it on
                self.assertNotIn("run_command", T.phone_tools())
                T.set_commands(True)
                self.assertTrue(T.commands_on())
                self.assertIn("run_command", T.phone_tools())
                self.assertEqual(os.stat(cfg).st_mode & 0o777, 0o600)
                T.set_commands(False)                             # and off again, same line
                self.assertFalse(T.commands_on())
                self.assertNotIn("run_command", T.phone_tools())
                with open(cfg) as f:                              # written once, not appended each toggle
                    self.assertEqual(sum("TELEGRAM_COMMANDS" in l for l in f), 1)
        os.environ.pop("TELEGRAM_COMMANDS", None)

    def test_refused_when_off_even_if_asked(self):
        with mock.patch.object(T, "commands_on", lambda: False):
            c = T.Chat(111)
            self.assertFalse(c.approve("run_command", {"command": "ls"}))
            self.assertEqual(self.sent(), [])                     # and nothing was sent to ask

    def approve_in_thread(self, chat, args):
        out = {}
        th = threading.Thread(target=lambda: out.setdefault("ok", chat.approve("run_command", args)))
        th.start()
        return out, th

    def tap(self, answer):
        self.assertTrue(wait_for(lambda: T.ASKS))
        token = next(iter(T.ASKS))
        T.on_button({"id": "c", "data": f"{token}:{answer}", "message": {"chat": {"id": 111}}})

    def test_a_command_is_shown_and_runs_on_yes(self):
        with mock.patch.object(T, "commands_on", lambda: True):
            c = T.Chat(111)
            out, th = self.approve_in_thread(c, {"command": "uptime"})
            self.tap("y")
            th.join(3)
            self.assertTrue(out["ok"])
            asked = self.sent()[0]
            self.assertEqual(asked["parse_mode"], "HTML")         # the command is shown as HTML
            self.assertIn("uptime", asked["text"])

    def test_no_refuses(self):
        with mock.patch.object(T, "commands_on", lambda: True):
            c = T.Chat(111)
            out, th = self.approve_in_thread(c, {"command": "uptime"})
            self.tap("n")
            th.join(3)
            self.assertFalse(out["ok"])

    def test_always_remembers_a_simple_program(self):
        with mock.patch.object(T, "commands_on", lambda: True):
            c = T.Chat(111)
            out, th = self.approve_in_thread(c, {"command": "ls -la /tmp"})
            self.tap("a")
            th.join(3)
            self.assertTrue(out["ok"])
            self.assertIn("ls", c.cmds)
            # a second ls needs no tap now
            self.assertTrue(c.approve("run_command", {"command": "ls /etc"}))
            # ...but a different program still asks
            out2, th2 = self.approve_in_thread(c, {"command": "cat /etc/hostname"})
            self.tap("y")
            th2.join(3)
            self.assertTrue(out2["ok"])

    def test_dangerous_programs_are_asked_every_time(self):
        with mock.patch.object(T, "commands_on", lambda: True):
            c = T.Chat(111)
            for cmd in ("rm -rf build", "sudo pacman -Syu", "git push", "bash deploy.sh"):
                out, th = self.approve_in_thread(c, {"command": cmd})
                self.tap("a")                                     # even "Always"
                th.join(3)
                self.assertTrue(out["ok"])
            self.assertEqual(c.cmds, set())                       # none of them were remembered
            # so each one still asks the next time
            before = len(self.sent())
            out, th = self.approve_in_thread(c, {"command": "git status"})
            self.tap("y")
            th.join(3)
            self.assertGreater(len(self.sent()), before)

    def test_shell_metacharacters_are_asked_every_time(self):
        with mock.patch.object(T, "commands_on", lambda: True):
            c = T.Chat(111)
            for cmd in ("ls | grep foo", "echo hi > f", "a && b", "echo $(whoami)"):
                out, th = self.approve_in_thread(c, {"command": cmd})
                self.tap("a")
                th.join(3)
                self.assertTrue(out["ok"])
            self.assertEqual(c.cmds, set())                       # a pipe or redirect is never remembered


class PlainWords(Base):
    """ "lock", "vol 40", "shutdown in 10 min": the computer's own controls, with no model. Here they are only written down."""

    def setUp(self):
        super().setUp()
        import workspace
        from agx_env.platforms import session
        self.controls, self.log = [], []

        def control(body):
            self.controls.append(body)
            return {"ok": True, "msg": "Shutting down at 21:10" if body.get("after") else ""}
        mock.patch.object(workspace, "_computer_do", control).start()
        mock.patch.object(session, "planned", lambda: []).start()

    def chat(self, commands=True, taps=()):
        mock.patch.object(T, "commands_on", lambda: commands).start()
        taps = list(taps)
        self.asked = []
        mock.patch.object(T, "ask", lambda cid, q, **k: self.asked.append(q) or taps.pop(0)).start()
        c = T.Chat(111)
        c._record, c._keep = (lambda: {"id": "c", "log": self.log}), (lambda rec: None)
        c.reply = mock.Mock(side_effect=AssertionError("no model for this"))
        return c

    def test_done_at_once_and_kept_in_the_chat(self):
        c = self.chat(commands=False)                     # these need no switch: they undo with one more word
        for text in ("lock my laptop", "vol 40", "pause"):
            c.handle({"text": text})
        self.assertEqual([t for _, t in self.texts], ["🔒 Locked.", "🔊 Volume 40%.", "⏸ Paused."])
        self.assertEqual([b["op"] for b in self.controls], ["lock", "volume", "pause"])
        self.assertEqual([m["content"] for m in self.log[:2]], ["lock my laptop", "🔒 Locked."])

    def test_power_follows_the_switch_and_is_asked(self):
        self.chat(commands=False).handle({"text": "shutdown"})
        self.assertIn("agx telegram commands on", self.texts[-1][1])
        c = self.chat(taps=["n", "y", "y"])
        c.handle({"text": "shutdown"})
        self.assertEqual((self.asked, self.controls), (["⏻ Shut the computer down?"], []))
        c.handle({"text": "shutdown in 10 min"})
        self.assertEqual(self.controls, [{"op": "poweroff", "after": 10}])
        self.assertEqual(self.texts[-1][1], "⏻ Shutting down at 21:10. Say **cancel** to stop it.")
        c.handle({"text": "restart"})
        self.assertEqual(self.texts[-1][1], "↻ Restarting…")
        self.assertEqual(self.controls[-1], {"op": "reboot"})

    def test_what_is_opened_is_shown_whole(self):
        c = self.chat(taps=["y", "n"])
        self.assertTrue(c.approve("computer", {"action": "launch firefox", "text": "firefox", "shown": "Command: firefox"}))
        self.assertFalse(c.approve("computer", {"action": "launch x", "text": "sh -c 'x'", "shown": "Command: sh -c 'x'"}))
        self.assertEqual(self.asked[0], "Open firefox on your laptop?")
        self.assertIn("Command: sh -c 'x'", self.asked[1])

    def test_quick_words_do_not_wait_for_a_long_answer(self):
        c = self.chat()
        c.busy = True
        with mock.patch.dict(T.CHATS, {111: c}):
            T.dispatch({"message": {"chat": {"id": 111, "type": "private"}, "text": "lock", "from": {"id": 111}}})
            self.assertTrue(wait_for(lambda: self.controls))
        self.assertEqual(self.controls, [{"op": "lock"}])


if __name__ == "__main__":
    unittest.main()
