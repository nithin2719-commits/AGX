"""Attacks a web page, another website or a stranger on the network could try on the dashboard, sent as raw requests to
one that is running, and files made to exhaust the computer that opens them."""
import gzip
import http.client
import io
import json
import os
import re
import resource
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import ctfengine
import fileanalyze
from tests.webharness import free_port

REMOTE = "box.tail1234.ts.net"
ACTION = {"action": "no_such_action"}


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="agx-attack-")
        cls.addClassCleanup(cls.tmp.cleanup)
        home, state = os.path.join(cls.tmp.name, "home"), os.path.join(cls.tmp.name, "state")
        os.makedirs(home), os.makedirs(state)
        cls.state, cls.port = state, free_port()
        env = dict(os.environ, HOME=home, AGX_STATE_DIR=state, AGX_PORT=str(cls.port), AGX_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
        cls.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "src", "dashboard.py")], cwd=ROOT, env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.addClassCleanup(cls.proc.wait)
        cls.addClassCleanup(cls.proc.terminate)
        for _ in range(120):
            try:
                if cls.ask("GET", "/api/health")[0] == 200:
                    break
            except OSError:
                time.sleep(0.25)
        else:
            raise RuntimeError("the test dashboard did not start")
        cls.token = re.search(r'name="agx-token" content="([^"]+)"', cls.ask("GET", "/")[2]).group(1)

    @classmethod
    def ask(cls, method, path, headers=(), body=None):
        c = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=20)
        try:
            c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            headers = dict({"Host": f"127.0.0.1:{cls.port}"}, **dict(headers))
            raw = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else b""
            if method == "POST":
                headers.setdefault("Content-Type", "application/json")
                headers.setdefault("Content-Length", str(len(raw)))
            for k, v in headers.items():
                c.putheader(k, v)
            c.endheaders(raw or None)
            r = c.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def post(self, headers=(), body=ACTION, path="/action"):
        return self.ask("POST", path, headers, body)[0]

    def test_the_real_page_is_let_in(self):
        """Without this, a dashboard that refuses everything would pass the rest."""
        self.assertNotIn(self.post({"X-AGX-Token": self.token, "Origin": f"http://127.0.0.1:{self.port}"}), (401, 403, 413, 415))

    def test_another_website_cannot_act(self):
        for headers in ({}, {"X-AGX-Token": ""}, {"X-AGX-Token": "x" * len(self.token)}, {"Authorization": "Bearer nope"},
                        {"X-AGX-Token": self.token, "Origin": "https://evil.example"},
                        {"X-AGX-Token": self.token, "Origin": "null"},
                        {"X-AGX-Token": self.token, "Origin": "http://127.0.0.1.evil.example"},
                        {"X-AGX-Token": self.token, "Origin": "http://127.0.0.1@evil.example"}):
            self.assertIn(self.post(headers), (401, 403), headers)

    def test_a_form_on_another_website_cannot_act(self):
        for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x"):
            self.assertEqual(self.post({"X-AGX-Token": self.token, "Content-Type": kind}), 415, kind)
        for path in ("/", "/api"):
            self.assertNotIn("access-control-allow-origin", self.ask("GET", path, {"Origin": "https://evil.example"})[1])

    def test_a_name_pointed_at_this_computer_gets_nothing(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1.evil.example", "localhost.evil.example", "",
                     "evil@127.0.0.1", "127.0.0.1@evil.example", REMOTE):
            for path in ("/", "/api", "/api/os"):
                status, _, text = self.ask("GET", path, {"Host": host})
                self.assertEqual(status, 403, (host, path))
                self.assertNotIn(self.token, text)

    def test_the_page_cannot_be_put_in_a_frame(self):
        head = self.ask("GET", "/")[1]
        self.assertTrue(head.get("x-frame-options", "").upper() in ("DENY", "SAMEORIGIN")
                        or "frame-ancestors" in head.get("content-security-policy", ""), head)

    def test_someone_on_the_network_has_to_sign_in(self):
        self.assertEqual(self.ask("GET", "/", {"Host": REMOTE})[0], 403)          # remote access is off
        path = os.path.join(self.state, "tailnet-host")
        with open(path, "w") as fh:
            fh.write(REMOTE + "\n")
        self.addCleanup(os.remove, path)
        for headers in ({"Host": REMOTE}, {"X-Forwarded-Host": REMOTE}, {"X-Forwarded-For": "100.64.0.9"},
                        {"Host": REMOTE, "Cookie": "agx_session=guess"}, {"Host": REMOTE, "Tailscale-User-Login": "me@example.com"}):
            for p in ("/", "/api", "/api/hud", "/graph?p=x"):
                status, head, text = self.ask("GET", p, headers)
                self.assertEqual((status, head.get("location")), (303, "/login"), (headers, p))
                self.assertNotIn(self.token, text)
            self.assertEqual(self.post(headers), 401)
        self.assertNotIn(self.token, self.ask("GET", "/login", {"Host": REMOTE})[2])

    def test_paths_do_not_lead_out(self):
        with open(os.path.join(self.state, "secret.txt"), "w") as fh:
            fh.write("CANARY-91")
        for p in ("/../secret.txt", "/%2e%2e/secret.txt", "/fonts/../../secret.txt", "/fonts/%2e%2e%2fsecret.txt",
                  "//etc/passwd", "/..%5csecret.txt", "/graph?p=../../..", "/graph?p=/etc", "/api/ctf/report?id=../secret.txt",
                  "/api/ctf/report?id=/etc/passwd", "/api/ctf/report?id=..%2f..%2fsecret", "/app.js/../../secret.txt"):
            text = self.ask("GET", p)[2]
            self.assertNotIn("CANARY-91", text, p)
            self.assertNotIn("root:x:0", text, p)

    def test_sizes_are_checked_before_anything_is_read(self):
        ok = {"X-AGX-Token": self.token}
        self.assertEqual(self.post(dict(ok, **{"Content-Length": str(10**12)}), b"{}"), 413)
        self.assertEqual(self.post(dict(ok, **{"Content-Length": "-1"}), b"{}"), 413)
        self.assertEqual(self.post(dict(ok, **{"Content-Length": "abc"}), b"{}"), 413)
        self.assertEqual(self.post(ok, b"[1, 2]"), 400)
        self.assertEqual(self.post(ok, b"[" * 100_000), 400)
        self.assertEqual(self.ask("GET", "/api/health")[0], 200)


class Bombs(unittest.TestCase):
    """Small files that unpack to a great deal."""

    def grown(self, f):
        before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        t = time.time()
        f()
        self.assertLess(time.time() - t, 10)
        self.assertLess((resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) / 1024, 250)

    def test_office_files(self):
        for ext, member in (("docx", "word/document.xml"), ("xlsx", "xl/sharedStrings.xml"), ("xlsx", "xl/worksheets/sheet1.xml"),
                            ("pptx", "ppt/slides/slide1.xml"), ("odt", "content.xml")):
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z, z.open(member, "w") as fh:
                fh.write(b"<a>")
                for _ in range(400):
                    fh.write(b" " * 2**20)
                fh.write(b"</a>")
            with mock.patch.dict(os.environ, {"AGX_DISABLE_DOCLING": "1"}):
                self.grown(lambda: self.assertRaisesRegex(ValueError, "unpacks to more than", fileanalyze.analyze_bytes, b.getvalue(), "x." + ext))

    def test_layers_of_gzip(self):
        data = gzip.compress(b"\0" * (200 * 2**20), 9)
        self.assertLess(len(data), 262144)
        self.grown(lambda: ctfengine.auto_peel(data))
        self.assertTrue(any("gzip" in f["chain"] for f in ctfengine.auto_peel(gzip.compress(b"the words inside it"))))

    def test_xml_that_defines_itself_over_and_over(self):
        xml = '<!DOCTYPE a [<!ENTITY x0 "lol">' + "".join(f'<!ENTITY x{i} "{f"&x{i-1};" * 10}">' for i in range(1, 10)) + "]><a>&x9;</a>"
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr("content.xml", xml)

        def read():
            try:
                fileanalyze.analyze_bytes(b.getvalue(), "x.odt")
            except Exception:
                pass
        self.grown(read)


if __name__ == "__main__":
    unittest.main()
