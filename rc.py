#!/usr/bin/env python3
"""Remote control: carry on with a running agx from your phone.

Type /rc in agx (or start it with `agx rc`) and walk away. From then on:

- what the assistant does shows up on your phone - in Telegram, and on the web
  app's Remote page: your messages, the tools it uses, its answers;
- its questions ("Run this command in ~/proj?", "Let AGX click [9] button
  "Sign in" on github.com?") come with buttons, and the first answer wins: a
  key in the terminal or a tap on the phone;
- what you send from the phone is agx's next message, and /stop stops a reply.

The hub lives in the dashboard (POST /rc, with the dashboard token); agx and
the phone both talk to it, so it works over the tailnet too. Sessions that stop
checking in for two minutes are dropped.
"""
import json, os, queue, secrets, threading, time, urllib.error, urllib.request

KEEP_EVENTS = 400
GONE_AFTER = 120            # seconds without a poll before a session is dropped
POLL_MAX = 25


# ================================================================== the hub (in the dashboard)
LOCK = threading.Condition()
SESSIONS = {}
LISTENERS = []              # fn(session_public, event): the Telegram gateway


class Session:
    def __init__(self, name, cwd, kind):
        self.id = secrets.token_hex(4)
        self.name, self.cwd, self.kind = (name or "agx")[:60], (cwd or "")[:300], kind or "terminal"
        self.created = self.seen = time.time()
        self.events, self.seq = [], 0
        self.inbox, self.pending = [], {}
        self.busy = False

    def public(self):
        return {"id": self.id, "name": self.name, "cwd": self.cwd, "kind": self.kind, "busy": self.busy,
                "since": int(self.created), "seen": int(self.seen), "pending": list(self.pending.values()),
                "last": self.seq}


def _sweep():
    now = time.time()
    for sid in [k for k, s in SESSIONS.items() if now - s.seen > GONE_AFTER]:
        s = SESSIONS.pop(sid)
        _emit(s, {"type": "closed", "why": "stopped checking in"})


_OUT = queue.Queue()        # events for the listeners, in order, on one thread


def _deliver():
    while True:
        fn, pub, ev = _OUT.get()
        try:
            fn(pub, ev)
        except Exception:
            pass


threading.Thread(target=_deliver, daemon=True, name="rc-listeners").start()


def _emit(s, ev):
    s.seq += 1
    ev = dict(ev, seq=s.seq, at=int(time.time()))
    s.events.append(ev)
    del s.events[:-KEEP_EVENTS]
    LOCK.notify_all()
    pub = s.public()
    for fn in list(LISTENERS):
        _OUT.put((fn, pub, ev))
    return ev


def _clean(ev):
    """Only the fields a phone needs, trimmed: events come from a client."""
    t = str(ev.get("type") or "")
    out = {"type": t}
    for k, n in (("text", 12000), ("summary", 300), ("question", 400), ("preview", 3000), ("model", 120),
                 ("aid", 40), ("answer", 4), ("media", 200), ("from", 20), ("error", 300)):
        if ev.get(k) is not None:
            out[k] = str(ev[k])[:n]
    if "busy" in ev:
        out["busy"] = bool(ev["busy"])
    return out


def handle(body):
    """POST /rc: one operation on the hub."""
    op = str(body.get("op") or "")
    sid = str(body.get("id") or "")
    with LOCK:
        _sweep()
        if op == "open":
            s = Session(str(body.get("name") or ""), str(body.get("cwd") or ""), str(body.get("kind") or ""))
            SESSIONS[s.id] = s
            _emit(s, {"type": "opened"})
            return {"id": s.id}
        if op == "list":
            return {"sessions": [s.public() for s in sorted(SESSIONS.values(), key=lambda s: -s.created)]}
        s = SESSIONS.get(sid)
        if not s:
            return {"error": "gone"}
        if op == "close":
            SESSIONS.pop(sid, None)
            _emit(s, {"type": "closed", "why": "closed in the terminal"})
            return {"ok": True}
        if op == "push":
            s.seen = time.time()
            for ev in (body.get("events") or [])[:200]:
                if not isinstance(ev, dict):
                    continue
                ev = _clean(ev)
                if ev["type"] == "ask" and ev.get("aid"):
                    s.pending[ev["aid"]] = ev
                elif ev["type"] == "asked":
                    if ev.get("aid") not in s.pending:
                        continue                    # answered from the phone already: said once
                    s.pending.pop(ev.get("aid"), None)
                elif ev["type"] == "status":
                    s.busy = ev.get("busy", False)
                _emit(s, ev)
            return {"ok": True}
        if op == "poll":                          # the terminal waits here for the phone
            s.seen = time.time()
            end = time.time() + min(float(body.get("wait") or 0), POLL_MAX)
            while not s.inbox and time.time() < end and sid in SESSIONS:
                LOCK.wait(max(end - time.time(), 0.05))
            got, s.inbox = s.inbox, []
            s.seen = time.time()
            return {"commands": got}
        if op == "feed":                          # a phone or web page waits here for news
            since = int(body.get("since") or 0)
            end = time.time() + min(float(body.get("wait") or 0), POLL_MAX)
            while s.seq <= since and time.time() < end and sid in SESSIONS:
                LOCK.wait(max(end - time.time(), 0.05))
            return {"session": s.public(), "events": [e for e in s.events if e["seq"] > since]}
        if op == "send":
            text = str(body.get("text") or "").strip()[:8000]
            if not text:
                return {"error": "empty message"}
            s.inbox.append({"type": "message", "text": text, "from": str(body.get("from") or "phone")[:20]})
            LOCK.notify_all()
            return {"ok": True}
        if op == "answer":
            aid, ans = str(body.get("aid") or ""), str(body.get("answer") or "n")[:1]
            if aid not in s.pending:
                return {"error": "already answered"}
            s.pending.pop(aid)
            s.inbox.append({"type": "answer", "aid": aid, "answer": ans if ans in "yna" else "n"})
            _emit(s, {"type": "asked", "aid": aid, "answer": ans, "from": str(body.get("from") or "phone")[:20]})
            return {"ok": True}
        if op == "stop":
            s.inbox.append({"type": "stop"})
            LOCK.notify_all()
            return {"ok": True}
    return {"error": f"unknown op {op!r}"}


def sessions():
    return handle({"op": "list"})["sessions"]


# ================================================================== the client (in agx)
class Client:
    """agx's side: pushes what happens, polls for the phone's messages and
    answers. Callbacks run on the poll thread.

    Two threads talk to the hub: one sends events in small batches, one
    waits for the phone. Events wait in a list until they are delivered (a
    failed batch goes back to the front and is tried again), only one batch
    is ever in flight, and after a dashboard restart exactly one new session
    is opened, never after close()."""

    KEEP = 500                                   # events kept while the dashboard cannot be reached

    def __init__(self, url, token, name, cwd, on_message, on_answer, on_stop):
        self.url, self.token = url.rstrip("/"), token
        self.name, self.cwd = name, cwd
        self.on_message, self.on_answer, self.on_stop = on_message, on_answer, on_stop
        self.id = None
        self.pending = []
        self.cv = threading.Condition()
        self.send_lock = threading.Lock()        # one batch in flight; close() waits for it
        self.id_lock = threading.Lock()
        self.closed = threading.Event()
        self.error = ""

    def _post(self, body, timeout=15):
        req = urllib.request.Request(self.url + "/rc", data=json.dumps(body).encode(),
                                     headers={"X-AGX-Token": self.token, "Content-Type": "application/json",
                                              "User-Agent": "agx-rc"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            got = json.loads(r.read())
        if not isinstance(got, dict):
            raise ValueError("the dashboard sent something that is not a JSON object")
        return got

    def start(self):
        got = self._post({"op": "open", "name": self.name, "cwd": self.cwd, "kind": "terminal"})
        self.id = got.get("id")
        if not self.id:
            raise RuntimeError(got.get("error") or "the dashboard did not open a session")
        threading.Thread(target=self._poll, daemon=True, name="rc-poll").start()
        threading.Thread(target=self._send, daemon=True, name="rc-send").start()
        return self.id

    def push(self, **ev):
        if self.closed.is_set():
            return
        with self.cv:
            self.pending.append(ev)
            del self.pending[:-self.KEEP]
            self.cv.notify()

    def asking(self, question, preview=None):
        aid = secrets.token_hex(4)
        text = preview[0] if isinstance(preview, tuple) else preview
        self.push(type="ask", aid=aid, question=question, preview=(text or "")[:3000] or None)
        return aid

    def asked(self, aid, answer):
        self.push(type="asked", aid=aid, answer=answer, **{"from": "terminal"})

    def close(self):
        if self.closed.is_set():
            return
        self.closed.set()
        with self.cv:
            self.cv.notify_all()
        with self.send_lock:                     # the batch in flight first, then the rest, then goodbye
            with self.cv:
                batch, self.pending = self.pending, []
            try:
                self._deliver(batch)
                self._post({"op": "close", "id": self.id}, timeout=5)
            except Exception:
                pass

    def _deliver(self, batch):
        if not batch or not self.id:
            return
        sid = self.id
        got = self._post({"op": "push", "id": sid, "events": batch})
        if got.get("error") == "gone":
            if self.closed.is_set():
                return                           # closing: the session is meant to be gone
            self._reopen(sid)
            self._post({"op": "push", "id": self.id, "events": batch})

    def _reopen(self, stale):
        """The dashboard lost session `stale` (it restarted): open one new
        session, once, whichever thread notices first."""
        with self.id_lock:
            if self.closed.is_set() or self.id != stale:
                return
            got = self._post({"op": "open", "name": self.name, "cwd": self.cwd, "kind": "terminal"})
            self.id = got.get("id") or self.id

    def _send(self):
        backoff = 1
        while not self.closed.is_set():
            with self.cv:
                while not self.pending and not self.closed.is_set():
                    self.cv.wait(1)
            if self.closed.is_set():
                return
            time.sleep(0.4)                       # gather a burst into one request
            with self.send_lock:
                if self.closed.is_set():
                    return                        # close() delivers what is left
                with self.cv:
                    batch, self.pending = self.pending, []
                try:
                    self._deliver(batch)
                    self.error, backoff = "", 1
                    continue
                except Exception as e:
                    self.error = str(e)[:120]
                    with self.cv:                 # not delivered: back to the front, in order
                        self.pending = (batch + self.pending)[-self.KEEP:]
            self.closed.wait(backoff)
            backoff = min(backoff * 2, 30)

    def _poll(self):
        wait = 1
        while not self.closed.is_set():
            sid = self.id
            try:
                got = self._post({"op": "poll", "id": sid, "wait": POLL_MAX}, timeout=POLL_MAX + 15)
                wait, self.error = 1, ""
                if got.get("error") == "gone":       # the dashboard restarted: open again
                    self._reopen(sid)
                    continue
                commands = got.get("commands") or []
            except Exception as e:
                self.error = str(e)[:120]
                self.closed.wait(wait)
                wait = min(wait * 2, 30)
                continue
            for c in commands if isinstance(commands, list) else []:
                try:
                    if c.get("type") == "message":
                        self.on_message(c.get("text", ""), c.get("from", "phone"))
                    elif c.get("type") == "answer":
                        self.on_answer(c.get("aid"), c.get("answer", "n"))
                    elif c.get("type") == "stop":
                        self.on_stop()
                except Exception:
                    pass


def tee(gen, client):
    """Pass a reply's events through, telling the phone what happens."""
    text, model = "", ""
    client.push(type="status", busy=True)
    try:
        for kind, val in gen:
            if kind == "model":
                model = val
            elif kind == "delta":
                text += val
            elif kind == "tool_done":
                res = val.get("result") or {}
                client.push(type="tool", summary=val.get("summary", ""), error=val.get("error") or None,
                            media=res.get("media") if isinstance(res, dict) else None)
            elif kind == "error":
                client.push(type="error", error=str(val))
            yield kind, val
    finally:
        if text:
            client.push(type="reply", text=text, model=model)
        client.push(type="status", busy=False)
