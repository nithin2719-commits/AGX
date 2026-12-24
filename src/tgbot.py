#!/usr/bin/env python3
"""Talk to your AGX from Telegram, like texting a person.

Set it up once:

  1. In Telegram, ask @BotFather for a new bot (/newbot) and copy its token.
  2. agx telegram setup <token>
  3. agx telegram pair      -> a six-digit code; send it to your bot.

The dashboard service then answers your messages (agx telegram run does it in
the foreground). Only chats that sent a pairing code are answered; anyone else
gets one line saying the bot is private.

From the phone the assistant has its safe tools: web search, reading pages,
memory, skills, searching your past chats, helper agents and its checklist. It
does not write files or run commands from a phone. /img draws a picture, a
photo with a question goes to a vision model, /routines and /run <name> work
with your routines, /new starts a fresh chat. Phone chats are saved with the
others, so they show up in the web app and in `agx /history` too.

The phone assistant can use AGX's browser on your computer too: it reads pages
freely, and asks you with buttons before it clicks or types on a site. /shot
sends you a picture of what that browser shows.

Remote control (rc.py): when you type /rc in agx, this chat follows that
terminal session - its steps in one live message, its answers, and its
questions with Yes / Always / No buttons. What you send goes to agx as your
next message; /detach talks to the phone assistant again and /rc switches.
"""
import json, os, queue, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request, uuid

import browser
import phone
import providers
from phone import browser_question, routines_text  # noqa: F401 (routines asks with it)

STATE = os.path.join(providers.STATE, "telegram")
API = "https://api.telegram.org"
PHONE_TOOLS = ("web_search", "read_url", "browser", "remember", "remind", "use_skill", "search_chats", "delegate", "make_skill",
               "todo", "computer", "draw")
ASK_MINUTES = 10             # how long a question with buttons waits for a tap
# Programs "Always" never covers: each run of these is asked about (they can do anything, or undo a lot).
ASK_EVERY_TIME = {"sh", "bash", "zsh", "fish", "sudo", "doas", "su", "pkexec", "rm", "dd", "mkfs", "shred", "chmod", "chown",
                  "python", "python3", "node", "perl", "ruby", "eval", "exec", "env", "xargs", "find", "git", "curl",
                  "wget", "ssh", "scp", "rsync", "mv", "cp", "kill", "pkill", "killall", "systemctl", "reboot",
                  "shutdown", "poweroff"}
SHELL_JOIN = re.compile(r"[;&|`<>\n]|\$\(")
PAIR_MINUTES = 10
STEPS = 40                   # a job in the browser takes many small ones
COMMANDS = [("new", "start a fresh chat"), ("img", "draw a picture: /img a fox in snow"),
            ("shot", "a picture of what AGX's browser shows"),
            ("rc", "remote control: follow and steer an agx terminal session"),
            ("detach", "stop following the terminal; talk to the phone assistant"),
            ("routines", "your routines and when they run"), ("run", "run a routine now: /run morning-brief"),
            ("stop", "stop the reply in progress"), ("help", "what this bot can do")]
HELP = ("I'm your AGX. Text me like a person: ask anything, or tell me what to do on your laptop.\n\n"
        "**Done at once, no AI:** lock · battery · vol 40 · mute · brightness 60 · pause · next · wifi · ip · "
        "shutdown in 10 min\n\n"
        "Send a photo with a question about it · /img a fox in snow · /shot shows the browser · /rc steers an agx terminal "
        "· /routines · /run <routine> · /new starts a fresh chat · /stop")


DESCRIPTION = ("Your own AGX, on your phone. Ask anything: it searches the web, uses a real browser on your computer "
               "(and asks before it clicks or types), draws pictures, runs your routines, and with /rc you follow and "
               "steer an agx terminal session, approving its steps with a tap.\n\nPrivate: it only answers chats its "
               "owner paired with `agx telegram pair`.")
SHORT_DESCRIPTION = "Your AGX: web search, a real browser, pictures, routines and remote control of your terminal."


class TelegramError(Exception):
    pass


def commands_on():
    """Whether the phone assistant may run commands on this computer (each
    one approved with a tap): `agx telegram commands on|off`. Read from
    config.env every time, so switching needs no restart."""
    value = os.environ.get("TELEGRAM_COMMANDS", "")
    try:
        with open(providers.CONFIG, encoding="utf-8") as f:
            for line in f:
                m = re.match(r"\s*(?:export\s+)?TELEGRAM_COMMANDS=[\"']?([A-Za-z0-9]*)", line)
                if m:
                    value = m.group(1)
    except OSError:
        pass
    return value.lower() in ("1", "on", "yes", "true")


def set_commands(on):
    """Switch commands from the phone on or off in config.env (mode 600)."""
    try:
        with open(providers.CONFIG, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        lines = []
    lines = [l for l in lines if not re.match(r"^\s*#?\s*(export\s+)?TELEGRAM_COMMANDS=", l)]
    lines.append(f'export TELEGRAM_COMMANDS="{"on" if on else "off"}"')
    tmp = providers.CONFIG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, providers.CONFIG)
    os.environ["TELEGRAM_COMMANDS"] = "on" if on else "off"


def phone_tools():
    return PHONE_TOOLS + (("run_command",) if commands_on() else ())


def token():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


# ------------------------------------------------------------------ the Bot API
def call(method, payload=None, timeout=40, tok=None, tries=3):
    """One Bot API call; returns its result or raises TelegramError. When
    Telegram says to slow down (429: a chat takes about one message a
    second), wait as long as it asks and try again."""
    tok = tok or token()
    if not tok:
        raise TelegramError("no bot token: agx telegram setup <token>")
    for attempt in range(tries):
        req = urllib.request.Request(f"{API}/bot{tok}/{method}", data=json.dumps(payload or {}).encode(),
                                     headers={"Content-Type": "application/json", "User-Agent": "AGX/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                got = json.load(r)
        except urllib.error.HTTPError as e:
            try:
                got = json.load(e)
            except ValueError:
                raise TelegramError(f"HTTP {e.code}") from None
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise TelegramError(f"cannot reach Telegram: {e}") from None
        if got.get("ok"):
            return got.get("result")
        wait = (got.get("parameters") or {}).get("retry_after")
        if got.get("error_code") == 429 and wait and attempt < tries - 1 and method != "getUpdates":
            time.sleep(min(float(wait), 30) + 0.2)
            continue
        raise TelegramError(f"{got.get('error_code', '')} {got.get('description', 'failed')}".strip())
    raise TelegramError("Telegram kept asking to slow down")


def set_profile(tok=None):
    """The bot's command menu, its description (shown before someone starts
    it) and the short one on its profile. Best effort."""
    for method, payload in (("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in COMMANDS]}),
                            ("setMyDescription", {"description": DESCRIPTION}),
                            ("setMyShortDescription", {"short_description": SHORT_DESCRIPTION})):
        try:
            call(method, payload, timeout=15, tok=tok)
        except TelegramError:
            pass


def send_photo(chat_id, path, caption=""):
    """sendPhoto with the file itself (multipart/form-data)."""
    boundary = uuid.uuid4().hex
    with open(path, "rb") as f:
        data = f.read()
    parts = []
    for k, v in (("chat_id", str(chat_id)), ("caption", caption[:1000])):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="{os.path.basename(path)}"\r\n'
                 f"Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"{API}/bot{token()}/sendPhoto", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def photo_data_url(file_id):
    """A photo someone sent, as a data: URL for a vision model."""
    import base64
    info = call("getFile", {"file_id": file_id})
    with urllib.request.urlopen(f"{API}/file/bot{token()}/{info['file_path']}", timeout=60) as r:
        raw = r.read(8 * 1024 * 1024)
    return "data:image/jpeg;base64," + base64.b64encode(raw).decode()


def send_text(chat_id, md):
    """Send a Markdown reply as Telegram HTML, split to fit; plain text if
    Telegram rejects the markup."""
    try:
        import tgformat
        chunks, fallback = tgformat.split(tgformat.to_html(md)), tgformat.plain(md)
        mode = "HTML"
    except ImportError:
        chunks, fallback, mode = [md[i:i + 4000] for i in range(0, len(md), 4000)] or [md], md, None
    for chunk in chunks:
        try:
            call("sendMessage", {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": True,
                                 **({"parse_mode": mode} if mode else {})})
        except TelegramError as e:
            if "parse" not in str(e).lower() and "can't" not in str(e).lower():
                raise
            for i in range(0, len(fallback), 4000):              # the markup was refused: send it plain
                call("sendMessage", {"chat_id": chat_id, "text": fallback[i:i + 4000]})
            return


# ------------------------------------------------------------------ who may talk to it
def _path(name):
    return os.path.join(STATE, name)


def load():
    try:
        with open(_path("telegram.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"allowed": {}, "chats": {}}


def save(d):
    os.makedirs(STATE, exist_ok=True)
    tmp = _path("telegram.json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, _path("telegram.json"))


def new_code():
    """A one-time pairing code, good for PAIR_MINUTES."""
    d = load()
    d["code"], d["until"] = f"{secrets.randbelow(10**6):06d}", time.time() + PAIR_MINUTES * 60
    save(d)
    return d["code"]


def try_pair(chat_id, text, who):
    d = load()
    code = re.sub(r"\D", "", text or "")
    if d.get("code") and code == d["code"] and time.time() < d.get("until", 0):
        d.setdefault("allowed", {})[str(chat_id)] = {"name": who, "since": time.time()}
        d.pop("code", None)
        d.pop("until", None)
        save(d)
        return True
    return False


def allowed(chat_id):
    return str(chat_id) in load().get("allowed", {})


def unpair(chat_id=None):
    d = load()
    gone = list(d.get("allowed", {})) if chat_id is None else [str(chat_id)]
    for c in gone:
        d.get("allowed", {}).pop(c, None)
        d.get("chats", {}).pop(c, None)
    save(d)
    return gone


# ------------------------------------------------------------------ one chat
class Chat:
    """One paired Telegram chat: its AGX conversation, worked through one
    message at a time on its own thread."""

    def __init__(self, chat_id):
        self.chat_id, self.inbox, self.stop = chat_id, queue.Queue(), threading.Event()
        self.busy = False
        self.sites = set()                       # sites "Always" was tapped for
        self.said = ""                           # the request being worked on, in the owner's words
        self.cmds = set()                        # programs "Always" was tapped for
        threading.Thread(target=self._loop, daemon=True).start()

    def approve(self, kind, args):
        """The phone assistant wants to run a command on the computer, or click
        or type in the browser: ask with buttons and wait for a tap (or /stop,
        or ASK_MINUTES)."""
        if kind == "run_command":
            if not commands_on():
                return False
            cmd = (args.get("command") or "").strip()
            prog = os.path.basename((cmd.split() or [""])[0])
            simple = bool(prog) and not SHELL_JOIN.search(cmd) and prog not in ASK_EVERY_TIME
            if simple and prog in self.cmds:
                return True
            note = "" if simple else "\n<i>(asked every time: it can do a lot)</i>"
            ans = ask(self.chat_id, f"💻 <b>Run this on your computer?</b>\n<pre>{_esc(cmd[:3000])}</pre>{note}",
                      stop=self.stop, html=True)
            if ans == "a" and simple:
                self.cmds.add(prog)
            return ans in ("y", "a")
        if kind == "computer":                    # sleep, restart, shut down, or input on the desktop: this once
            act = args.get("action")
            if act == "lock":
                return True
            q = (phone.desktop_question(args) if args.get("shown") else phone.power_question(args)).replace("```", "\n").replace("*", "")
            if not commands_on() or ask(self.chat_id, q, stop=self.stop) != "y":
                return False
            if act in phone.BYE and not args.get("after"):       # said now: in a moment there is nobody left to say it
                send_text(self.chat_id, phone.BYE[act])
            return True
        if kind != "browser":
            return False
        return phone.browser_ok(args, self.said, self.sites, ask=lambda q: ask(self.chat_id, q, stop=self.stop))

    def _record(self):
        import agent
        d = load().get("chats", {}).get(str(self.chat_id)) or {}
        c = agent.get_chat(d["id"]) if d.get("id") else None
        return c if phone.fresh(c) else {"id": time.strftime("%Y%m%d-%H%M%S") + "-tg", "log": [], "source": "telegram"}

    def _keep(self, c):
        import agent
        rec = agent.save_chat(dict(c, source="telegram", at=int(time.time() * 1000)))
        d = load()
        d.setdefault("chats", {})[str(self.chat_id)] = {"id": rec["id"]}
        save(d)

    def _typing(self, done, action="typing"):
        while not done.is_set():
            try:
                call("sendChatAction", {"chat_id": self.chat_id, "action": action}, timeout=10)
            except TelegramError:
                pass
            done.wait(4.5)

    def _loop(self):
        while True:
            msg = self.inbox.get()
            self.busy = True
            self.stop.clear()
            try:
                self.handle(msg)
            except Exception as e:                  # one bad message never stops the chat
                try:
                    call("sendMessage", {"chat_id": self.chat_id, "text": f"Something went wrong: {str(e)[:300]}"})
                except TelegramError:
                    pass
            finally:
                self.busy = False

    def handle(self, msg):
        text = (msg.get("text") or msg.get("caption") or "").strip()
        cmd, _, arg = text.partition(" ")
        cmd = cmd.split("@")[0].lower()
        if cmd in ("/start", "/help"):
            return send_text(self.chat_id, HELP + ("\n\n💻 I can also run commands on your computer; each one waits "
                                                  "for your tap." if commands_on() else ""))
        if cmd == "/new":
            d = load()
            d.get("chats", {}).pop(str(self.chat_id), None)
            save(d)
            return send_text(self.chat_id, "Fresh chat. What's next?")
        if cmd == "/routines":
            return send_text(self.chat_id, routines_text())
        if cmd in ("/shot", "/screen"):
            return self.shot()
        if cmd == "/run":
            return self.run_routine(arg.strip())
        if cmd in ("/img", "/draw", "/image"):
            return self.draw(arg.strip())
        if cmd.startswith("/") and cmd != "/stop":
            return send_text(self.chat_id, f"I don't know {cmd}. /help lists what I do.")
        image = photo_data_url(msg["photo"][-1]["file_id"]) if msg.get("photo") else None
        if not text and not image:
            return
        q = None if image else phone.quick(text)      # "lock", "vol 40", "battery": done at once, with no model
        if q and self.quick(q, text):
            return
        self.reply(text, image)

    def quick(self, q, text=""):
        """A plain-words action. False: a model should take the message after all. `text` is what was said, to keep in the chat."""
        import agent
        op, after, sent = q["op"], q.get("after"), False
        if op not in phone.POWER:
            said = None if op == "card" else phone.act(q, "tgbot", self.approve)
            if not said:
                return False
        elif not commands_on():
            said = "🔒 Commands from the phone are off, so I can't do that. In a terminal: agx telegram commands on"
        else:
            r = agent.run_tool("computer", {"action": op, **({"after": after} if after else {})}, approve=self.approve, ctx={"actor": "tgbot"})
            no = "did not approve" in str(r.get("error"))
            sent = no or not (r.get("error") or after)          # a no shows on the question itself, a goodbye left before it happened
            said = ("Okay, didn't do it." if no else f"⚠️ That didn't work: {r['error'][:300]}" if r.get("error") else
                    phone.planned_text(phone.POWER[op], r) if after else phone.BYE[op])
        if not sent:
            send_text(self.chat_id, said.replace("*", "**"))
        if text:
            phone.keep_quick(self._record, self._keep, text, said)
        return True

    def reply(self, text, image=None):
        import workspace
        c = self._record()
        c["log"].append({"role": "user", "content": text or "What is in this picture?", "kind": "text",
                         "at": time.strftime("%H:%M")})
        msgs = [{"role": m["role"], "content": m["content"]} for m in c["log"][-16:]
                if m.get("kind", "text") == "text" and m.get("content") and not m.get("err")]
        self.said = browser.last_words(msgs)
        ctx = {"todo": c.get("todo") or [], "chat_id": c["id"],
               "trace": [t for m in c["log"] if m.get("tools") for t in m["tools"] if isinstance(t, str)][-30:]}
        done = threading.Event()
        threading.Thread(target=self._typing, args=(done,), daemon=True).start()
        pieces, used, model, error, note = [""], [], "", "", ""
        tools = phone_tools()
        try:
            if image:                                     # a photo: straight to a vision model
                msgs.insert(0, {"role": "system", "content": phone.brief("Telegram", (), "")})
                gen = ((k, v) for piece in workspace.chat_stream({"messages": msgs, "image": image})
                       for k, v in piece.items())
            else:
                gen = phone.run(msgs, tools=tools, ctx=ctx, max_steps=STEPS, approve=self.approve, cwd=os.path.expanduser("~"),
                                system=phone.brief("Telegram", tools, "`agx telegram commands on`, in a terminal on the laptop"))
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
                        try:
                            send_photo(self.chat_id, pic, (res.get("title") or "")[:200])
                        except Exception:
                            pass
                elif kind == "note":
                    note = f"\n\n_{val}_"
                elif kind == "error":
                    error = str(val)
        finally:
            done.set()
        out = phone.answer(pieces)
        if error != "stopped":                            # /stop was answered already
            send_text(self.chat_id, (out + note + phone.did(used)) if out else
                      f"No answer just now ({error or 'every model was busy'}). Try again.")
        c["log"].append({"role": "assistant", "content": out or error, "kind": "text", "model": model,
                         "err": bool(error and not out), "tools": [t["summary"] for t in used] or None})
        c["todo"] = ctx.get("todo") or None
        self._keep(c)

    def shot(self):
        try:
            import browser
        except ImportError:
            return send_text(self.chat_id, "The browser is not available on this AGX.")
        done = threading.Event()
        threading.Thread(target=self._typing, args=(done, "upload_photo"), daemon=True).start()
        try:
            r = browser.act("screenshot")
        finally:
            done.set()
        if r.get("error"):
            return send_text(self.chat_id, f"No picture: {r['error']}")
        send_photo(self.chat_id, r["screenshot"], f"{r.get('title') or ''}\n{r.get('url') or ''}"[:1000])

    def draw(self, prompt):
        import images
        if not prompt:
            return send_text(self.chat_id, "Say what to draw: /img a fox in the snow, watercolour")
        done = threading.Event()
        threading.Thread(target=self._typing, args=(done, "upload_photo"), daemon=True).start()
        try:
            meta = images.generate(prompt[:2000], engine="quick", source="telegram")
        except images.ImageError as e:
            return send_text(self.chat_id, f"Could not draw it: {e}")
        finally:
            done.set()
        send_photo(self.chat_id, meta["path"], f"{prompt[:200]} · {meta.get('engine_label', '')}")

    def run_routine(self, name):
        import routines as R
        rec = R.get(name) if name else None
        if not rec:
            return send_text(self.chat_id, "Which one? " + routines_text())
        send_text(self.chat_id, f"Running *{rec['name']}*…")
        done = threading.Event()
        threading.Thread(target=self._typing, args=(done,), daemon=True).start()
        try:
            path = R.run_now(rec["slug"])
        finally:
            done.set()
        try:
            with open(path, encoding="utf-8") as f:
                report = f.read()
        except (OSError, TypeError):
            report = "It finished, but there is no report."
        send_text(self.chat_id, report[:12000])


# ------------------------------------------------------------------ questions with buttons
ASKS = {}                    # token -> {"ev", "ans"}: a question waiting for a tap


def buttons(token):
    return {"inline_keyboard": [[{"text": "✅ Yes", "callback_data": f"{token}:y"},
                                 {"text": "♾ Always", "callback_data": f"{token}:a"},
                                 {"text": "✖ No", "callback_data": f"{token}:n"}]]}


ANSWERED = {"y": "✅ Yes", "a": "♾ Always (for this chat)", "n": "✖ No", "": "⌛ No answer in time"}


def ask(chat_id, question, stop=None, minutes=ASK_MINUTES, html=False):
    """Send a question with Yes / Always / No and wait for the tap: 'y',
    'a', 'n', or '' when nobody answered. `html`: the question is Telegram
    HTML (already escaped)."""
    token = "p:" + secrets.token_hex(4)
    box = ASKS[token] = {"ev": threading.Event(), "ans": ""}
    mode = {"parse_mode": "HTML"} if html else {}
    try:
        m = call("sendMessage", {"chat_id": chat_id, "text": question[:4000], "reply_markup": buttons(token), **mode})
    except TelegramError:
        ASKS.pop(token, None)
        return ""
    end = time.time() + minutes * 60
    while not box["ev"].wait(1):
        if time.time() > end or (stop and stop.is_set()):
            break
    ASKS.pop(token, None)
    try:
        call("editMessageText", {"chat_id": chat_id, "message_id": m["message_id"], **mode,
                                 "text": f"{question[:3800]}\n\n{ANSWERED.get(box['ans'], box['ans'])}"})
    except TelegramError:
        pass
    return box["ans"]


GATEWAY = threading.Event()  # set while this process reads Telegram (taps only arrive then)


def ask_owner(question, minutes=ASK_MINUTES):
    """Ask the owner (the first paired chat) with buttons, from work nobody
    is watching. '' when Telegram is not running here or nobody answers."""
    if not token() or not GATEWAY.is_set():
        return ""
    chats = list(load().get("allowed", {}))
    return ask(int(chats[0]), question, minutes=minutes) if chats else ""


def notify_owner(text):
    """Tell the owner (the first paired chat) something, unasked. False when
    Telegram is not running here or nobody is paired."""
    if not token() or not GATEWAY.is_set():
        return False
    chats = list(load().get("allowed", {}))
    if not chats:
        return False
    send_text(int(chats[0]), text)
    return True


def on_button(cq):
    """A tap on a button: an answer to the phone assistant, to a terminal on
    remote control, or a session to follow."""
    msg = cq.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    note = ""
    if not chat_id or not allowed(chat_id):
        note = "This bot is private."
    else:
        tok, _, ans = (cq.get("data") or "").rpartition(":")
        if tok.startswith("p:"):
            box = ASKS.get(tok)
            if box:
                box["ans"] = ans if ans in ("y", "a", "n") else "n"
                box["ev"].set()
            else:
                note = "That question has expired."
        elif tok.startswith("r:"):
            import rc
            _, sid, aid = (tok.split(":") + ["", ""])[:3]
            got = rc.handle({"op": "answer", "id": sid, "aid": aid, "answer": ans, "from": "telegram"})
            note = {"gone": "That agx session has ended.", "already answered": "Already answered."}.get(
                got.get("error"), "")
        elif tok == "attach":
            import rc
            pub = next((x for x in rc.sessions() if x["id"] == ans), None)
            if pub:
                attach(chat_id, pub)
            else:
                note = "That session has ended."
    try:
        call("answerCallbackQuery", {"callback_query_id": cq["id"], **({"text": note} if note else {})}, timeout=10)
    except TelegramError:
        pass


# ------------------------------------------------------------------ remote control: follow an agx session
VIEWS = {}                   # chat_id -> RCView


def _esc(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def log(line):
    """Problems talking to Telegram, for `agx telegram status` and you."""
    try:
        os.makedirs(STATE, exist_ok=True)
        with open(_path("telegram.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(line)[:500] + "\n")
    except OSError:
        pass


class RCView:
    """A paired chat following one agx session on remote control: steps go
    into one live message, answers and questions arrive as messages."""

    def __init__(self, chat_id, pub):
        self.chat_id, self.sid, self.name = chat_id, pub["id"], pub.get("name") or "agx"
        self.q = queue.Queue()
        self.progress, self.lines, self.asks = None, [], {}
        self.gone = False
        threading.Thread(target=self._loop, daemon=True).start()

    def _send(self, text, **kw):
        try:
            return call("sendMessage", {"chat_id": self.chat_id, "text": text[:4000], "disable_web_page_preview": True,
                                        **kw})
        except TelegramError as e:
            log(f"rc send: {e}")
            return None

    def _show_progress(self, final=False):
        if not self.lines:
            return
        head = ("✓ " if final else "⏳ ") + self.name
        body = head + "\n" + "\n".join(self.lines[-14:])
        if self.progress:
            try:
                call("editMessageText", {"chat_id": self.chat_id, "message_id": self.progress, "text": body[:4000]})
            except TelegramError:
                pass
        else:
            m = self._send(body, disable_notification=True)
            self.progress = m and m.get("message_id")
        if final:
            self.progress, self.lines = None, []

    def _loop(self):
        while not self.gone:
            ev = self.q.get()
            pending = [ev]
            time.sleep(0.6)                     # a burst of steps becomes one edit
            while True:
                try:
                    pending.append(self.q.get_nowait())
                except queue.Empty:
                    break
            touched = False
            for e in pending:
                try:
                    touched |= bool(self.handle(e))
                except Exception as err:                 # one bad event never stops the follower
                    log(f"rc {e.get('type')}: {type(err).__name__}: {err}")
            if touched:
                try:
                    self._show_progress()
                except Exception as err:
                    log(f"rc progress: {err}")

    def handle(self, ev):
        t = ev.get("type")
        if t == "hello":
            self._send(f"💻 Following {self.name}" + (f" in {ev['cwd']}" if ev.get("cwd") else "")
                       + " on remote control.\nMessages you send now go to it, and it asks you here before risky "
                       "steps. /stop stops a reply · /shot shows its browser · /detach talks to the phone assistant "
                       "again.")
        elif t == "user" and ev.get("from") not in ("telegram", "phone"):
            self._show_progress(final=True)
            self._send(f"💻 › {ev.get('text', '')}", disable_notification=True)
        elif t == "tool":
            self.lines.append(("⚠ " if ev.get("error") else "• ") + ev.get("summary", ""))
            media = ev.get("media")
            if media:
                import images
                p = images.path_for(media.rsplit("/", 1)[-1])
                if p:
                    try:
                        send_photo(self.chat_id, p, ev.get("summary", "")[:200])
                    except Exception:
                        pass
            return True
        elif t == "error":
            self.lines.append("⚠ " + ev.get("error", ""))
            return True
        elif t == "reply":
            self._show_progress(final=True)
            md = ev.get("text", "")
            if ev.get("model"):
                md += f"\n\n_{ev['model'].split('/')[-1]}_"
            try:
                send_text(self.chat_id, md)
            except TelegramError as e:
                log(f"rc reply: {e}")
                self._send(md[:4000])                   # as plain text, rather than not at all
        elif t == "status" and not ev.get("busy"):
            self._show_progress(final=True)
        elif t == "ask":
            self._show_progress()
            text = "❓ <b>" + _esc(ev.get("question", "")) + "</b>"
            if ev.get("preview"):                  # a command or a diff: kept exactly as it is
                text += "\n<pre>" + _esc(ev["preview"][:2500]) + "</pre>"
            m = self._send(text, parse_mode="HTML", reply_markup=buttons(f"r:{self.sid}:{ev.get('aid', '')}"))
            if not m:                              # the markup was refused: the question still gets through
                m = self._send(re.sub(r"<[^>]+>", "", text).replace("&lt;", "<").replace("&gt;", ">")
                               .replace("&amp;", "&"), reply_markup=buttons(f"r:{self.sid}:{ev.get('aid', '')}"))
            if m:
                self.asks[ev.get("aid")] = (m["message_id"], text)
        elif t == "asked":
            got = self.asks.pop(ev.get("aid"), None)
            if got:
                who = " (in the terminal)" if ev.get("from") == "terminal" else ""
                try:
                    call("editMessageText", {"chat_id": self.chat_id, "message_id": got[0], "parse_mode": "HTML",
                                             "text": f"{got[1][:3800]}\n\n{ANSWERED.get(ev.get('answer'), '')}{who}"})
                except TelegramError as e:
                    log(f"rc asked: {e}")
        elif t == "closed":
            self._show_progress(final=True)
            self._send(f"Remote control of {self.name} ended ({ev.get('why', 'closed')}). You're talking to the "
                       "phone assistant again.")
            detach(self.chat_id, quiet=True)
        return False


VIEWS_LOCK = threading.Lock()


def attach(chat_id, pub, announce=True):
    """Follow session `pub` in this chat. Never talks to Telegram itself:
    it runs on rc's delivery thread, so the view's own thread says hello."""
    with VIEWS_LOCK:
        old = VIEWS.get(chat_id)
        if old and old.sid == pub["id"]:
            return old
        if old:
            old.gone = True
            old.q.put({"type": "noop"})
        v = VIEWS[chat_id] = RCView(chat_id, pub)
    if announce:
        v.q.put({"type": "hello", "cwd": pub.get("cwd") or ""})
    return v


def detach(chat_id, quiet=False):
    with VIEWS_LOCK:
        v = VIEWS.pop(chat_id, None)
    if v:
        v.gone = True
        v.q.put({"type": "noop"})
    return v


def on_rc(pub, ev):
    """rc.py's news: a new session is followed by every paired chat; the
    rest goes to the chats following that session."""
    if not token():
        return
    if ev.get("type") == "opened":
        for cid in load().get("allowed", {}):
            attach(int(cid), pub)
        return
    with VIEWS_LOCK:
        views = list(VIEWS.values())
    for v in views:
        if v.sid == pub["id"]:
            v.q.put(ev)


def rc_menu(chat_id):
    import rc
    got = rc.sessions()
    if not got:
        return send_text(chat_id, "No agx is on remote control right now. In agx, type /rc (or start it with "
                                  "`agx rc`).")
    cur = VIEWS.get(chat_id)
    rows = [[{"text": ("● " if cur and cur.sid == x["id"] else "") + f"{x['name']}"[:40] + (" · busy" if x["busy"] else ""),
              "callback_data": f"attach:{x['id']}"}] for x in got[:8]]
    try:
        call("sendMessage", {"chat_id": chat_id, "text": "agx sessions on remote control - tap one to follow it:",
                             "reply_markup": {"inline_keyboard": rows}})
    except TelegramError:
        pass


# ------------------------------------------------------------------ the gateway
CHATS = {}
NUDGED = {}                  # unpaired chats told once (per 10 minutes) that the bot is private


def dispatch(update):
    if update.get("callback_query"):
        return on_button(update["callback_query"])
    msg = update.get("message") or update.get("edited_message")
    if not msg or not msg.get("chat"):
        return
    chat_id = msg["chat"]["id"]
    who = (msg.get("from") or {}).get("username") or (msg.get("from") or {}).get("first_name") or str(chat_id)
    text = (msg.get("text") or "").strip()
    if not allowed(chat_id):
        if try_pair(chat_id, text, who):
            send_text(chat_id, "Paired ✓  This chat now talks to your AGX.\n\n" + HELP)
        elif time.time() - NUDGED.get(chat_id, 0) > 600:
            NUDGED[chat_id] = time.time()
            send_text(chat_id, "This is a private AGX. Its owner runs `agx telegram pair` and sends the code here.")
        return
    cmd = text.split(" ")[0].split("@")[0].lower()
    view = VIEWS.get(chat_id)
    if cmd == "/rc":
        return rc_menu(chat_id)
    if cmd == "/detach":
        return send_text(chat_id, f"Stopped following {view.name}. You're talking to the phone assistant."
                         if detach(chat_id) else "You were not following an agx session.")
    if view and cmd == "/stop":
        import rc
        rc.handle({"op": "stop", "id": view.sid})
        return send_text(chat_id, f"Asked {view.name} to stop.")
    if view and text and not text.startswith("/"):   # remote control: this is agx's next message
        import rc
        got = rc.handle({"op": "send", "id": view.sid, "text": text, "from": "telegram"})
        if got.get("error") == "gone":
            detach(chat_id)
            return send_text(chat_id, "That agx session has ended; you're talking to the phone assistant again.")
        if (next((x for x in rc.sessions() if x["id"] == view.sid), {}) or {}).get("busy"):
            send_text(chat_id, "agx is busy; your message is next.")
        return
    chat = CHATS.get(chat_id) or CHATS.setdefault(chat_id, Chat(chat_id))
    if cmd == "/stop" or (chat.busy and text.lower().strip(" .!") in ("stop", "stop it", "cancel")):
        chat.stop.set()
        return send_text(chat_id, "Stopped." if chat.busy else "Nothing is running.")
    if chat.busy:
        q = None if msg.get("photo") else phone.quick(text)
        if q and q["op"] not in phone.POWER and q["op"] != "card":      # "lock" does not wait for a long answer to end
            return threading.Thread(target=chat.quick, args=(q,), daemon=True).start()
        send_text(chat_id, "Still on your last message; this one is next.")
    chat.inbox.put(msg)


def serve(stop=None):
    """Answer messages until `stop` is set: long-poll getUpdates, so no public
    address or webhook is needed. Only one gateway runs per AGX (a lock file),
    and Telegram itself allows only one reader per bot."""
    from agx_env.core.locks import FileLock
    os.makedirs(STATE, exist_ok=True)
    held = FileLock(_path(".gateway.lock"), timeout=0.0)
    if not held.acquire():
        return "another gateway is already running"
    set_profile()
    offset, wait = None, 1
    GATEWAY.set()
    try:
        return _read(stop, offset, wait)
    finally:
        GATEWAY.clear()
        held.release()


def _read(stop, offset, wait):
    while not (stop and stop.is_set()):
        try:
            got = call("getUpdates", {"timeout": 30, "allowed_updates": ["message", "edited_message", "callback_query"],
                                      **({"offset": offset} if offset else {})}, timeout=45)
            wait = 1
        except TelegramError as e:
            if "401" in str(e) or "404" in str(e):
                return f"Telegram refused the token ({e}); run agx telegram setup again"
            time.sleep(wait)                      # offline or 409 (another reader): back off
            wait = min(wait * 2, 60)
            continue
        for u in got or []:
            offset = u["update_id"] + 1
            try:
                dispatch(u)
            except Exception:
                pass                              # one bad update never stops the gateway
    return "stopped"


def start_gateway():
    """Run the gateway on a thread of the dashboard service, when a token is set."""
    if token() and os.environ.get("AGX_TELEGRAM", "1") != "0":
        threading.Thread(target=serve, daemon=True, name="telegram").start()
        try:
            import rc
            rc.LISTENERS.append(on_rc)            # remote control sessions show up on the phone
        except ImportError:
            pass


def status():
    d = load()
    out = {"token": bool(token()), "paired": [{"chat": k, **v} for k, v in d.get("allowed", {}).items()],
           "pairing": bool(d.get("code") and time.time() < d.get("until", 0))}
    if token():
        try:
            me = call("getMe", timeout=15)
            out["bot"] = "@" + me.get("username", "")
        except TelegramError as e:
            out["error"] = str(e)
    return out


if __name__ == "__main__":
    print(serve())
