"""Tests for browser.py and the browser tool: which sites only get read, how
elements are described, the approval rules in agent.browse, the web chat's
Yes / Always / No, and - when Playwright and Chromium are installed - a real
run against a page served from this test."""
import http.server
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import browser as B
import workspace


class Graded(unittest.TestCase):
    def test_tests_and_quizzes(self):
        for url in ("https://docs.google.com/forms/d/e/1FAIpQ/viewform", "https://forms.gle/abc",
                    "https://forms.office.com/r/xyz", "https://moodle.college.edu/mod/quiz/attempt.php?id=4",
                    "https://college.instructure.com/courses/1/quizzes/7", "https://quizizz.com/join",
                    "https://www.hackerrank.com/test/abc/questions"):
            self.assertTrue(B.graded(url), url)

    def test_ordinary_sites(self):
        for url in ("https://docs.google.com/document/d/1/edit", "https://github.com/trending",
                    "https://en.wikipedia.org/wiki/Quiz", "https://www.hackerrank.com/domains/python", "", "not a url"):
            self.assertFalse(B.graded(url), url)

    def test_site(self):
        self.assertEqual(B.site("https://www.github.com/x"), "github.com")
        self.assertEqual(B.site("https://en.wikipedia.org"), "en.wikipedia.org")


class OffLimits(unittest.TestCase):
    def test_local_network_and_dashboard(self):
        with mock.patch.dict(os.environ, {"AGX_BROWSER_LOCAL": "0", "AGX_PORT": "8765"}):
            for url in ("http://127.0.0.1:3000/", "http://localhost/", "http://192.168.1.1/admin", "http://10.0.0.5:8080",
                        "http://100.101.102.103/", "http://[::1]:5000/"):
                self.assertIn("network", B.off_limits(url), url)
            self.assertIn("dashboard", B.off_limits("http://127.0.0.1:8765/"))
        with mock.patch.dict(os.environ, {"AGX_BROWSER_LOCAL": "1", "AGX_PORT": "8765"}):
            self.assertEqual(B.off_limits("http://127.0.0.1:3000/"), "")
            self.assertIn("dashboard", B.off_limits("http://localhost:8765/#/"))      # never, even then
        self.assertEqual(B.off_limits("about:blank"), "")

    def test_public_sites(self):
        with mock.patch.object(B.socket, "getaddrinfo", lambda h, p: [(0, 0, 0, "", ("140.82.121.4", 0))]):
            self.assertEqual(B.off_limits("https://github.com/trending"), "")


class Words(unittest.TestCase):
    def test_line(self):
        self.assertEqual(B._line({"ref": 4, "k": "link", "name": "Pricing", "href": "/pricing"}),
                         '[4] link "Pricing" -> /pricing')
        self.assertEqual(B._line({"ref": 7, "k": "search", "name": "Search", "input": True, "value": ""}),
                         '[7] search "Search" (empty)')
        self.assertEqual(B._line({"ref": 9, "k": "checkbox", "name": "Remember me", "on": True, "off": True}),
                         '[9] checkbox "Remember me" (on) ·')
        self.assertIn("[India | Nepal]", B._line({"ref": 2, "k": "select", "name": "Country", "value": "India",
                                                  "options": ["India", "Nepal"]}))

    def test_element_in_words(self):
        w = mock.Mock(refs={3: {"ref": 3, "k": "button", "name": "Sign in"}, 5: {"ref": 5, "k": "clickable", "name": ""}})
        with mock.patch.object(B, "W", w):
            self.assertEqual(B.element(3), "the button “Sign in”")
            self.assertEqual(B.element("[5]"), "the item")
            self.assertEqual(B.element(99), "")
            self.assertEqual(B.element("x"), "")

    def test_url_rules(self):
        self.assertEqual(B._url("github.com"), "https://github.com")
        for bad in ("javascript:alert(1)", "file:///etc/passwd", "data:text/html,hi", ""):
            with self.assertRaises(B.BrowserError):
                B._url(bad)

    def test_unknown_action(self):
        self.assertIn("unknown browser action", B.act("fly")["error"])

    def test_describe(self):
        self.assertEqual(B.describe({"action": "click"}, {"note": "clicked the button “Go”", "url": "https://www.x.org/a"}),
                         "clicked the button “Go” on x.org")
        self.assertIn("browser open:", B.describe({"action": "open"}, {"error": "timeout"}))


class BrowseTool(unittest.TestCase):
    """agent.browse: reading needs no OK; acting asks, per site."""

    def setUp(self):
        mock.patch.object(B, "available", lambda: "").start()
        mock.patch.object(B, "current_url", lambda: "https://github.com/trending").start()
        mock.patch.object(B, "element", lambda ref: "the button “Language: Any”").start()
        self.acts = []
        mock.patch.object(B, "act", lambda **kw: self.acts.append(kw) or {"url": "https://github.com", "title": "t"}).start()

    def tearDown(self):
        mock.patch.stopall()

    def test_reading_needs_no_approval(self):
        r = agent.browse({"action": "open", "url": "github.com"}, approve=None)
        self.assertNotIn("error", r)
        self.assertEqual(self.acts[0]["url"], "github.com")

    def test_clicking_asks_with_site_and_element(self):
        seen = []
        agent.browse({"action": "click", "ref": 21}, approve=lambda k, a: seen.append((k, a)) or True)
        self.assertEqual(seen[0][0], "browser")
        self.assertEqual(seen[0][1]["site"], "github.com")
        self.assertEqual(seen[0][1]["element"], "the button “Language: Any”")
        self.assertEqual(self.acts[0]["ref"], 21)

    def test_no_means_no(self):
        r = agent.browse({"action": "type", "ref": 2, "text": "hi"}, approve=lambda k, a: False)
        self.assertIn("did not allow", r["error"])
        self.assertEqual(self.acts, [])

    def test_without_anyone_to_ask(self):
        r = agent.browse({"action": "click", "ref": 2}, approve=None)
        self.assertIn("only read", r["error"])

    def test_graded_pages_are_left_to_the_browser_guard(self):
        with mock.patch.object(B, "current_url", lambda: "https://forms.gle/x"):
            asked = []
            agent.browse({"action": "click", "ref": 1}, approve=lambda k, a: asked.append(1) or True)
        self.assertEqual(asked, [])            # nobody is asked: browser.act itself refuses there

    def test_routines_ask_the_phone_before_acting(self):
        import routines, tgbot
        rec = {"name": "prices"}
        ask = mock.Mock(side_effect=["n", "a"])
        with mock.patch.object(tgbot, "ask_owner", ask):
            a = routines.approver(rec)
            self.assertFalse(a("run_command", {"command": "ls"}))
            self.assertTrue(a("write_file", {"path": "x"}))
            self.assertFalse(a("browser", {"action": "click", "site": "shop.example"}))
            self.assertTrue(a("browser", {"action": "click", "site": "shop.example"}))
            self.assertTrue(a("browser", {"action": "type", "site": "shop.example"}))   # "Always": not asked again
        self.assertEqual(ask.call_count, 2)
        self.assertIn("prices", ask.call_args[0][0])

    def test_nobody_to_ask_means_no(self):
        import routines, tgbot
        with mock.patch.object(tgbot, "token", lambda: ""):
            self.assertFalse(routines.approver({"name": "r"})("browser", {"action": "click", "site": "x.org"}))

    def test_tool_is_offered_only_when_it_can_run(self):
        names = [t["function"]["name"] for t in [agent.TOOLS["browser"]]]
        self.assertEqual(names, ["browser"])
        self.assertIn("browser", agent.PLAN_TOOLS)
        self.assertNotIn("browser", agent.HELPER_TOOLS)


class WebAsks(unittest.TestCase):
    """The web chat runs the assistant on a thread so a browser step can wait
    for the page's Yes / Always / No."""

    def fake_run(self, answers):
        def run(convo, tools=None, project=None, approve=None, max_steps=8, **kw):
            yield "model", "nvidia/x"
            for _ in range(2):
                ok = approve("browser", {"action": "click", "site": "github.com", "element": "the button “Go”"})
                answers.append(ok)
            yield "delta", "done"
            yield "done", ""
        return run

    def test_ask_answer_always(self):
        answers = []
        with mock.patch.object(agent, "run", self.fake_run(answers)):
            out = []
            for piece in workspace._run_with_asks([], ("browser",), None, []):
                out.append(piece)
                if "ask" in piece:
                    self.assertIn("github.com", piece["ask"]["question"])
                    self.assertEqual(workspace.answer({"aid": piece["ask"]["aid"], "answer": "a"}), {"ok": True})
        self.assertEqual(answers, [True, True])            # "Always": the second click was not asked about
        self.assertEqual(sum("ask" in p for p in out), 1)
        self.assertEqual([p["asked"]["answer"] for p in out if "asked" in p], ["a"])
        self.assertEqual(out[-1], {"done": True})

    def test_sites_from_earlier_turns(self):
        answers = []
        with mock.patch.object(agent, "run", self.fake_run(answers)):
            out = list(workspace._run_with_asks([], ("browser",), None, ["github.com"]))
        self.assertFalse(any("ask" in p for p in out))
        self.assertEqual(answers, [True, True])

    def test_page_going_away_says_no(self):
        answers = []
        with mock.patch.object(agent, "run", self.fake_run(answers)):
            g = workspace._run_with_asks([], ("browser",), None, [])
            for piece in g:
                if "ask" in piece:
                    break
            g.close()                                     # the browser tab closed mid-question
        deadline = time.time() + 3
        while len(answers) < 2 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(answers[:1], [False])

    def test_expired_answer(self):
        self.assertFalse(workspace.answer({"aid": "nope", "answer": "y"})["ok"])

    def test_ext_long_poll_wakes_immediately(self):
        saved_seen = B._EXT_SEEN
        try:
            self.assertEqual(B.ext_next(), {"idle": True})
            got = []
            t = threading.Thread(target=lambda: got.append(B.ext_next(wait=2.0)), daemon=True)
            t.start()
            deadline = time.time() + 1.0
            while B._EXT_POLLERS == 0 and time.time() < deadline:
                time.sleep(0.01)
            self.assertTrue(B.ext_connected())
            with B._EXT_COND:
                B._EXT_QUEUE.put({"id": "c1", "action": "tabs"})
                B._EXT_COND.notify_all()
            t.join(timeout=1.0)
            self.assertEqual(got, [{"id": "c1", "action": "tabs"}])
        finally:
            B._EXT_SEEN = saved_seen


PAGE = """<!doctype html><html><head><title>AGX test shop</title></head><body>
<main><h1>Test shop</h1><p>Everything here is made up for a test.</p>
<form action="/search"><input name="q" placeholder="Search the shop"><button>Search</button></form>
<label><input type="checkbox" id="news"> Send me news</label>
<select id="size" aria-label="Size"><option>Small</option><option>Large</option></select>
<a href="/second">Second page</a>
<input type="password" aria-label="Password">
<div style="height:3000px"></div><p id="end">The end of the page</p></main></body></html>"""


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = PAGE if not self.path.startswith("/second") and not self.path.startswith("/search") else (
            "<title>Second</title><main><p>" + ("You searched for " + self.path.split("q=")[-1]
                                                if "q=" in self.path else "The second page") + "</p></main>")
        b = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


@unittest.skipIf(B.available() or os.environ.get("AGX_SKIP_BROWSER"), "needs Playwright and Chromium")
class RealBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.patches = [mock.patch.dict(os.environ, {"AGX_BROWSER_LOCAL": "1"}), mock.patch.object(B, "HOME", cls.tmp), mock.patch.object(B, "PROFILE", os.path.join(cls.tmp, "p")),
                       mock.patch.object(B, "RUN", os.path.join(cls.tmp, "run.json")),
                       mock.patch.object(B, "SHOTS", os.path.join(cls.tmp, "shots")), mock.patch.object(B, "W", None)]
        for p in cls.patches:
            p.start()
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"

    @classmethod
    def tearDownClass(cls):
        B.close()
        for p in cls.patches:
            p.stop()
        cls.srv.shutdown()
        cls.srv.server_close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_a_browser_that_will_not_start_is_skipped(self):
        B.close()
        stub = os.path.join(self.tmp, "chromium-stub")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\necho 'Command chromium requires the snap' >&2\nexit 1\n")
        os.chmod(stub, 0o755)
        real = [b for b in B.binaries() if b != stub]
        with mock.patch.object(B, "binaries", lambda: [stub] + real):
            v = B.act("open", url=self.url)
        self.assertNotIn("error", v, v)
        with mock.patch.object(B, "binaries", lambda: [stub]):
            B.close()
            self.assertIn("no browser would start (chromium-stub)", B.act("open", url=self.url)["error"])
        B.close()

    def ref(self, view, text):
        line = next(l for l in view["elements"].splitlines() if text in l)
        return int(line.split("]")[0][1:])

    def test_a_visit(self):
        v = B.act("open", url=self.url)
        self.assertNotIn("error", v, v)
        self.assertEqual(v["title"], "AGX test shop")
        self.assertIn("Everything here is made up", v["text"])
        self.assertIn('textbox "Search the shop" (empty)', v["elements"])
        v = B.act("check", ref=self.ref(v, "Send me news"))
        self.assertIn('"Send me news" (on)', v["elements"])
        v = B.act("select", ref=self.ref(v, "Size"), option="Large")
        self.assertIn("= Large", v["elements"])
        r = B.act("type", ref=self.ref(v, "Password"), text="hunter2")
        self.assertIn("does not type passwords", r["error"])
        v = B.act("type", ref=self.ref(v, "Search the shop"), text="socks", submit=True)
        self.assertIn("You searched for socks", v["text"])
        v = B.act("back")
        self.assertEqual(v["title"], "AGX test shop")
        v = B.act("scroll", direction="bottom")
        self.assertIn("scrolled", v["note"])
        f = B.act("find", text="end of the page")
        self.assertEqual(f["count"], 1)
        s = B.act("screenshot")
        self.assertTrue(os.path.getsize(s["screenshot"]) > 1000)
        self.assertTrue(s["media"].startswith("/media/"))
        v = B.act("open", url=self.url + "second", new_tab=True)
        self.assertEqual(B.act("tabs")["tabs"][-1]["title"], "Second")
        self.assertIn("/2", v["tab"])
        self.assertIn("no element", B.act("click", ref=999)["error"])
        with mock.patch.dict(os.environ, {"AGX_BROWSER_LOCAL": "0"}):
            self.assertIn("network", B.act("open", url=self.url)["error"])
            self.assertIn("does not read", B.act("read")["error"])     # the tab already there is not read either


if __name__ == "__main__":
    unittest.main()
