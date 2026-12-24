"""Offline tests for rc.py, remote control: the hub's operations, a client
talking to it over a real local HTTP server, and tee (a reply's events passed
through while the phone is told what happens)."""
import http.server
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import rc


def wait_for(cond, secs=3.0):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class Hub(unittest.TestCase):
    def setUp(self):
        rc.SESSIONS.clear()
        self.sid = rc.handle({"op": "open", "name": "fix-bug", "cwd": "~/code/shop"})["id"]

    def tearDown(self):
        rc.SESSIONS.clear()
        rc.LISTENERS.clear()

    def feed(self, since=0):
        return rc.handle({"op": "feed", "id": self.sid, "since": since})["events"]

    def test_open_and_list(self):
        got = rc.handle({"op": "list"})["sessions"]
        self.assertEqual([(s["id"], s["name"], s["cwd"], s["kind"]) for s in got],
                         [(self.sid, "fix-bug", "~/code/shop", "terminal")])

    def test_unknown_session_and_op(self):
        self.assertEqual(rc.handle({"op": "poll", "id": "nope"}), {"error": "gone"})
        self.assertIn("error", rc.handle({"op": "dance", "id": self.sid}))

    def test_ask_then_terminal_answer_is_said_once(self):
        rc.handle({"op": "push", "id": self.sid, "events": [{"type": "ask", "aid": "a1", "question": "Run it?"}]})
        pending = rc.handle({"op": "list"})["sessions"][0]["pending"]
        self.assertEqual([p["aid"] for p in pending], ["a1"])
        for _ in range(2):
            rc.handle({"op": "push", "id": self.sid, "events": [{"type": "asked", "aid": "a1", "answer": "y"}]})
        self.assertEqual([e["type"] for e in self.feed()].count("asked"), 1)
        self.assertEqual(rc.handle({"op": "list"})["sessions"][0]["pending"], [])

    def test_phone_answer_once(self):
        rc.handle({"op": "push", "id": self.sid, "events": [{"type": "ask", "aid": "a1", "question": "Run it?"}]})
        self.assertEqual(rc.handle({"op": "answer", "id": self.sid, "aid": "a1", "answer": "y", "from": "telegram"}),
                         {"ok": True})
        self.assertEqual(rc.handle({"op": "answer", "id": self.sid, "aid": "a1", "answer": "n"}),
                         {"error": "already answered"})
        got = rc.handle({"op": "poll", "id": self.sid})["commands"]
        self.assertEqual(got, [{"type": "answer", "aid": "a1", "answer": "y"}])
        asked = [e for e in self.feed() if e["type"] == "asked"]
        self.assertEqual((asked[0]["answer"], asked[0]["from"]), ("y", "telegram"))
        # the terminal reporting its own (later) answer is not shown again
        rc.handle({"op": "push", "id": self.sid, "events": [{"type": "asked", "aid": "a1", "answer": "y"}]})
        self.assertEqual(len([e for e in self.feed() if e["type"] == "asked"]), 1)

    def test_odd_answer_is_no(self):
        rc.handle({"op": "push", "id": self.sid, "events": [{"type": "ask", "aid": "a1"}]})
        rc.handle({"op": "answer", "id": self.sid, "aid": "a1", "answer": "maybe"})
        self.assertEqual(rc.handle({"op": "poll", "id": self.sid})["commands"][0]["answer"], "n")

    def test_send_and_poll(self):
        self.assertIn("error", rc.handle({"op": "send", "id": self.sid, "text": "  "}))
        rc.handle({"op": "send", "id": self.sid, "text": "run the tests", "from": "web"})
        self.assertEqual(rc.handle({"op": "poll", "id": self.sid})["commands"],
                         [{"type": "message", "text": "run the tests", "from": "web"}])
        self.assertEqual(rc.handle({"op": "poll", "id": self.sid})["commands"], [])

    def test_poll_wakes_on_send(self):
        out = {}

        def poll():
            t0 = time.time()
            out["got"] = rc.handle({"op": "poll", "id": self.sid, "wait": 2})["commands"]
            out["secs"] = time.time() - t0
        th = threading.Thread(target=poll)
        th.start()
        time.sleep(0.1)
        rc.handle({"op": "send", "id": self.sid, "text": "hi"})
        th.join(3)
        self.assertEqual(out["got"][0]["text"], "hi")
        self.assertLess(out["secs"], 1.5)

    def test_stop(self):
        rc.handle({"op": "stop", "id": self.sid})
        self.assertEqual(rc.handle({"op": "poll", "id": self.sid})["commands"], [{"type": "stop"}])

    def test_feed_since(self):
        rc.handle({"op": "push", "id": self.sid, "events": [{"type": "tool", "summary": "one"},
                                                             {"type": "tool", "summary": "two"}]})
        events = self.feed()
        last = events[-2]["seq"]
        self.assertEqual([e["summary"] for e in self.feed(last)], ["two"])
        got = rc.handle({"op": "feed", "id": self.sid, "since": 10 ** 6})
        self.assertEqual(got["events"], [])
        self.assertEqual(got["session"]["id"], self.sid)

    def test_clean_trims_and_drops(self):
        ev = rc._clean({"type": "reply", "text": "x" * 20000, "secret": "no", "busy": 1})
        self.assertEqual(len(ev["text"]), 12000)
        self.assertNotIn("secret", ev)
        self.assertIs(ev["busy"], True)

    def test_sweep_drops_quiet_sessions(self):
        seen = []
        rc.LISTENERS.append(lambda pub, ev: seen.append(ev["type"]))
        rc.SESSIONS[self.sid].seen = time.time() - rc.GONE_AFTER - 5
        self.assertEqual(rc.handle({"op": "list"})["sessions"], [])
        self.assertTrue(wait_for(lambda: "closed" in seen))

    def test_listeners_get_events_in_order(self):
        seen = []
        rc.LISTENERS.append(lambda pub, ev: seen.append((pub["id"], ev.get("summary"))))
        rc.handle({"op": "push", "id": self.sid, "events": [{"type": "tool", "summary": str(i)} for i in range(20)]})
        self.assertTrue(wait_for(lambda: len(seen) >= 20))
        self.assertEqual([s for _, s in seen], [str(i) for i in range(20)])
        self.assertEqual({sid for sid, _ in seen}, {self.sid})

    def test_close(self):
        self.assertEqual(rc.handle({"op": "close", "id": self.sid}), {"ok": True})
        self.assertEqual(rc.handle({"op": "list"})["sessions"], [])


class Handler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        if self.headers.get("X-AGX-Token") != "tok":
            self.send_response(401)
            self.end_headers()
            return
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        out = json.dumps(rc.handle(body)).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


class ClientOverHTTP(unittest.TestCase):
    def setUp(self):
        rc.SESSIONS.clear()
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.got = {"msg": [], "ans": [], "stop": 0}
        mock.patch.object(rc, "POLL_MAX", 1).start()
        self.c = rc.Client(self.url, "tok", "name", "~/x", lambda t, f: self.got["msg"].append((t, f)),
                           lambda a, x: self.got["ans"].append((a, x)),
                           lambda: self.got.__setitem__("stop", self.got["stop"] + 1))
        self.sid = self.c.start()

    def tearDown(self):
        self.c.close()
        mock.patch.stopall()
        self.srv.shutdown()
        self.srv.server_close()
        rc.SESSIONS.clear()

    def test_session_opens(self):
        self.assertIn(self.sid, [s["id"] for s in rc.handle({"op": "list"})["sessions"]])

    def test_push_arrives(self):
        self.c.push(type="tool", summary="read a.py")
        self.assertTrue(wait_for(lambda: any(e.get("summary") == "read a.py" for e in rc.SESSIONS[self.sid].events)))

    def test_phone_answers_messages_and_stops(self):
        aid = self.c.asking("Run it?", ("ls", "bash"))
        self.assertTrue(wait_for(lambda: aid in rc.SESSIONS[self.sid].pending))
        self.assertEqual(rc.SESSIONS[self.sid].pending[aid]["preview"], "ls")
        rc.handle({"op": "answer", "id": self.sid, "aid": aid, "answer": "y"})
        rc.handle({"op": "send", "id": self.sid, "text": "next"})
        rc.handle({"op": "stop", "id": self.sid})
        self.assertTrue(wait_for(lambda: self.got["ans"] and self.got["msg"] and self.got["stop"]))
        self.assertEqual(self.got["ans"], [(aid, "y")])
        self.assertEqual(self.got["msg"], [("next", "phone")])

    def test_close_removes(self):
        self.c.close()
        self.assertEqual(rc.handle({"op": "list"})["sessions"], [])

    def test_wrong_token_does_not_open(self):
        bad = rc.Client(self.url, "nope", "n", "", None, None, None)
        with self.assertRaises(Exception):
            bad.start()


class ClientTrouble(unittest.TestCase):
    """What agy's review found: lost batches, double reopening, a zombie
    session after close, a poll thread killed by a strange reply."""

    def setUp(self):
        rc.SESSIONS.clear()
        self.posts, self.down = [], threading.Event()
        self.c = rc.Client("http://x", "tok", "n", "~", lambda *a: None, lambda *a: None, lambda: None)
        mock.patch.object(rc, "POLL_MAX", 0).start()

        def post(body, timeout=15):
            self.posts.append(body)
            if self.down.is_set():
                raise OSError("connection refused")
            return rc.handle(dict(body))
        self.c._post = post

    def tearDown(self):
        self.down.clear()
        self.c.close()
        mock.patch.stopall()
        rc.SESSIONS.clear()

    def events(self):
        return [e for s in rc.SESSIONS.values() for e in s.events if e["type"] == "tool"]

    def test_a_failed_batch_is_sent_again(self):
        self.c.start()
        self.down.set()
        self.c.push(type="tool", summary="one")
        self.c.push(type="tool", summary="two")
        time.sleep(1)
        self.assertEqual(self.events(), [])
        self.down.clear()
        self.assertTrue(wait_for(lambda: len(self.events()) == 2, 5))
        self.assertEqual([e["summary"] for e in self.events()], ["one", "two"])

    def test_one_reopen_after_a_restart(self):
        self.c.start()
        old = self.c.id
        rc.SESSIONS.clear()                              # the dashboard restarted
        threads = [threading.Thread(target=self.c._reopen, args=(old,)) for _ in range(5)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(len(rc.SESSIONS), 1)
        self.assertEqual(list(rc.SESSIONS), [self.c.id])

    def test_no_session_is_opened_after_close(self):
        self.c.start()
        self.c.push(type="tool", summary="last")
        self.c.close()
        time.sleep(0.8)
        self.assertEqual(rc.SESSIONS, {})
        self.assertEqual([b["op"] for b in self.posts].count("open"), 1)

    def test_a_strange_reply_does_not_stop_polling(self):
        answers = iter([[], None, "x", {"commands": [{"type": "stop"}]}])
        got = []
        self.c.on_stop = lambda: got.append("stop")
        self.c._post = lambda body, timeout=15: self._strange(next(answers, {"commands": []}))
        self.c.id = "s"
        th = threading.Thread(target=self.c._poll, daemon=True)
        with mock.patch.object(self.c.closed, "wait", lambda t=None: time.sleep(0.01)):
            th.start()
            self.assertTrue(wait_for(lambda: got == ["stop"], 3))

    @staticmethod
    def _strange(value):
        if not isinstance(value, dict):
            raise ValueError("not a JSON object")
        return value


class Tee(unittest.TestCase):
    class Fake:
        def __init__(self):
            self.pushed = []

        def push(self, **ev):
            self.pushed.append(ev)

    def events(self):
        yield "model", "nvidia/x"
        yield "delta", "Hel"
        yield "tool_done", {"name": "read_file", "summary": "read a.py", "error": "", "result": {}}
        yield "delta", "lo"
        yield "done", ""

    def test_passes_through_and_reports(self):
        f = self.Fake()
        self.assertEqual(list(rc.tee(self.events(), f)), list(self.events()))
        kinds = [e["type"] for e in f.pushed]
        self.assertEqual(kinds, ["status", "tool", "reply", "status"])
        self.assertIs(f.pushed[0]["busy"], True)
        self.assertEqual((f.pushed[2]["text"], f.pushed[2]["model"]), ("Hello", "nvidia/x"))
        self.assertIs(f.pushed[-1]["busy"], False)

    def test_busy_off_when_stopped_early(self):
        f = self.Fake()
        g = rc.tee(self.events(), f)
        next(g)
        g.close()
        self.assertEqual(f.pushed[-1], {"type": "status", "busy": False})


if __name__ == "__main__":
    unittest.main()
