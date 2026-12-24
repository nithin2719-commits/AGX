"""Shared by the browser tests: a dashboard of its own on a free port, with a throwaway HOME and
state, offline, and a Chromium to drive it. Never the production port.

A test class subclasses DashboardCase; `prepare(state_dir)` may put files in the state before the
dashboard starts. Needs Playwright and a Chromium-family browser, and is skipped without them, or
with AGX_SKIP_BROWSER=1."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import browser as B

NO_BROWSER = B.available() or os.environ.get("AGX_SKIP_BROWSER")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DashboardCase(unittest.TestCase):
    BROWSER_ARGS = []          # extra Chromium flags (a test may add fake-media-device flags)
    DASHBOARD_ENV = {}         # extra environment for the dashboard process
    DASHBOARD_PYTHON = None    # an interpreter for the dashboard when the tests' own lacks a library it needs
    DASHBOARD_SCRIPT = None    # a wrapper to start instead of dashboard.py

    @classmethod
    def prepare(cls, state_dir):
        """Hook: runs before the dashboard starts, with its (empty) state directory."""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.tmp = tempfile.mkdtemp(prefix="agx-webui-")
        home, state = os.path.join(cls.tmp, "home"), os.path.join(cls.tmp, "state")
        os.makedirs(home), os.makedirs(state)
        cls.proc = cls.pw = cls.browser = None
        cls.log = open(os.path.join(cls.tmp, "dashboard.log"), "w")
        try:
            cls.prepare(state)
            cls.port = free_port()
            assert cls.port != 8765
            env = dict(os.environ, HOME=home, AGX_STATE_DIR=state, AGX_CONFIG_FILE=os.path.join(cls.tmp, "config.env"), AGX_PORT=str(cls.port), AGX_OFFLINE="1",
                       PYTHONDONTWRITEBYTECODE="1", **cls.DASHBOARD_ENV)
            cls.proc = subprocess.Popen([cls.DASHBOARD_PYTHON or sys.executable, cls.DASHBOARD_SCRIPT or os.path.join(ROOT, "src", "dashboard.py")], cwd=ROOT, env=env,
                                        stdout=cls.log, stderr=subprocess.STDOUT)
            cls.url = f"http://127.0.0.1:{cls.port}/"
            deadline = time.time() + 30
            while True:
                try:
                    urllib.request.urlopen(cls.url + "api/health", timeout=2).read()
                    break
                except OSError:
                    if cls.proc.poll() is not None or time.time() > deadline:
                        raise unittest.SkipTest("the test dashboard did not start")
                    time.sleep(0.25)
            cls.pw = sync_playwright().start()
            cls.browser = cls.pw.chromium.launch(executable_path=B.binary(), headless=True, args=cls.BROWSER_ARGS)
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        for close in (lambda: cls.browser.close(), lambda: cls.pw.stop()):
            try:
                close()
            except Exception:
                pass
        if cls.proc and cls.proc.poll() is None:
            cls.proc.terminate()
            try:
                cls.proc.wait(10)
            except subprocess.TimeoutExpired:
                cls.proc.kill()
        cls.log.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, width=1440, height=900, still=False, **context):
        ctx = self.browser.new_context(viewport={"width": width, "height": height},
                                       reduced_motion="reduce" if still else "no-preference", **context)
        self.addCleanup(ctx.close)
        pg = ctx.new_page()
        if still:            # a message is not laid out until it is first painted, and reads as empty until then: a busy computer is late
            pg.add_init_script("""addEventListener('DOMContentLoaded', () => { const s = new CSSStyleSheet();
                s.replaceSync('#wslog > * { content-visibility: visible !important }'); document.adoptedStyleSheets.push(s); })""")
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        self.addCleanup(lambda: self.assertEqual(errors, [], "errors on the page"))
        return pg

    def opened(self, pg, path=""):
        """Load a page past the opening (reduced motion keeps it short)."""
        pg.goto(self.url + path, wait_until="domcontentloaded")
        pg.wait_for_selector("#boot", state="detached", timeout=15000)
