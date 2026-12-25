#!/usr/bin/env python3
"""Talk to your AGX from your own WhatsApp, like texting a person.

This links to your real WhatsApp as a device (the same "Linked devices" feature
you use for WhatsApp Web): scan a QR once and your machine stays connected. The
dashboard service then answers you, so there is no public address, port
forwarding or webhook. A small Node helper (wa/bridge.js, using Baileys) is the
transport; this module is the brain, and it is a close sibling of tgbot.py:

  1. agx whatsapp setup      # installs the Node helper (npm install in wa/)
  2. agx whatsapp pair       # shows a QR; scan it from WhatsApp
  3. agx restart             # restart the service so it starts answering

Your command channel is your own **"message yourself"** chat: open the chat with
your own name (the one WhatsApp labels "You"/"(You)") and text it. The bot only
ever answers that chat and any extra chat you pair with a code - never your real
conversations with other people, which it ignores completely.

From WhatsApp the assistant has its safe tools: web search, reading pages,
memory, skills, searching your past chats, helper agents and its checklist. It
does not write or edit files from the phone. Running commands on the computer is
**off until you turn it on** (`agx whatsapp commands on`), and then every command
waits for you to reply *yes* / *always* / *no*, with the exact command shown
first - the same gate as the Telegram side. Plain words for the usual things
("lock", "vol 40", "battery") are done at once, with no model (phone.py). /shot
sends a picture of your desktop, /img draws one, /routines and /run work with
your routines, /new starts a fresh chat, /stop stops the reply in progress.
"""
import glob, json, os, queue, re, secrets, shutil, subprocess, sys, tempfile, threading, time

import browser
import phone
import providers
import tgbot  # single source of truth for the dangerous-command list and shell markers
from agx_env.platforms.session import clock, screen_locked, session_env
from phone import routines_text

# ------------------------------------------------------------------ paths & config
BASE = providers.BASE
WA_DIR = os.path.join(BASE, "wa")
BRIDGE_JS = os.path.join(WA_DIR, "bridge.js")
STATE = os.path.join(providers.STATE, "whatsapp")
AUTH_DIR = os.path.join(STATE, "auth")

PHONE_TOOLS = ("web_search", "read_url", "browser", "remember", "remind", "use_skill", "search_chats", "delegate", "make_skill",
               "todo", "run_code", "computer", "draw")
ASK_MINUTES = 10                 # how long a yes/always/no question waits for a reply
PAIR_MINUTES = 10
STEPS = 40                       # a job in the browser takes many small ones
CONFIG_VAR = "WHATSAPP_COMMANDS"
AUTORUN_VAR = "WHATSAPP_AUTORUN"  # run commands with no yes/no confirmation (opt-in, needs commands on)
ALERTS_VAR = "WHATSAPP_ALERTS"    # proactive alerts (battery/disk); on unless turned off
ALERT_INTERVAL = 120              # seconds between health checks
BATTERY_LOW = 15                  # % (and discharging) to warn at
DISK_FULL = 95                    # % used on / to warn at

# Programs "always" never covers and the shell markers that make a command
# "asked every time": shared with the Telegram gateway so the two never drift.
ASK_EVERY_TIME = tgbot.ASK_EVERY_TIME
SHELL_JOIN = tgbot.SHELL_JOIN

# Turning the computer off always waits for your yes, auto-run or not: WhatsApp
# can deliver a message again after a reboot, and a replayed "shut down" that
# ran with no question switched the laptop off again on every boot.
POWER_CMD = re.compile(r"\b(?:poweroff|power-off|shutdown|reboot|halt|kexec|suspend|hibernate|hybrid-sleep)\b", re.I)


def power_action(cmd):
    """'sleep' / 'reboot' / 'poweroff' when a shell command turns the computer
    off, else None."""
    m = POWER_CMD.search(cmd or "")
    if not m:
        return None
    w = m.group(0).lower()
    return "reboot" if w in ("reboot", "kexec") else "sleep" if w in ("suspend", "hibernate", "hybrid-sleep") \
        else "poweroff"

HELP = """*I'm your AGX.* Text me like a person: ask anything, or tell me what to do on your laptop.

*Done at once, no AI*
lock · battery · status · vol 40 · mute · brightness 60 · pause · next · wifi · ip
shutdown · restart · sleep, also "in 10 min" _(I ask first)_
!uptime runs that command

*Send me*
a photo, with a question about it
code in a ``` block, and I run it and send the output (add a line *input:* for what it reads)

*And*
/shot your screen · /img a fox in snow · /get ~/Downloads/report.pdf
/routines · /run <routine> · /log what ran here · /alerts on|off
/notes <text> pops a note on your laptop (gone in 10 s)
/new fresh chat · /stop"""

COMMANDS_OFF = "🔒 Commands are off, so I can't do that. Turn them on with */commands on*."


STATUS_SCRIPT = r"""
echo "📟 *$(hostname)*"
up=$(uptime -p 2>/dev/null | sed 's/^up //'); echo "⏱ ${up:-$(awk '{print int($1/3600)"h"}' /proc/uptime)}"
b=$(cat /sys/class/power_supply/BAT*/capacity 2>/dev/null | head -1)
[ -n "$b" ] && echo "🔋 ${b}% ($(cat /sys/class/power_supply/BAT*/status 2>/dev/null | head -1))"
echo "💾 $(df -h / | awk 'NR==2{print $4" free, "$5" used"}')"
echo "🧠 $(free -h | awk '/Mem:/{print $3" / "$2}')"
echo "📊 load $(cut -d' ' -f1-3 /proc/loadavg)"
t=$(sensors 2>/dev/null | awk 'match($0,/\+[0-9]+\.[0-9]/){print substr($0,RSTART+1,RLENGTH-1); exit}')
[ -n "$t" ] && echo "🌡 ${t}°C"
"""


def _flag_on(var):
    """Read a boolean flag from config.env every time, so switching needs no
    restart. Variables already in the environment lose to the file."""
    value = os.environ.get(var, "")
    try:
        with open(providers.CONFIG, encoding="utf-8") as f:
            for line in f:
                m = re.match(rf"\s*(?:export\s+)?{var}=[\"']?([A-Za-z0-9]*)", line)
                if m:
                    value = m.group(1)
    except OSError:
        pass
    return value.lower() in ("1", "on", "yes", "true")


def _set_flag(var, on):
    """Write a boolean flag to config.env (mode 600), replacing any earlier line."""
    try:
        with open(providers.CONFIG, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    lines = [l for l in lines if not re.match(rf"^\s*#?\s*(export\s+)?{var}=", l)]
    lines.append(f'export {var}="{"on" if on else "off"}"')
    tmp = providers.CONFIG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, providers.CONFIG)
    os.environ[var] = "on" if on else "off"


def commands_on():
    """Whether the phone assistant may run commands on this computer:
    `agx whatsapp commands on|off`."""
    return _flag_on(CONFIG_VAR)


def set_commands(on):
    _set_flag(CONFIG_VAR, on)


def autorun_on():
    """Whether commands run with no yes/no confirmation: `agx whatsapp autorun
    on|off` (or /autorun from the phone). Opt-in, and only matters while
    commands are on."""
    return _flag_on(AUTORUN_VAR)


def set_autorun(on):
    _set_flag(AUTORUN_VAR, on)


def alerts_on():
    """Proactive alerts (battery, disk) to your chat: on unless turned off."""
    value = os.environ.get(ALERTS_VAR, "")
    try:
        with open(providers.CONFIG, encoding="utf-8") as f:
            for line in f:
                m = re.match(rf"\s*(?:export\s+)?{ALERTS_VAR}=[\"']?([A-Za-z0-9]*)", line)
                if m:
                    value = m.group(1)
    except OSError:
        pass
    return value.lower() not in ("0", "off", "no", "false")


def set_alerts(on):
    _set_flag(ALERTS_VAR, on)


# ------------------------------------------------------------------ proactive alerts
def notify_owner(text):
    """Send a message to your chat without being asked (an alert). Needs the
    gateway connected. Returns True if it went out."""
    if BRIDGE is None or not GATEWAY.is_set():
        return False
    jid = load().get("self_jid") or load().get("me")
    if not jid:
        return False
    send_text(jid, text)
    return True


def _battery():
    caps = sorted(glob.glob("/sys/class/power_supply/BAT*/capacity"))
    if not caps:
        return None, None
    try:
        cap = int(open(caps[0]).read().strip())
        status = open(os.path.join(os.path.dirname(caps[0]), "status")).read().strip()
        return cap, status
    except (OSError, ValueError):
        return None, None


def _disk_used_pct(path="/"):
    try:
        s = os.statvfs(path)
        return round(100 * (s.f_blocks - s.f_bfree) / s.f_blocks) if s.f_blocks else None
    except OSError:
        return None


def _disk_free_h(path="/"):
    try:
        free = os.statvfs(path).f_bavail * os.statvfs(path).f_frsize
    except OSError:
        return "?"
    for unit in ("B", "K", "M", "G"):
        if free < 1024:
            return f"{free:.0f}{unit}"
        free /= 1024
    return f"{free:.0f}T"


def _check_alerts(seen):
    """One pass: alert on a crossed threshold, once, until it recovers."""
    cap, status = _battery()
    if cap is not None:
        if status == "Discharging" and cap <= BATTERY_LOW:
            if not seen.get("batlow"):
                notify_owner(f"🔋 *Battery low* — {cap}% and discharging. Plug in soon.")
                seen["batlow"] = True
        elif status != "Discharging" or cap >= BATTERY_LOW + 10:
            seen["batlow"] = False
    pct = _disk_used_pct("/")
    if pct is not None:
        if pct >= DISK_FULL:
            if not seen.get("diskfull"):
                notify_owner(f"💾 *Disk almost full* — {pct}% used on /, only {_disk_free_h()} free. Time to clean up.")
                seen["diskfull"] = True
        elif pct < DISK_FULL - 5:
            seen["diskfull"] = False


def _alert_monitor(stop=None):
    seen = dict(load().get("alert_seen") or {})    # kept across restarts: one alert per problem, not per start
    while not (stop and stop.is_set()):
        if alerts_on() and GATEWAY.is_set():
            before = dict(seen)
            try:
                _check_alerts(seen)
            except Exception:
                pass
            if seen != before:
                d = load()
                d["alert_seen"] = seen
                save(d)
            time.sleep(ALERT_INTERVAL)
        else:
            time.sleep(5)                             # gateway not up yet; look again soon


def phone_tools():
    return PHONE_TOOLS + (("run_command",) if commands_on() else ())


# ------------------------------------------------------------------ state file
def _path(name):
    return os.path.join(STATE, name)


def load():
    try:
        with open(_path("whatsapp.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"allowed": {}, "chats": {}}


def save(d):
    os.makedirs(STATE, exist_ok=True)
    tmp = _path("whatsapp.json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, _path("whatsapp.json"))


# What the phone was allowed to run here, and why: one JSON line per command or
# power action, newest last. Shown on the Phone page and by /log, so "why did
# my laptop do that?" has an answer.
ACTIVITY_KEEP = 300
POWER_WORDS = {"sleep": "sleep", "reboot": "restart", "poweroff": "shut down"}


def log_activity(what, ok, how, kind="command"):
    line = json.dumps({"at": int(time.time()), "kind": kind, "what": str(what)[:300], "ok": bool(ok), "how": how})
    try:
        os.makedirs(STATE, exist_ok=True)
        path = _path("activity.jsonl")
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        if os.path.getsize(path) > ACTIVITY_KEEP * 400:      # trim now and then, not on every line
            with open(path, encoding="utf-8") as f:
                keep = f.readlines()[-ACTIVITY_KEEP:]
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(keep)
    except OSError:
        pass


def activity(n=20):
    """The last n entries, newest first."""
    try:
        with open(_path("activity.jsonl"), encoding="utf-8") as f:
            lines = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def activity_text(n=10):
    rows = activity(n)
    if not rows:
        return "🧾 Nothing has run on your computer from WhatsApp yet."
    lines = [f"{time.strftime('%d %b %H:%M', time.localtime(r['at']))} {'✅' if r.get('ok') else '🚫'} "
             f"`{r.get('what', '')[:80]}` · {r.get('how', '')}" for r in rows]
    return "🧾 *What WhatsApp ran on your computer* (newest first)\n" + "\n".join(lines)


def _save_me(me):
    if me:
        d = load()
        d["me"] = me
        save(d)


def deps_ready():
    return os.path.isdir(os.path.join(WA_DIR, "node_modules", "@whiskeysockets", "baileys"))


def linked():
    """A finished link: the saved login names the account. (Baileys can write
    creds.json before the QR is scanned, so the file alone is not enough.)"""
    try:
        with open(os.path.join(AUTH_DIR, "creds.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("me"))
    except (OSError, ValueError):
        return False


def new_code():
    """A one-time pairing code, good for PAIR_MINUTES, to add an extra chat."""
    d = load()
    d["code"], d["until"] = f"{secrets.randbelow(10**6):06d}", time.time() + PAIR_MINUTES * 60
    save(d)
    return d["code"]


def try_pair(jid, text):
    d = load()
    code = re.sub(r"\D", "", text or "")
    if d.get("code") and code == d["code"] and time.time() < d.get("until", 0):
        d.setdefault("allowed", {})[jid] = {"since": time.time()}
        d.pop("code", None)
        d.pop("until", None)
        save(d)
        return True
    return False


def is_owner(ev):
    """The self ("message yourself") chat is always the owner once linked; any
    chat paired with a code is too. Everything else is ignored."""
    return bool(ev.get("self")) or ev.get("from") in load().get("allowed", {})


def unpair(jid=None):
    d = load()
    gone = list(d.get("allowed", {})) if jid is None else [jid]
    for c in gone:
        d.get("allowed", {}).pop(c, None)
        d.get("chats", {}).pop(c, None)
    save(d)
    return gone


# ------------------------------------------------------------------ the Node bridge (transport)
GATEWAY = threading.Event()      # set while this process is connected to WhatsApp
BRIDGE = None                    # the running Bridge, for send_text/send_image


def _trim_log(path, limit=1_000_000, keep=200_000):
    """Keep the end of a log that has grown past the limit."""
    try:
        if os.path.getsize(path) <= limit:
            return
        with open(path, "rb") as f:
            f.seek(-keep, os.SEEK_END)
            tail = f.read().split(b"\n", 1)[-1]
        with open(path, "wb") as f:
            f.write(tail)
    except OSError:
        pass


class Bridge:
    """The Node helper as a subprocess: JSON events in on stdout, JSON ops out
    on stdin. One per gateway."""

    def __init__(self, on_message=None, logfile=None):
        self.on_message = on_message
        self.logfile = logfile
        self.proc = None
        self.lock = threading.Lock()
        self.me = None
        self.ready = threading.Event()
        self.alive = threading.Event()
        self.sent = threading.Event()            # a message has gone out since this was last cleared
        self.loggedout = False                   # WhatsApp said the saved login is dead

    def start(self):
        node = shutil.which("node") or "node"
        if self.logfile:
            _trim_log(self.logfile)
        err = open(self.logfile, "a") if self.logfile else subprocess.DEVNULL
        self.proc = subprocess.Popen([node, BRIDGE_JS, AUTH_DIR], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=err, text=True, bufsize=1, cwd=WA_DIR,
                                     env=dict(os.environ, AGX_WA_SELF=",".join(self_ids())))
        self.alive.set()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                t = ev.get("type")
                if t == "ready":
                    self.me = ev.get("me")
                    _save_me(self.me)
                    self.ready.set()
                    _set_state("online", qr=None, note="")
                elif t == "closed":
                    self.ready.clear()
                    if STATE_INFO["state"] == "pairing" and ev.get("code") != 515:
                        STATE_INFO["qr"] = None          # that code no longer works; the next one is on its way
                    else:
                        _set_state("connecting", qr=None, note=CLOSED.get(ev.get("code"), "The connection dropped; making it again."))
                elif t == "sent":
                    self.sent.set()
                elif t == "qr":
                    _set_state("pairing", qr=ev.get("matrix"))
                elif t == "loggedout":
                    self.ready.clear()
                    self.loggedout = True
                elif t == "message" and self.on_message:
                    try:
                        self.on_message(ev)
                    except Exception:
                        pass
                elif t in ("late", "unreadable"):
                    try:
                        (on_late if t == "late" else on_unreadable)(ev)
                    except Exception:
                        pass
        finally:
            self.alive.clear()

    def op(self, obj):
        with self.lock:
            if self.proc and self.proc.stdin and self.proc.poll() is None:
                try:
                    self.proc.stdin.write(json.dumps(obj) + "\n")
                    self.proc.stdin.flush()
                    return True
                except (BrokenPipeError, ValueError):
                    return False
        return False

    def stop(self):
        self.op({"op": "quit"})
        _leave(self.proc)


def _leave(proc):
    """Let a helper that was asked to quit finish. It first saves the keys its messages were read with: cut off half way, the
    next messages cannot be read."""
    for give_up in (None, "terminate", "kill"):
        try:
            if give_up:
                getattr(proc, give_up)()
            proc.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue
        except Exception:                        # never started
            return


# ------------------------------------------------------------------ sending
_BLOCK = re.compile(r"(```.*?(?:```|\Z))", re.S)
_CODE = re.compile(r"(`[^`\n]+`)")
_TABLE = re.compile(r"(?:^[ \t]*\|.*\|[ \t]*(?:\n|\Z)){2,}", re.M)


def _rows(m):
    """A Markdown table as lines: WhatsApp has no tables."""
    rows = [[c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", re.sub(r"^\||\|$", "", line.strip()))] for line in m[0].splitlines()]
    rows = [r for r in rows if not all(re.fullmatch(r":?-+:?", c) for c in r)]
    head, body = rows[0], rows[1:]
    if not body:
        return " · ".join(head) + "\n"
    names = [n + ": " for n in head[1:]] if len(head) > 2 else [""] * len(head)
    return "".join(f"• *{r[0].strip('*')}*: " + " · ".join(n + c for n, c in zip(names, r[1:]) if c) + "\n" for r in body)


def wa_format(md):
    """AGX writes Markdown; WhatsApp wants *bold*, has no headings, tables or named links, and shows the rest as it is. Code
    is left alone, only without the language after its fence, which WhatsApp would print."""
    out = []
    for i, block in enumerate(_BLOCK.split(md or "")):
        if i % 2:
            out.append(re.sub(r"^```[\w+#.-]+\n", "```\n", block))
            continue
        for j, part in enumerate(_CODE.split(_TABLE.sub(_rows, block))):
            if j % 2 == 0:
                part = re.sub(r"!?\[([^\]\n]*)\]\((https?://[^)\s]+)\)", lambda m: m[2] if m[1] in ("", m[2]) else f"{m[1]}: {m[2]}", part)
                part = re.sub(r"\*\*(.+?)\*\*", r"*\1*", part, flags=re.S)
                part = re.sub(r"~~(.+?)~~", r"~\1~", part)
                part = re.sub(r"(?m)^#{1,6}\s*(.+?)\s*$", lambda m: f"*{m[1].strip('*')}*", part)
            out.append(part)
    return "".join(out)


def send_text(jid, md):
    if BRIDGE is None:
        return
    text = wa_format(md).strip() or "…"
    for chunk in _split(text, 4000):
        BRIDGE.op({"op": "send", "to": jid, "text": chunk})


def send_first(jid, text, wait=4):
    """Send something and give it time to leave, before the computer goes down."""
    if BRIDGE is not None:
        BRIDGE.sent.clear()
    send_text(jid, text)
    if BRIDGE is not None:
        BRIDGE.sent.wait(wait)


def send_image(jid, path, caption=""):
    if BRIDGE is not None:
        BRIDGE.op({"op": "sendImage", "to": jid, "path": path, "caption": caption[:900]})


def send_file(jid, path, caption="", name=None, mimetype=None):
    if BRIDGE is not None:
        BRIDGE.op({"op": "sendFile", "to": jid, "path": path, "caption": caption[:900],
                   "name": name or os.path.basename(path), "mimetype": mimetype or "application/octet-stream"})


def _data_url(path, limit=8 * 1024 * 1024):
    """A photo on disk as a data: URL a vision model accepts (PNG/JPEG/WebP/GIF,
    8 MB max). '' if it cannot be read or is too big."""
    try:
        with open(path, "rb") as f:
            raw = f.read(limit + 1)
    except OSError:
        return ""
    if not raw or len(raw) > limit:
        return ""
    import base64
    kind = "jpeg"
    if raw[:4] == b"\x89PNG":
        kind = "png"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        kind = "webp"
    elif raw[:6] in (b"GIF87a", b"GIF89a"):
        kind = "gif"
    return f"data:image/{kind};base64," + base64.b64encode(raw).decode()


def _split(text, limit):
    """Pieces of at most `limit` characters, cut between lines. A cut inside a code block closes it, and opens it again."""
    out, cur, code = [], "", False
    for line in text.split("\n"):
        fence = line.count("```") % 2 == 1
        room = limit - (4 if code or fence else 0)
        while len(line) > room - 4:                            # a single very long line
            if cur and cur != "```":
                out.append(cur + ("\n```" if code else ""))
            out.append(("```\n" if code else "") + line[:room - 4] + ("\n```" if code else ""))
            line, cur = line[room - 4:], "```" if code else ""
        if len(cur) + len(line) + 1 > room:
            out.append(cur + ("\n```" if code else ""))
            cur = ("```\n" if code else "") + line
        else:
            cur = (cur + "\n" + line) if cur else line
        code ^= fence
    if cur:
        out.append(cur)
    return out or [""]


def react(jid, msg_id, emoji, from_me=True):
    """A reaction on one of your messages (👀 = AGX has it; '' clears it)."""
    if BRIDGE is not None and msg_id:
        BRIDGE.op({"op": "react", "to": jid, "id": msg_id, "fromMe": bool(from_me), "emoji": emoji})


def presence(jid, state="composing"):
    if BRIDGE is not None:
        BRIDGE.op({"op": "presence", "to": jid, "state": state})


# ------------------------------------------------------------------ answers (no buttons on WhatsApp)
_YES = {"y", "yes", "yess", "yeah", "yea", "ya", "yep", "yup", "ok", "okay", "k", "sure", "go", "run", "confirm", "do", "seri", "aama",
        "👍", "✅", "1"}
_ALWAYS = {"a", "always", "trust", "whitelist", "2"}
_NO = {"n", "no", "nope", "nah", "not", "cancel", "stop", "abort", "never", "dont", "don't", "leave", "venda", "vendam", "✖", "❌", "3"}
_FILL = {"it", "that", "this", "now", "then", "please", "pls", "plz", "ahead", "for", "me", "da", "man", "dude", "machi", "allow"}


SHOT_INTENT = re.compile(r"screen\s*shot|scrn\s*shot|\bss\b|"
                         r"\b(capture|grab|snap)\s+(the\s+|my\s+)?screen\b", re.I)


def wants_shot(text):
    """A plain-words request for a screenshot, so the gateway can send the real
    picture itself instead of the assistant running a command (which can only
    return text)."""
    t = (text or "").strip().lower()
    return t in ("ss", "shot", "screen") or bool(SHOT_INTENT.search(t))


def answer_word(raw):
    """A reply to a question as 'y' / 'a' / 'n', or '' when it is something else. A no anywhere wins, and only a reply that is
    nothing but a yes counts as one: "ok now show me the weather" must not start the command that was asked about."""
    words = re.findall(r"[^\s,.!?]+", re.sub("[\U0001F3FB-\U0001F3FF\uFE0F]", "", (raw or "").lower().replace("\u2019", "'")))
    if len(words) <= 5 and any(w in _NO for w in words):
        return "n"
    said = [w for w in words if w not in _FILL and not re.fullmatch("bro+", w)]
    if not said or not all(w in _YES or w in _ALWAYS for w in said):
        return ""
    return "a" if any(w in _ALWAYS for w in said) else "y"


# ------------------------------------------------------------------ fast paths (no AI)
CODE_CMDS = {"/py": "python", "/python": "python", "/java": "java", "/c": "c", "/cpp": "cpp", "/c++": "cpp",
             "/js": "javascript", "/node": "javascript", "/go": "go", "/rs": "rust", "/rust": "rust",
             "/sh": "bash", "/bash": "bash"}
# Phones "smarten" quotes and spaces; code needs the plain ones.
_PLAIN = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", " ": " ", " ": " "})
_FENCE = re.compile(r"^```[ \t]*([A-Za-z+#]*)[ \t]*\n?(.*?)\n?```[ \t]*(.*)$", re.S)
_INPUT = re.compile(r"^(?:input|stdin)\s*:[ \t]*", re.I | re.M)


def guess_lang(code):
    """The language of a pasted program with no tag, from its tell-tale signs."""
    if re.search(r"\bstatic\s+void\s+main\s*\(", code) or "System.out." in code:
        return "java"
    if "#include" in code:
        return "cpp" if re.search(r"<(iostream|bits/stdc\+\+\.h|vector|string|map|algorithm)>|std::|\bcout\b|\bcin\b",
                                  code) else "c"
    if re.search(r"^\s*package\s+main\b", code, re.M):
        return "go"
    if re.search(r"\bfn\s+main\s*\(", code):
        return "rust"
    if re.search(r"console\.log\(|^\s*(const|let)\s+\w+\s*=", code, re.M):
        return "javascript"
    if code.startswith("#!") and "sh" in code.split("\n", 1)[0]:
        return "bash"
    return "python"


def _split_input(rest):
    """Text after the code: an 'input:' section becomes what the program reads."""
    m = _INPUT.search(rest or "")
    if not m:
        return None if (rest or "").strip() else ""
    return rest[m.end():].strip("\n") + "\n"


def code_request(text):
    """(language, code, stdin) when a message is a program to run, else None.
    Runs: '/py <code>' (and /java, /c, /cpp, /js, /go, /rs, /sh); a message that
    is only a ``` block; a pasted Java/C/C++ program. An 'input:' line after the
    code starts what it reads. Words around a block mean a question about the
    code, which goes to the assistant instead."""
    t = (text or "").translate(_PLAIN).strip()
    if not t:
        return None
    first, _, body = t.partition("\n")
    word, _, same_line = first.partition(" ")
    if word.lower() in CODE_CMDS:
        lang = CODE_CMDS[word.lower()]
        code = (same_line + "\n" + body).strip("\n") if same_line.strip() else body
        m = _FENCE.match(code.strip())
        if m:
            code, rest = m.group(2), m.group(3)
        else:
            code, rest = (code[:_INPUT.search(code).start()], code[_INPUT.search(code).start():]) \
                if _INPUT.search(code) else (code, "")
        stdin = _split_input(rest)
        return (lang, code.strip("\n"), stdin or "") if code.strip() else None
    m = _FENCE.match(t)
    if m:
        stdin = _split_input(m.group(3))
        if stdin is None:                                   # prose after the block: a question, not a run
            return None
        code = m.group(2)
        from agent import lang_of
        lang = lang_of(m.group(1)) or guess_lang(code)
        return (lang, code, stdin) if code.strip() else None
    # a whole program pasted with no fences (Java / C / C++ are unmistakable)
    im = _INPUT.search(t)
    code, stdin = (t[:im.start()], t[im.end():].strip("\n") + "\n") if im else (t, "")
    if re.search(r"\bstatic\s+void\s+main\s*\(", code) and code.rstrip().endswith("}"):
        return "java", code, stdin
    if re.search(r"^\s*#include\s*<", code, re.M) and re.search(r"\bmain\s*\(", code) and code.rstrip().endswith("}"):
        return guess_lang(code), code, stdin
    return None


_LANG_NAME = {"python": "Python", "javascript": "JavaScript", "java": "Java", "c": "C", "cpp": "C++", "go": "Go",
              "rust": "Rust", "bash": "Bash"}


def format_run(r, lang, secs, had_input=False):
    """A sandbox run as a WhatsApp message: a header line, then the output."""
    name = _LANG_NAME.get(r.get("language") or lang, lang)
    if r.get("error"):
        return f"⚠️ Couldn't run it: {r['error']}"
    out = (r.get("stdout") or "").rstrip()
    err = (r.get("stderr") or "").rstrip()
    code = r.get("exit")
    if r.get("stage") == "compile" and code:
        return f"🛠 *{name}* · compile error\n```\n{(err or out)[-3000:]}\n```"
    if code == 124 or "stopped after" in err:
        head = f"⏱ *{name}* · stopped after 20 s"
    elif code == 0:
        head = f"▶ *{name}* · {secs:.1f} s ✓"
    else:
        head = f"▶ *{name}* · {secs:.1f} s · exit {code}"
    body = out[-3500:] if out else ""
    if err and code != 0:
        body = (body + "\n" if body else "") + err[-1500:]
    msg = head + (f"\n```\n{body}\n```" if body else "\n_(no output)_")
    wants_input = re.search(r"EOFError|NoSuchElementException|end of file|Scanner", err) and not had_input
    if code not in (0, None) and wants_input:
        msg += "\n_It wanted input. Add a line *input:* after the code with the values, one per line._"
    return msg


# ------------------------------------------------------------------ one chat
CHATS = {}                       # jid -> Chat


class Chat:
    """One owner chat: its AGX conversation, worked through one message at a
    time on its own thread. Approvals come back as text replies."""

    def __init__(self, jid):
        self.jid, self.inbox, self.stop = jid, queue.Queue(), threading.Event()
        self.busy = False
        self.sites = set()                       # sites "always" was replied for
        self.said = ""                           # the request being worked on, in the owner's words
        self.cmds = set()                        # programs "always" was replied for
        self.awaiting = None                     # {"ev", "text"} while a yes/no is pending
        self.alock = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- approval, over text ----
    def deliver_answer(self, text):
        with self.alock:
            box = self.awaiting
        if box is not None:
            box["text"] = text
            box["ev"].set()

    def ask(self, question, minutes=ASK_MINUTES):
        """Send a question and wait for a *yes* / *always* / *no* reply (or
        /stop, or the timeout). Returns 'y' / 'a' / 'n' / ''."""
        with self.alock:
            self.awaiting = {"ev": threading.Event(), "text": None}
        box = self.awaiting
        send_text(self.jid, question)
        end = time.time() + minutes * 60
        ans = ""
        while True:
            left = end - time.time()
            if left <= 0 or self.stop.is_set():
                break
            if box["ev"].wait(min(left, 1)):
                box["ev"].clear()
                raw = box["text"] or ""
                box["text"] = None
                if raw.strip().lower() == "/stop":
                    self.stop.set()
                    break
                ans = answer_word(raw)
                if ans:
                    break
                send_text(self.jid, "Reply *yes*, *always*, or *no*.")
        with self.alock:
            self.awaiting = None
        return ans

    def approve(self, kind, args):
        """The phone assistant wants to run a command, or click/type in the
        browser: ask and wait for the reply (or /stop, or ASK_MINUTES).
        Commands and power actions land in the activity log either way."""
        if kind in ("run_command", "computer"):
            ok, how = self._allow(kind, args)
            if kind == "computer":
                act, after = args.get("action"), int(args.get("after") or 0)
                log_activity(POWER_WORDS.get(act, act) + (f" at {clock(after)}" if after else ""), ok, how,
                             "power" if act in phone.POWER else "command")
                if ok and act in phone.BYE and not after:       # said now: in a moment there is nobody left to say it
                    send_first(self.jid, phone.BYE[act])
            else:
                cmd = (args.get("command") or "").strip()
                log_activity(cmd, ok, how, "power" if power_action(cmd) else "command")
            return ok
        if kind != "browser":
            return False
        ok = phone.browser_ok(args, self.said, self.sites, auto=autorun_on(),
                              ask=lambda q: self.ask(q + "\nreply: *yes* / " + ("" if args.get("weighty") else "*always* / ") + "*no*"))
        if args.get("weighty") or not ok:
            log_activity(f"{args.get('action')} {args.get('element') or 'the page'} on {args.get('site')}", ok,
                         "you asked for it" if ok else "you said no", "browser")
        return ok

    def _allow(self, kind, args):
        """(allowed, why) for a command or a power action."""
        if kind == "computer" and args.get("action") == "lock":
            return True, "locking is always fine"
        if not commands_on():
            return False, "commands off"
        if kind == "computer" and autorun_on() and phone.said_to_open(args, self.said):
            return True, "auto-run"
        if kind == "computer":                            # power, and input on the desktop: always asked, this once
            q = phone.desktop_question(args) if args.get("shown") else phone.power_question(args)
            ans = self.ask(q + "\nreply: *yes* / *no*")
            return (False, "“always” is not a yes to this") if ans == "a" else self._said(ans)
        cmd = (args.get("command") or "").strip()
        power = power_action(cmd)
        if power:                                         # asked even with auto-run on, never "always"
            return self._said(self.ask(f"{phone.power_question({'action': power})}\n```{cmd[:3000]}```\nreply: *yes* / *no*"))
        if autorun_on():                                  # the user turned confirmations off
            return True, "auto-run"
        prog = os.path.basename((cmd.split() or [""])[0])
        simple = bool(prog) and not SHELL_JOIN.search(cmd) and prog not in ASK_EVERY_TIME
        if simple and prog in self.cmds:
            return True, "always"
        note = "" if simple else "\n_(asked every time: it can do a lot)_"
        ans = self.ask(f"💻 *Run this on your computer?*\n```{cmd[:3000]}```\nreply: *yes* / *always* / *no*{note}")
        if ans == "a" and simple:
            self.cmds.add(prog)
        return self._said(ans)

    @staticmethod
    def _said(ans):
        return ans in ("y", "a"), {"y": "you said yes", "a": "you said always", "n": "you said no"}.get(ans, "no answer")

    # ---- chat storage (shared with the web app) ----
    def _record(self):
        import agent
        d = load().get("chats", {}).get(self.jid) or {}
        c = agent.get_chat(d["id"]) if d.get("id") else None
        return c if phone.fresh(c) else {"id": time.strftime("%Y%m%d-%H%M%S") + "-wa", "log": [], "source": "whatsapp"}

    def _keep(self, c):
        import agent
        rec = agent.save_chat(dict(c, source="whatsapp", at=int(time.time() * 1000)))
        d = load()
        d.setdefault("chats", {})[self.jid] = {"id": rec["id"]}
        save(d)

    def _busy(self, done):
        while not done.is_set():
            presence(self.jid, "composing")
            done.wait(6)

    def _loop(self):
        while True:
            msg = self.inbox.get()
            self.busy = True
            self.stop.clear()
            try:
                self.handle(msg)
            except Exception as e:                  # one bad message never stops the chat
                send_text(self.jid, f"⚠️ Something went wrong: {str(e)[:300]}")
            finally:
                self.busy = False

    def handle(self, msg):
        if isinstance(msg, str):
            msg = {"text": msg}
        text = (msg.get("text") or "").strip()
        image = msg.get("image")
        cmd, _, arg = text.partition(" ")
        cmd = cmd.lower()
        if cmd in ("/start", "/help"):
            extra = ""
            if commands_on():
                extra = ("\n\n💻 I can run commands on your computer. " +
                         ("Auto-run is *on* — I run them with no confirmation (*/autorun off* to re-enable the "
                          "yes/no)." if autorun_on() else
                          "Each one waits for your *yes* / *always* / *no* (*/autorun on* to stop being asked).") +
                         "\nKill switch: */commands off* stops me running anything.")
            else:
                extra = "\n\n🔒 Commands are off — */commands on* lets me run things on your computer."
            return send_text(self.jid, HELP + extra)
        if cmd == "/new":
            d = load()
            d.get("chats", {}).pop(self.jid, None)
            save(d)
            return send_text(self.jid, "Fresh chat. What's next?")
        if cmd == "/routines":
            return send_text(self.jid, routines_text())
        if cmd in ("/shot", "/screen", "/screenshot"):
            return self.shot()
        if cmd in ("/status", "/sys", "/health"):
            return self.status_report()
        if cmd in ("/log", "/activity", "/history"):
            return send_text(self.jid, activity_text())
        if cmd == "/alerts":
            a = arg.strip().lower()
            if a in ("on", "yes", "1", "true"):
                set_alerts(True)
            elif a in ("off", "no", "0", "false"):
                set_alerts(False)
            return send_text(self.jid, "🔔 Alerts are *on* — I'll warn you about low battery and a full disk. "
                             "*/alerts off* to stop." if alerts_on() else
                             "🔕 Alerts are *off*. */alerts on* for battery/disk warnings.")
        if cmd in ("/notes", "/note"):
            body = arg.strip()
            if not body:
                return send_text(self.jid, "What should the note say? e.g. */notes call Amma at 6*")
            ok, why = desktop_note(body)
            log_activity("note: " + body[:80], ok, "you asked for it", "control")
            if ok:
                return send_text(self.jid, f"📌 Flashed it on your laptop — it fades in {NOTE_SECONDS} s.")
            return send_text(self.jid, f"Couldn't show it: {why}")
        if cmd == "/run":
            return self.run_routine(arg.strip())
        if cmd in ("/img", "/draw", "/image"):
            return self.draw(arg.strip())
        if cmd in ("/get", "/file", "/send"):
            return self.get_file(arg.strip())
        if cmd in ("/commands", "/cmd", "/cmds"):
            a = arg.strip().lower()
            if a in ("on", "yes", "1", "true", "start"):
                set_commands(True)
            elif a in ("off", "no", "0", "false", "stop"):
                set_commands(False)                       # the kill switch: no shell commands at all
            if commands_on():
                return send_text(self.jid, "💻 Commands are *on* — I can run things on your computer"
                                 + (" with no confirmation (auto-run is on)." if autorun_on()
                                    else ", each one confirmed.") + "\nTurn off any time with */commands off*.")
            return send_text(self.jid, "🔒 Commands are *off* — I won't run commands or turn the computer off. Locking, "
                                       "sound, brightness and music still work. Turn back on with */commands on*.")
        if cmd == "/autorun":
            a = arg.strip().lower()
            if a in ("on", "yes", "1", "true"):
                set_commands(True)                        # autorun is meaningless without commands on
                set_autorun(True)
            elif a in ("off", "no", "0", "false"):
                set_autorun(False)
            if autorun_on():
                return send_text(self.jid, "⚠️ *Auto-run is ON.* I now run every command with no confirmation — "
                                           "including ones that can wipe the machine (shut down, restart and sleep "
                                           "still wait for your *yes*). Anyone who can message this chat can control "
                                           "your computer. Turn it off any time with */autorun off*.")
            return send_text(self.jid, "Auto-run is *off* — I ask before each command (dangerous ones always). "
                                       "Turn on with */autorun on*.")
        if cmd.split("\n")[0] in CODE_CMDS:
            req = code_request(text)
            return self.run_snippet(*req) if req else send_text(self.jid, f"Put the code after {cmd}, e.g. /py print(2**10)")
        if cmd.startswith("/") and cmd != "/stop":
            return send_text(self.jid, f"I don't know {cmd}. /help lists what I do.")
        if not text and not image:
            return
        if image is None and text[:1] in ("!", "$"):  # !<command>: run it directly, no AI round-trip (fast)
            return self.run_direct(text[1:].strip())
        if image is None and wants_shot(text):        # "take a screenshot" -> send the real picture, no command
            return self.shot()
        if image is None:
            req = code_request(text)                  # code to run: straight to the sandbox, no AI
            if req:
                return self.run_snippet(*req)
            q = phone.quick(text)                     # "lock", "vol 40", "battery": no AI either
            if q and self.quick(q, text):
                return
        # the model takes a few seconds: react 👀 at once so you know it arrived
        react(self.jid, msg.get("id"), "👀", msg.get("fromMe", True))
        try:
            self.reply(text, image)
        finally:
            react(self.jid, msg.get("id"), "", msg.get("fromMe", True))

    def run_direct(self, cmd):
        """`!<command>`: run a shell command straight away, skipping the assistant
        — the fast path. Still goes through the same gate (commands on, and the
        yes/no unless auto-run is on)."""
        if not commands_on():
            return send_text(self.jid, COMMANDS_OFF)
        if not cmd:
            return send_text(self.jid, "Give a command, e.g. *!uptime*")
        q = phone.plain_power(cmd)                     # "!hyprlock", "!shutdown +10": the computer's own controls
        if q:
            return self.quick(q, "!" + cmd)
        r = _gated_command(cmd, self.approve)          # central policy + the same yes/no, audited
        if r.get("refused"):
            return send_text(self.jid, r["refused"])
        out = (r.get("stdout") or "").strip() or "(no output)"
        tail = "" if r.get("exit") == 0 else f"\n_exit {r.get('exit')}_"
        send_text(self.jid, f"```\n{out[:3500]}\n```{tail}")

    def run_snippet(self, lang, code, stdin=""):
        """Code from the phone: compile + run it in the sandbox (no network, no
        home folder, 20 s) and send back the output. Needs no permission: it
        cannot touch the computer."""
        import agent
        t0 = time.time()
        r = agent.run_code(lang, code, stdin)
        send_text(self.jid, format_run(r, lang, time.time() - t0, bool(stdin)))

    def quick(self, q, text=""):
        """A plain-words action ("lock", "vol 40"), done with no model. Turning the computer off follows the commands switch
        and always asks; the rest is harmless and just happens. False: a model should take the message after all. `text` is
        what was said, to keep in the chat."""
        op = q["op"]
        if op == "card":
            self.status_report()
        elif op in phone.POWER:
            said = self.power(op, q.get("after"))
        else:
            said = phone.act(q, "wabot", lambda kind, args: (commands_on() and autorun_on() and phone.said_to_open(args, text)) or self.approve(kind, args))
            if said is None:
                return False
            if op not in ("say", "read", "ip"):
                what = q.get("value", q.get("step", f"in {q['after']} min" if q.get("after") else None))
                log_activity(op + (f" {what}" if what is not None else ""), not said.startswith("⚠️"), "plain words", "control")
            send_text(self.jid, said)
        if text and op != "card":
            phone.keep_quick(self._record, self._keep, text, said)
        return True

    def power(self, op, after=None):
        """Sleep, restart or shut down, now or in `after` minutes, after a yes. Returns what was said."""
        import agent
        if not commands_on():
            said = COMMANDS_OFF
        else:
            r = agent.run_tool("computer", {"action": op, **({"after": after} if after else {})}, approve=self.approve, ctx={"actor": "wabot"})
            if not r.get("error") and not after:
                return phone.BYE[op]                       # sent before it happened
            said = (phone.planned_text(phone.POWER[op], r) if not r.get("error") else
                    "Okay, didn't do it." if "did not approve" in r["error"] else f"⚠️ That didn't work: {r['error'][:300]}")
        send_text(self.jid, said)
        return said

    def reply(self, text, image=None):
        c = self._record()
        c["log"].append({"role": "user", "content": text or "What's in this picture?", "kind": "text",
                         "at": time.strftime("%H:%M")})
        msgs = [{"role": m["role"], "content": m["content"]} for m in c["log"][-16:]
                if m.get("kind", "text") == "text" and m.get("content") and not m.get("err")]
        self.said = browser.last_words(msgs)
        ctx = {"todo": c.get("todo") or [], "chat_id": c["id"],
               "trace": [t for m in c["log"] if m.get("tools") for t in m["tools"] if isinstance(t, str)][-30:]}
        done = threading.Event()
        threading.Thread(target=self._busy, args=(done,), daemon=True).start()
        pieces, used, model, error, note = [""], [], "", "", ""
        tools = phone_tools()
        try:
            if image:                                     # a photo: straight to a vision model
                import workspace
                data_url = _data_url(image)
                if not data_url:
                    done.set()
                    return send_text(self.jid, "I couldn't read that image (PNG/JPEG/WebP/GIF, 8 MB max).")
                msgs.insert(0, {"role": "system", "content": phone.brief("WhatsApp", (), "")})
                gen = ((k, v) for piece in workspace.chat_stream({"messages": msgs, "image": data_url})
                       for k, v in piece.items())
            else:
                gen = phone.run(msgs, tools=tools, ctx=ctx, max_steps=STEPS, approve=self.approve, cwd=os.path.expanduser("~"),
                                system=phone.brief("WhatsApp", tools, "send */commands on*"))
            for kind, val in gen:
                if self.stop.is_set():
                    error = "stopped"
                    break
                if kind == "delta":
                    pieces[-1] += val
                elif kind == "model":
                    model = val
                elif kind in ("tool", "again"):
                    pieces.append("")
                elif kind == "tool_done":
                    used.append(val)
                    res = val.get("result") or {}
                    pic = (res.get("screenshot") or res.get("picture")) if val["name"] in phone.PICTURES else None
                    if pic:
                        send_image(self.jid, pic, (res.get("title") or "")[:200])
                elif kind == "note":
                    note = f"\n\n_{val}_"
                elif kind == "error":
                    error = str(val)
        finally:
            done.set()
            if image:
                try:
                    os.unlink(image)                      # the downloaded photo was only needed for this reply
                except OSError:
                    pass
        out = phone.answer(pieces)
        if error != "stopped":                            # /stop was answered already
            send_text(self.jid, (out + note + phone.did(used)) if out else
                      f"No answer just now ({error or 'every model was busy'}). Try again.")
        c["log"].append({"role": "assistant", "content": out or error, "kind": "text", "model": model,
                         "err": bool(error and not out), "tools": [t["summary"] for t in used] or None})
        c["todo"] = ctx.get("todo") or None
        self._keep(c)

    def shot(self):
        done = threading.Event()
        threading.Thread(target=self._busy, args=(done,), daemon=True).start()
        try:
            path, err = desktop_screenshot()
        finally:
            done.set()
        if err:
            return send_text(self.jid, f"No picture: {err}")
        send_image(self.jid, path, "the screen is locked" if screen_locked() else "your desktop")

    def status_report(self):
        """/status: a quick laptop health card — no AI, read-only."""
        import agent
        r = agent.run_command(STATUS_SCRIPT, os.path.expanduser("~"), timeout=15)
        send_text(self.jid, (r.get("stdout") or "").strip() or "Couldn't read system status.")

    def get_file(self, arg):
        """/get <path>: send a file from the computer to this chat."""
        if not arg:
            return send_text(self.jid, "Which file? e.g. /get ~/Downloads/report.pdf")
        path = os.path.expanduser(os.path.expandvars(arg.strip().strip('"').strip("'")))
        if not os.path.isfile(path):
            return send_text(self.jid, f"No such file: {path}")
        size = os.path.getsize(path)
        if size > 90 * 1024 * 1024:
            return send_text(self.jid, f"That's {size // (1024 * 1024)} MB — too big to send over WhatsApp (90 MB max).")
        import mimetypes
        mt = mimetypes.guess_type(path)[0] or "application/octet-stream"
        self._busy_once("document")
        send_file(self.jid, path, caption=os.path.basename(path), mimetype=mt)

    def _busy_once(self, _kind="composing"):
        presence(self.jid, "composing")

    def draw(self, prompt):
        import images
        if not prompt:
            return send_text(self.jid, "Say what to draw: /img a fox in the snow, watercolour")
        done = threading.Event()
        threading.Thread(target=self._busy, args=(done,), daemon=True).start()
        try:
            meta = images.generate(prompt[:2000], engine="quick", source="whatsapp")
        except images.ImageError as e:
            return send_text(self.jid, f"Could not draw it: {e}")
        finally:
            done.set()
        send_image(self.jid, meta["path"], f"{prompt[:200]} · {meta.get('engine_label', '')}")

    def run_routine(self, name):
        import routines as R
        rec = R.get(name) if name else None
        if not rec:
            return send_text(self.jid, "Which one? " + routines_text())
        send_text(self.jid, f"Running *{rec['name']}*…")
        done = threading.Event()
        threading.Thread(target=self._busy, args=(done,), daemon=True).start()
        try:
            path = R.run_now(rec["slug"])
        finally:
            done.set()
        try:
            with open(path, encoding="utf-8") as f:
                report = f.read()
        except (OSError, TypeError):
            report = "It finished, but there is no report."
        send_text(self.jid, report[:12000])


def _screens_off(env):
    """Hyprland monitors whose power is off (DPMS). A screen that is off draws
    no frames, so a screenshot tool waits forever; these get woken for it."""
    if not shutil.which("hyprctl"):
        return []
    try:
        r = subprocess.run(["hyprctl", "monitors", "-j"], capture_output=True, text=True, timeout=5, env=env)
        return [m["name"] for m in json.loads(r.stdout or "[]") if not m.get("dpmsStatus", True)]
    except (OSError, ValueError, subprocess.TimeoutExpired, KeyError, TypeError):
        return []


def _gated_command(cmd, approve, timeout=120):
    """Run a phone-sent shell command through agent.run_tool, i.e. the one central authorization layer
    (security.check_tool_policy + ToolInspectorPipeline, structured dangerous-command policy, the user's
    yes/no and the audit log) instead of calling agent.run_command directly.

    Returns run_command's result, or {"refused": message, "declined": bool} when nothing ran."""
    import agent
    r = agent.run_tool("run_command", {"command": cmd, "timeout": timeout}, approve=approve,
                       cwd=os.path.expanduser("~"), ctx={"actor": "wabot"})
    if r.get("error") and "exit" not in r:
        declined = "did not approve" in r["error"]
        return {"refused": "Okay, didn't run it." if declined else f"⛔ Not run: {r['error'][:300]}",
                "declined": declined}
    return r


def desktop_screenshot():
    """A picture of the whole desktop. Returns (path, None) or (None, reason).
    Uses native desktop screenshot capture on Windows and grim/X11 tools on Linux."""
    out = os.path.join(tempfile.gettempdir(), f"agx-shot-{int(time.time())}.png")
    if not sys.platform.startswith("linux"):
        from agx_env.platforms.desktop import capture_screenshot
        ok_cap, backend = capture_screenshot(out)
        if ok_cap and os.path.exists(out) and os.path.getsize(out) > 0:
            return out, None
        return None, backend
    env = session_env()
    asleep = _screens_off(env)
    if asleep:                                    # wake the screen for the picture, put it back after
        subprocess.run(["hyprctl", "dispatch", "dpms", "on"], capture_output=True, timeout=5, env=env)
        time.sleep(0.8)
    try:
        return _grab(out, env)
    finally:
        if asleep:
            for name in asleep:
                subprocess.run(["hyprctl", "dispatch", "dpms", "off", name], capture_output=True, timeout=5, env=env)


def _grab(out, env):
    candidates = [["grim", out], ["grimshot", "--notify", "save", "screen", out],
                  ["maim", out], ["scrot", "-o", out], ["spectacle", "-b", "-n", "-o", out],
                  ["gnome-screenshot", "-f", out]]
    tried, last = [], ""
    for cmd in candidates:
        if not shutil.which(cmd[0]):
            continue
        tried.append(cmd[0])
        try:
            r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               timeout=12, env=env)
            last = (r.stderr or b"").decode("utf-8", "replace").strip()[:200]
        except Exception as e:
            last = str(e)[:200]
            continue
        if os.path.exists(out) and os.path.getsize(out) > 0:
            return out, None
    if not tried:
        return None, "no screenshot tool found (install grim for Hyprland, or maim/scrot/spectacle)"
    return None, (f"{', '.join(tried)} could not grab the screen "
                  f"(WAYLAND_DISPLAY={env.get('WAYLAND_DISPLAY') or 'unset'}). {last}").strip()


# ------------------------------------------------------------------ dispatch
def self_ids():
    """Every id your "message yourself" chat has come from (phone number and
    LID), so a fresh link recognises it before WhatsApp names the LID."""
    d = load()
    ids = list(d.get("self_ids") or [])
    if d.get("self_jid") and d["self_jid"] not in ids:
        ids.append(d["self_jid"])
    return ids


_late, _told = {}, {}            # chat -> late messages to mention together; chat -> when it heard about an unreadable one


def _say_late(jid, rows):
    if not rows:
        return
    said = []
    for ev in rows[:5]:
        mins = max(1, int(ev.get("age") or 0) // 60)
        text = " ".join((ev.get("text") or "").split())
        said.append(f"“{text[:60]}{'…' if len(text) > 60 else ''}” ({f'{mins} min' if mins < 90 else f'{mins // 60} h'} late)")
    send_text(jid, "⏳ " + ("This reached me late, so I didn't act on it:\n" if len(rows) == 1 else
                           f"{len(rows)} messages reached me late, so I didn't act on them:\n") + "\n".join(said)
              + ("\n…" if len(rows) > 5 else "") + "\nSend it again if you still want it.")


def on_late(ev):
    """A message that reached us 10 min - 6 h after you sent it (WhatsApp resent it, or the laptop was off). Never run it
    late: say so instead. After a night away many come at once, and are mentioned in one go."""
    jid = ev.get("from")
    if not jid or not is_owner(ev):
        return
    if jid in _late:
        return _late[jid].append(ev)
    _late[jid] = []
    _say_late(jid, [ev])
    t = threading.Timer(4, lambda: _say_late(jid, _late.pop(jid, [])))
    t.daemon = True
    t.start()


def on_unreadable(ev):
    """A message of yours that could not be decrypted, and the phone sent no readable copy. Say so (now and then, not each
    time): from your side it looks as if AGX ignored you."""
    STATE_INFO["unread"], STATE_INFO["unread_at"] = STATE_INFO.get("unread", 0) + 1, time.time()
    jid = ev.get("from")
    if not jid or not is_owner(ev) or time.time() - _told.get(jid, 0) < 600:
        return
    _told[jid] = time.time()
    send_text(jid, "⚠️ I got a message from you that I couldn't read, and your phone didn't send it again. Please send it once more.")


def dispatch(ev):
    jid = ev.get("from")
    text = (ev.get("text") or "").strip()
    if not jid:
        return
    if ev.get("self"):                                      # remember the chat to send alerts to
        d = load()
        if d.get("self_jid") != jid or jid not in (d.get("self_ids") or []):
            d["self_jid"] = jid
            d["self_ids"] = list(dict.fromkeys((d.get("self_ids") or []) + [jid]))[-6:]
            save(d)
    if not is_owner(ev):
        # Not the owner: the only thing we ever act on is a correct pairing code
        # (sent from the chat to be added). Strangers get no reply at all.
        if try_pair(jid, text):
            send_text(jid, "Paired ✓  This chat now talks to your AGX.\n\n" + HELP)
        return
    chat = CHATS.get(jid) or CHATS.setdefault(jid, Chat(jid))
    if chat.awaiting is not None:                 # a yes/always/no is pending: this is the answer
        other = ev.get("image") or text[:1] in ("/", "!") or len(text.split()) > 2 or phone.quick(text)
        if answer_word(text) or text.lower() == "/stop" or not other:
            return chat.deliver_answer(text)
        chat.deliver_answer("no")                 # you asked for something else instead
    cmd = text.split(" ")[0].lower()
    if cmd == "/stop" or (chat.busy and text.lower().strip(" .!") in ("stop", "stop it", "cancel")):
        chat.stop.set()
        return send_text(jid, "Stopped." if chat.busy else "Nothing is running.")
    if chat.busy:
        q = None if ev.get("image") else phone.quick(text)
        if q and q["op"] not in phone.POWER:      # "lock" does not wait for a long answer to end
            return threading.Thread(target=chat.quick, args=(q,), daemon=True).start()
        send_text(jid, "Still on your last message; this one is next.")
    chat.inbox.put({"text": text, "image": ev.get("image"), "id": ev.get("id"), "fromMe": ev.get("fromMe", True)})


# ------------------------------------------------------------------ gateway
# What the gateway is doing, for the web app and `agx whatsapp status`:
#   off        not running (no helper, or turned off)
#   unlinked   no working login: link with a QR (web app or `agx whatsapp pair`)
#   pairing    showing a QR, waiting for the scan (STATE_INFO["qr"] = module rows)
#   connecting starting / reconnecting with the saved login
#   online     connected and answering
STATE_INFO = {"state": "off", "qr": None, "since": 0, "note": "", "unread": 0, "unread_at": 0}
# Why WhatsApp closed the connection, where that says more than "it dropped".
CLOSED = {515: "Finishing the link.", 440: "Something else uses this WhatsApp link (another AGX?). Trying again in a minute.",
          405: "WhatsApp wants a newer version; looking it up."}
PAIR_REQUEST = threading.Event()   # the web app asked for a QR
PAIR_CANCEL = threading.Event()
BACKOFF_MAX = 300                  # seconds between restarts when the helper keeps dying


def _set_state(state, **kw):
    if STATE_INFO.get("state") != state:
        STATE_INFO["since"] = time.time()
    STATE_INFO["state"] = state
    STATE_INFO.update(kw)


def _forget_dead_login():
    """WhatsApp unlinked this device, so the saved login can never connect
    again. Move it aside (kept once, for a look) and remember when, instead of
    starting the helper on it forever."""
    dead = AUTH_DIR + ".unlinked"
    shutil.rmtree(dead, ignore_errors=True)
    try:
        os.replace(AUTH_DIR, dead)
    except OSError:
        shutil.rmtree(AUTH_DIR, ignore_errors=True)
    d = load()
    d["unlinked_at"] = time.time()
    save(d)


NOTE_SECONDS = 10                  # how long a /notes popup stays on the laptop's screen


def desktop_note(text, seconds=NOTE_SECONDS):
    """Flash a note on the laptop's screen as a desktop notification that fades
    after `seconds` (the /notes command). Display only: it runs no shell and
    cannot touch anything, so it works whether or not commands are on, and can
    never crash the machine. Non-blocking — a wedged notification daemon can
    never hold up the chat. Returns (shown, reason)."""
    text = (text or "").strip()
    if not text:
        return False, "nothing to show"
    if not shutil.which("notify-send"):
        return False, "notify-send isn't installed (pacman -S libnotify)"
    try:
        subprocess.Popen(
            ["notify-send", "-a", "AGX", "-u", "normal", "-t", str(max(1, int(seconds)) * 1000),
             "📌 Note from your phone", text[:1000]],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=session_env())
    except OSError as e:
        return False, str(e)[:120]
    return True, ""


def _tell_unlinked():
    """Say so where the user will see it: the desktop and, if paired, Telegram."""
    msg = "WhatsApp unlinked AGX. Open the AGX web app → Phone to scan a new QR (or run agx whatsapp pair)."
    try:
        subprocess.Popen(["notify-send", "-a", "AGX", "AGX · WhatsApp", msg], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env=session_env())
    except OSError:
        pass
    try:
        if tgbot.GATEWAY.is_set():
            tgbot.notify_owner("📵 " + msg)
    except Exception:
        pass


def _run_bridge(stop, pairing=False):
    """One helper process, until it exits (or stop / a cancelled pairing).
    Returns 'loggedout', 'ready-then-died', 'died', 'stopped' or 'timeout'."""
    global BRIDGE
    BRIDGE = Bridge(on_message=dispatch, logfile=_path("bridge.log"))
    BRIDGE.start()
    _set_state("connecting" if not pairing else "pairing", qr=None)
    end = time.time() + PAIR_MINUTES * 60
    was_ready = False
    try:
        while BRIDGE.alive.is_set():
            if stop and stop.is_set():
                return "stopped"
            if BRIDGE.ready.is_set():
                was_ready = True
                GATEWAY.set()
            elif GATEWAY.is_set():
                GATEWAY.clear()                   # reconnecting inside the helper
                _set_state("connecting", qr=None)
            if pairing and not was_ready:
                if PAIR_CANCEL.is_set():
                    return "stopped"
                if time.time() > end:
                    return "timeout"
            time.sleep(0.3)
    finally:
        GATEWAY.clear()
        BRIDGE.stop()
    if BRIDGE.loggedout:
        return "loggedout"
    return "ready-then-died" if was_ready else "died"


def serve(stop=None):
    """Stay connected to WhatsApp and answer, until `stop` is set. One gateway
    per AGX (a lock file). No public address: it is a linked device.

    When there is no working login it does not hammer WhatsApp: it waits for
    the web app to ask for a QR (request_pair). If WhatsApp unlinks the device
    it stops, says so, and waits the same way. A helper that keeps crashing is
    restarted with a growing pause (3 s doubling to 5 min)."""
    if not deps_ready():
        return "the WhatsApp helper is not installed yet: agx whatsapp setup"
    from agx_env.core.locks import FileLock
    os.makedirs(STATE, exist_ok=True)
    held = FileLock(_path(".gateway.lock"), timeout=0.0)
    if not held.acquire():
        return "another gateway is already running"
    fails = 0
    try:
        while not (stop and stop.is_set()):
            if not linked():
                if not PAIR_REQUEST.is_set():
                    _set_state("unlinked", qr=None)
                    time.sleep(0.5)
                    continue
                PAIR_REQUEST.clear()
                PAIR_CANCEL.clear()
                os.makedirs(AUTH_DIR, exist_ok=True)
                res = _run_bridge(stop, pairing=True)
                if stop and stop.is_set():
                    break
                if res == "loggedout":
                    _forget_dead_login()
                    _set_state("unlinked", qr=None, note="WhatsApp refused the link; try again")
                elif not linked():
                    shutil.rmtree(AUTH_DIR, ignore_errors=True)   # half-made login from an unscanned QR
                    _set_state("unlinked", qr=None, note="no scan in time" if res == "timeout" else "")
                continue                           # linked: the normal loop below takes over
            res = _run_bridge(stop)
            if res == "stopped":
                break
            if res == "loggedout":
                _forget_dead_login()
                if USER_UNLINK.is_set():          # you pressed Unlink: nothing to warn about
                    USER_UNLINK.clear()
                    _set_state("unlinked", qr=None, note="")
                else:
                    _set_state("unlinked", qr=None, note="WhatsApp unlinked this device")
                    _tell_unlinked()
                fails = 0
                continue
            fails = 0 if res == "ready-then-died" else fails + 1
            pause = min(3 * 2 ** max(fails - 1, 0), BACKOFF_MAX)
            _set_state("connecting", qr=None, note=f"restarting the helper in {pause} s")
            end = time.time() + pause
            while time.time() < end and not (stop and stop.is_set()):
                time.sleep(0.5)
    finally:
        GATEWAY.clear()
        _set_state("off", qr=None)
        held.release()
    return "stopped"


def request_pair():
    """Ask the running gateway for a QR (the web app's Link button). Returns
    False if it is already linked."""
    if linked():
        return False
    PAIR_CANCEL.clear()
    PAIR_REQUEST.set()
    return True


def cancel_pair():
    PAIR_REQUEST.clear()
    PAIR_CANCEL.set()


USER_UNLINK = threading.Event()    # the unlink was asked for here, so it is not news to tell anyone


def unlink():
    """Unlink this device (the web app's Unlink button). Goes through the running
    helper when there is one, so two sessions never fight over the login."""
    if not linked():
        return "not linked"
    if BRIDGE is not None and BRIDGE.alive.is_set():
        USER_UNLINK.set()
        BRIDGE.op({"op": "logout"})
        end = time.time() + 15
        while linked() and time.time() < end:
            time.sleep(0.2)
        if not linked():
            d = load()
            d["allowed"], d["unlinked_at"] = {}, None
            d.pop("me", None)
            save(d)
            return "ok"
    return logout()


def start_gateway():
    """Run the gateway on a thread of the dashboard service. It starts even
    when not linked, so the web app can link it with a QR."""
    if deps_ready() and os.environ.get("AGX_WHATSAPP", "1") != "0":
        threading.Thread(target=serve, daemon=True, name="whatsapp").start()
        threading.Thread(target=_alert_monitor, daemon=True, name="wa-alerts").start()


def status():
    d = load()
    return {"deps": deps_ready(), "linked": linked(), "me": d.get("me"), "commands": commands_on(),
            "autorun": autorun_on(), "alerts": alerts_on(), "state": STATE_INFO["state"],
            "since": STATE_INFO["since"], "note": STATE_INFO.get("note", ""), "qr": STATE_INFO.get("qr"),
            "unread": STATE_INFO["unread"] if time.time() - STATE_INFO["unread_at"] < 86400 else 0,
            "unlinked_at": d.get("unlinked_at"),
            "paired": [{"jid": k, **v} for k, v in d.get("allowed", {}).items()],
            "pairing": bool(d.get("code") and time.time() < d.get("until", 0))}


# ------------------------------------------------------------------ setup helpers (called by the CLI)
def install_deps():
    """npm install in wa/. Returns (ok, message)."""
    npm = shutil.which("npm")
    if not npm:
        return False, "npm is not installed. Install Node.js (which includes npm), then run this again."
    try:
        r = subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=WA_DIR, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return False, "npm install took too long; run it yourself in wa/."
    if r.returncode != 0 or not deps_ready():
        out = r.stdout or "npm install failed"
        if "EALLOWGIT" in out or "git+http" in out or "Fetching packages of type" in out:
            return False, ("npm could not fetch a git-hosted dependency (libsignal). Make sure git is installed and "
                           "can reach github.com, then run `agx whatsapp setup` again. Details:\n" + out[-800:])
        return False, out[-1500:]
    return True, "the WhatsApp helper is installed"


def pair_interactive(timeout=180):
    """Run the helper attached to the terminal so its QR shows, and return once
    linked. Returns 'ready' / 'timeout' / 'loggedout' / 'nodeps'."""
    if not deps_ready():
        return "nodeps"
    os.makedirs(AUTH_DIR, exist_ok=True)
    node = shutil.which("node") or "node"
    # stderr inherits the terminal (so the QR is visible); stdout is the event stream.
    proc = subprocess.Popen([node, BRIDGE_JS, AUTH_DIR], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, bufsize=1, cwd=WA_DIR)
    result = "timeout"
    end = time.time() + timeout
    try:
        while time.time() < end:
            line = proc.stdout.readline()
            if not line:
                if proc.poll() is not None:
                    break
                continue
            try:
                ev = json.loads(line.strip())
            except ValueError:
                continue
            if ev.get("type") == "ready":
                _save_me(ev.get("me"))
                result = "ready"
                break
            if ev.get("type") in ("loggedout", "fatal"):
                result = "loggedout"
                break
    finally:
        try:
            proc.stdin.write(json.dumps({"op": "quit"}) + "\n")
            proc.stdin.flush()
        except Exception:
            pass
        _leave(proc)
    return result


def logout():
    """Unlink the device and forget the owner. Returns 'ok' or 'not linked'."""
    if not linked():
        return "not linked"
    if deps_ready():
        node = shutil.which("node") or "node"
        try:
            proc = subprocess.Popen([node, BRIDGE_JS, AUTH_DIR], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, bufsize=1, cwd=WA_DIR)
            end = time.time() + 30
            while time.time() < end:
                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    continue
                try:
                    ev = json.loads(line.strip())
                except ValueError:
                    continue
                if ev.get("type") == "ready":
                    proc.stdin.write(json.dumps({"op": "logout"}) + "\n")
                    proc.stdin.flush()
                if ev.get("type") == "loggedout":
                    break
            proc.terminate()
        except Exception:
            pass
    shutil.rmtree(AUTH_DIR, ignore_errors=True)
    d = load()
    d.pop("me", None)
    d["allowed"] = {}
    save(d)
    return "ok"


if __name__ == "__main__":
    print(serve())
