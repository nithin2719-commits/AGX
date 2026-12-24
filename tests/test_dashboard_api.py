"""Offline tests for the dashboard's /api pieces that must stay fast: the page
polls /api every few seconds, so nothing on that path may wait on a slow CLI."""
import http.client
import http.server
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import dashboard


class ModelList(unittest.TestCase):
    """`agy models` takes seconds. Once a list is known it is served at once,
    and a stale one is refreshed on a thread instead of in the request."""

    def setUp(self):
        self.saved = dict(dashboard._MODEL_CACHE)

    def tearDown(self):
        dashboard._MODEL_CACHE.clear()
        dashboard._MODEL_CACHE.update(self.saved)

    def test_stale_list_is_served_and_refreshed_in_the_background(self):
        old = {"claude": [], "agy": [{"id": "old"}]}
        dashboard._MODEL_CACHE.update({"t": time.time() - 3600, "v": old, "busy": False})
        started = []
        with mock.patch.object(dashboard.threading, "Thread",
                               side_effect=lambda target, daemon: mock.Mock(start=lambda: started.append(target))):
            self.assertIs(dashboard.discover_models(), old)
            self.assertIs(dashboard.discover_models(), old)          # a refresh already running: not a second one
        self.assertEqual(started, [dashboard._find_models])

    def test_fresh_list_starts_nothing(self):
        cur = {"claude": [], "agy": []}
        dashboard._MODEL_CACHE.update({"t": time.time(), "v": cur, "busy": False})
        with mock.patch.object(dashboard.threading, "Thread", side_effect=AssertionError("must not refresh")):
            self.assertIs(dashboard.discover_models(), cur)

    def test_first_call_finds_the_list(self):
        dashboard._MODEL_CACHE.update({"t": 0, "v": None, "busy": False})
        with mock.patch.object(dashboard.subprocess, "run",
                               return_value=mock.Mock(stdout="gemini-x-high\tGemini X (High)\n")):
            v = dashboard.discover_models()
        self.assertEqual([m["id"] for m in v["agy"]], ["gemini-x-high"])
        self.assertTrue(v["claude"])


class PageFiles(unittest.TestCase):
    """The page's own files go out whole: read() cuts at 200k by default, and a
    cut app.js is a syntax error that leaves the opening on screen for good."""
    def test_app_files_are_served_in_full(self):
        for name in ("app.js", "app.css", "index.html"):
            path = os.path.join(dashboard.WEB, name)
            with open(path, encoding="utf-8") as f:
                whole = f.read()
            self.assertLess(len(whole), dashboard.WEB_MAX, name)
            self.assertEqual(dashboard.read(path, dashboard.WEB_MAX), whole, name)
        with open(os.path.join(dashboard.WEB, "index.html"), encoding="utf-8") as f:
            self.assertIn("__AGX_TOKEN__", f.read())
        self.assertNotIn("__AGX_TOKEN__", dashboard.index_page())


class Headers(unittest.TestCase):
    """Every answer, whatever it is, says that no other site may show AGX inside its page: an invisible frame could steer your
    clicks onto a button here."""
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_pages_files_answers_and_refusals_cannot_be_framed(self):
        for method, path, body in (("GET", "/", None), ("GET", "/app.js", None), ("GET", "/api/health", None), ("GET", "/login", None), ("GET", "/nothing-here", None),
                                   ("GET", "/office", None), ("POST", "/api/act", b"not json")):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=20)
            c.request(method, path, body)
            r = c.getresponse()
            r.read()
            with self.subTest(path=path, status=r.status):
                self.assertEqual((r.getheader("X-Frame-Options"), r.getheader("Content-Security-Policy"), r.getheader("X-Content-Type-Options")),
                                 ("SAMEORIGIN", "frame-ancestors 'self'", "nosniff"))
                self.assertEqual(len(r.headers.get_all("X-Frame-Options")), 1)
            c.close()


if __name__ == "__main__":
    unittest.main()
