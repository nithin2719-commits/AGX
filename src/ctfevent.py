"""The CTF autopilot: a whole event on its own, for platforms that run CTFd.

`agx ctf auto https://ctf.example.org` lists the challenges, downloads their files, works on one after the other with
the solver (ctfagent), hands flags in when it is allowed to, and comes back to the ones it did not get, with more time
in each round. It asks nothing while it works. What it did is kept in ~/ctf_runs/events/<host>/, so it can be stopped
and started again at any point.

It never does more on the platform than a player would: read challenges, download their files, submit a flag. Flags are
handed in only when you allowed that for this event, only when the solver has proof that they came out of the
challenge, and never more than a few per challenge. Many events forbid automated solving: read the rules first.
"""
import html
import http.cookiejar
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import ctfengine

ROUNDS = (10, 20, 40, 90)                      # minutes for a challenge in the first round, the second, ...; the last one repeats
TRIES = 3                                      # wrong flags handed in for one challenge before it is left to you
BIGGEST = 500_000_000                          # bytes of one file
AGENT = "AGX"


class EventError(Exception):
    """Something about the platform that the person has to know, in words for them."""


class _SameHost(urllib.request.HTTPRedirectHandler):
    """The token goes to the event and to nobody it redirects to."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            new.headers.pop("Authorization", None)
            new.unredirected_hdrs.pop("Authorization", None)
        return new


class CTFd:
    """The few calls of CTFd's API that a player's browser makes too."""

    def __init__(self, url, token):
        u = urllib.parse.urlsplit(url if "//" in url else "https://" + url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise EventError("give the address of the event, like https://ctf.example.org")
        path = re.sub(r"/(challenges|login|scoreboard|users|teams|settings|rules).*$", "", u.path).rstrip("/")
        self.base, self.host, self.token = f"{u.scheme}://{u.netloc}{path}", u.netloc, token
        self.open = urllib.request.build_opener(_SameHost(), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())).open

    def _get(self, path, body=None, timeout=30):
        req = urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode())
        for k, v in (("Authorization", f"Token {self.token}"), ("Content-Type", "application/json"), ("User-Agent", AGENT)):
            req.add_header(k, v)
        for wait in (5, 15, 45, 0):
            try:
                with self.open(req, timeout=timeout) as r:
                    raw = r.read(20_000_000)
                try:
                    return json.loads(raw)
                except ValueError:
                    raise EventError("the event did not answer like CTFd does: is the address right, and is the token still valid?") from None
            except urllib.error.HTTPError as e:
                if e.code == 429 or e.code >= 500:
                    if wait:
                        try:
                            wait = min(120, max(wait, int(e.headers.get("Retry-After") or 0)))
                        except ValueError:
                            pass
                        time.sleep(wait)
                        continue
                if e.code in (400, 403) and body is not None:      # a refused submission says why in its body
                    try:
                        return json.loads(e.read(100_000))
                    except ValueError:
                        pass
                raise EventError({401: "the event does not accept this token", 403: "the event refuses: it may not have started, may be over, "
                                  "or this account may not take part", 404: "this is not a CTFd event, or its address is different"}
                                 .get(e.code, f"the event answered with an error ({e.code})")) from None
            except (urllib.error.URLError, OSError) as e:
                if not wait:
                    raise EventError(f"the event cannot be reached: {getattr(e, 'reason', e)}") from None
                time.sleep(min(wait, 15))

    def challenges(self):
        got = self._get("/api/v1/challenges")
        if not got.get("success"):
            raise EventError("the event did not list its challenges")
        return got["data"]

    def challenge(self, cid):
        return self._get(f"/api/v1/challenges/{int(cid)}")["data"]

    def submit(self, cid, flag):
        """(status, message): correct, incorrect, already_solved, ratelimited, paused ..."""
        got = self._get("/api/v1/challenges/attempt", {"challenge_id": int(cid), "submission": flag}).get("data") or {}
        return str(got.get("status") or "unknown"), str(got.get("message") or "")

    def download(self, path, folder):
        """One file of a challenge. It has to come from the event's own address or one the event links to over http(s)."""
        url = urllib.parse.urljoin(self.base + "/", path)
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("http", "https"):
            raise EventError(f"not a web address: {url[:80]}")
        name = re.sub(r"[^\w.+-]+", "_", os.path.basename(urllib.parse.unquote(u.path))).strip(".") or "file"
        dst, req = os.path.join(folder, name[:120]), urllib.request.Request(url, headers={"User-Agent": AGENT})
        if u.netloc == self.host:
            req.add_header("Authorization", f"Token {self.token}")
        try:
            with self.open(req, timeout=60) as r, open(dst + ".part", "wb") as fh:
                size = 0
                while True:
                    piece = r.read(1 << 20)
                    if not piece:
                        break
                    size += len(piece)
                    if size > BIGGEST:
                        raise EventError(f"{name} is larger than {BIGGEST // 1_000_000} MB")
                    fh.write(piece)
        except OSError as e:
            raise EventError(f"{name} could not be downloaded: {e}") from None
        os.replace(dst + ".part", dst)
        return dst


def plain(text):
    """A description as a person reads it: CTFd sends Markdown mixed with HTML. Links keep their address."""
    text = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", text or "")
    text = re.sub(r"""(?is)<a\b[^>]*?href=["']([^"']+)["'][^>]*>(.*?)</a>""",
                  lambda m: m.group(2) if m.group(1) in m.group(2) else f"{m.group(2)} ({m.group(1)})", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|li|pre|h\d)>", "\n", text)
    text = re.sub(r"(?s)</?[a-zA-Z][^<>]*>", "", text)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(text)).strip()


def target_of(text):
    """The address of a challenge's service, from what the event says about how to connect."""
    m = re.search(r"https?://[^\s<>\"')]+", text or "")
    if m:
        return m.group(0).rstrip(".,")
    m = re.search(r"\b(?:nc|ncat|netcat)\s+(?:-\S+\s+)*([\w.-]+)\s+(\d{2,5})\b", text or "") or re.search(r"\b([\w-]+(?:\.[\w-]+)+):(\d{2,5})\b", text or "")
    return f"{m.group(1)}:{m.group(2)}" if m else ""


# ------------------------------------------------------------------ the event
def folder(host):
    return os.path.join(ctfengine.RUNS_ROOT, "events", re.sub(r"[^\w.-]+", "_", host))


def load(host):
    try:
        with open(os.path.join(folder(host), "event.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def token(host, new=""):
    """The access token for an event, kept beside its state and readable by you only."""
    path = os.path.join(folder(host), "token")
    if new:
        os.makedirs(folder(host), mode=0o700, exist_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as fh:
            fh.write(new.strip())
        return new.strip()
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def until(text, now=None):
    """The moment meant by "07:00" (the next one), "3h" or "90m"."""
    now = time.time() if now is None else now
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([hm])", text)
    if m:
        return now + float(m.group(1)) * (3600 if m.group(2) == "h" else 60)
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text)
    if not m:
        raise EventError("say when to stop as 07:00, 3h or 90m")
    t = time.localtime(now)
    at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, int(m.group(1)), int(m.group(2)), 0, 0, 0, -1))
    return at if at > now else time.mktime((t.tm_year, t.tm_mon, t.tm_mday + 1, int(m.group(1)), int(m.group(2)), 0, 0, 0, -1))


def events():
    """What is known of every event, the latest first."""
    root, out = os.path.join(ctfengine.RUNS_ROOT, "events"), []
    for n in os.listdir(root) if os.path.isdir(root) else []:
        e = load(n)
        if e:
            out.append(e)
    return sorted(out, key=lambda e: e.get("at", 0), reverse=True)


class Autopilot:
    """Works through an event. `say(text)` is told what happens; `start(run, options)` solves one challenge and is there
    so that the terminal can show its card (by default ctfagent.solve)."""

    def __init__(self, site, *, submit=False, only=(), skip=(), minutes=0, local=False, model="", lanes=0, say=lambda t: None, start=None):
        self.site, self.may_submit, self.minutes, self.say = site, submit, minutes, say
        self.only, self.skip = [w.lower() for w in only], [w.lower() for w in skip]
        self.opts = {"local": local, "model": model, **({"lanes": lanes} if lanes else {})}
        self.start = start or self._solve
        self.dir, self.over, self.run, self.late = folder(site.host), threading.Event(), None, False
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        old = load(site.host)
        self.state = {"host": site.host, "url": site.base, "submit": submit, "challenges": old.get("challenges") or {}}

    def _solve(self, run, opts):
        import ctfagent
        return ctfagent.solve(run, verbose=self.say, **opts)

    def save(self):
        self.state["at"] = time.time()
        path = os.path.join(self.dir, "event.json")
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(self.state, fh, indent=1)
        os.replace(path + ".tmp", path)

    def stop(self):
        self.over.set()
        if self.run is not None:
            self.run.stop()

    # -- which one next
    def refresh(self):
        """What the event offers now: new challenges appear during an event, and teammates solve some."""
        for c in self.site.challenges():
            mine = self.state["challenges"].setdefault(str(c["id"]), {"rounds": 0, "wrong": [], "status": "open"})
            mine.update(id=c["id"], name=str(c.get("name") or c["id"]), category=str(c.get("category") or ""),
                        value=int(c.get("value") or 0), solves=int(c.get("solves") or 0))
            if c.get("solved_by_me") and mine["status"] != "solved":
                mine["status"] = "solved"
        self.save()

    def wanted(self, c):
        named = lambda words: any(w in (c["name"].lower(), c["category"].lower(), str(c["id"])) for w in words)
        return (not self.only or named(self.only)) and not named(self.skip)

    def queue(self):
        """Open challenges: the least tried first, and among those the ones most teams have solved."""
        return sorted((c for c in self.state["challenges"].values() if c["status"] == "open" and self.wanted(c)),
                      key=lambda c: (c["rounds"], -c["solves"], c["value"], c["name"]))

    # -- one challenge
    def prepare(self, c):
        """(CTFRun, options): a new run the first time, afterwards the old one with everything it knows."""
        import ctfagent
        if c.get("run"):
            again = ctfagent.reopen(c["run"])
            if again:
                run, opts = again
                run.bb.wrong = list(dict.fromkeys(run.bb.wrong + c["wrong"]))
                return run, {**opts, **self.opts}
        d = self.site.challenge(c["id"])
        connect, text = plain(d.get("connection_info") or ""), plain(d.get("description") or "")
        text = "\n\n".join(t for t in (f"{c['name']} ({c['category']}, {c['value']} points)", text, connect) if t)
        hints = [plain(h["content"]) for h in d.get("hints") or [] if isinstance(h, dict) and h.get("content")]     # only those already open
        if hints:
            text += "\n\nHints:\n" + "\n".join(hints)
        into = os.path.join(self.dir, "files", str(int(c["id"])))
        os.makedirs(into, exist_ok=True)
        files = []
        for f in d.get("files") or []:
            try:
                files.append(self.site.download(f, into))
            except EventError as e:
                self.say(str(e))
        kind = self.kind(c["category"])
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", c["name"])[:36].strip("_.") or "challenge"
        run = ctfengine.CTFRun(f"{slug}-{int(time.time() * 1000) % 100000000}", category=kind, description=text,
                               target=target_of(connect) or target_of(text), flag_regex="", files=files, name=c["name"])
        c["run"] = run.id
        return run, dict(self.opts)

    @staticmethod
    def kind(category):
        """An event's own category name as one of ours."""
        for ours, words in (("web", "web"), ("pwn", "pwn|binary|exploit"), ("rev", "rev"), ("crypto", "crypto"),
                            ("forensics", "forensic|stego|steg|dfir|network"), ("osint", "osint"), ("misc", "misc|jail|program|warm|sanity")):
            if re.search(words, category, re.I):
                return ours
        return "auto"

    def limit(self, c):
        return 60 * (self.minutes or ROUNDS[min(c["rounds"], len(ROUNDS) - 1)])

    def work(self, c):
        self.run, opts = self.prepare(c)
        limit = self.limit(c)
        self.say(f"{c['name']} · {c['category']} · {c['value']} points · up to {limit // 60:.0f} minutes")
        self.save()
        end, self.late = time.time() + limit, False

        def enough():
            self.late = True
            if self.run is not None:
                self.run.stop()
        while not self.over.is_set():
            timer = threading.Timer(max(1, end - time.time()), enough)
            timer.daemon = True
            timer.start()
            try:
                flag = (self.start(self.run, opts) or {}).get("flag") or ""
            finally:
                timer.cancel()
            if not flag:
                break
            c["flag"] = flag
            if not self.may_submit:
                c["status"] = "found"
                self.say(f"{c['name']}: {flag}")
                break
            if self.hand_in(c, flag) or c["status"] != "open" or time.time() > end - 30:
                break
            self.run, opts = self.prepare(c)                      # refused: on with it in the time that is left
        c["rounds"] += 1
        self.run = None
        self.save()

    def hand_in(self, c, flag):
        """Submit it. True when the challenge is done."""
        for _ in range(4):
            status, message = self.site.submit(c["id"], flag)
            if status != "ratelimited":
                break
            self.say("the event asks to wait before the next flag")
            if self.over.wait(65):
                break
        if status in ("correct", "already_solved"):
            c["status"] = "solved"
            self.say(f"{c['name']}: solved with {flag}")
            return True
        if status == "incorrect":
            c["wrong"].append(flag)
            c.pop("flag", None)
            self.say(f"{c['name']}: the event says {flag} is wrong ({len(c['wrong'])} of {TRIES})")
            if len(c["wrong"]) >= TRIES:
                c["status"] = "yours"
                self.say(f"{c['name']}: {TRIES} wrong flags, so it is left to you")
            return False
        c["status"] = "found"                                      # paused, over, out of attempts: keep it for you
        self.say(f"{c['name']}: {flag} could not be handed in ({message or status})")
        return True

    # -- all of them
    def go(self, until=0):
        """Until everything is solved, it is stopped, or the time `until` has come."""
        failed = 0
        while not self.over.is_set() and not (until and time.time() >= until):
            try:
                self.refresh()
                todo = self.queue()
                if not todo:
                    break
                if until:
                    left = threading.Timer(max(1, until - time.time()), self.stop)
                    left.daemon = True
                    left.start()
                try:
                    self.work(todo[0])
                finally:
                    if until:
                        left.cancel()
                failed = 0
            except EventError as e:
                failed += 1
                self.say(str(e))
                if failed >= 5:
                    raise
                self.over.wait(60 * failed)
        self.save()
        return self.state

    def summary(self):
        cs = [c for c in self.state["challenges"].values() if self.wanted(c)]
        n = lambda s: sum(c["status"] == s for c in cs)
        parts = [f"{n('solved')} of {len(cs)} solved"]
        if n("found"):
            parts.append(f"{n('found')} flag{'s' if n('found') != 1 else ''} for you to hand in")
        if n("yours"):
            parts.append(f"{n('yours')} left to you after wrong flags")
        return " · ".join(parts)
