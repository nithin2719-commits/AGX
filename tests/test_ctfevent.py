"""The CTF autopilot against a stand-in CTFd: what it reads, what it hands in, and what it leaves alone."""
import http.server
import json
import os
import re
import shutil
import stat
import tempfile
import threading
import time
import unittest
from unittest import mock

import ctfengine
import ctfevent

LIST = [
    {"id": 1, "name": "Baby XOR", "category": "Crypto", "value": 50, "solves": 90, "solved_by_me": False},
    {"id": 2, "name": "Heap of Trouble", "category": "Binary Exploitation", "value": 500, "solves": 1, "solved_by_me": False},
    {"id": 3, "name": "Mate did it", "category": "Web", "value": 100, "solves": 40, "solved_by_me": True}]
MORE = {1: {"description": "<p>Decode <b>it</b> &amp; win.</p>", "files": ["/files/ab/chal.txt?token=x"], "connection_info": None, "hints": [{"id": 1, "cost": 5}]},
        2: {"description": "pwn me", "files": [], "connection_info": "nc pwn.example.org 1337", "hints": [{"content": "tcache"}]}}
RIGHT = {1: "flag{one}", 2: "flag{two}"}


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def answer(self, data, code=200, **headers):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        s = self.server
        s.seen.append((self.path, self.headers.get("Authorization")))
        if self.path.startswith("/files/"):
            return self.answer(b"cipher")
        if self.headers.get("Authorization") != "Token good":
            return self.answer({"message": "no"}, 401)
        if self.path == "/api/v1/challenges":
            return self.answer({"success": True, "data": LIST})
        if self.path == "/api/v1/challenges/9":
            return self.answer(b"", 302, Location=s.elsewhere + "/api/v1/challenges/9")
        cid = int(self.path.rsplit("/", 1)[1])
        self.answer({"success": True, "data": {**next(c for c in LIST if c["id"] == cid), **MORE[cid]}})

    def do_POST(self):
        s, b = self.server, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        s.sent.append((b["challenge_id"], b["submission"]))
        ok = RIGHT[b["challenge_id"]] == b["submission"]
        self.answer({"success": True, "data": {"status": "correct" if ok else "incorrect", "message": ""}})


class Event(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        p = mock.patch.object(ctfengine, "RUNS_ROOT", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        self.srv = self.serve()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        self.site = ctfevent.CTFd(self.url + "/challenges#x", "good")
        self.said, self.asked = [], []

    def serve(self):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        srv.seen, srv.sent, srv.elsewhere = [], [], ""
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv

    def pilot(self, answers, **kw):
        """A pilot whose solver gives these answers per challenge, one after the other, then nothing."""
        import ctfagent

        def solve(run, opts):
            ctfagent.remember(run, **opts)
            self.asked.append(run)
            left = answers.get(run.bb.name, [])
            flag = left.pop(0) if left else ""
            if not flag and not any(answers.values()):
                p.over.set()                              # nothing more to come: end the test
            return run.finish(flag or None)
        p = ctfevent.Autopilot(self.site, say=self.said.append, start=solve, **kw)
        return p

    def test_an_event_from_start_to_end(self):
        p = self.pilot({"Baby XOR": ["flag{one}"], "Heap of Trouble": ["flag{two}"]}, submit=True)
        p.go()
        self.assertEqual(self.srv.sent, [(1, "flag{one}"), (2, "flag{two}")])           # the easiest first, the mate's not at all
        self.assertEqual(p.summary(), "3 of 3 solved")
        one, two = self.asked
        self.assertIn("Decode it & win.", one.description)
        self.assertEqual([os.path.basename(f) for f in one._files], ["chal.txt"])
        self.assertEqual((one.bb.category, two.bb.category, two.target), ("crypto", "pwn", "pwn.example.org:1337"))
        self.assertIn("tcache", two.description)
        self.assertEqual(ctfevent.load(self.site.host)["challenges"]["1"]["status"], "solved")

    def test_nothing_is_handed_in_unless_allowed(self):
        p = self.pilot({"Baby XOR": ["flag{one}"], "Heap of Trouble": ["flag{two}"]})
        p.go()
        self.assertEqual(self.srv.sent, [])
        self.assertIn("2 flags for you to hand in", p.summary())

    def test_a_wrong_flag_goes_back_to_the_solver_and_three_end_it(self):
        p = self.pilot({"Baby XOR": ["flag{a}", "flag{b}", "flag{c}", "flag{one}"]}, submit=True, only=["baby xor"])
        p.go()
        self.assertEqual([f for _, f in self.srv.sent], ["flag{a}", "flag{b}", "flag{c}"])
        self.assertEqual(p.state["challenges"]["1"]["status"], "yours")
        self.assertIn("flag{b}", self.asked[2].bb.wrong)
        self.assertEqual(len({r.id for r in self.asked}), 1)                             # the same run all along

    def test_what_is_not_solved_comes_again_later_with_more_time(self):
        p = self.pilot({"Heap of Trouble": ["", "flag{two}"], "Baby XOR": [""]}, submit=True)
        limits, real = [], p.limit
        p.limit = lambda c: limits.append((c["name"], real(c))) or real(c)
        p.go()
        self.assertEqual(limits[:4], [("Baby XOR", 600), ("Heap of Trouble", 600), ("Baby XOR", 1200), ("Heap of Trouble", 1200)])
        self.assertEqual(p.state["challenges"]["2"]["status"], "solved")

    def test_it_stops_at_the_hour(self):
        p = ctfevent.Autopilot(self.site, say=self.said.append, start=lambda run, opts: run._stop_ev.wait(20) and {})
        t0 = time.time()
        p.go(until=t0 + 1.5)
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(ctfevent.until("90m", 1000), 1000 + 5400)
        now = time.mktime((2026, 12, 31, 23, 30, 0, 0, 0, -1))
        self.assertEqual(time.localtime(ctfevent.until("07:00", now))[:5], (2027, 1, 1, 7, 0))
        self.assertRaises(ctfevent.EventError, ctfevent.until, "soon")

    def test_the_token_stays_with_the_event(self):
        other = self.serve()
        self.srv.elsewhere = f"http://127.0.0.1:{other.server_port}"
        with self.assertRaises(ctfevent.EventError):
            self.site.challenge(9)
        self.assertEqual([a for _, a in other.seen], [None])
        self.site.download(f"{self.srv.elsewhere}/files/x", self.tmp)
        self.assertIsNone(other.seen[-1][1])
        ctfevent.token("ctf.example.org", "secret")
        path = os.path.join(ctfevent.folder("ctf.example.org"), "token")
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(ctfevent.token("ctf.example.org"), "secret")

    def test_a_file_name_cannot_leave_the_folder(self):
        for name in ("/files/..%2f..%2fevil", "/files/a/..", "/files/%2e%2e"):
            got = self.site.download(name, self.tmp)
            self.assertEqual(os.path.dirname(got), self.tmp)
            self.assertFalse(re.search(r"/\.\.?$", got))
        self.assertRaises(ctfevent.EventError, self.site.download, "file:///etc/passwd", self.tmp)

    def test_problems_are_said_in_plain_words(self):
        with self.assertRaisesRegex(ctfevent.EventError, "does not accept this token"):
            ctfevent.CTFd(self.url, "bad").challenges()
        with self.assertRaisesRegex(ctfevent.EventError, "address of the event"):
            ctfevent.CTFd("ftp://x", "t")

    def test_addresses_in_a_description(self):
        for text, want in (("nc a.b.org 31337", "a.b.org:31337"), ("ncat --ssl x.org 443", "x.org:443"), ("see http://h.org:81/a.", "http://h.org:81/a"),
                           ("host.example.com:9001 now", "host.example.com:9001"), ("nothing at 12:30", "")):
            self.assertEqual(ctfevent.target_of(text), want)
        self.assertEqual(ctfevent.plain('<a href="http://x.org/a">here</a><br>x &lt; 3'), "here (http://x.org/a)\nx < 3")


if __name__ == "__main__":
    unittest.main()
