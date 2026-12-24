"""How the CTF solver works with several models at once: answers are read while they are written, a silent model costs seconds, a
busy one is asked again soon, and the strongest one that is awake gets the next turn. The models are a small server on this computer."""
import http.server
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import ctfagent
import ctfengine
import providers

MSGS = [{"role": "user", "content": "go"}]


class Models(http.server.BaseHTTPRequestHandler):
    """Answers like an OpenAI-style service. What a model does depends on its name."""
    asked, closed, behave = [], [], {}

    def log_message(self, *a):
        pass

    def piece(self, **delta):
        self.wfile.write(b"data: " + json.dumps({"choices": [{"index": 0, "delta": delta}]}).encode() + b"\n\n")
        self.wfile.flush()

    def fail(self, code, text, **headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name, how = body["model"], self.behave.get(body["model"], body["model"])
        self.asked.append((time.time(), name, bool(body.get("stream"))))
        if how == "full":
            return self.fail(429, '{"status":429,"title":"Too Many Requests"}')
        if how == "until":
            return self.fail(429, '{"error":"slow down"}', Retry_After="77")
        if how == "plain" and body.get("stream"):
            return self.fail(400, '{"error":"tool calls cannot be used with stream"}')
        if how == "plain":
            return self.fail(200, json.dumps({"choices": [{"message": {"content": "plain words"}}], "usage": {"prompt_tokens": 3}}))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.flush()
        try:
            if how == "silent":
                for _ in range(100):                      # until the other side has had enough
                    time.sleep(0.05)
                    self.wfile.write(b"")
                    self.wfile.flush()
                return
            if how == "queue":
                for _ in range(8):
                    self.wfile.write(b": OPENROUTER PROCESSING\n\n")
                    self.wfile.flush()
                    time.sleep(0.1)
            if isinstance(how, (int, float)):             # writes for that many seconds
                t0 = time.time()
                while time.time() - t0 < how:
                    self.piece(reasoning_content="hm ")
                    time.sleep(0.03)
            self.piece(role="assistant", reasoning_content="think", content=None)
            self.piece(tool_calls=[{"index": 0, "id": "x", "function": {"name": "shell", "arguments": ""}}])
            self.piece(tool_calls=[{"index": 0, "function": {"arguments": '{"comm'}}])
            self.piece(tool_calls=[{"index": 0, "function": {"arguments": 'and": "id"}'}},
                                   {"index": 1, "function": {"name": "note", "arguments": '{"text": "by %s"}' % name}}])
            self.wfile.write(b'data: {"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7}}\n\ndata: [DONE]\n\n')
        except OSError:
            self.closed.append(name)


class Base(unittest.TestCase):
    def setUp(self):
        Models.asked, Models.closed, Models.behave = [], [], {}
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Models)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_address[1]}/v1"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.used = []
        for p in (mock.patch.dict(providers.PROVIDERS, {"fake": {"url": self.url, "label": "fake"}}), mock.patch.object(ctfengine, "RUNS_ROOT", tmp.name),
                  mock.patch.object(providers, "key_for", lambda prov: ""), mock.patch.object(ctfagent, "PLAIN", set()),
                  mock.patch.object(providers, "record_usage", lambda *a, **k: self.used.append((a, k)))):
            p.start()
            self.addCleanup(p.stop)

    def solve(self, *names, lanes=1):
        with mock.patch.object(ctfagent, "lineup", lambda local=False: [("fake", n) for n in names]):
            s = ctfagent.Solve(ctfengine.CTFRun("m", category="crypto"), lanes=lanes)
        s.lanes = [ctfagent.Lane(s, i) for i in range(lanes)]
        for lane in s.lanes:
            lane.msgs = list(MSGS)
        self.addCleanup(s.over.set)
        return s


class OneTurn(Base):
    def test_a_turn_is_put_together_from_its_pieces(self):
        heard = []
        text, think, calls = ctfagent.ask("fake", "good", MSGS, heard=lambda: heard.append(1))
        self.assertEqual((text, think), ("", "think"))
        self.assertEqual(calls, [("shell", '{"command": "id"}'), ("note", '{"text": "by good"}')])
        self.assertEqual(heard, [1])
        self.assertEqual(self.used[0][0], ("fake", "good", 11, 7))
        self.assertTrue(self.used[0][1]["ok"])

    def test_silence_fails_soon_but_writing_for_long_does_not(self):
        t0 = time.time()
        with self.assertRaisesRegex(providers.ProviderError, "timed out"):
            ctfagent.ask("fake", "silent", MSGS, timeout=0.5)
        self.assertLess(time.time() - t0, 2)
        Models.behave["long"] = 1.5
        self.assertTrue(ctfagent.ask("fake", "long", MSGS, timeout=0.5)[2])

    def test_a_model_in_a_queue_gets_more_time(self):
        self.assertTrue(ctfagent.ask("fake", "queue", MSGS, timeout=0.4)[2])

    def test_an_answer_nobody_needs_is_hung_up_on_and_is_no_error(self):
        Models.behave["long"] = 5
        t0 = time.time()
        with self.assertRaises(providers.Stopped):
            ctfagent.ask("fake", "long", MSGS, stopped=lambda: time.time() - t0 > 0.4)
        self.assertLess(time.time() - t0, 1.5)
        self.assertTrue(self.used[0][1]["stopped"])
        for _ in range(40):
            if Models.closed:
                break
            time.sleep(0.05)
        self.assertEqual(Models.closed, ["long"])                      # the provider notices too, and stops working

    def test_a_model_that_cannot_stream_is_asked_the_plain_way_from_then_on(self):
        for _ in range(2):
            self.assertEqual(ctfagent.ask("fake", "plain", MSGS)[0], "plain words")
        self.assertEqual([stream for _, _, stream in Models.asked], [True, False, False])

    def test_full_and_told_when_are_not_the_same(self):
        with self.assertRaises(providers.RateLimited) as e:
            ctfagent.ask("fake", "full", MSGS)
        self.assertTrue(e.exception.guess)
        with self.assertRaises(providers.RateLimited) as e:
            ctfagent.ask("fake", "until", MSGS)
        self.assertEqual((e.exception.guess, e.exception.retry_after), (False, 77))


class Turns(Base):
    def by(self, got):
        return json.loads(got[2][1][1])["text"][3:]

    def test_a_small_model_helps_out_for_one_turn_and_the_strong_one_is_asked_again_soon(self):
        s = self.solve("big", "small")
        Models.behave["big"] = "full"
        self.assertEqual(self.by(s.lanes[0].turn()), "small")
        self.assertLess(s.rest[("fake", "big")] - time.time(), 9)         # not a minute: the refusal costs nothing
        Models.behave.clear()
        s.rest.clear()
        self.assertEqual(self.by(s.lanes[0].turn()), "big")

    def test_two_lanes_never_start_on_the_same_model(self):
        s = self.solve("big", "middle", "small", lanes=3)
        Models.behave.update(big=0.6, middle=0.6, small=0.6)
        got, go = [None] * 3, threading.Barrier(3)

        def run(k):
            go.wait()
            got[k] = self.by(s.lanes[k].turn())
        ts = [threading.Thread(target=run, args=(k,)) for k in range(3)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(10)
        self.assertEqual(sorted(got), ["big", "middle", "small"])

    def test_a_dead_model_is_not_tried_again_and_again(self):
        s = self.solve("dead", "small")
        Models.behave["dead"] = "silent"
        with mock.patch.object(ctfagent, "HEDGE", 0.2), mock.patch.object(ctfagent, "QUIET", 0.4), \
                mock.patch.object(ctfagent.ask, "__defaults__", (ctfagent.TOOLS, 0.4, None, None)):
            for _ in range(3):
                self.assertEqual(self.by(s.lanes[0].turn()), "small")
            time.sleep(0.5)
        self.assertTrue(s.dud(("fake", "dead")))
        self.assertGreater(s.rest[("fake", "dead")] - time.time(), 60)
        s.rest.clear()
        self.assertEqual([m[1] for m in s.lanes[0].order()], ["small", "dead"])            # awake or not, it comes last now

    def test_a_quick_answer_waits_a_moment_for_a_stronger_model_that_is_writing(self):
        s = self.solve("big", "small")
        Models.behave["big"] = 1.2
        with mock.patch.object(ctfagent, "THINK", 0.2):
            self.assertEqual(self.by(s.lanes[0].turn()), "big")
        self.assertEqual({m for _, m, _ in Models.asked}, {"big", "small"})
        Models.behave["big"] = 6
        with mock.patch.object(ctfagent, "THINK", 0.2), mock.patch.object(ctfagent, "GRACE", 0.4):
            self.assertEqual(self.by(s.lanes[0].turn()), "small")                          # but not for ever

    def test_when_one_of_those_asked_has_failed_another_takes_its_place(self):
        s = self.solve("slow", "broken", "good")
        Models.behave.update(slow="silent", broken="full")
        s.took(("fake", "broken"), 0.1)
        with mock.patch.object(ctfagent, "HEDGE", 0.3), mock.patch.object(ctfagent, "ASKED", 2):
            t0 = time.time()
            self.assertEqual(self.by(s.lanes[0].turn()), "good")
        self.assertLess(time.time() - t0, 3)

    def test_after_a_summary_another_model_begins(self):
        s = self.solve("big", "small")
        lane = s.lanes[0]
        s.task = "the task"
        self.assertEqual(self.by(lane.turn()), "big")
        lane.rethink()
        self.assertEqual(self.by(lane.turn()), "small")
        lane.msgs = list(MSGS)
        self.assertEqual(self.by(lane.turn()), "big")


if __name__ == "__main__":
    unittest.main()
