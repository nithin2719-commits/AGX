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
"""
import fcntl, json, os, queue, re, secrets, threading, time, urllib.error, urllib.parse, urllib.request, uuid

import providers

STATE = os.path.join(providers.STATE, "telegram")
API = "https://api.telegram.org"
PHONE_TOOLS = ("web_search", "read_url", "remember", "use_skill", "search_chats", "delegate", "make_skill", "todo")
PAIR_MINUTES = 10
STEPS = 16
COMMANDS = [("new", "start a fresh chat"), ("img", "draw a picture: /img a fox in snow"),
            ("routines", "your routines and when they run"), ("run", "run a routine now: /run morning-brief"),
            ("stop", "stop the reply in progress"), ("help", "what this bot can do")]
HELP = ("I'm your AGX. Ask me anything: I search the web, read pages, remember what you tell me and use your "
        "skills.\n\n/img <prompt> draws a picture · send a photo with a question about it · /routines · "
        "/run <routine> · /new starts a fresh chat · /stop")


class TelegramError(Exception):
    pass


def token():
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


# ------------------------------------------------------------------ the Bot API
def call(method, payload=None, timeout=40, tok=None):
    """One Bot API call; returns its result or raises TelegramError."""
    tok = tok or token()
    if not tok:
        raise TelegramError("no bot token: agx telegram setup <token>")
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
    if not got.get("ok"):
        raise TelegramError(f"{got.get('error_code', '')} {got.get('description', 'failed')}".strip())
    return got.get("result")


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
        threading.Thread(target=self._loop, daemon=True).start()

    def _record(self):
        import agent
        d = load().get("chats", {}).get(str(self.chat_id)) or {}
        c = agent.get_chat(d["id"]) if d.get("id") else None
        return c or {"id": time.strftime("%Y%m%d-%H%M%S") + "-tg", "log": [], "source": "telegram"}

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
            return send_text(self.chat_id, HELP)
        if cmd == "/new":
            d = load()
            d.get("chats", {}).pop(str(self.chat_id), None)
            save(d)
            return send_text(self.chat_id, "Fresh chat. What's next?")
        if cmd == "/routines":
            return send_text(self.chat_id, routines_text())
        if cmd == "/run":
            return self.run_routine(arg.strip())
        if cmd in ("/img", "/draw", "/image"):
            return self.draw(arg.strip())
        if cmd.startswith("/") and cmd != "/stop":
            return send_text(self.chat_id, f"I don't know {cmd}. /help lists what I do.")
        image = photo_data_url(msg["photo"][-1]["file_id"]) if msg.get("photo") else None
        if not text and not image:
            return
        self.reply(text, image)

    def reply(self, text, image=None):
        import agent, workspace
        c = self._record()
        c["log"].append({"role": "user", "content": text or "What is in this picture?", "kind": "text",
                         "at": time.strftime("%H:%M")})
        msgs = [{"role": m["role"], "content": m["content"]} for m in c["log"][-16:]
                if m.get("kind", "text") == "text" and m.get("content") and not m.get("err")]
        ctx = {"todo": c.get("todo") or [], "chat_id": c["id"],
               "trace": [t for m in c["log"] if m.get("tools") for t in m["tools"] if isinstance(t, str)][-30:]}
        done = threading.Event()
        threading.Thread(target=self._typing, args=(done,), daemon=True).start()
        out, used, model, error = "", [], "", ""
        try:
            if image:                                     # a photo: straight to a vision model
                gen = ((k, v) for piece in workspace.chat_stream({"messages": msgs, "image": image})
                       for k, v in piece.items())
            else:
                gen = agent.run(msgs, tools=PHONE_TOOLS, ctx=ctx, max_steps=STEPS)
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
                elif kind == "error":
                    error = str(val)
        finally:
            done.set()
        if used:
            out = out.rstrip() + "\n\n" + "_" + " · ".join(used[:6]) + ("…" if len(used) > 6 else "") + "_"
        send_text(self.chat_id, out.strip() or f"No answer just now ({error or 'every model was busy'}). Try again.")
        c["log"].append({"role": "assistant", "content": out.strip() or error, "kind": "text", "model": model,
                         "err": bool(error and not out.strip()), "tools": used or None})
        c["todo"] = ctx.get("todo") or None
        self._keep(c)

    def draw(self, prompt):
        import images
        if not prompt:
            return send_text(self.chat_id, "Say what to draw: /img a fox in the snow, watercolour")
        done = threading.Event()
        threading.Thread(target=self._typing, args=(done, "upload_photo"), daemon=True).start()
        try:
            meta = images.generate(prompt[:2000], source="telegram")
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


# ------------------------------------------------------------------ the gateway
CHATS = {}
NUDGED = {}                  # unpaired chats told once (per 10 minutes) that the bot is private


def dispatch(update):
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
    chat = CHATS.get(chat_id) or CHATS.setdefault(chat_id, Chat(chat_id))
    if text.split("@")[0].lower() == "/stop":
        chat.stop.set()
        return send_text(chat_id, "Stopped." if chat.busy else "Nothing is running.")
    if chat.busy:
        send_text(chat_id, "Still on your last message; this one is next.")
    chat.inbox.put(msg)


def serve(stop=None):
    """Answer messages until `stop` is set: long-poll getUpdates, so no public
    address or webhook is needed. Only one gateway runs per AGX (a lock file),
    and Telegram itself allows only one reader per bot."""
    os.makedirs(STATE, exist_ok=True)
    held = open(_path(".gateway.lock"), "w")
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return "another gateway is already running"
    try:
        call("setMyCommands", {"commands": [{"command": c, "description": d} for c, d in COMMANDS]})
    except TelegramError:
        pass
    offset, wait = None, 1
    while not (stop and stop.is_set()):
        try:
            got = call("getUpdates", {"timeout": 30, "allowed_updates": ["message", "edited_message"],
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
