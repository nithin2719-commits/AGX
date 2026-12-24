"""The extension that lets AGX work in the user's own Chrome, for real: a Chromium of its own (hidden, its own profile) with the
extension loaded, an AGX behind it, and pages like a mail program's."""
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
import browser as B  # noqa: E402

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

CHROMIUM = next((p for p in ("/usr/bin/chromium", "/usr/bin/chromium-browser") if os.path.exists(p)), None) or shutil.which("chromium")

MAIL = """<!doctype html><title>Inbox - Mail</title><style>.row{padding:4px}</style>
<body><h1>Inbox</h1><button id=new onclick="compose()">Compose</button><div id=rows></div><div id=said role=alert></div>
<script>
for (let i = 1; i <= 90; i++) rows.insertAdjacentHTML('beforeend', `<div class=row><input type=checkbox aria-label="Select ${i}"><button aria-label="Star ${i}">*</button><button aria-label="Archive ${i}">a</button><a href="#m${i}">Mail number ${i}</a></div>`);
function compose() {
  document.body.insertAdjacentHTML('beforeend', `<div role=dialog aria-label="New Message" id=dlg style="position:fixed;right:10px;bottom:0;width:420px;background:#fff;border:1px solid">
    <div id=towrap tabindex=0 onclick="to.focus()">To <span id=chips></span><input id=to aria-label="To recipients"></div>
    <input id=su name=subjectbox placeholder=Subject><div id=body role=textbox contenteditable=true aria-label="Message Body" style="min-height:60px"></div>
    <div role=button tabindex=0 aria-label="Send" id=send>Send</div></div>`);
  to.addEventListener('keydown', e => { if (e.key === 'Enter' && to.value) { chips.textContent += to.value + ' '; to.value = ''; e.preventDefault(); } });
  send.addEventListener('mouseup', e => {
    if (!e.isTrusted) return;
    fetch('/sent', {method: 'POST', body: JSON.stringify({to: (chips.textContent + to.value).trim(), su: su.value, body: body.innerText})});
    dlg.remove(); said.textContent = 'Message sent';
  });
  // the page rearranges itself all the time, as a mail program does
  rows.insertAdjacentHTML('afterbegin', '<div class=row><button>Undo</button><a href="#x">A new mail came in</a></div>');
}
</script>"""

PAGES = {
    "/mail": MAIL,
    "/form": """<!doctype html><title>Search</title><form action=/found><input name=q aria-label=Query value="old words"></form>
        <x-box></x-box><script>customElements.define('x-box', class extends HTMLElement{connectedCallback(){const r=this.attachShadow({mode:'open'});
        r.innerHTML='<button>Inside a component</button>';r.querySelector('button').onclick=()=>{document.title='component clicked'}}})</script>
        <select aria-label=Colour><option>Red<option>Green</select><input type=password aria-label=Password><input autocomplete=cc-number aria-label=Card>
        <a href=/next target=_blank>Opens a tab</a><button onclick="if(confirm('Really delete it?'))document.title='deleted'">Ask me</button>
        <p>""" + "word " * 3000 + "needle at the very end</p>",
    "/next": "<!doctype html><title>Next page</title><p>the next page",
    "/frame": "<!doctype html><title>Framed</title><p>outside</p><iframe src=/inner width=400 height=200></iframe>",
    "/inner": "<!doctype html><body><input aria-label='Name in frame'><button onclick=\"document.title='x';this.textContent='Pressed inside'\">Inside</button>",
    "/panel": """<!doctype html><title>Panel</title><body style="margin:0;height:100vh;overflow:hidden"><div style="height:100vh;overflow:auto">
        <button>Top</button><div style="height:4000px"></div><button>Bottom</button></div>""",
    "/mod/quiz/attempt": "<!doctype html><title>Quiz</title><button>Submit all</button>",
}


class Site(http.server.BaseHTTPRequestHandler):
    sent = []

    def do_GET(self):
        path, _, q = self.path.partition("?")
        body = f"<!doctype html><title>Found</title><p>you asked for {q}" if path == "/found" else PAGES.get(path)
        self.send_response(200 if body else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write((body or "").encode())

    def do_POST(self):
        self.sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


class Bridge(http.server.BaseHTTPRequestHandler):
    """The two addresses of AGX the extension talks to."""
    def do_GET(self):
        body = json.dumps(dict(B.ext_next(wait=2), build="1")).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        B.ext_result(d["id"], d["result"])
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


def serve(handler):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


@unittest.skipUnless(sync_playwright and CHROMIUM, "needs Playwright and Chromium")
class RealTabs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site, cls.bridge = serve(Site), serve(Bridge)
        cls.at = f"http://127.0.0.1:{cls.site.server_port}"
        cls.tmp = tempfile.mkdtemp(prefix="agx-ext-")
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        for p in (mock.patch.object(B, "HOME", os.path.expanduser("~/.agx/browser")), mock.patch.object(B, "SHOTS", cls.tmp),
                  mock.patch.dict(os.environ, {"AGX_BROWSER_LOCAL": "1", "AGX_BROWSER_NO_EXT": "", "AGX_DASHBOARD_SERVER": "1"})):
            p.start()
            cls.addClassCleanup(p.stop)
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        ext = os.path.join(B.ROOT, "extension")
        cls.ctx = cls.pw.chromium.launch_persistent_context(
            os.path.join(cls.tmp, "profile"), executable_path=CHROMIUM, headless=False, viewport=None,
            ignore_default_args=["--disable-extensions"],
            args=["--headless=new", "--window-size=1200,800", "--no-sandbox", f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
        cls.addClassCleanup(cls.ctx.close)
        cls.worker = cls.ctx.service_workers[0] if cls.ctx.service_workers else cls.ctx.wait_for_event("serviceworker", timeout=15000)
        cls.worker.evaluate("u => chrome.storage.local.set({url: u, token: 'test'})", f"http://127.0.0.1:{cls.bridge.server_port}")
        cls.mine = cls.ctx.pages[0]
        cls.mine.goto(cls.at + "/next")
        end = time.time() + 15
        while not B.ext_connected() and time.time() < end:
            cls.mine.wait_for_timeout(100)

    def setUp(self):
        self.assertTrue(B.ext_connected(), "the extension found AGX")
        B._EXT_REFS, B._EXT_URL = {}, ""
        self.worker.evaluate("release()")
        self.mine.bring_to_front()

    def go(self, action, ok=True, **kw):
        """One step, while this thread keeps the test's own browser connection going."""
        got = []
        t = threading.Thread(target=lambda: got.append(B.act(action, **kw)))
        t.start()
        while t.is_alive():
            self.mine.wait_for_timeout(20)
        if ok:
            self.assertNotIn("error", got[0], (action, kw))
        return got[0]

    def ref(self, name):
        """The number of the element with this name, from the newest list."""
        return next(n for n, e in B._EXT_REFS.items() if e["name"] == name)

    def test_a_mail_is_written_and_sent_with_the_numbers_read_before(self):
        self.go("open", url=self.at + "/mail")
        self.go("click", ref=self.ref("Compose"))
        to, subject, body, send = (self.ref(n) for n in ("To recipients", "Subject", "Message Body", "Send"))
        r = self.go("type", ref=to, text="ada@example.com", submit=True)
        self.assertIn("pressed Enter", r["note"])
        self.assertEqual(to, self.ref("To recipients"), "a number stays with its box")
        self.assertIn("it now says “Hello”", self.go("type", ref=subject, text="Hello")["note"])
        self.go("type", ref=body, text="First words")
        self.go("type", ref=body, text="Hi Ada,\nsee you at six.")
        r = self.go("click", ref=send)
        self.assertIn("Message sent", r["text"])
        self.assertEqual(Site.sent[-1]["to"], "ada@example.com")
        self.assertEqual(Site.sent[-1]["su"], "Hello")
        self.assertEqual(Site.sent[-1]["body"].split(), "Hi Ada, see you at six.".split(), "typing replaces what was there")

    def test_the_users_own_tab_is_left_alone(self):
        self.mine.bring_to_front()
        self.go("open", url=self.at + "/form")
        self.go("click", ref=self.ref("Inside a component"))
        self.assertEqual(self.mine.url, self.at + "/next")
        tabs = self.go("tabs")["tabs"]
        self.assertEqual([t["url"] for t in tabs if t["in_front"]], [self.at + "/next"], "it did not come to the front")
        self.assertEqual([t["title"] for t in tabs if t["current"]], ["component clicked"])

    def test_a_tab_of_the_user_is_used_when_asked_and_never_navigated_away(self):
        n = next(t["tab"] for t in self.go("tabs")["tabs"] if t["in_front"])
        self.assertEqual(self.go("tab", tab=n)["title"], "Next page")
        self.go("open", url=self.at + "/form")
        self.assertEqual(self.mine.url, self.at + "/next")

    def test_a_form(self):
        self.go("open", url=self.at + "/form")
        self.assertIn("chose “Green”", self.go("select", ref=self.ref("Colour"), option="green")["note"])
        for name in ("Password", "Card"):
            self.assertIn("does not type passwords", self.go("type", ok=False, ref=self.ref(name), text="x")["error"])
        self.assertEqual(self.go("find", text="needle")["count"], 1, "all of a long page is searched")
        self.assertIn("needle", self.go("read", offset=12000)["text"])
        self.assertIn("AGX answered no", self.go("click", ref=self.ref("Ask me"))["dialogs"][0])
        r = self.go("type", ref=self.ref("Query"), text="new words", submit=True)
        self.assertEqual((r["title"], "q=new+words" in r["text"]), ("Found", True))
        self.assertIn("no element", self.go("click", ok=False, ref=1)["error"], "numbers of the page before mean nothing now")

    def test_a_click_that_opens_a_tab_is_followed(self):
        self.go("open", url=self.at + "/form")
        self.assertEqual(self.go("click", ref=self.ref("Opens a tab"))["title"], "Next page")
        self.assertEqual(self.go("read")["title"], "Next page")

    def test_a_frame_in_the_page(self):
        self.go("open", url=self.at + "/frame")
        self.assertIn("it now says “Ada”", self.go("type", ref=self.ref("Name in frame"), text="Ada")["note"])
        self.assertIn("Pressed inside", self.go("click", ref=self.ref("Inside"))["elements"])

    def test_scrolling_keys_and_a_picture(self):
        self.go("open", url=self.at + "/panel")
        self.assertEqual(self.go("scroll", direction="bottom")["note"], "scrolled bottom")
        self.assertIn("any further", self.go("scroll", direction="down")["note"])
        self.assertIn("one key", self.go("press", ok=False, key="Hyper+Banana")["error"])
        self.assertIn("pressed Control+a", self.go("press", key="Control+a")["note"])
        shot = self.go("screenshot")
        self.assertGreater(os.path.getsize(shot["screenshot"]), 1000)
        self.assertTrue(shot["media"].startswith("/media/"))

    def test_a_zoomed_page_is_clicked_in_the_right_place(self):
        self.go("open", url=self.at + "/form")
        self.worker.evaluate("chrome.tabs.setZoom(work.id, 1.5)")
        self.addCleanup(lambda: self.worker.evaluate("chrome.tabs.query({}).then(ts => Promise.all(ts.map(t => chrome.tabs.setZoom(t.id, 1))))"))
        self.assertEqual(self.go("click", ref=self.ref("Inside a component"))["title"], "component clicked")

    def test_tests_and_the_home_network_are_off_limits(self):
        self.go("open", url=self.at + "/mod/quiz/attempt")
        self.assertIn("graded form", self.go("click", ok=False, ref=self.ref("Submit all"))["error"])
        with mock.patch.dict(os.environ, {"AGX_BROWSER_LOCAL": ""}):
            self.assertIn("does not read", self.go("read", ok=False)["error"])
            self.assertEqual([t["url"] for t in self.go("tabs")["tabs"] if t["url"]], [], "nor are their addresses told")

    def test_a_yes_is_for_the_site_it_was_given_for(self):
        self.go("open", url=self.at + "/form")
        B._EXT_URL = "https://elsewhere.example/"
        self.assertIn("read it before", self.go("click", ok=False, ref=self.ref("Ask me"))["error"])


if __name__ == "__main__":
    unittest.main()
