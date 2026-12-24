#!/usr/bin/env python3
"""A real web browser for the assistant: Chromium, driven through Playwright.

It opens pages (JavaScript-built ones too), reads them, clicks, types, picks
from lists, presses keys, scrolls, goes back, works with tabs and takes
screenshots. Every page comes back as its text plus a numbered list of what
can be clicked or typed into, and the assistant acts on those numbers:

  [4] link "Pricing" -> /pricing
  [7] textbox "Search" (search)
  [9] button "Sign in"

One browser is shared by the terminal, the web app and Telegram: it runs as
its own Chromium process with its own profile in ~/.agx/browser, so a site you
sign in to once stays signed in. It is hidden (headless) unless you want to
watch it work:

  browser.py show | hide        watch it on your screen, or hide it again
  browser.py open <url>         open a page and print what the assistant sees
  browser.py shot               save a screenshot of the current tab
  browser.py status | close

Clicks and typing are asked about once per site (the "a" answer allows that
site for the chat). It never types passwords - sign in yourself in the shown
window - and on tests, quizzes and graded forms (Google Forms, Microsoft Forms,
Moodle and Canvas quizzes, ...) it only reads: clicking and typing there are
refused. It stays off pages on this machine, your LAN and your tailnet
(AGX_BROWSER_LOCAL=1 allows them, to test a web app you are building) and
never opens AGX's own dashboard.
"""
import atexit, hashlib, ipaddress, json, os, queue, re, shutil, signal, socket, subprocess, sys, threading, time
import urllib.parse, urllib.request

import providers

HOME = os.path.expanduser(os.environ.get("AGX_BROWSER_HOME", "~/.agx/browser"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILE = os.path.join(HOME, "profile")
RUN = os.path.join(HOME, "run.json")              # the shared Chromium: pid, port, shown or not
SHOTS = os.path.join(providers.STATE, "images")   # screenshots are served like pictures (/media/<name>)
IDLE = int(os.environ.get("AGX_BROWSER_IDLE", "900"))   # a hidden browser nobody used for 15 min closes
TIMEOUT = 25_000                                  # ms for a page load or an action
START_WAIT = float(os.environ.get("AGX_BROWSER_START", "30"))   # s for a cold Chromium to open its port
TEXT_CHARS = 3500                                 # page text sent back after an action
READ_CHARS = 12000                                # ... and by "read"
MAX_ELEMENTS = 150
VIEWPORT = {"width": 1280, "height": 860}

READ_ACTIONS = ("open", "read", "scroll", "back", "forward", "reload", "tabs", "tab", "close_tab", "screenshot",
                "wait", "find", "show", "hide")
ACT_ACTIONS = ("click", "type", "select", "press", "hover", "check")
ACTIONS = READ_ACTIONS + ACT_ACTIONS

# Tests, quizzes and graded forms: reading them is fine (to study), filling
# them in is not something AGX does.
GRADED = [
    (r"(^|\.)docs\.google\.com$", r"^/forms/"), (r"^forms\.gle$", ""), (r"(^|\.)forms\.app\.goo\.gl$", ""),
    (r"^forms\.office\.com$", ""), (r"^forms\.microsoft\.com$", ""), (r"(^|\.)forms\.cloud\.microsoft$", ""),
    (r"", r"/mod/quiz/"),                                        # Moodle
    (r"(^|\.)instructure\.com$", r"/quizzes"),                   # Canvas
    (r"", r"/webapps/assessment/"),                              # Blackboard
    (r"(^|\.)quizizz\.com$", ""), (r"(^|\.)wayground\.com$", ""), (r"(^|\.)kahoot\.it$", ""),
    (r"(^|\.)testbook\.com$", ""), (r"(^|\.)mettl\.com$", ""), (r"(^|\.)hackerrank\.com$", r"^/test"),
    (r"(^|\.)codility\.com$", ""), (r"(^|\.)testmoz\.com$", ""), (r"(^|\.)classmarker\.com$", ""),
    (r"(^|\.)edpuzzle\.com$", ""), (r"(^|\.)examsoft\.com$", ""), (r"(^|\.)proprofs\.com$", r"quiz"),
]


class BrowserError(Exception):
    pass


_PROCS = []


def graded(url):
    """True for a test, quiz or graded form, where AGX reads but does not act."""
    try:
        u = urllib.parse.urlsplit(url or "")
    except ValueError:
        return False
    host, path = (u.hostname or "").lower(), u.path or "/"
    return any((not h or re.search(h, host)) and (not p or re.search(p, path)) for h, p in GRADED)


CGNAT = ipaddress.ip_network("100.64.0.0/10")        # Tailscale addresses


from agx_env.core.locks import is_pid_alive as _is_pid_alive
from agx_env.platforms.session import session_env
from agx_env.core.net import (
    is_dangerous_scheme,
    is_loopback_host as _is_loopback,
    is_offline_env as _is_offline_env,
    is_public_host as _core_public_host,
)


def _public(host):
    """Every address the name resolves to is on the public internet (blocks disguised IPs & NAT64)."""
    return _core_public_host(host)


def _offline_route(route):
    """Playwright route handler used while offline: loopback continues, anything else is aborted."""
    try:
        u = urllib.parse.urlsplit(route.request.url)
        scheme, host = (u.scheme or "").lower(), u.hostname or ""
    except Exception:
        scheme, host = "", ""
    if scheme in ("http", "https", "ws", "wss") and not _is_loopback(host) and _is_offline_env():
        try:
            route.abort("blockedbyclient")
        except Exception:
            pass
        return
    try:
        route.continue_()
    except Exception:
        pass


def off_limits(url):
    """Why AGX's browser stays away from url ('' when it may go there).

    Blocks non-HTTP schemes (file://, javascript:, data:, chrome://), offline external navigation
    when AGX_OFFLINE=1, as well as localhost, disguised IPv4 notations, LAN, metadata IPs, and
    tailnet hosts unless AGX_BROWSER_LOCAL=1."""
    try:
        u = urllib.parse.urlsplit(url or "")
    except ValueError:
        return "an address AGX cannot read"
    raw = (url or "").strip()
    if raw == "about:blank":
        return ""
    scheme = (u.scheme or "").lower()
    if is_dangerous_scheme(raw) or (scheme and scheme not in ("http", "https")):
        return f"unsupported or unsafe URL scheme: {scheme}"
    if scheme not in ("http", "https") or not u.hostname:
        return "an address AGX cannot read"
    if "@" in (u.netloc or "") or u.username or u.password:
        return "userinfo in browser URL is disallowed"
    try:
        port = u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        port = 0
    if port == int(os.environ.get("AGX_PORT", "8765")):
        return "AGX's own dashboard"
    if _is_offline_env():
        if os.environ.get("AGX_BROWSER_LOCAL") == "1" and _is_loopback(u.hostname):
            return ""
        return "external browsing is disabled in offline mode (AGX_OFFLINE=1)"
    if _public(u.hostname):
        return ""
    if os.environ.get("AGX_BROWSER_LOCAL") == "1":
        return ""
    return "an address on this machine or your network (AGX_BROWSER_LOCAL=1 allows them, e.g. to test your own web app)"


def site(url):
    host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def binaries():
    """Every Chromium-family browser here across Linux and Windows, AGX_CHROMIUM first."""
    out = []
    candidates = [
        os.environ.get("AGX_CHROMIUM", ""),
        "chromium",
        "google-chrome-stable",
        "google-chrome",
        "chromium-browser",
        "brave",
        "microsoft-edge-stable",
        "msedge",
    ]
    if sys.platform == "win32":
        for root_env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(root_env, "")
            if base:
                candidates.extend([
                    os.path.join(base, "Google", "Chrome", "Application", "chrome.exe"),
                    os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                    os.path.join(base, "BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
                ])
    for name in candidates:
        if not name:
            continue
        path = name if os.path.isfile(name) else shutil.which(name)
        if path and os.path.realpath(path) not in [os.path.realpath(p) for p in out]:
            out.append(path)
    return out


def binary():
    found = binaries()
    return found[0] if found else None


def available():
    """'' when the browser can run here, else why not."""
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return "Playwright is not installed (pip install playwright)"
    if not binary():
        return "no Chromium or Chrome found (install chromium, or set AGX_CHROMIUM)"
    return ""


# ------------------------------------------------------------------ the shared Chromium process
def _alive(pid):
    if not _is_pid_alive(pid):
        return False
    for p in _PROCS:                              # our own child that ended is a zombie until reaped
        if getattr(p, "pid", None) == pid and hasattr(p, "poll") and p.poll() is not None:
            return False
    return True


def axtree_snapshot_script():
    """Return compact DOM/ARIA accessibility tree JS extractor inspired by OpenUltron."""
    return (
        "(() => {"
        "const out = [];"
        "const els = document.querySelectorAll('a,button,input,select,textarea,[role],h1,h2,h3');"
        "for (const el of els) {"
        "if (out.length >= 120) break;"
        "const r = el.getBoundingClientRect();"
        "if (r.width <= 0 && r.height <= 0) continue;"
        "const role = el.getAttribute('role') || el.tagName.toLowerCase();"
        "const label = (el.getAttribute('aria-label') || el.innerText || el.placeholder || el.value || '').trim().slice(0, 80);"
        "out.push({role, label, name: el.getAttribute('name') || '', disabled: !!el.disabled});"
        "}"
        "return out;"
        "})()"
    )


def _run():
    try:
        with open(RUN) as f:
            r = json.load(f)
    except (OSError, ValueError):
        return None
    if not _alive(r.get("pid")):
        return None
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{r['port']}/json/version", timeout=3).read()
    except Exception:
        return None
    return r


def _die_with_parent():
    """In the child, before Chromium starts: a hidden browser ends when the
    process that started it ends, however it ends (a closed terminal, a kill),
    so none is left running out of sight. A shown one stays until you close it."""
    try:
        import ctypes
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)    # PR_SET_PDEATHSIG
    except Exception:
        pass


def launch(show=False):
    """Start the shared Chromium (shown or hidden) unless it already runs;
    returns its record."""
    r = _run()
    if r and bool(r.get("show")) == bool(show):
        return r
    if r:
        stop()
    why = available()
    if why:
        raise BrowserError(why)
    os.makedirs(PROFILE, exist_ok=True)
    port_file = os.path.join(PROFILE, "DevToolsActivePort")
    try:
        os.remove(port_file)
    except OSError:
        pass
    env = session_env() if show else dict(os.environ)      # the dashboard has no display of its own
    if show and not (env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")):
        raise BrowserError("no desktop to show the browser on (no WAYLAND_DISPLAY or DISPLAY)")
    tried = []
    for exe in binaries():                        # one that will not start (a snap stub, a broken install): the next
        proc, port = _start(exe, env, show, port_file)
        if port:
            break
        tried.append(os.path.basename(exe))
    else:
        raise BrowserError(f"no browser would start ({', '.join(tried) or 'none found'}); is another Chromium "
                           "using ~/.agx/browser?")
    rec = {"pid": proc.pid, "port": port, "show": bool(show), "started": time.time(), "by": os.getpid()}
    with open(RUN, "w") as f:
        json.dump(rec, f)
    return rec


def _start(exe, env, show, port_file):
    """Start one browser; (process, DevTools port) or (None, None)."""
    args = [exe, f"--user-data-dir={PROFILE}", "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
            "--no-first-run", "--no-default-browser-check", "--disable-features=Translate",
            "--disable-session-crashed-bubble", "--password-store=basic",
            f"--window-size={VIEWPORT['width']},{VIEWPORT['height'] + 120}"]
    if show:
        if env.get("WAYLAND_DISPLAY"):
            args.append("--ozone-platform-hint=auto")
    else:
        args.append("--headless=new")
    if _is_offline_env():
        # Offline mode: point every non-loopback request at a closed local port. Chromium always bypasses
        # the proxy for loopback, so local test apps keep working; nothing else leaves the machine.
        args.append("--proxy-server=http://127.0.0.1:9")
    args.append("about:blank")
    from agx_env.platforms.process import Win32JobObject, kill_tree, popen_kwargs

    try:
        pk = popen_kwargs(hide_window=not show, new_group=True)
        if not show and sys.platform.startswith("linux"):
            pk["preexec_fn"] = _die_with_parent
        proc = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            **pk,
        )
        if sys.platform == "win32" and not show:
            job = Win32JobObject()
            if job.active:
                job.assign_pid(proc.pid)
                _PROCS.append(job)  # keep job handle alive until process exit
    except OSError:
        return None, None
    _PROCS.append(proc)                           # it outlives this call (and maybe this process)
    for _ in range(int(START_WAIT * 10)):
        try:
            with open(port_file) as f:
                first = f.readline().strip()
            if first:
                return proc, int(first)
        except (OSError, ValueError):
            pass
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    try:
        kill_tree(proc)
    except Exception:
        pass
    return None, None


def stop():
    """Close the shared Chromium cleanly across Linux and Windows."""
    from agx_env.platforms.process import kill_tree

    r = None
    try:
        with open(RUN) as f:
            r = json.load(f)
    except (OSError, ValueError):
        pass
    if r and _alive(r.get("pid")):
        kill_tree(r["pid"])
        for p in _PROCS:                          # reap our own child
            if getattr(p, "pid", None) == r["pid"]:
                try:
                    p.wait(1)
                except Exception:
                    pass
    try:
        os.remove(RUN)
    except OSError:
        pass
    return bool(r)


# ------------------------------------------------------------------ what the assistant sees
SNAPSHOT_JS = r"""
([maxN, drawBadges]) => {
  const oldB = document.getElementById('__agx_badges');
  if (oldB) oldB.remove();
  const sel = 'a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],[role=radio],' +
    '[role=tab],[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox],[role=option],[role=switch],[role=combobox],' +
    '[role=textbox],[role=searchbox],[role=treeitem],' +
    '[contenteditable=""],[contenteditable=true],[onclick],[tabindex]:not([tabindex="-1"])';
  document.querySelectorAll('[data-agx]').forEach(e => e.removeAttribute('data-agx'));
  const vh = innerHeight, out = [], seen = new Set();
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const label = el => {
    const by = el.getAttribute('aria-labelledby');
    if (by) { const t = by.split(' ').map(i => document.getElementById(i)).filter(Boolean).map(e => e.innerText).join(' '); if (clean(t)) return t; }
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l && clean(l.innerText)) return l.innerText; }
    const wrap = el.closest('label'); if (wrap && clean(wrap.innerText) && el.tagName !== 'BUTTON') return wrap.innerText;
    const tag = el.tagName;
    if (tag === 'INPUT' || tag === 'TEXTAREA') return el.placeholder || el.title || el.name || '';
    if (tag === 'SELECT') return el.title || el.name || '';
    if (tag === 'IMG') return el.alt;
    const t = el.innerText || el.value || el.title || '';
    if (clean(t)) return t;
    const img = el.querySelector('img[alt]'); return img ? img.alt : (el.title || '');
  };
  const kind = el => {
    const r = el.getAttribute('role'); if (r) return r;
    const t = el.tagName.toLowerCase();
    if (t === 'a') return 'link';
    if (t === 'input') {
      const ty = (el.type || 'text').toLowerCase();
      if (['checkbox', 'radio'].includes(ty)) return ty;
      if (['submit', 'button', 'reset', 'image'].includes(ty)) return 'button';
      return ty === 'text' ? 'textbox' : ty;
    }
    if (t === 'textarea' || el.isContentEditable) return 'textbox';
    if (t === 'summary') return 'button';
    return t === 'select' ? 'select' : (t === 'button' ? 'button' : 'clickable');
  };
  const els = [...document.querySelectorAll(sel)];
  for (const el of els) {
    if (out.length >= maxN * 3) break;
    if (seen.has(el) || el.closest('[aria-hidden=true]') || el.disabled && el.tagName !== 'A') continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || +st.opacity === 0) continue;
    let parent = el.parentElement, nested = false;
    while (parent) { if (seen.has(parent) && parent.tagName !== 'LABEL' && parent.tagName !== 'FORM') { nested = kind(el) === 'clickable'; break; } parent = parent.parentElement; }
    if (nested) continue;
    seen.add(el);
    const k = kind(el);
    let name = clean(label(el)).slice(0, 90);
    if (!name && k === 'clickable') continue;
    // On screen and not covered or scrolled out of its box: what a person sees now comes first.
    const cx = r.left + Math.min(r.width / 2, 20), cy = r.top + r.height / 2;
    let seenNow = false;
    if (cy >= 0 && cy < vh && cx >= 0 && cx < innerWidth) {
      const hit = document.elementFromPoint(cx, cy);
      seenNow = !!hit && (hit === el || el.contains(hit) || hit.contains(el));
    }
    const item = {k, name, el, n: out.length, rect: r,
                  dist: seenNow ? 0 : r.bottom < 0 ? -r.bottom + 1 : r.top > vh ? r.top - vh + 1 : vh * 0.5};
    if (k === 'link') { const h = el.getAttribute('href') || ''; item.href = h.startsWith('javascript') ? '' : h.slice(0, 80); }
    if (['checkbox', 'radio', 'switch'].includes(k)) item.on = el.checked ?? el.getAttribute('aria-checked') === 'true';
    if (k === 'select') item.value = clean(el.options[el.selectedIndex]?.text || '').slice(0, 40), item.options = [...el.options].slice(0, 12).map(o => clean(o.text).slice(0, 30));
    if (['textbox', 'search', 'email', 'url', 'tel', 'number', 'password', 'date', 'combobox', 'searchbox'].includes(k)) {
      const v = el.isContentEditable ? el.innerText : el.value; item.value = clean(v).slice(0, 40); item.input = true;
      if (el.type === 'password') item.password = true;
    }
    out.push(item);
  }
  const keep = new Set([...out].sort((a, b) => a.dist - b.dist || a.n - b.n).slice(0, maxN));
  const list = out.filter(i => keep.has(i));
  list.forEach((i, n) => i.el.setAttribute('data-agx', String(n + 1)));
  const tidy = t => (t || '').replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
  const main = document.querySelector('main, [role=main], article');
  const mainText = main ? tidy(main.innerText) : '';
  const text = mainText.length > 400 ? mainText : tidy(document.body ? document.body.innerText : '');
  if (drawBadges && document.documentElement) {
    const box = document.createElement('div');
    box.id = '__agx_badges';
    box.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483645;';
    list.forEach((i, n) => {
      if (i.dist > 0) return;
      const b = document.createElement('span');
      b.textContent = String(n + 1);
      b.style.cssText = 'position:fixed;font:600 10px/1 monospace;padding:1px 4px;border-radius:3px;'
        + 'background:#0284c7;color:#fff;box-shadow:0 1px 2px rgba(0,0,0,.45);'
        + 'left:' + Math.max(0, Math.round(i.rect.left)) + 'px;top:' + Math.max(0, Math.round(i.rect.top - 12)) + 'px;';
      box.appendChild(b);
    });
    document.documentElement.appendChild(box);
  }
  return {
    elements: list.map((i, n) => ({ref: n + 1, k: i.k, name: i.name, href: i.href, on: i.on, value: i.value,
                                   options: i.options, input: i.input, password: i.password, off: i.dist > 0})),
    more: out.length - list.length, text, scrollY: Math.round(scrollY),
    height: Math.round(document.documentElement.scrollHeight), vh,
  };
}
"""

TEXT_JS = r"""() => {
  const b = document.body; if (!b) return '';
  return b.innerText.replace(/[ \t]+/g, ' ').replace(/\n\s*\n+/g, '\n').trim();
}"""


def _line(e):
    s = f"[{e['ref']}] {e['k']}"
    if e.get("name"):
        s += f' "{e["name"]}"'
    if e.get("href") and e["k"] == "link":
        s += f" -> {e['href']}"
    if e.get("on") is not None:
        s += " (on)" if e["on"] else " (off)"
    if e.get("k") == "select":
        s += f" = {e.get('value') or '-'}"
        if e.get("options"):
            s += " [" + " | ".join(e["options"]) + "]"
    elif e.get("input"):
        s += f" = \"{e['value']}\"" if e.get("value") else " (empty)"
        if e.get("password"):
            s += " (password)"
    if e.get("off"):
        s += " ·"
    return s


def discover_cdp():
    """Find a running user Chrome/Chromium CDP endpoint (AGX_BROWSER_CDP, :9222, or DevToolsActivePort)."""
    env_cdp = os.environ.get("AGX_BROWSER_CDP", "").strip()
    if env_cdp:
        return env_cdp
    try:
        with urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=0.3) as r:
            if r.status == 200:
                return "http://127.0.0.1:9222"
    except Exception:
        pass
    for base in ("~/.config/google-chrome", "~/.config/chromium", "~/.config/BraveSoftware/Brave-Browser"):
        p = os.path.join(os.path.expanduser(base), "DevToolsActivePort")
        try:
            with open(p, encoding="utf-8") as f:
                port = f.readline().strip()
            if port.isdigit():
                with socket.create_connection(("127.0.0.1", int(port)), timeout=0.2):
                    return f"http://127.0.0.1:{port}"
        except Exception:
            pass
    return ""


# ------------------------------------------------------------------ the worker
class _Worker:
    """Playwright's sync API must stay on the thread that started it, and the
    terminal, web chats and Telegram all call from their own threads - so one
    thread here owns the connection and runs every command in turn."""

    def __init__(self):
        self.q = queue.Queue()
        self.pw = self.cdp = self.page = None
        self.port = None
        self.last = time.time()
        self.refs = {}
        self.dialogs = []
        self._watched = set()
        self._offline_routed = set()
        threading.Thread(target=self._loop, daemon=True, name="agx-browser").start()

    def call(self, fn, *a, timeout=120):
        box = queue.Queue()
        self.q.put((fn, a, box))
        try:
            ok, val = box.get(timeout=timeout)
        except queue.Empty:
            raise BrowserError("the browser did not answer in time") from None
        if not ok:
            raise val
        return val

    def _loop(self):
        while True:
            try:
                item = self.q.get(timeout=30)
            except queue.Empty:
                self._idle()
                continue
            fn, a, box = item
            self.last = time.time()
            try:
                box.put((True, fn(self, *a)))
            except BrowserError as e:
                box.put((False, e))
            except Exception as e:                     # Playwright's errors are long: keep the first line
                msg = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
                box.put((False, BrowserError(msg[:300])))
                if "closed" in msg.lower() or "disconnected" in msg.lower():
                    self._drop()

    def _idle(self):
        r = _run()
        if (self.cdp and r and not r.get("show") and r.get("by") == os.getpid()
                and time.time() - self.last > IDLE):
            self._drop()
            stop()

    def _drop(self):
        try:
            if self.cdp:
                self.cdp.close()
        except Exception:
            pass
        self.cdp = self.page = None
        self.port = None

    def connect(self, show=None):
        self._connect_any(show)
        self._offline_guard()

    def _offline_guard(self):
        """Offline mode: abort every non-loopback request AGX's pages make, subresources included.

        Installed only while offline (request routing turns off Chromium's HTTP cache), and re-checked
        on every action, so turning offline mode on mid-session applies at the next step."""
        if not self.cdp or not _is_offline_env():
            return
        try:
            ctx = self.cdp.contexts[0] if self.cdp.contexts else None
        except Exception:
            ctx = None
        if ctx is None or id(ctx) in self._offline_routed:
            return
        try:
            ctx.route("**/*", _offline_route)
            self._offline_routed.add(id(ctx))
        except Exception:
            pass

    def _connect_any(self, show=None):
        cdp_url = discover_cdp() if show is not False else ""
        if cdp_url:
            if not self.cdp or not self.cdp.is_connected():
                if not self.pw:
                    from playwright.sync_api import sync_playwright
                    self.pw = sync_playwright().start()
                self.cdp = self.pw.chromium.connect_over_cdp(cdp_url, timeout=TIMEOUT)
                self.port = 0
                ctx = self.cdp.contexts[0] if self.cdp.contexts else self.cdp.new_context()
                pages = [p for p in ctx.pages if not p.is_closed()]
                self.page = pages[-1] if pages else ctx.new_page()
            return
        r = _run()
        if show is not None and (not r or bool(r.get("show")) != bool(show)):
            urls = self._urls() if self.cdp else []
            self._drop()
            r = launch(show)
            self._connect(r)
            for i, u in enumerate(urls):
                if u and not u.startswith("about:"):
                    p = self.cdp.contexts[0].pages[0] if i == 0 and self.cdp.contexts[0].pages else self.cdp.contexts[0].new_page()
                    try:
                        p.goto(u, timeout=TIMEOUT, wait_until="domcontentloaded")
                    except Exception:
                        pass
                    self.page = p
            return
        if not r:
            self._drop()
            r = launch(False)
        if not self.cdp or self.port != r["port"] or not self.cdp.is_connected():
            self._connect(r)

    def _connect(self, r):
        if not self.pw:
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
        self.cdp = self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{r['port']}", timeout=TIMEOUT)
        self.port = r["port"]
        ctx = self.cdp.contexts[0] if self.cdp.contexts else self.cdp.new_context()
        pages = [p for p in ctx.pages if not p.is_closed()]
        self.page = pages[-1] if pages else ctx.new_page()

    def _urls(self):
        try:
            return [p.url for p in self.cdp.contexts[0].pages]
        except Exception:
            return []

    def ctx(self):
        self.connect()
        return self.cdp.contexts[0]

    def _watch(self, page):
        pid = id(page)
        if pid in self._watched:
            return
        self._watched.add(pid)

        def _on_dialog(d):
            self.dialogs.append(f"{d.type}: {d.message[:160]}")
            try:
                d.dismiss()
            except Exception:
                pass

        try:
            page.on("dialog", _on_dialog)
        except Exception:
            pass

    def cur(self):
        ctx = self.ctx()
        if self.page is None or self.page.is_closed():
            pages = [p for p in ctx.pages if not p.is_closed()]
            self.page = pages[-1] if pages else ctx.new_page()
        self._watch(self.page)
        return self.page


W = None
_W_LOCK = threading.Lock()


def worker():
    global W
    with _W_LOCK:
        if W is None:
            W = _Worker()
        return W


def _close_mine():
    """When the process that started a hidden browser ends, the browser goes too."""
    r = _run()
    if r and r.get("by") == os.getpid() and not r.get("show"):
        stop()


atexit.register(_close_mine)


# ------------------------------------------------------------------ actions (run on the worker thread)
def _settle(page, ms=1500):
    """Wait until the page has its content (at most 4 x ms), then for the
    network to go quiet (at most ms). A page from the back/forward cache is
    ready at once and fires no load events, so ask the page itself."""
    end = time.time() + ms * 4 / 1000
    while time.time() < end:
        try:
            if page.evaluate("document.readyState") != "loading":
                break
        except Exception:                        # mid-navigation: the old document is gone
            pass
        time.sleep(0.1)
    try:
        page.wait_for_load_state("networkidle", timeout=ms)
    except Exception:
        pass


QUIET_JS = r"""() => new Promise(done => {
  // resolve once the page has stopped changing for 350 ms (at most 2.5 s): menus that filter as you type,
  // results that render after a click
  let t; const end = () => { mo.disconnect(); clearTimeout(t); clearTimeout(cap); done(true); };
  const mo = new MutationObserver(() => { clearTimeout(t); t = setTimeout(end, 350); });
  mo.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  t = setTimeout(end, 350); const cap = setTimeout(end, 2500);
})"""


def _quiet(page):
    try:
        page.evaluate(QUIET_JS)
    except Exception:                            # navigated away meanwhile: the new page settles itself
        _settle(page, 800)


def _allowed(page):
    why = off_limits(page.url)
    if why:
        raise BrowserError(f"this tab is on {why} ({site(page.url) or page.url}); AGX does not read or use pages "
                           "there. Open a public site instead.")


def _view(w, chars=TEXT_CHARS, note=None, offset=0):
    page = w.cur()
    if note:                                     # after an action: let the page finish reacting
        _quiet(page)
    _allowed(page)
    draw_badges = bool((_run() or {}).get("show")) or os.environ.get("AGX_BROWSER_BADGES") == "1"
    try:
        snap = page.evaluate(SNAPSHOT_JS, [MAX_ELEMENTS, draw_badges])
    except Exception:
        _settle(page, 800)
        snap = page.evaluate(SNAPSHOT_JS, [MAX_ELEMENTS, draw_badges])
    pages = [p for p in w.ctx().pages if not p.is_closed()]
    text = snap.get("text") or ""
    out = {"url": page.url, "title": page.title()[:200], "tab": f"{pages.index(page) + 1 if page in pages else 1}/{len(pages)}",
           "scroll": f"{snap.get('scrollY', 0)} of {max(snap.get('height', 0) - snap.get('vh', 0), 0)} px",
           "elements": "\n".join(_line(e) for e in snap.get("elements", [])) or "(nothing to click or type into)",
           "text": text[offset:offset + chars] + (f" … ({len(text) - offset - chars} more characters: read with offset "
                                                  f"{offset + chars})" if len(text) > offset + chars else "")}
    if snap.get("more"):
        out["elements"] += f"\n(+{snap['more']} more further down: scroll to reach them)"
    if any(e.get("off") for e in snap.get("elements", [])):
        out["elements"] += "\n(· = not visible right now: scrolled away, covered, or inside a closed menu)"
    w.refs = {e["ref"]: e for e in snap.get("elements", [])}
    if w.dialogs:
        out["dialogs"] = list(w.dialogs)
        w.dialogs.clear()
    if graded(page.url):
        out["graded"] = ("This is a test, quiz or graded form: AGX reads it but does not fill it in or submit it. "
                         "Help the user study it instead (explain the questions; do not hand over answers to submit).")
    if note:
        out["note"] = note
    try:
        ax = page.evaluate(axtree_snapshot_script())
        if isinstance(ax, list) and ax:
            out["axtree"] = ax[:60]
    except Exception:
        pass
    return out


def _url(u):
    u = (u or "").strip()
    if not u:
        raise BrowserError("which page? give a url")
    if re.match(r"^(javascript|data|file|chrome|view-source):", u, re.I):
        raise BrowserError("only web pages (http/https) can be opened")
    if not re.match(r"^https?://", u, re.I) and not u.startswith("about:"):
        u = "https://" + u
    return u


def _open(w, url, new_tab=False):
    url = _url(url)
    why = off_limits(url)
    if why:
        raise BrowserError(f"AGX's browser does not open {why}")
    if new_tab:
        w.page = w.ctx().new_page()
    page = w.cur()
    try:
        page.goto(url, timeout=TIMEOUT, wait_until="domcontentloaded")
    except Exception as e:
        if "timeout" not in str(e).lower():
            raise
    _settle(page)
    return _view(w)


def _el(w, ref):
    try:
        ref = int(str(ref).strip("[] "))
    except (TypeError, ValueError):
        raise BrowserError("say which element by its number, e.g. ref 7") from None
    loc = w.cur().locator(f'[data-agx="{ref}"]')
    if loc.count() == 0:
        raise BrowserError(f"there is no element [{ref}] on the page now; look at the page again for fresh numbers")
    return ref, loc.first


def _words(w, ref):
    e = w.refs.get(ref)
    if not e:
        return f"[{ref}]"
    what = KIND_WORDS.get(e["k"], "the " + e["k"])
    return f"{what} “{e['name']}”" if e.get("name") else what


def _act(fn, ref, *a, **kw):
    """An element action with a plain error when the element cannot be used."""
    try:
        return fn(*a, **kw)
    except Exception as e:
        if "timeout" in str(e).lower():
            raise BrowserError(f"[{ref}] cannot be used right now: it is hidden, covered, disabled or inside a closed "
                               "menu. Look at the page again (open the menu, scroll, or close what covers it).") from None
        raise


def _guard(w, action):
    _allowed(w.cur())
    if graded(w.cur().url):
        raise BrowserError("this is a test, quiz or graded form: AGX reads it but does not click or type in it")


_CURSOR_JS = """(x, y, doClick) => {
  let c = document.getElementById('__agx_cursor');
  if (!c) {
    c = document.createElement('div');
    c.id = '__agx_cursor';
    c.style.cssText = 'position:fixed;z-index:2147483647;pointer-events:none;width:22px;height:22px;'
      + 'margin:-3px 0 0 -3px;transition:left 180ms cubic-bezier(.22,1,.36,1),top 180ms cubic-bezier(.22,1,.36,1);';
    c.innerHTML = '<svg width="22" height="22" viewBox="0 0 24 24">'
      + '<path d="M4 2l14 10-6.2 1.4L15 20l-2.6 1.2-3.2-6.6L4 18z" fill="#38bdf8" stroke="#0f172a" stroke-width="1.6"/></svg>';
    document.documentElement.appendChild(c);
  }
  c.style.left = x + 'px';
  c.style.top = y + 'px';
  if (doClick) {
    const r = document.createElement('div');
    r.style.cssText = 'position:fixed;z-index:2147483646;pointer-events:none;width:28px;height:28px;'
      + 'border-radius:50%;border:2px solid #38bdf8;left:' + (x - 14) + 'px;top:' + (y - 14) + 'px;'
      + 'transform:scale(.4);opacity:1;transition:transform 320ms ease-out,opacity 320ms ease-out;';
    document.documentElement.appendChild(r);
    requestAnimationFrame(() => { r.style.transform = 'scale(1.6)'; r.style.opacity = '0'; });
    setTimeout(() => r.remove(), 360);
  }
}"""


def _move_cursor(page, x, y, click=False):
    try:
        page.evaluate(_CURSOR_JS, [x, y, click])
    except Exception:
        pass
    try:
        page.mouse.move(x, y, steps=8)
    except Exception:
        pass


def _el_center(el):
    try:
        el.scroll_into_view_if_needed(timeout=3000)
        box = el.bounding_box()
        if box and box["width"] > 0 and box["height"] > 0:
            return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    except Exception:
        pass
    return None


def _click(w, ref=None, x=None, y=None):
    _guard(w, "click")
    page = w.cur()
    pages_before = len(w.ctx().pages)
    if ref is None and x is not None and y is not None:
        cx, cy = float(x), float(y)
        _move_cursor(page, cx, cy, click=True)
        page.mouse.click(cx, cy)
        said = f"({int(cx)}, {int(cy)})"
    else:
        ref, el = _el(w, ref)
        said = _words(w, ref)
        pos = _el_center(el)
        if pos:
            _move_cursor(page, pos[0], pos[1], click=True)
        _act(el.click, ref, timeout=8000)
    _settle(page)
    pages = [p for p in w.ctx().pages if not p.is_closed()]
    if len(pages) > pages_before:                 # it opened a new tab: follow it
        w.page = pages[-1]
        _settle(w.page)
    return _view(w, note=f"clicked {said}")


def _type(w, ref, text, submit=False, clear=True):
    _guard(w, "type")
    ref, el = _el(w, ref)
    said = _words(w, ref)
    info = w.refs.get(ref) or {}
    if info.get("password") or (el.get_attribute("type") or "").lower() == "password":
        raise BrowserError("AGX does not type passwords: the user signs in themselves in the shown browser "
                           "(agx browser show), and the sign-in is kept")
    pos = _el_center(el)
    if pos:
        _move_cursor(w.cur(), pos[0], pos[1], click=True)
    if clear:
        try:
            el.fill(text, timeout=8000)
        except Exception:
            _act(el.click, ref, timeout=5000)
            w.cur().keyboard.press("Control+A")
            w.cur().keyboard.type(text, delay=12)
    else:
        _act(el.click, ref, timeout=5000)
        w.cur().keyboard.type(text, delay=12)
    if submit:
        el.press("Enter")
        _settle(w.cur())
    return _view(w, note=f"typed into {said}" + (" and pressed Enter" if submit else ""))


def _select(w, ref, option):
    _guard(w, "select")
    ref, el = _el(w, ref)
    said = _words(w, ref)
    try:
        el.select_option(label=option, timeout=5000)
    except Exception:
        _act(el.select_option, ref, value=option, timeout=5000)
    _settle(w.cur(), 800)
    return _view(w, note=f"chose “{option}” in {said}")


def _check(w, ref, on=True):
    _guard(w, "check")
    ref, el = _el(w, ref)
    said = _words(w, ref)
    _act(el.set_checked, ref, bool(on), timeout=5000)
    return _view(w, note=f"{'ticked' if on else 'unticked'} {said}")


def _hover(w, ref=None, x=None, y=None):
    _guard(w, "hover")
    page = w.cur()
    if ref is None and x is not None and y is not None:
        cx, cy = float(x), float(y)
        _move_cursor(page, cx, cy, click=False)
        said = f"({int(cx)}, {int(cy)})"
    else:
        ref, el = _el(w, ref)
        said = _words(w, ref)
        pos = _el_center(el)
        if pos:
            _move_cursor(page, pos[0], pos[1], click=False)
        _act(el.hover, ref, timeout=5000)
    page.wait_for_timeout(500)
    return _view(w, note=f"pointed at {said}")


KEY_ALIASES = {"ctrl": "Control", "control": "Control", "cmd": "Meta", "esc": "Escape", "escape": "Escape",
               "return": "Enter", "enter": "Enter", "space": "Space", "del": "Delete", "pgdn": "PageDown",
               "pgup": "PageUp", "shift": "Shift", "alt": "Alt", "tab": "Tab", "up": "ArrowUp", "down": "ArrowDown",
               "left": "ArrowLeft", "right": "ArrowRight", "backspace": "Backspace", "pagedown": "PageDown",
               "pageup": "PageUp", "home": "Home", "end": "End"}
KEY_RE = re.compile(r"^((Control|Shift|Alt|Meta)\+)*([A-Za-z0-9]|F\d{1,2}|Enter|Escape|Tab|Backspace|Delete|Space|"
                    r"ArrowUp|ArrowDown|ArrowLeft|ArrowRight|PageUp|PageDown|Home|End)$")


def _press(w, key):
    _guard(w, "press")
    key = (key or "").strip()
    key = "+".join(KEY_ALIASES.get(k.lower(), k) for k in key.split("+")) if key != "+" else key
    if not KEY_RE.match(key):
        raise BrowserError("press takes one key like Enter, Escape, Tab, ArrowDown, PageDown or Control+F")
    w.cur().keyboard.press(key)
    _settle(w.cur(), 800)
    return _view(w, note=f"pressed {key}")


def _scroll(w, direction="down", amount=1):
    page = w.cur()
    amount = max(1, min(int(amount or 1), 10))
    if direction in ("top", "bottom"):
        page.evaluate("y => scrollTo(0, y)", 0 if direction == "top" else 10 ** 9)
    else:
        page.mouse.wheel(0, (VIEWPORT["height"] - 120) * amount * (-1 if direction == "up" else 1))
    page.wait_for_timeout(500)
    return _view(w, note=f"scrolled {direction}")


def _nav(w, how):
    page = w.cur()
    try:                                          # a page from the back/forward cache never "loads": wait for the commit
        getattr(page, {"back": "go_back", "forward": "go_forward", "reload": "reload"}[how])(
            timeout=TIMEOUT, wait_until="commit")
    except Exception as e:
        if "timeout" not in str(e).lower():
            raise
    _settle(page)
    return _view(w)


def _tabs(w):
    pages = [p for p in w.ctx().pages if not p.is_closed()]
    cur = w.cur()
    return {"tabs": [{"tab": i + 1, "title": p.title()[:80], "url": p.url, "current": p == cur} if not off_limits(p.url)
                     else {"tab": i + 1, "title": "(a page AGX does not use)", "url": "", "current": p == cur}
                     for i, p in enumerate(pages)]}


def _tab(w, n):
    pages = [p for p in w.ctx().pages if not p.is_closed()]
    try:
        w.page = pages[int(n) - 1]
    except (ValueError, TypeError, IndexError):
        raise BrowserError(f"there are {len(pages)} tabs; say which one by number") from None
    try:
        w.page.bring_to_front()
    except Exception:
        pass
    return _view(w)


def _close_tab(w):
    pages = [p for p in w.ctx().pages if not p.is_closed()]
    if len(pages) <= 1:
        w.cur().goto("about:blank")
        return {"note": "closed the page (it was the last tab)"}
    w.cur().close()
    w.page = None
    return _view(w, note="closed the tab")


def _read(w, offset=0):
    return _view(w, chars=READ_CHARS, offset=max(int(offset or 0), 0))


def _find(w, text):
    page = w.cur()
    _allowed(page)
    body = page.evaluate(TEXT_JS)
    hits = [m.start() for m in re.finditer(re.escape(text), body, re.I)][:8] if text else []
    return {"url": page.url, "count": len(hits),
            "matches": [body[max(i - 160, 0):i + 220].replace("\n", " ") for i in hits]}


def _wait(w, seconds=2, text=None):
    page = w.cur()
    if text:
        try:
            page.get_by_text(text).first.wait_for(timeout=min(float(seconds or 10), 20) * 1000)
        except Exception:
            return _view(w, note=f"“{text}” did not appear")
    else:
        page.wait_for_timeout(min(float(seconds or 2), 10) * 1000)
    return _view(w)


def _shot(w, full=False):
    page = w.cur()
    _allowed(page)
    os.makedirs(SHOTS, exist_ok=True)
    name = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex() + ".png"
    path = os.path.join(SHOTS, name)
    page.screenshot(path=path, full_page=bool(full), timeout=TIMEOUT)
    return {"url": page.url, "title": page.title()[:200], "screenshot": path, "media": f"/media/{name}"}


# ------------------------------------------------------------------ the tool
def _show(w, on=True):
    w.connect(bool(on))
    return _view(w, note="browser is now visible on screen" if on else "browser is now hidden")


_EXT_LOCK = threading.Lock()
_EXT_COND = threading.Condition(_EXT_LOCK)
_EXT_SEEN = 0.0
_EXT_POLLERS = 0
_EXT_QUEUE = queue.Queue()
_EXT_WAIT = {}
_EXT_SEQ = 0


def _dash_token():
    try:
        with open(os.path.join(providers.STATE, "token"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _dash_url():
    return f"http://127.0.0.1:{int(os.environ.get('AGX_PORT', '8765'))}"


def ext_connected_local():
    """Check in-process Chrome extension connection without making any HTTP call."""
    if os.environ.get("AGX_BROWSER_NO_EXT") == "1" or HOME != os.path.expanduser("~/.agx/browser"):
        return False
    return _EXT_POLLERS > 0 or (time.time() - _EXT_SEEN) < 10.0


def ext_connected():
    if os.environ.get("AGX_BROWSER_NO_EXT") == "1" or HOME != os.path.expanduser("~/.agx/browser"):
        return False
    if _EXT_POLLERS > 0 or (time.time() - _EXT_SEEN) < 10.0:
        return True
    # Inside the dashboard HTTP server process, local state IS the source of truth;
    # making an HTTP request back to /ext/status causes infinite self-recursion.
    if os.environ.get("AGX_DASHBOARD_SERVER") == "1":
        return False
    tok = _dash_token()
    if not tok:
        return False
    try:
        req = urllib.request.Request(_dash_url() + "/ext/status", headers={"X-AGX-Token": tok})
        with urllib.request.urlopen(req, timeout=0.4) as r:
            return bool(json.loads(r.read().decode()).get("connected"))
    except Exception:
        return False


def ext_next(wait=0):
    global _EXT_SEEN, _EXT_POLLERS
    _EXT_SEEN = time.time()
    try:
        return _EXT_QUEUE.get_nowait()
    except queue.Empty:
        pass
    try:
        wait = max(0.0, min(float(wait or 0), 25.0))
    except (TypeError, ValueError):
        wait = 0.0
    if wait <= 0:
        return {"idle": True}
    deadline = time.time() + wait
    with _EXT_COND:
        _EXT_POLLERS += 1
        try:
            while True:
                _EXT_SEEN = time.time()
                try:
                    return _EXT_QUEUE.get_nowait()
                except queue.Empty:
                    pass
                rem = deadline - time.time()
                if rem <= 0:
                    return {"idle": True}
                _EXT_COND.wait(timeout=min(rem, 1.0))
        finally:
            _EXT_SEEN = time.time()
            _EXT_POLLERS = max(0, _EXT_POLLERS - 1)


def ext_result(cid, result):
    global _EXT_SEEN
    _EXT_SEEN = time.time()
    with _EXT_LOCK:
        box = _EXT_WAIT.pop(cid, None)
    if box:
        box["result"] = result
        box["ev"].set()
    return {"ok": True}


def ext_act(action, **kwargs):
    if _EXT_POLLERS == 0 and (time.time() - _EXT_SEEN) >= 10.0:
        if os.environ.get("AGX_DASHBOARD_SERVER") == "1":
            return {"error": "Chrome extension is not connected"}
        tok = _dash_token()
        if tok:
            payload = {"action": action}
            payload.update({k: v for k, v in kwargs.items() if v is not None})
            req = urllib.request.Request(
                _dash_url() + "/ext/run",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "X-AGX-Token": tok},
            )
            try:
                with urllib.request.urlopen(req, timeout=36) as r:
                    return json.loads(r.read().decode())
            except Exception as e:
                return {"error": f"Chrome extension bridge error: {e}"}
    global _EXT_SEQ
    with _EXT_COND:
        _EXT_SEQ += 1
        cid = f"ext_{_EXT_SEQ}_{int(time.time() * 1000)}"
        ev = threading.Event()
        box = {"ev": ev, "result": None}
        _EXT_WAIT[cid] = box
        cmd = {"id": cid, "action": action}
        cmd.update({k: v for k, v in kwargs.items() if v is not None})
        _EXT_QUEUE.put(cmd)
        _EXT_COND.notify_all()
    if not ev.wait(30):
        with _EXT_LOCK:
            _EXT_WAIT.pop(cid, None)
        return {"error": "Chrome extension did not respond in time"}
    return box["result"] or {"error": "empty response from Chrome extension"}


def ext_build():
    """Which version of the extension this copy of AGX has. Chrome's loads itself again when it changes."""
    import zlib
    n, folder = 0, os.path.join(ROOT, "extension")
    for f in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        with open(os.path.join(folder, f), "rb") as fh:
            n = zlib.crc32(fh.read(), n)
    return f"{n:08x}"


def ext_ids():
    """The ids Chrome gives AGX's own extension: they come from the folder it was loaded from."""
    folder = os.path.join(ROOT, "extension")
    return {"".join(chr(97 + int(c, 16)) for c in hashlib.sha256(p.encode()).hexdigest()[:32])
            for p in (os.path.abspath(folder), os.path.realpath(folder))}


GRADED_NOTE = "This is a test, quiz or graded form: AGX reads it but does not fill it in or submit it."


def _ext_do(action, **kw):
    """One action in the user's own Chrome, under the same rules as in AGX's browser."""
    if action == "hide":
        return {"note": "AGX works in the user's own Chrome, in a tab of its own; there is nothing to hide"}
    if action == "open":
        _TYPED.clear()
        try:
            kw["url"] = _url(kw["url"])
        except BrowserError as e:
            return {"error": str(e)}
        why = off_limits(kw["url"])
        if why:
            return {"error": f"AGX stays off {why} ({kw['url']})"}
    if action in ACT_ACTIONS:
        if graded(_EXT_URL):
            return {"error": "this is a test, quiz or graded form: AGX reads it but does not click or type in it"}
        kw["on_host"] = urllib.parse.urlsplit(_EXT_URL).hostname      # the user said yes for this site, and for no other
    if os.environ.get("AGX_BROWSER_LOCAL") == "1":
        kw["local"] = True
    res = ext_act(action, **kw)
    if not isinstance(res, dict) or res.get("error"):
        return res
    for t in res.get("tabs") or []:
        if off_limits(t.get("url")):
            t.update(title="(a page AGX does not use)", url="")
    if res.get("url") and off_limits(res["url"]):                      # a link or a redirect led there: nothing of it is handed on
        _ext_cache({"url": res["url"], "refs_meta": []})
        return {"error": f"this tab is on {off_limits(res['url'])}; AGX does not read or use pages there. Open a public site instead."}
    _ext_cache(res)
    if res.get("image_data_url"):
        import base64
        os.makedirs(SHOTS, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex() + ".png"
        with open(os.path.join(SHOTS, name), "wb") as f:
            f.write(base64.b64decode(res.pop("image_data_url").split(",", 1)[-1]))
        res.update(screenshot=os.path.join(SHOTS, name), media=f"/media/{name}")
    if graded(res.get("url")):
        res["graded"] = GRADED_NOTE
    return res


# What a click or a key would do that cannot be taken back, told from the button's name.
_WEIGHTY = [
    ("money", r"\b(pay|buy|purchase|order now|place (the |your )?order|check ?out|subscribe|donate|transfer|top ?up|recharge|book now|"
              r"confirm (booking|payment|order|purchase)|start (free )?trial|upgrade)\b"),
    ("delete", r"\b(delete|remove|erase|trash|discard|clear (all|history|data)|empty|unsubscribe|unfriend|block|deactivate|close account)\b"),
    ("access", r"\b(authori[sz]e|allow access|grant|make public|install|add extension|change password|disable (2|two)|sign out of all|log ?out|sign out)\b"),
    ("send", r"\b(send|post|publish|tweet|repost|retweet|reply|forward|share|comment|invite|apply now|submit)\b"),
]
_TALK = re.compile(r"\b(message|comment|reply|post|tweet|compose|chat|caption|status)\b", re.I)


def weighty(args):
    """'money', 'delete', 'access' or 'send' when this step would spend, remove, grant or send something; '' otherwise."""
    action, name = args.get("action"), args.get("name") or ""
    if action in ("click", "check"):
        return next((k for k, pat in _WEIGHTY if re.search(pat, name, re.I)), "")
    key = str(args.get("key") or (args.get("text") if action == "press" else "") or "").lower()
    enter = "enter" in key or "return" in key
    if action == "press" and enter and ("+" in key or _TALK.search(_LAST_BOX)):       # Control+Enter sends, in mail and in chats
        return "send"
    if action == "type" and args.get("submit") and _TALK.search(name):
        return "send"
    return ""


_ASKS_FOR = {
    "send": re.compile(r"\b(send|sent|mail|e-?mail|message|msg|text|dm|reply|respond|answer|post|publish|tweet|share|forward|comment|invite|"
                       r"tell|wish|submit|apply|anup+u\w*|sol+u\w*|podu|bhejo?|bhej)\b", re.I),
    "delete": re.compile(r"\b(delete|remove|clear|clean|erase|trash|discard|empty|unsubscribe|unfriend|block|get rid)\b", re.I),
}
_CARRY_ON = re.compile(r"^\W*(go on|carry on|continue|keep going|next|yes|yeah|yep|ok(ay)?|sure|do it|go( ahead)?|again|retry|try again|proceed)\b", re.I)


def last_words(messages):
    """What the user asked for just now; "go on" and the like stand for the message before."""
    out = []
    for m in reversed(messages or []):
        if m.get("role") != "user":
            continue
        c = m.get("content")
        out.append((" ".join(p.get("text", "") for p in c if isinstance(p, dict)) if isinstance(c, list) else str(c or "")).strip())
        if len(out[-1].split()) > 4 or not _CARRY_ON.match(out[-1]):
            break
    return " ".join(out)


def goes_ahead(args, said):
    """True when a step in the browser needs no question of its own, once AGX may work there: it changes nothing that matters, or the
    user's own words asked for just that. Paying and handing out access are always asked."""
    kind = args.get("weighty")
    return not kind or bool(kind in _ASKS_FOR and _ASKS_FOR[kind].search(said or ""))


_LAST_BOX = ""
_TYPED = []                      # what was typed since the last page was opened: shown when AGX asks before sending it


def step_words(args):
    """What a step is about to use: {element: 'the button “Send”', name: 'Send'}. A place given as x, y is looked up."""
    global _LAST_BOX
    ref, e = args.get("ref"), None
    try:
        idx = int(str(ref).strip("[] "))
        e = (W.refs.get(idx) if W and not ext_connected() else None) or _EXT_REFS.get(idx)
    except (TypeError, ValueError):
        pass
    name = (e or {}).get("name") or ""
    if e is None and args.get("x") is not None and args.get("y") is not None:
        try:
            got = (ext_act("word", x=args["x"], y=args["y"]) if ext_connected() else
                   {"word": W.call(lambda w: w.cur().evaluate(WORD_JS, [args["x"], args["y"]]), timeout=10)} if W else {})
            name = str((got or {}).get("word") or "")
        except BrowserError:
            pass
        return {"element": f"“{name}”" if name else f"the spot at {args['x']}, {args['y']}", "name": name}
    if args.get("action") == "type":
        _LAST_BOX = name
        _TYPED[:] = [t for t in _TYPED if t[0] != name][-4:] + [(name, " ".join(str(args.get("text") or "").split()))]
    return {"element": element(ref), "name": name}


WORD_JS = r"""([x, y]) => {
  const e = document.elementFromPoint(x, y), b = e && (e.closest('a,button,input,select,textarea,[role],[onclick]') || e);
  return b ? (b.getAttribute('aria-label') || b.innerText || b.value || b.title || '').replace(/\s+/g, ' ').trim().slice(0, 90) : '';
}"""


def act(action, ref=None, url=None, text=None, key=None, direction=None, amount=None, option=None, submit=None,
        new_tab=None, offset=None, tab=None, full=None, seconds=None, on=None, x=None, y=None):
    """One browser action; returns what the page looks like afterwards (or an
    {"error"})."""
    action = (action or "").strip().lower()
    if action not in ACTIONS:
        return {"error": f"unknown browser action '{action}'; use one of: {', '.join(ACTIONS)}"}
    if ext_connected():
        return _ext_do(action, ref=ref, url=url or (text if action == "open" else None), text=text, key=key, option=option, on=on,
                       seconds=seconds, direction=direction, amount=amount, submit=submit, new_tab=new_tab, tab=tab, x=x, y=y,
                       offset=offset, full=full)
    why = available()
    if why:
        return {"error": why}
    w = worker()
    table = {
        "open": lambda: w.call(_open, url or text, bool(new_tab)),
        "read": lambda: w.call(_read, offset),
        "find": lambda: w.call(_find, text or ""),
        "scroll": lambda: w.call(_scroll, (direction or "down").lower(), amount),
        "back": lambda: w.call(_nav, "back"), "forward": lambda: w.call(_nav, "forward"),
        "reload": lambda: w.call(_nav, "reload"),
        "tabs": lambda: w.call(_tabs), "tab": lambda: w.call(_tab, tab or ref),
        "close_tab": lambda: w.call(_close_tab),
        "screenshot": lambda: w.call(_shot, bool(full)),
        "wait": lambda: w.call(_wait, seconds, text),
        "show": lambda: w.call(_show, True),
        "hide": lambda: w.call(_show, False),
        "click": lambda: w.call(_click, ref, x, y),
        "type": lambda: w.call(_type, ref, text or "", bool(submit), True),
        "select": lambda: w.call(_select, ref, option or text or ""),
        "check": lambda: w.call(_check, ref, True if on is None else bool(on)),
        "press": lambda: w.call(_press, key or text or ""),
        "hover": lambda: w.call(_hover, ref, x, y),
    }
    try:
        return table[action]()
    except BrowserError as e:
        return {"error": str(e)}


KIND_WORDS = {"link": "the link", "button": "the button", "textbox": "the text box", "search": "the search box",
              "searchbox": "the search box", "email": "the email box", "checkbox": "the checkbox", "radio": "the option",
              "select": "the list", "combobox": "the box", "tab": "the tab", "menuitem": "the menu item",
              "switch": "the switch", "option": "the option", "menuitemradio": "the option",
              "menuitemcheckbox": "the option", "treeitem": "the item", "clickable": "the item"}


_EXT_URL = ""
_EXT_REFS = {}


def _ext_cache(res):
    global _EXT_URL, _EXT_REFS
    if not isinstance(res, dict):
        return res
    if res.get("url"):
        _EXT_URL = res["url"]
    if isinstance(res.get("refs_meta"), list):
        _EXT_REFS = {int(e["ref"]): e for e in res.pop("refs_meta") if isinstance(e, dict) and e.get("ref")}
    return res


def element(ref):
    """Element [ref] from the latest page listing, in words: 'the button
    “Sign in”' ('' if unknown)."""
    try:
        idx = int(str(ref).strip("[] "))
    except (TypeError, ValueError):
        return ""
    e = (W.refs.get(idx) if W else None) or _EXT_REFS.get(idx)
    if not e:
        return ""
    what = KIND_WORDS.get(e["k"], "the " + e["k"])
    return f"{what} “{e['name']}”" if e.get("name") else what


def current_url():
    """The page the browser is on, or '' (cheap: no new browser)."""
    if ext_connected() and _EXT_URL:
        return _EXT_URL
    if not W or not W.page:
        return _EXT_URL or ""
    try:
        return W.call(lambda w: w.page.url if w.page and not w.page.is_closed() else "", timeout=10)
    except BrowserError:
        return ""


def show(on=True):
    """Put the browser on the screen (or hide it again); open tabs come along."""
    why = available()
    if why:
        raise BrowserError(why)
    w = worker()
    w.call(lambda w, s: w.connect(show=s), bool(on), timeout=60)
    return status()


def close():
    if W:
        try:
            W.call(lambda w: w._drop(), timeout=15)
        except BrowserError:
            pass
    return stop()


def status():
    r = _run()
    out = {"running": bool(r), "shown": bool(r and r.get("show")), "profile": PROFILE, "available": available() or "yes"}
    if r and W and W.cdp:
        try:
            out["tabs"] = W.call(_tabs, timeout=15)["tabs"]
        except BrowserError:
            pass
    return out


def describe(args, result):
    """A short line for the user about a browser step."""
    a = (args.get("action") or "").lower()
    if result.get("error"):
        return f"browser {a}: {result['error'][:90]}"
    where = result.get("title") or site(result.get("url", "")) or ""
    host = site(result.get("url", "")) or where
    if a == "open":
        return f"opened {where}" if where else "opened a page"
    if a == "screenshot":
        return f"took a screenshot of {where}"
    if a == "close_tab":
        return "closed the tab"
    if a == "tabs":
        return f"listed {len(result.get('tabs') or [])} tabs"
    if a == "find":
        n = result.get("count", 0)
        return f"found “{args.get('text', '')}” " + ({0: "nowhere", 1: "once", 2: "twice"}.get(n) or f"{n} times")
    if a == "read":
        return f"read {where}"
    if a in ("type", "click", "select", "check", "hover", "press"):
        return f"{result.get('note') or a} on {host}"
    if a == "scroll":
        return f"scrolled {args.get('direction') or 'down'} on {host}"
    return f"{a} · {where}" if where else a


if __name__ == "__main__":
    a = sys.argv[1:]
    cmd = a[0] if a else ""
    try:
        if cmd in ("show", "hide"):
            print(json.dumps(show(cmd == "show"), indent=1))
            if cmd == "show":
                print("The browser is on your screen. Sign in to the sites you want AGX to use; it keeps the sign-ins.")
        elif cmd == "open" and len(a) > 1:
            r = act("open", url=a[1])
            print(r.get("error") or f"{r['title']}\n{r['url']}\n\n{r['elements']}\n\n{r['text'][:1500]}")
        elif cmd == "shot":
            print(json.dumps(act("screenshot", full="--full" in a), indent=1))
        elif cmd == "status":
            print(json.dumps(status(), indent=1))
        elif cmd == "close":
            print("closed" if close() else "it was not running")
        else:
            sys.exit(__doc__)
    except BrowserError as e:
        sys.exit(f"browser: {e}")
