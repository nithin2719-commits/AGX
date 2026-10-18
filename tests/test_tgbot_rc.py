"""Offline tests for the phone side of remote control and the buttons in
tgbot.py: following an agx session, its questions with Yes / Always / No,
taps, and the phone assistant's own questions. Telegram itself is faked."""
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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
        self.assertTrue(any("fix-bug" in p["text"] for p in self.sent()))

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


if __name__ == "__main__":
    unittest.main()
