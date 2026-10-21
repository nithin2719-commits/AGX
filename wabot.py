#!/usr/bin/env python3
"""Talk to your AGX from your own WhatsApp, like texting a person.

This links to your real WhatsApp as a device (the same "Linked devices" feature
you use for WhatsApp Web): scan a QR once and your machine stays connected. The
dashboard service then answers you, so there is no public address, port
forwarding or webhook. A small Node helper (wa/bridge.js, using Baileys) is the
transport; this module is the brain, and it is a close sibling of tgbot.py:

  1. agx whatsapp setup      # installs the Node helper (npm install in wa/)
  2. agx whatsapp pair       # shows a QR; scan it from WhatsApp
  3. agx down && agx up      # restart the service so it starts answering

Your command channel is your own **"message yourself"** chat: open the chat with
your own name (the one WhatsApp labels "You"/"(You)") and text it. The bot only
ever answers that chat and any extra chat you pair with a code - never your real
conversations with other people, which it ignores completely.

From WhatsApp the assistant has its safe tools: web search, reading pages,
memory, skills, searching your past chats, helper agents and its checklist. It
does not write or edit files from the phone. Running commands on the computer is
**off until you turn it on** (`agx whatsapp commands on`), and then every command
waits for you to reply *yes* / *always* / *no*, with the exact command shown
first - the same gate as the Telegram side. /shot sends a picture of your
desktop, /img draws one, /routines and /run work with your routines, /new starts
a fresh chat, /stop stops the reply in progress.
"""
import fcntl, glob, json, os, queue, re, secrets, shutil, subprocess, tempfile, threading, time

import providers
import tgbot  # single source of truth for the dangerous-command list and shell markers

# ------------------------------------------------------------------ paths & config
BASE = providers.BASE
WA_DIR = os.path.join(BASE, "wa")
BRIDGE_JS = os.path.join(WA_DIR, "bridge.js")
STATE = os.path.join(providers.STATE, "whatsapp")
AUTH_DIR = os.path.join(STATE, "auth")

PHONE_TOOLS = ("web_search", "read_url", "browser", "remember", "use_skill", "search_chats", "delegate", "make_skill",
               "todo")
ASK_MINUTES = 10                 # how long a yes/always/no question waits for a reply
PAIR_MINUTES = 10
STEPS = 16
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

HELP = ("I'm your AGX on WhatsApp. Ask me anything: I search the web, read pages, use the browser on your computer "
        "(I ask before I click or type), remember what you tell me and use your skills.\n\n"
        "⚡ *!command* runs a shell command instantly (no AI): *!uptime*, *!systemctl poweroff* · "
        "/status a quick laptop health card (battery, disk, RAM, temp) · /alerts on|off (I warn you about low "
        "battery / full disk) · "
        "📷 send a photo to ask about it · /shot a picture of your desktop · /img <prompt> draws a picture · "
        "/get <path> sends you a file from the computer · /routines · /run <routine> · /new starts a fresh chat · /stop")

COMMANDS_NOTE = ("You are answering on the user's phone, over WhatsApp. run_command runs on their own computer "
                 "(Linux, Arch + Hyprland), in their home folder, and the user replies yes to each command before it "
                 "runs. Use it when they ask for something done on the computer (its status, apps, files, settings). "
                 "Power actions use systemd and need no password: shut down with `systemctl poweroff`, restart with "
                 "`systemctl reboot`, sleep with `systemctl suspend`, lock with `hyprlock` or `loginctl lock-session`. "
                 "`sudo` does NOT work here (it cannot prompt for a password), so never use sudo or plain `shutdown`; "
                 "prefer a command that needs no root. If they ask for a screenshot or a picture of the screen, do NOT "
                 "run a command (a command only returns text, it cannot send an image) - tell them to send /shot, "
                 "which sends the actual picture. Run exactly what the task needs, one step at a time, never anything "
                 "destructive they did not ask for, and nothing interactive (commands get no keyboard). Then say "
                 "briefly what happened, with the relevant output.")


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
    seen = {}
    while not (stop and stop.is_set()):
        if alerts_on() and GATEWAY.is_set():
            try:
                _check_alerts(seen)
            except Exception:
                pass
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


def _save_me(me):
    if me:
        d = load()
        d["me"] = me
        save(d)


def deps_ready():
    return os.path.isdir(os.path.join(WA_DIR, "node_modules", "@whiskeysockets", "baileys"))


def linked():
    return os.path.exists(os.path.join(AUTH_DIR, "creds.json"))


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

    def start(self):
        node = shutil.which("node") or "node"
        err = open(self.logfile, "a") if self.logfile else subprocess.DEVNULL
        self.proc = subprocess.Popen([node, BRIDGE_JS, AUTH_DIR], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=err, text=True, bufsize=1, cwd=WA_DIR)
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
                elif t == "loggedout":
                    self.ready.clear()
                elif t == "message" and self.on_message:
                    try:
                        self.on_message(ev)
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
        try:
            self.proc.terminate()
        except Exception:
            pass


# ------------------------------------------------------------------ sending
def wa_format(md):
    """AGX answers are Markdown; WhatsApp wants *bold* and _italic_. Convert the
    few things that differ and leave the rest (it reads fine as plain text)."""
    s = md or ""
    s = re.sub(r"\*\*(.+?)\*\*", r"*\1*", s, flags=re.S)       # **bold** -> *bold*
    s = re.sub(r"(?m)^#{1,6}\s*(.+?)\s*$", r"*\1*", s)         # headings -> bold line
    return s


def send_text(jid, md):
    if BRIDGE is None:
        return
    text = wa_format(md).strip() or "…"
    for chunk in _split(text, 4000):
        BRIDGE.op({"op": "send", "to": jid, "text": chunk})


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
    out, cur = [], ""
    for line in text.split("\n"):
        while len(line) > limit:                               # a single very long line
            out.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = line
        else:
            cur = (cur + "\n" + line) if cur else line
    if cur:
        out.append(cur)
    return out or [""]


def presence(jid, state="composing"):
    if BRIDGE is not None:
        BRIDGE.op({"op": "presence", "to": jid, "state": state})


# ------------------------------------------------------------------ answers (no buttons on WhatsApp)
_YES = {"y", "yes", "yeah", "yep", "ok", "okay", "sure", "go", "run", "confirm", "do", "👍", "✅", "1"}
_ALWAYS = {"a", "always", "trust", "whitelist", "2"}
_NO = {"n", "no", "nope", "cancel", "stop", "abort", "never", "dont", "don't", "✖", "❌", "3"}


SHOT_INTENT = re.compile(r"screen\s*shot|scrn\s*shot|\bss\b|"
                         r"\b(capture|grab|snap)\s+(the\s+|my\s+)?screen\b", re.I)


def wants_shot(text):
    """A plain-words request for a screenshot, so the gateway can send the real
    picture itself instead of the assistant running a command (which can only
    return text)."""
    t = (text or "").strip().lower()
    return t in ("ss", "shot", "screen") or bool(SHOT_INTENT.search(t))


def answer_word(raw):
    """Map a free-text reply to 'y' / 'a' / 'n', or '' if it is neither."""
    r = (raw or "").strip().lower()
    for bucket, code in ((_ALWAYS, "a"), (_YES, "y"), (_NO, "n")):
        if r in bucket:
            return code
    tok = r.split()[0] if r.split() else ""
    for bucket, code in ((_ALWAYS, "a"), (_YES, "y"), (_NO, "n")):
        if tok in bucket:
            return code
    return ""


# ------------------------------------------------------------------ one chat
CHATS = {}                       # jid -> Chat


class Chat:
    """One owner chat: its AGX conversation, worked through one message at a
    time on its own thread. Approvals come back as text replies."""

    def __init__(self, jid):
        self.jid, self.inbox, self.stop = jid, queue.Queue(), threading.Event()
        self.busy = False
        self.sites = set()                       # sites "always" was replied for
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
        browser: ask and wait for the reply (or /stop, or ASK_MINUTES)."""
        if kind == "run_command":
            if not commands_on():
                return False
            if autorun_on():                              # the user turned confirmations off
                return True
            cmd = (args.get("command") or "").strip()
            prog = os.path.basename((cmd.split() or [""])[0])
            simple = bool(prog) and not SHELL_JOIN.search(cmd) and prog not in ASK_EVERY_TIME
            if simple and prog in self.cmds:
                return True
            note = "" if simple else "\n_(asked every time: it can do a lot)_"
            ans = self.ask(f"💻 *Run this on your computer?*\n```{cmd[:3000]}```\nreply: *yes* / *always* / *no*{note}")
            if ans == "a" and simple:
                self.cmds.add(prog)
            return ans in ("y", "a")
        if kind != "browser":
            return False
        site = args.get("site", "")
        if site in self.sites:
            return True
        ans = self.ask(browser_question(args) + "\nreply: *yes* / *always* / *no*")
        if ans == "a":
            self.sites.add(site)
        return ans in ("y", "a")

    # ---- chat storage (shared with the web app) ----
    def _record(self):
        import agent
        d = load().get("chats", {}).get(self.jid) or {}
        c = agent.get_chat(d["id"]) if d.get("id") else None
        return c or {"id": time.strftime("%Y%m%d-%H%M%S") + "-wa", "log": [], "source": "whatsapp"}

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
                send_text(self.jid, f"Something went wrong: {str(e)[:300]}")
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
        if cmd == "/alerts":
            a = arg.strip().lower()
            if a in ("on", "yes", "1", "true"):
                set_alerts(True)
            elif a in ("off", "no", "0", "false"):
                set_alerts(False)
            return send_text(self.jid, "🔔 Alerts are *on* — I'll warn you about low battery and a full disk. "
                             "*/alerts off* to stop." if alerts_on() else
                             "🔕 Alerts are *off*. */alerts on* for battery/disk warnings.")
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
            return send_text(self.jid, "🔒 Commands are *off* — I won't run anything on your computer now. "
                                       "Turn back on with */commands on*.")
        if cmd == "/autorun":
            a = arg.strip().lower()
            if a in ("on", "yes", "1", "true"):
                set_commands(True)                        # autorun is meaningless without commands on
                set_autorun(True)
            elif a in ("off", "no", "0", "false"):
                set_autorun(False)
            if autorun_on():
                return send_text(self.jid, "⚠️ *Auto-run is ON.* I now run every command with no confirmation — "
                                           "including ones that can wipe or shut down the machine. Anyone who can "
                                           "message this chat can control your computer. Turn it off any time with "
                                           "*/autorun off*.")
            return send_text(self.jid, "Auto-run is *off* — I ask before each command (dangerous ones always). "
                                       "Turn on with */autorun on*.")
        if cmd.startswith("/") and cmd != "/stop":
            return send_text(self.jid, f"I don't know {cmd}. /help lists what I do.")
        if not text and not image:
            return
        if image is None and text[:1] in ("!", "$"):  # !<command>: run it directly, no AI round-trip (fast)
            return self.run_direct(text[1:].strip())
        if image is None and wants_shot(text):        # "take a screenshot" -> send the real picture, no command
            return self.shot()
        self.reply(text, image)

    def run_direct(self, cmd):
        """`!<command>`: run a shell command straight away, skipping the assistant
        — the fast path. Still goes through the same gate (commands on, and the
        yes/no unless auto-run is on)."""
        if not commands_on():
            return send_text(self.jid, "🔒 Commands are off. Turn on with */commands on*.")
        if not cmd:
            return send_text(self.jid, "Give a command, e.g. *!uptime*")
        if not self.approve("run_command", {"command": cmd}):
            return send_text(self.jid, "Okay, didn't run it.")
        import agent                                   # no typing indicator: the command is instant
        r = agent.run_command(cmd, os.path.expanduser("~"))
        out = (r.get("stdout") or "").strip() or "(no output)"
        tail = "" if r.get("exit") == 0 else f"\n_exit {r.get('exit')}_"
        send_text(self.jid, f"```\n{out[:3500]}\n```{tail}")

    def reply(self, text, image=None):
        import agent
        c = self._record()
        c["log"].append({"role": "user", "content": text or "What's in this picture?", "kind": "text",
                         "at": time.strftime("%H:%M")})
        msgs = [{"role": m["role"], "content": m["content"]} for m in c["log"][-16:]
                if m.get("kind", "text") == "text" and m.get("content") and not m.get("err")]
        ctx = {"todo": c.get("todo") or [], "chat_id": c["id"],
               "trace": [t for m in c["log"] if m.get("tools") for t in m["tools"] if isinstance(t, str)][-30:]}
        done = threading.Event()
        threading.Thread(target=self._busy, args=(done,), daemon=True).start()
        out, used, model, error = "", [], "", ""
        try:
            if image:                                     # a photo: straight to a vision model
                import workspace
                data_url = _data_url(image)
                if not data_url:
                    done.set()
                    return send_text(self.jid, "I couldn't read that image (PNG/JPEG/WebP/GIF, 8 MB max).")
                gen = ((k, v) for piece in workspace.chat_stream({"messages": msgs, "image": data_url})
                       for k, v in piece.items())
            else:
                if commands_on():
                    msgs.insert(0, {"role": "system", "content": COMMANDS_NOTE})
                gen = agent.run(msgs, tools=phone_tools(), ctx=ctx, max_steps=STEPS, approve=self.approve,
                                cwd=os.path.expanduser("~"))
            for kind, val in gen:
                if self.stop.is_set():
                    error = "stopped"
                    break
                if kind == "delta":
                    out += val
                elif kind == "model":
                    model = val
                elif kind == "tool_done":
                    used.append(val["summary"])
                    shot = (val.get("result") or {}).get("screenshot") if val["name"] == "browser" else None
                    if shot:
                        try:
                            send_image(self.jid, shot, (val["result"].get("title") or "")[:200])
                        except Exception:
                            pass
                elif kind == "error":
                    error = str(val)
        finally:
            done.set()
            if image:
                try:
                    os.unlink(image)                      # the downloaded photo was only needed for this reply
                except OSError:
                    pass
        if used:
            out = out.rstrip() + "\n\n" + "_" + " · ".join(used[:6]) + ("…" if len(used) > 6 else "") + "_"
        send_text(self.jid, out.strip() or f"No answer just now ({error or 'every model was busy'}). Try again.")
        c["log"].append({"role": "assistant", "content": out.strip() or error, "kind": "text", "model": model,
                         "err": bool(error and not out.strip()), "tools": used or None})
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
        send_image(self.jid, path, "your desktop")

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
            meta = images.generate(prompt[:2000], source="whatsapp")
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


def browser_question(args):
    verb = {"click": "click", "type": "type into", "select": "choose in", "check": "tick", "press": "press a key on",
            "hover": "point at"}.get(args.get("action"), args.get("action", "use"))
    q = f"🌐 May I {verb} {args.get('element') or 'the page'} on {args.get('site') or 'this site'}?"
    said = args.get("text") if args.get("action") == "type" else args.get("option") or args.get("key")
    return q + (f"\n\n“{said}”" + (" ⏎" if args.get("submit") else "") if said else "")


def routines_text():
    import routines as R
    recs = R.list_all()
    if not recs:
        return 'No routines yet. Add one in the web app or with agx routine add name "every day at 8am" "what to do".'
    lines = []
    for r in recs:
        when = ("off" if not r.get("enabled", True) else
                time.strftime("next %a %H:%M", time.localtime(r["next_run"])) if r.get("next_run") else "on demand")
        lines.append(f"• *{r['name']}* · {R.describe(r['schedule'])} · {when}"
                     + (f" · last {r['last_status']}" if r.get("last_status") else ""))
    return "\n".join(lines) + "\n\n/run <name> runs one now."


def _display_env():
    """An environment a screenshot tool can use even when the background service
    did not inherit the graphical session: point it at the user's Wayland (and
    X11) display by finding the socket under the runtime dir."""
    env = dict(os.environ)
    xdg = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env["XDG_RUNTIME_DIR"] = xdg
    if not env.get("WAYLAND_DISPLAY"):
        try:
            socks = sorted(n for n in os.listdir(xdg) if n.startswith("wayland-") and not n.endswith(".lock"))
            if socks:
                env["WAYLAND_DISPLAY"] = socks[0]
        except OSError:
            pass
    env.setdefault("DISPLAY", ":0")
    return env


def desktop_screenshot():
    """A picture of the whole desktop. Returns (path, None) or (None, reason).
    Uses whatever is installed; grim for Wayland/Hyprland, then X11 fallbacks."""
    out = os.path.join(tempfile.gettempdir(), f"agx-shot-{int(time.time())}.png")
    env = _display_env()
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
                               timeout=25, env=env)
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
def dispatch(ev):
    jid = ev.get("from")
    text = (ev.get("text") or "").strip()
    if not jid:
        return
    if ev.get("self") and load().get("self_jid") != jid:    # remember the chat to send alerts to
        d = load()
        d["self_jid"] = jid
        save(d)
    if not is_owner(ev):
        # Not the owner: the only thing we ever act on is a correct pairing code
        # (sent from the chat to be added). Strangers get no reply at all.
        if try_pair(jid, text):
            send_text(jid, "Paired ✓  This chat now talks to your AGX.\n\n" + HELP)
        return
    chat = CHATS.get(jid) or CHATS.setdefault(jid, Chat(jid))
    if chat.awaiting is not None:                 # a yes/always/no is pending: this is the answer
        return chat.deliver_answer(text)
    cmd = text.split(" ")[0].lower()
    if cmd == "/stop":
        chat.stop.set()
        return send_text(jid, "Stopped." if chat.busy else "Nothing is running.")
    if chat.busy:
        send_text(jid, "Still on your last message; this one is next.")
    chat.inbox.put({"text": text, "image": ev.get("image")})


# ------------------------------------------------------------------ gateway
def serve(stop=None):
    """Stay connected to WhatsApp and answer, until `stop` is set. One gateway
    per AGX (a lock file). No public address: it is a linked device."""
    if not deps_ready():
        return "the WhatsApp helper is not installed yet: agx whatsapp setup"
    if not linked():
        return "not linked yet: agx whatsapp pair"
    os.makedirs(STATE, exist_ok=True)
    held = open(_path(".gateway.lock"), "w")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return "another gateway is already running"
    global BRIDGE
    BRIDGE = Bridge(on_message=dispatch, logfile=_path("bridge.log"))
    BRIDGE.start()
    GATEWAY.set()
    try:
        while not (stop and stop.is_set()):
            if not BRIDGE.alive.is_set():         # the helper died: restart it after a breath
                time.sleep(3)
                if stop and stop.is_set():
                    break
                BRIDGE = Bridge(on_message=dispatch, logfile=_path("bridge.log"))
                BRIDGE.start()
            time.sleep(0.5)
    finally:
        GATEWAY.clear()
        BRIDGE.stop()
    return "stopped"


def start_gateway():
    """Run the gateway on a thread of the dashboard service, when linked."""
    if deps_ready() and linked() and os.environ.get("AGX_WHATSAPP", "1") != "0":
        threading.Thread(target=serve, daemon=True, name="whatsapp").start()
        threading.Thread(target=_alert_monitor, daemon=True, name="wa-alerts").start()


def status():
    d = load()
    return {"deps": deps_ready(), "linked": linked(), "me": d.get("me"), "commands": commands_on(),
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
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            pass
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
