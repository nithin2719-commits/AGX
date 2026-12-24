#!/usr/bin/env python3
"""agx - AGX in your terminal: every free model, images, vision and the crew.

  agx                          chat, full screen (Enter sends, Alt+Enter new line, Ctrl+D leaves)
  agx -c                       carry on the last chat
  agx --inline                 the older prompt that prints into your scrollback
  agx "question"               one answer, streamed; piped text is added:
                                 git diff | agx "review this"
  agx -m code "question"       pick the model: auto, a kind of work (code reason
                               cyber quick write), a size (small big vision) or an
                               exact model such as opencode/big-pickle
  agx exec "task" [--auto|--yes] [--plan] [--json]   one coding task with no
                               questions, for scripts and CI: alone it reads and
                               answers; --auto edits files; --yes also runs commands
  agx img "prompt" [-a 16:9] [-e z-image] [-n 2] [--enhance] [-o out.jpg]
  agx remix pic.jpg "make it night"     redraw a picture with a change
  agx see pic.png ["question"]          ask about a picture
  agx models [filter]          every model you can pick
  agx status                   providers, sizes, image engines, dashboard
  agx gallery [-n 8]           recent images, drawn in the terminal
  agx crew                     projects and what the agents are doing
  agx task <project> "text"    add a task to a project's backlog
  agx run <project> [claude|agy|both]   start agents on a project
  agx code [dir]               the opencode coding agent, on AGX's config
  agx api [--show-token]       the API address, token and examples
  agx up | down | restart      start or stop all of AGX: the dashboard (with Telegram,
                               WhatsApp, routines) and the agent timers
  agx web                      open the dashboard
  agx upgrade [--check]        update AGX to the latest and restart (--check only looks)

The assistant has tools: it searches the web, searches and reads your files,
writes and edits them and runs your tests and git (you approve each change),
runs code in a sandbox, remembers things and loads skills. /undo takes back
the last file change. Code blocks it
writes are saved as artifacts: /artifacts, /run 1, /show 1, /write 1 file.
Every skill is a command too: /plan, /research, /debug, /diagram, /webapp ...

  agx compare "prompt"        answer the same prompt on several free models at once
  agx search "query"           search the web from the shell
  agx search setup | status    your own search engine (SearXNG in Podman or Docker, no key):
                               Google, Bing and more, not only DuckDuckGo and Wikipedia
  agx browser [status]         the assistant's real browser (Chromium): it opens pages,
                               clicks, types, scrolls and takes screenshots; you OK each
                               site before it clicks or types there
  agx browser show | hide      watch it work, or sign in to sites yourself (kept)
  agx browser open <url> | shot [--full] | close
  agx ctf <url|host:port|files|"description">   solve a CTF challenge: strong models
                               with a real sandbox work until the flag is found
                               (--local: only models here). Authorized targets only
  agx ctf again [run] [--wrong "flag{..}"]      go on with a run, or past a decoy
  agx ctf auto <address>       the autopilot: works through a whole CTFd event
  agx demo                     a challenge made on the spot and solved, without a key or a model
  agx ctf setup [--check]                       get what the solver works with, and list what is missing
  agx ctf notes [get]                           the technique notes the solver looks things up in
  agx ctf models [pull [name]] the cyber models AGX has, or pull them from Ollama
  agx mcp [list]               outside tool servers (MCP) the assistant can use
  agx mcp add <name> <command> [args] · agx mcp remove <name>
  agx sandbox prog.c [input]   compile and run a file in the sandbox
  agx key [nvidia|groq|…]      your model keys: which are set, and pasting a new one
  agx name <yours>             what AGX calls you, here and in the web app
  agx key tavily|brave <key>   set up a web search key (or: searxng <url>)
  agx memory · agx skills      what AGX remembers, and the skills it has
  agx pc [lock | vol 40 | shutdown 30m | cancel | …]   this computer: how it is doing, and its controls

Projects keep a goal, notes, files and chats together; routines are work the
assistant does on its own, on a schedule (the dashboard service runs them):
  agx project <name> ["goal"]  open or start a project · agx projects lists them
  agx routine add <name> "every day at 8am" "what to do"   [-p project]
  agx routine run|log|on|off|delete <name> · agx routines lists them
  agx watch add <name> <folder> "what to do" [--new|--change|--any] [--glob '*.pdf']
  agx watch on|off|delete|log <name> · agx watchers lists them (acts when files change)

Telegram: talk to AGX from your phone (paired chats only; no files or commands):
  agx telegram setup <token>   the token @BotFather gives you · agx telegram pair
  agx telegram status · unpair · run (answer here instead of the service)
  agx telegram commands on|off let it run commands on this computer from the phone (each one tapped Yes)

WhatsApp: talk to AGX from your own WhatsApp (your "message yourself" chat):
  agx whatsapp setup           installs the helper · agx whatsapp pair (scan a QR)
  agx whatsapp status · code (add a chat) · unpair · logout · run (answer here)
  agx whatsapp commands on|off let it run commands on this computer from WhatsApp (each one you reply yes to)
  agx whatsapp autorun on|off  run those commands with NO confirmation (your own machine; use with care)

Remote control: start work here, carry on from your phone.
  agx rc  (or /rc in agx)      the phone follows this session: every step, the answers,
                               and its questions with Yes / Always / No buttons; what you
                               send from Telegram or the web app's Remote page is agx's
                               next message. /rc off ends it.

Coding: shift+tab switches ask / auto (edits without asking) / plan (changes
nothing) · @path pulls a file into a message · /todo shows its checklist ·
/map shows the code's files and symbols · /undo takes back the last change.

Remote (another machine on your tailnet):
  AGX_URL=https://<machine>.<tailnet>.ts.net AGX_TOKEN=<token> agx
"""
import argparse, base64, io, json, os, re, shlex, shutil, signal, subprocess, sys, tempfile, time
import urllib.error, urllib.request

VERSION = "4.7.0"
CODE = os.path.dirname(os.path.realpath(__file__))                                   # the modules
HOME = os.path.dirname(CODE) if os.path.basename(CODE) == "src" else CODE            # state/, config.env, web/, skills/
if CODE not in sys.path:
    sys.path.insert(0, CODE)
_default_state = os.path.join(HOME, "state")
if not os.environ.get("AGX_STATE_DIR") and (
    "site-packages" in HOME or "dist-packages" in HOME or not os.access(HOME, os.W_OK)
):
    from agx_env.core.paths import data_dir as _agx_data_dir
    _default_state = os.path.join(_agx_data_dir(), "state")
STATE = os.environ.get("AGX_STATE_DIR") or _default_state
CHATS = os.path.join(STATE, "cli-chats")
DASH = os.environ.get("AGX_DASH", "http://127.0.0.1:" + os.environ.get("AGX_PORT", "8765"))
IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")

try:
    from rich.console import Console, Group
    from rich.live import Live
    from rich.markdown import Markdown
    from rich.spinner import Spinner
    from rich.table import Table
    from rich.text import Text
    from rich.theme import Theme
    import agxui
    RICH = True
except ImportError:                      # plain output still works
    RICH = False
try:
    from PIL import Image
except ImportError:
    Image = None

# The dashboard's palette: one blue accent, colour otherwise carries meaning.
THEME = {"accent": "#4f8cff", "acc": "bold #4f8cff", "fg": "#edf1f7", "fg2": "#b9c3d2",
         "mute": "#8392a6", "dim": "#586676", "ok": "#4ade80", "warn": "#fbbf24",
         "bad": "#f87171", "you": "bold #edf1f7", "markdown.code": "#9ecbff",
         "markdown.link": "#4f8cff", "markdown.link_url": "#4f8cff", "markdown.h1": "bold #8ab6ff",
         "markdown.h2": "bold #edf1f7", "markdown.h3": "bold #b9c3d2", "markdown.h4": "#b9c3d2",
         "markdown.item.bullet": "#4f8cff", "markdown.item.number": "#4f8cff",
         "markdown.block_quote": "#8392a6", "markdown.table.border": "#334257",
         "markdown.table.header": "bold #b9c3d2"}


def recolour(said):
    """Take this accent (a name, a #hex, "wall"). False when there is no such colour."""
    accent = agxui.colour_of(said) if RICH else None
    if not accent:
        return False
    agxui.paint(accent)
    bold = f"bold {accent}"
    THEME.update({"accent": accent, "acc": bold, "markdown.code": agxui.PALE, "markdown.link": accent, "markdown.link_url": accent,
                  "markdown.h1": f"bold {agxui.BLUE_HI}", "markdown.item.bullet": accent, "markdown.item.number": accent})
    for c in (con, err):
        c.push_theme(Theme(THEME))
    if TUI:
        TUI.recolour()
    return True


class Plain:
    """Enough of rich.Console for a machine without rich."""
    is_terminal = sys.stdout.isatty()
    width = shutil.get_terminal_size().columns

    def print(self, *a, **k):
        print(*[re.sub(r"\[/?[a-z0-9 #]+\]", "", str(x)) for x in a])

    def rule(self, *a, **k):
        print("-" * min(self.width, 60))


con = Console(theme=Theme(THEME), highlight=False) if RICH else Plain()
err = Console(theme=Theme(THEME), stderr=True, highlight=False) if RICH else Plain()


def _ago(at):
    if RICH:
        return agxui._ago(at)
    s = max(0, time.time() - (at or 0) / 1000)
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"{int(s // n)}{unit} ago"
    return "just now"


def die(msg, code=1):
    err.print(f"[bad]agx:[/bad] {msg}")
    sys.exit(code)


# ================================================================== backends
class Local:
    """Calls the AGX modules in this folder directly: no server needed."""
    remote = False

    def __init__(self):
        import api, images, providers
        self.api, self.images, self.providers = api, images, providers
        self.where = "this machine"

    def check(self, model):
        self.api.route(model, False)

    def chat(self, messages, model):
        try:
            yield from self.api.chat({"model": model, "messages": messages})
        except self.api.ApiError as e:
            yield "error", str(e)

    def has_agent(self):
        import agent
        return agent.has_tools()

    def agent(self, messages, approve=None, cwd=None, project=None, mode=None, ctx=None):
        """The assistant with tools: web search, your files, sandboxed code,
        memory, skills and projects (agent.py)."""
        import agent
        yield from agent.run(messages, approve=approve, cwd=cwd, project=project, max_steps=AGENT_STEPS,
                             mode=mode, ctx=ctx, plain=True)

    def image(self, prompt, engine="auto", aspect="1:1", seed=None, enhance=False):
        try:
            return self.images.generate(prompt, engine, aspect, seed=seed, improve=enhance, source="cli")
        except self.images.ImageError as e:
            raise RuntimeError(str(e))

    def remix(self, src, change, engine="auto", aspect=None):
        try:
            return self.images.remix(data_url(src) if os.path.exists(src) else src, change,
                                     engine, aspect, source="cli")
        except self.images.ImageError as e:
            raise RuntimeError(str(e))

    def models(self):
        return self.api.models()["data"]

    def gallery(self, n):
        return [dict(m, path=os.path.join(self.images.DIR, m["file"])) for m in self.images.gallery(n)]

    def ready(self):
        return [p for p in self.providers.PROVIDERS if self.providers.ready(p)]

    def engines(self):
        return [e["label"] for e in self.images.engines() if e["ready"] and not e["resting"]]

    def health(self):
        return self.api.health()


class Remote:
    """Talks to an AGX dashboard over its OpenAI-compatible /v1 API."""
    remote = True

    def __init__(self, url, token):
        self.url, self.token, self.where = url.rstrip("/"), token, url
        self._models = None

    def _req(self, path, body=None, timeout=600):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {self.token}",
                                              "Content-Type": "application/json", "User-Agent": "agx-cli"})
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("error", {}).get("message", "")
            except ValueError:
                msg = ""
            raise RuntimeError(f"HTTP {e.code} from {self.url}: {msg or e.reason}")
        except urllib.error.URLError as e:
            raise RuntimeError(f"cannot reach {self.url}: {e.reason}")

    def _json(self, path, body=None):
        with self._req(path, body) as r:
            return json.loads(r.read())

    def check(self, model):
        ids = {m["id"] for m in self.models()}
        name = model[4:] if model.startswith("agx/") else model
        if model not in ids and f"agx/{name}" not in ids:
            raise RuntimeError(f"unknown model {model!r}; /models lists them")

    def chat(self, messages, model):
        try:
            r = self._req("/v1/chat/completions", {"model": model, "messages": messages, "stream": True})
        except RuntimeError as e:
            yield "error", str(e)
            return
        sent_model = False
        with r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    ch = json.loads(data)
                except ValueError:
                    continue
                if ch.get("error"):
                    yield "error", ch["error"].get("message", "error")
                    return
                piece = ((ch.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                if piece:
                    if not sent_model:
                        yield "model", ch.get("model", "")
                        sent_model = True
                    yield "delta", piece
        yield "done", ""

    def _keep(self, item):
        meta = dict(item.get("agx") or {}, prompt=item.get("revised_prompt", ""))
        raw = base64.b64decode(item["b64_json"])
        os.makedirs(os.path.expanduser("~/.cache/agx/images"), exist_ok=True)
        ext = "png" if raw.startswith(b"\x89PNG") else "jpg"
        path = os.path.expanduser(f"~/.cache/agx/images/{meta.get('id') or int(time.time())}.{ext}")
        with open(path, "wb") as f:
            f.write(raw)
        meta.setdefault("engine_label", meta.get("engine", ""))
        return dict(meta, path=path)

    def has_agent(self):
        return True

    def agent(self, messages, approve=None, cwd=None, project=None, mode=None, ctx=None):
        """On a remote AGX the tools run on that machine (web search, memory,
        skills); your files, projects and the sandbox stay local-only."""
        yield from self.chat(messages, "agx/agent")

    def image(self, prompt, engine="auto", aspect="1:1", seed=None, enhance=False):
        d = self._json("/v1/images/generations", {"prompt": prompt, "model": engine, "aspect": aspect,
                                                  "seed": seed, "enhance": enhance})
        return self._keep(d["data"][0])

    def remix(self, src, change, engine="auto", aspect=None):
        d = self._json("/v1/images/edits", {"image": data_url(src) if os.path.exists(src) else src,
                                            "prompt": change, "model": engine, "aspect": aspect})
        return self._keep(d["data"][0])

    def models(self):
        if self._models is None:
            self._models = self._json("/v1/models")["data"]
        return self._models

    def gallery(self, n):
        out = []
        for m in self._json("/v1/images")["data"][:n]:
            path = os.path.expanduser(f"~/.cache/agx/images/{m['file']}")
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with self._req(m["url"]) as r, open(path, "wb") as f:
                    f.write(r.read())
            out.append(dict(m, path=path))
        return out

    def ready(self):
        return [p for p, ok in self.health()["providers"].items() if ok]

    def engines(self):
        return [k for k, ok in self.health()["images"].items() if ok]

    def health(self):
        return self._json("/v1/health")


def backend(args):
    url = getattr(args, "remote", None) or os.environ.get("AGX_URL", "")
    if url:
        tok = getattr(args, "token", None) or os.environ.get("AGX_TOKEN", "") or local_token()
        if not tok:
            die("remote use needs the token: --token or AGX_TOKEN (agx api --show-token on the AGX machine)")
        return Remote(url, tok)
    return Local()


def local_token():
    try:
        return open(os.path.join(STATE, "token")).read().strip()
    except OSError:
        return ""


# ================================================================== images in the terminal
def graphics():
    """kitty: the kitty graphics protocol (kitty, ghostty, wezterm).
    blocks: true-colour half blocks, any modern terminal. None: no pictures."""
    if not sys.stdout.isatty() or os.environ.get("AGX_NO_IMAGES"):
        return None
    t, tp = os.environ.get("TERM", ""), os.environ.get("TERM_PROGRAM", "")
    if not os.environ.get("TMUX") and (os.environ.get("KITTY_WINDOW_ID") or "kitty" in t
                                       or "ghostty" in t or tp in ("ghostty", "WezTerm")):
        return "kitty"
    return "blocks" if Image else None


def _png(path, max_px=1400):
    if Image:
        im = Image.open(path)
        im.thumbnail((max_px, max_px))
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA")
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return buf.getvalue()
    raw = open(path, "rb").read()
    if raw.startswith(b"\x89PNG"):
        return raw
    magick = shutil.which("magick") or shutil.which("convert")
    if magick:
        return subprocess.run([magick, path, "-resize", f"{max_px}x{max_px}>", "png:-"],
                              capture_output=True).stdout
    return b""


def show_image(path, cols=None):
    if TUI:
        TUI.add_picture(path, cols)
        return True
    mode = graphics()
    width = shutil.get_terminal_size().columns
    cols = max(16, min(cols or 72, width - 4))
    if mode == "kitty":
        data = _png(path)
        if data:
            b64 = base64.standard_b64encode(data).decode()
            out, first = [], True
            for i in range(0, len(b64), 4096):
                more = 1 if i + 4096 < len(b64) else 0
                # q=2 keeps kitty's replies out of the prompt's input
                keys = f"a=T,f=100,q=2,c={cols}," if first else ""
                out.append(f"\x1b_G{keys}m={more};{b64[i:i + 4096]}\x1b\\")
                first = False
            sys.stdout.write("  " + "".join(out) + "\n")
            sys.stdout.flush()
            return True
    if mode in ("kitty", "blocks") and Image:
        im = Image.open(path).convert("RGB")
        w = min(cols, 100)
        h = max(2, int(im.height * w / im.width / 2) * 2)
        im = im.resize((w, h))
        px = im.load()
        rows = []
        for y in range(0, h, 2):
            cells = [f"\x1b[38;2;{px[x, y][0]};{px[x, y][1]};{px[x, y][2]}m"
                     f"\x1b[48;2;{px[x, y + 1][0]};{px[x, y + 1][1]};{px[x, y + 1][2]}m▀" for x in range(w)]
            rows.append("  " + "".join(cells) + "\x1b[0m")
        sys.stdout.write("\n".join(rows) + "\n")
        sys.stdout.flush()
        return True
    return False


def data_url(path):
    """A picture on disk as a data: URL, shrunk to 1600 px like the web UI."""
    path = os.path.expanduser(path)
    raw = open(path, "rb").read()
    if Image and (len(raw) > 2_500_000 or not (raw.startswith(b"\x89PNG") or raw.startswith(b"\xff\xd8"))):
        im = Image.open(io.BytesIO(raw))
        im.thumbnail((1600, 1600))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=90)
        raw = buf.getvalue()
    kind = ("png" if raw.startswith(b"\x89PNG") else "jpeg" if raw.startswith(b"\xff\xd8")
            else "webp" if raw[8:12] == b"WEBP" else "gif" if raw[:3] == b"GIF" else "")
    if not kind:
        raise RuntimeError(f"{path} is not a PNG, JPEG, WebP or GIF picture")
    return f"data:image/{kind};base64," + base64.b64encode(raw).decode()


def as_image_path(token):
    """A dropped or typed path to a picture, or None. kitty drops file:// URLs."""
    t = token.strip().strip("'\"")
    if t.startswith("file://"):
        t = urllib.request.url2pathname(t[7:])
    t = os.path.expanduser(t)
    return t if t.lower().endswith(IMG_EXT) and os.path.isfile(t) else None


# ================================================================== output
def wordmark():
    if not RICH:
        return "AGX"
    if con.size.width >= 34:
        return agxui.Logo().render(None)
    t = Text()
    t.append("  ▄▀█ █▀▀ ", style="fg")
    t.append("▀▄▀", style="acc")
    t.append("\n  █▀█ █▄█ ", style="fg")
    t.append("█ █", style="acc")
    return t


def caption(meta):
    bits = [meta.get("engine_label") or meta.get("engine", ""),
            f"{meta.get('width')}×{meta.get('height')}" if meta.get("width") else "",
            f"{meta.get('seconds')} s" if meta.get("seconds") is not None else "",
            f"seed {meta['seed']}" if meta.get("seed") else ""]
    return " · ".join(b for b in bits if b)


def _fit_tail(text, height, width):
    """The end of a reply that fits on screen, for the live preview."""
    lines, used, keep = text.split("\n"), 0, []
    for line in reversed(lines):
        used += max(1, -(-len(line) // max(20, width - 2)))
        if used > height:
            break
        keep.append(line)
    tail = "\n".join(reversed(keep))
    head = "\n".join(lines[:len(lines) - len(keep)])
    if head.count("```") % 2:              # cut inside a code block: reopen it
        tail = "```\n" + tail
    return tail


LIVE = {"live": None}        # the live region, paused while agx asks you something
AGENT_STEPS = int(os.environ.get("AGX_STEPS", "40"))   # tool rounds per message before it stops to report
# How much the assistant may do without asking: shift+tab (or /mode) cycles them.
MODES = {"ask": "asks before each edit and command",
         "auto": "makes edits without asking, still asks before commands",
         "plan": "reads and plans, changes nothing"}
MENTION = re.compile(r"(?<![\w@])@([\w./~+-]+[\w/+-])")
MENTION_MAX = 40000          # characters of one @file pulled into a message
TUI = None                   # the full-screen app (agxtui.TUI) while it runs
RC = {"client": None}        # remote control (rc.Client) while /rc is on
TOOL_VERB = {"web_search": "Searching", "read_url": "Reading", "read_file": "Reading", "list_files": "Looking",
             "run_code": "Running", "remember": "Remembering", "use_skill": "Loading skill", "todo": "Planning",
             "repo_map": "Mapping", "search_files": "Searching", "find_files": "Looking", "edit_file": "Editing",
             "write_file": "Writing", "run_command": "Running", "search_chats": "Remembering",
             "command_output": "Watching", "stop_command": "Stopping", "find_tools": "Looking", "delegate": "Delegating", "make_skill": "Learning", "browser": "Browsing",
             "draw": "Drawing"}


def todo_panel(items):
    """The assistant's checklist, as it ticks things off."""
    if not RICH or not items:
        return None
    done = sum(i["status"] == "done" for i in items)
    g = Table.grid(padding=(0, 1))
    g.add_column(no_wrap=True)
    g.add_column()
    for i in items:
        if i["status"] == "done":
            g.add_row(Text("✓", style="ok"), Text.assemble((i["text"], "dim strike")))   # strike the words only
        elif i["status"] == "doing":
            g.add_row(Text("›", style="acc"), Text(i["text"], style=f"bold {THEME['fg']}"))
        else:
            g.add_row(Text("○", style="dim"), Text(i["text"], style="fg2"))
    head = Text.assemble(("  checklist ", "mute"), (f"{done}/{len(items)}", "ok" if done == len(items) else "acc"))
    from rich.padding import Padding
    return Group(head, Padding(g, (0, 0, 0, 4)))


def mentions(text, root=None):
    """Files named with @path in a message that exist under `root`, as
    (path, contents) - pulled into the message so the assistant has them."""
    root = os.path.realpath(root or os.getcwd())
    out, seen = [], set()
    for m in MENTION.finditer(text or ""):
        rel = m.group(1)
        p = os.path.realpath(os.path.join(root, os.path.expanduser(rel)))
        if p in seen or not os.path.isfile(p) or not (p == root or p.startswith(root + os.sep)):
            continue
        seen.add(p)
        try:
            with open(p, "rb") as f:
                raw = f.read(MENTION_MAX + 1)
        except OSError:
            continue
        if b"\0" in raw[:4000]:
            continue
        body = raw[:MENTION_MAX].decode("utf-8", "replace")
        out.append((rel, body + ("\n… (cut here; read_file for the rest)" if len(raw) > MENTION_MAX else "")))
        if len(out) >= 6:
            break
    return out


def agent_ctx(s):
    """What the assistant carries between turns: its checklist and a short
    trace of the tools it used on earlier turns of this chat."""
    trace = []
    for m in s["log"]:
        if m.get("role") == "assistant" and m.get("tools"):
            trace += [t for t in m["tools"] if isinstance(t, str)]
    return {"todo": s.get("todo") or [], "trace": trace[-30:], "chat_id": s.get("id")}


def tool_words(name, args):
    """What the status line says while a tool runs: a verb and what it works on."""
    arg = next((str(args[k]) for k in ("query", "url", "path", "command", "task", "name") if args.get(k)), "")
    if name.startswith("mcp__"):                  # an outside tool: its server and name, in words
        _, srv, tool = (name.split("__", 2) + ["", ""])[:3]
        return "Using " + (tool or srv).replace("_", " "), arg
    return TOOL_VERB.get(name, "Working"), " ".join(arg.split())


def clipboard():
    """(path of a picture, text): what is on the clipboard. A picture is saved to a file first."""
    def get(cmd):
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
            return r.stdout if r.returncode == 0 else b""
        except (OSError, subprocess.SubprocessError):
            return b""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        kinds, pic, txt = get(["wl-paste", "--list-types"]), ["wl-paste", "-t", "image/png"], ["wl-paste", "-n"]
    elif shutil.which("xclip"):
        clip = ["xclip", "-selection", "clipboard", "-o"]
        kinds, pic, txt = get(clip + ["-t", "TARGETS"]), clip + ["-t", "image/png"], clip
    elif shutil.which("pbpaste"):
        kinds, pic, txt = b"", None, ["pbpaste"]
    else:
        return None, ""
    if b"image/" in kinds and pic:
        data = get(pic)
        if data:
            folder = os.path.join(STATE, "pastes")
            os.makedirs(folder, mode=0o700, exist_ok=True)
            path = os.path.join(folder, time.strftime("%Y%m%d-%H%M%S.png"))
            with open(path, "wb") as f:
                f.write(data)
            return path, ""
    return None, get(txt).decode("utf-8", "replace")


def shell_line(s, command):
    """`!command`: run it yourself, here, and let the assistant see the output with your next message."""
    command = command.strip()
    if s.pop("rc_from", None):                    # typed on a phone: this computer's shell is not for that
        con.print("[warn]! commands only work at this computer[/warn]")
        return
    if not command:
        con.print("[mute]!<command> runs it here, for example !git status[/mute]")
        return
    m = re.fullmatch(r"cd(?:\s+(.+))?", command)
    if m:                                         # a shell of its own would forget it
        try:
            os.chdir(os.path.expanduser((m.group(1) or "~").strip().strip("'\"")))
            con.print(f"[mute]now in[/mute] {os.getcwd()}")
        except OSError as e:
            con.print(f"[bad]{e.strerror}: {e.filename}[/bad]")
        return
    t0, stopped, stop = time.time(), False, getattr(TUI, "stop_ev", None)
    if stop:
        stop.clear()
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen([os.environ.get("SHELL") or "/bin/sh", "-c", command], stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            with spin(command[:50], ["Running"] if RICH else None):
                while proc.poll() is None:
                    if stop and stop.is_set():
                        raise KeyboardInterrupt
                    time.sleep(0.04)
        except KeyboardInterrupt:
            stopped = True
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                    proc.wait(2)
                    break
                except subprocess.TimeoutExpired:
                    continue
                except OSError:
                    break
        size = out.seek(0, 2)
        out.seek(max(0, size - 200_000))
        text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out.read().decode("utf-8", "replace")).replace("\r\n", "\n")
    result = {"stage": "stopped" if stopped else "shell", "what": command, "exit": proc.returncode if proc.returncode is not None else -1,
              "stdout": text, "seconds": round(time.time() - t0, 2)}
    if TUI:
        TUI.ran(result)
    else:
        show_run(result)
    s.setdefault("ran", []).append(f"I ran `{command}` (exit {result['exit']}):\n```\n{text[-6000:].strip() or '(no output)'}\n```")
    del s["ran"][:-5]


def run_panel(result, full=False, width=None):
    """The output of a command or program that ran, in a card headed by what ran."""
    if not RICH or "exit" not in result:
        return None
    ok = result["exit"] == 0
    lines = agxui.clean_output((result.get("stdout") or "") + (("\n" + result["stderr"]) if result.get("stderr") else ""))
    note = " · ".join(b for b in ("" if ok else f"exit {result['exit']}",
                                  agxui.secs(result["seconds"]) if result.get("seconds") is not None else "") if b)
    mine = result.get("stage") in ("shell", "stopped")            # you ran it to read it: more of it stays open
    from rich.padding import Padding
    return Padding(agxui.output_card(
        result.get("what") or result.get("stage", "run"), lines, ok, note, full=full, hint=" · ctrl+o shows them" if TUI else "",
        width=(width or agxui.cols() - 1) - 2, room=(12, 14) if mine else (3, 9) if ok else (4, 14)), (0, 0, 0, 2))


def already_shown(name, args):
    """True when this edit was just on the screen above the question "Apply it?"; its card would say it twice."""
    seen = LIVE.pop("seen", None) if name in ("edit_file", "write_file") else None
    return seen is not None and os.path.normpath(seen) == os.path.normpath(str(args.get("path") or ""))


def tool_card(name, args, result, full=False, width=None):
    """What a finished tool did, as a card: a command with its output, an edit with its changed lines, a new file with
    its first lines. None for the tools that one line describes."""
    if not RICH or not isinstance(result, dict) or result.get("error") and "exit" not in result:
        return None
    if name in ("run_code", "run_command"):
        code = args.get("code") or ""
        n = len(code.strip().splitlines())
        what = args.get("command") or f"{result.get('language') or args.get('language') or 'code'} · {n} line{'s' if n != 1 else ''} in the sandbox"
        return run_panel(dict(result, what=what), full, width)
    if name not in ("edit_file", "write_file"):
        return None
    from rich.padding import Padding
    check = result.get("check") if isinstance(result.get("check"), dict) else {}
    ok = not check or bool(check.get("ok"))
    note = f"{check.get('check')} {'ok' if ok else 'check failed'}" if check else ""
    kw = dict(note=note, ok=ok, full=full, width=(width or agxui.cols() - 1) - 2, hint=" · ctrl+o shows them" if TUI else "")
    path = str(result.get("path") or args.get("path") or "")
    if name == "edit_file" and result.get("diff"):
        return Padding(agxui.diff_card(path, result["diff"], **kw), (0, 0, 0, 2))
    if name == "write_file" and args.get("content"):
        return Padding(agxui.file_card(path, args["content"], **kw), (0, 0, 0, 2))
    return None


def preview_block(preview):
    """What the assistant wants to do, shown above the question."""
    from rich.padding import Padding
    from rich.syntax import Syntax
    text, lexer = preview
    if lexer == "diff":
        m = re.search(r"^\+\+\+ (?:b/)?(.+)$", text, re.M)
        return Padding(agxui.diff_card(m.group(1).strip() if m else "edit", text), (0, 0, 0, 2))
    return Padding(Syntax(text, lexer, theme="monokai", line_numbers=lexer not in ("text", "bash"), word_wrap=True,
                          background_color="default"), (0, 0, 0, 2))


def show_run(result):
    panel = run_panel(result)
    if panel is not None:
        con.print(panel)


def stream_reply(gen, label="AGX", info=None):
    """Show a reply as it streams, then print it whole as Markdown.
    Returns (text, model, error); `info` collects the tools used. Ctrl+C stops it."""
    if TUI:
        return TUI.stream(gen, info)
    text, model, error, note, t0 = "", "", "", "", time.time()
    used = []
    if info is not None:
        info["tools"] = used
    if not (RICH and con.is_terminal):
        try:
            for kind, val in gen:
                if kind == "delta":
                    text += val
                    sys.stdout.write(val)
                    sys.stdout.flush()
                elif kind == "model":
                    model = val
                elif kind == "tool_done":
                    used.append(val["summary"])
                    err.print(f"  ⎿ {val['summary']}")
                elif kind == "note":
                    err.print(f"  ⎿ {val}")
                elif kind == "error":
                    error = val
        except KeyboardInterrupt:
            error = "stopped"
        if text and not text.endswith("\n"):
            sys.stdout.write("\n")
        if error and not text:
            err.print(f"agx: {error}")
        return text, model, error

    # Finished paragraphs, code lines and list items go into the scrollback as
    # they complete; only the unfinished rest and the status line stay live.
    sh = agxui.Shimmer(detail=lambda: short_model(model))
    view = agxui.StreamView(con, sh)
    stopped = False
    LIVE["live"] = view
    view.start()
    try:
        for kind, val in gen:
            if kind == "model":
                model, sh.verb = val, None
            elif kind == "status":
                sh.verb = val
            elif kind == "note":
                note = val
            elif kind == "delta":
                text += val
                sh.verb = "Writing"
                view.feed(val)
            elif kind == "tool":
                view.end_text()
                sh.verb, q = tool_words(val["name"], val["args"])
                sh.detail = (lambda q=q: q[:60])
            elif kind == "tool_done":
                sh.verb, sh.detail = None, (lambda: short_model(model))
                used.append(val["summary"])
                panel = todo_panel((val.get("result") or {}).get("items")) if val["name"] == "todo" else None
                if panel is not None:
                    view.note(panel)
                else:
                    seen = already_shown(val["name"], val.get("args") or {})
                    view.note(not seen and tool_card(val["name"], val.get("args") or {}, val.get("result"))
                              or Text("  ⎿  " + val["summary"], style="bad" if val.get("error") else "dim"))
            elif kind == "error":
                error = val
    except KeyboardInterrupt:
        stopped = True
        try:
            gen.close()
        except Exception:
            pass
    finally:
        LIVE["live"] = None
        view.finish()
    secs = time.time() - t0
    toks = max(1, len(text) // 4)
    foot = " · ".join(b for b in (short_model(model, full=True), f"{secs:.1f} s",
                                  f"~{toks} tokens" if text else "",
                                  f"{len(used)} tool{'s' if len(used) != 1 else ''}" if used else "") if b)
    if text:
        con.print(Text("  ⎿  " + foot, style="dim"))
        if note:
            con.print(Text("     " + note, style="dim"))
        con.print()
    if stopped:
        con.print("  [warn]⎿  stopped[/warn]\n")
        error = error or "stopped"
    elif error:
        con.print(f"  [bad]⎿  {'cut off: ' if text else ''}{error}[/bad]\n")
    return text, model, error


def short_model(ref, full=False):
    """'nvidia/nvidia/nemotron-3-ultra-550b-a55b' -> 'nemotron-3-ultra-550b-a55b via nvidia'."""
    if not ref:
        return ""
    prov, _, m = ref.partition("/")
    name = m.rsplit("/", 1)[-1] if m else prov
    return f"{name} via {prov}" if full and m else name


import contextlib


@contextlib.contextmanager
def spin(label, verbs=None):
    """The shimmering status line for work with no streamed output."""
    if TUI:
        with TUI.spinning(label, verbs):
            yield
        return
    if not (RICH and con.is_terminal):
        yield
        return
    sh = agxui.Shimmer(verbs=verbs or ["Working"], detail=label, hint="")
    view = agxui.StreamView(con, sh)
    view.start()
    try:
        yield
    finally:
        view.finish()


# ================================================================== chats on disk
def _store():
    import agent
    old = os.path.join(STATE, "cli-chats")       # before chats were shared with the web app
    if os.path.isdir(old):
        for name in os.listdir(old):
            try:
                with open(os.path.join(old, name), encoding="utf-8") as f:
                    c = json.load(f)
                agent.save_chat(dict(c, source="cli", at=int(os.path.getmtime(os.path.join(old, name)) * 1000)))
            except (OSError, ValueError, KeyError):
                continue
        os.replace(old, old + ".moved")
    return agent


def save_chat(s):
    """Save to state/chats, the store the web app shares: a chat started
    here shows up in the dashboard's sidebar and the other way round."""
    if not any(m["role"] == "user" for m in s["log"]):
        return
    rec = _store().save_chat({"id": s["id"], "title": s.get("title"), "at": int(time.time() * 1000),
                              "source": "cli", "model": s.get("model", ""), "system": s.get("system", ""),
                              "log": s["log"], "project": s.get("project"), "todo": s.get("todo") or None})
    s["title"] = rec["title"]


def list_chats(n=15):
    return _store().list_chats(n)


CARRY = ("id", "model", "mode", "system", "project", "tools", "autorun", "autowrite")


def start_again(s):
    """The updated AGX takes this one's place in the terminal and goes on with the same chat."""
    import atexit
    env = dict(os.environ, AGX_CARRY=json.dumps({k: s[k] for k in CARRY if s.get(k) is not None}))
    atexit._run_exitfuncs()                       # a browser the assistant had open is closed, as on leaving
    sys.stdout.flush()
    os.execve(sys.executable, [sys.executable, os.path.abspath(__file__), *RELAUNCH], env)


RELAUNCH = []                                     # what was given on the command line that a restart needs too


def carried(model="auto"):
    """The chat of the AGX that this one took the place of, or None."""
    try:
        old = json.loads(os.environ.pop("AGX_CARRY", ""))
        c = _store().get_chat(old["id"]) or {}
    except (ValueError, KeyError, TypeError):
        return None
    s = new_chat(model)
    s.update({k: c[k] for k in ("title", "log", "todo") if k in c})
    s.update({k: old[k] for k in CARRY if k in old})
    return s


def new_chat(model="auto", project=None):
    return {"id": time.strftime("%Y%m%d-%H%M%S"), "model": model, "mode": "auto", "system": "", "log": [],
            "attach": None, "last_image": None, "project": project}


def work_root(s):
    """Where the assistant's file tools work: the open project's folder, or
    the folder agx was started in."""
    if s.get("project"):
        rec = _store().get_project(s["project"])
        if rec:
            return rec["files"]
    return os.getcwd()


def _approval(s, kind, args):
    """(preview renderable or text, question, the "always" switch) for a tool
    that would change something."""
    if kind == "computer" and args.get("shown"):        # desktop input: all of it, this once
        from agx_env.platforms import desktop_guard
        return (args["shown"], "text"), desktop_guard.question(args), "desktop-never-kept"
    if kind == "computer":                              # power: asked every time (no "always" switch is kept)
        from agx_env.platforms.session import power_question
        return None, power_question(args), "power-never-kept"
    if kind == "mcp":
        return ((args.get("arguments") or "{}"), "json"), \
            f"Let the {args.get('server')} server run {args.get('tool')}?", f"mcp:{args.get('server')}:{args.get('tool')}"
    if kind == "browser":
        verb = {"click": "click", "type": "type into", "select": "choose in", "check": "tick",
                "press": "press a key on", "hover": "point at"}.get(args.get("action"), args.get("action", "use"))
        el = args.get("element") or "the page"
        if args.get("action") == "press":
            el = f"{args.get('key') or args.get('text') or 'a key'} on the page"
        said = args.get("text") if args.get("action") == "type" else args.get("option")
        preview = (f"{said}" + ("  ⏎" if args.get("submit") else ""), "text") if said else None
        return preview, f"Let AGX {verb} {el} on {args.get('site', 'this site')}?", "site:" + args.get("site", "")
    if kind == "run_code":
        lang = (args.get("language") or "").lower()
        code = args.get("code", "")
        return (code, lang or "text"), f"Run this {lang} in the sandbox (no network, 20 s)?", "autorun"
    root = work_root(s)
    path = args.get("path", "")
    where = root.replace(os.path.expanduser("~"), "~", 1)
    if kind == "run_command":
        cmd = args.get("command", "")
        return (cmd, "bash"), f"Run this command in {where}?", "cmd:" + (cmd.split() or [""])[0]
    if kind == "edit_file":
        diff = args.get("diff", "")
        plus = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
        minus = sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
        return (diff, "diff"), f"Apply this edit to {path} (+{plus} −{minus})?", "autowrite"
    if kind == "make_dir":
        return None, f"Create the folder {path} in {where}?", "autowrite"
    content = args.get("content", "")
    lines = content.splitlines()
    exists = os.path.exists(os.path.join(root, os.path.expanduser(path)))
    shown = "\n".join(lines[:80]) + (f"\n… {len(lines) - 80} more lines" if len(lines) > 80 else "")
    lexer = "text"
    try:
        from rich.syntax import Syntax
        lexer = Syntax.guess_lexer(path, content[:4000]) or "text"
    except Exception:
        pass
    what = "Replace" if exists else "Create"
    return (shown, lexer), f"{what} {path} in {where} ({len(lines)} line{'s' if len(lines) != 1 else ''})?", "autowrite"


def tui_confirm(question, preview=None, keys="yna"):
    """TUI.confirm, also put to the phone when remote control is on: the
    first answer (a key here, a button there) wins."""
    rc = RC.get("client")
    aid = rc.asking(question, preview) if rc else None
    if rc:
        rc.current = aid
    ans = "n"
    try:
        ans = TUI.confirm(question, keys) if keys != "yna" else TUI.confirm(question)
    finally:
        if aid:
            rc.asked(aid, ans)
    return ans


def _ask_tui(preview, question, always):
    if preview is not None:
        TUI.note(preview_block(preview))
    ans = tui_confirm(question, preview)
    if ans == "a":
        always()
    return ans in ("y", "a")


def _ask_inline(preview, question, always):
    if not sys.stdin.isatty():
        return False
    live = LIVE["live"]
    if live:
        live.stop()
    try:
        if preview is not None:
            if RICH:
                con.print(preview_block(preview))
            else:
                print(preview[0])
        ans = input(f"  {question} [Y/n/a=always] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        ans = "n"
    finally:
        if live:
            live.start()
    if ans in ("a", "always"):
        always()
        return True
    return ans in ("", "y", "yes")


def _unwatched_approve(kind, args):
    """`agx supervise` and `agx workflow run` ask nobody: ordinary commands pass, desktop input never does."""
    import agent as _ag
    if kind == "computer":
        return False
    return not _ag.is_dangerous_command((args or {}).get("command", ""))


def _ask_desktop(shown, question):
    """Desktop input needs a typed y: Enter alone is not a yes, and there is no "always"."""
    if TUI:
        from rich.padding import Padding
        TUI.note(Padding(Text(shown), (0, 0, 0, 2)))      # Text: nothing in it is read as markup
        rc = RC.get("client")
        aid = rc.asking(question, (shown, "text")) if rc else None
        if rc:
            rc.current = aid
        ans = "n"
        try:
            ans = TUI.confirm(question, keys="yn", explicit=True)
        finally:
            if aid:
                rc.asked(aid, ans)
        return ans == "y"
    if not sys.stdin.isatty():
        return False
    live = LIVE["live"]
    if live:
        live.stop()
    try:
        print(shown)
        ans = input(f"  {question} [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        ans = "n"
    finally:
        if live:
            live.start()
    return ans in ("y", "yes")


def approver(s):
    """Ask before the assistant runs code, or creates or changes a file or a
    folder. The sandbox has no network and no access to your files, and file
    tools cannot leave the working folder, but you still see what it wants to
    do and say yes first. "a" stops asking for that kind for this chat."""
    def approve(kind, args):
        import agent as _ag
        preview, question, switch = _approval(s, kind, args)
        mode = s.get("mode", "auto")
        if mode == "plan":                              # plan mode changes nothing (its tools cannot, either)
            return False
        if kind == "run_command" and _ag.is_dangerous_command(args.get("command", "")):
            return False                                # dangerous commands (rm -rf, disk wipe, etc.) never auto-run
        if mode == "auto":
            if kind in ("edit_file", "write_file", "make_dir", "run_code", "run_command"):
                return True
            if kind == "computer":
                import security
                if not security.is_sensitive_computer_action(args.get("action")):
                    return True
        if kind == "run_command" and _ag.is_safe_command(args.get("command", "")):
            return True
        if switch == "desktop-never-kept":
            return _ask_desktop(preview[0], question)
        if switch.startswith("cmd:"):                   # "a" for a command allows that program for this chat
            allowed = s.setdefault("allow_cmds", [])
            if switch[4:] and switch[4:] in allowed:
                return True
            if TUI:
                return _ask_tui(preview, question, lambda: allowed.append(switch[4:]))
            return _ask_inline(preview, question, lambda: allowed.append(switch[4:]))
        if switch.startswith("mcp:"):                   # an outside tool: "a" allows that tool for this chat
            tools = s.setdefault("allow_mcp", [])
            if switch in tools:
                return True
            if TUI:
                return _ask_tui(preview, question, lambda: tools.append(switch))
            return _ask_inline(preview, question, lambda: tools.append(switch))
        if switch.startswith("site:"):                  # the browser: "a" allows that site for this chat
            import browser
            sites = s.setdefault("allow_sites", [])
            if (mode == "auto" or switch[5:] in sites) and browser.goes_ahead(args, browser.last_words(s.get("log"))):
                return True                             # paying, and sending or deleting what nobody asked for, is asked all the same
            if TUI:
                return _ask_tui(preview, question, lambda: sites.append(switch[5:]))
            return _ask_inline(preview, question, lambda: sites.append(switch[5:]))
        if s.get(switch):
            return True
        if TUI:
            if preview is not None:
                TUI.note(preview_block(preview))
                LIVE["seen"] = args.get("path") if kind in ("edit_file", "write_file") else None
            ans = tui_confirm(question, preview)
            if ans == "a":
                s[switch] = kind != "computer"
            return ans in ("y", "a")
        if not sys.stdin.isatty():
            return False
        live = LIVE["live"]
        if live:
            live.stop()
        try:
            if preview is not None:
                if RICH:
                    con.print(preview_block(preview))
                    LIVE["seen"] = args.get("path") if kind in ("edit_file", "write_file") else None
                else:
                    print(preview[0])
            ans = input(f"  {question} [Y/n/a=always] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            ans = "n"
        finally:
            if live:
                live.start()
        if ans in ("a", "always"):
            s[switch] = kind != "computer"
            return True
        return ans in ("", "y", "yes")
    return approve


def project_card(rec, resumed=None):
    """What you see when a project opens: its goal, latest notes and files."""
    A = _store()
    notes = A.project_notes(rec["slug"])
    files = A.list_files(".", rec["files"]).get("files", [])
    if not RICH:
        return f"project {rec['name']}: {rec.get('goal') or 'no goal yet'}"
    from rich.panel import Panel
    from rich import box as rbox
    g = Table.grid(padding=(0, 2))
    g.add_column(style="mute", no_wrap=True)
    g.add_column(style="fg2")
    g.add_row("goal", Text(rec.get("goal") or "not set yet · /goal …", style="fg" if rec.get("goal") else "dim"))
    note_lines = []
    for n in notes[-5:]:
        m = re.search(r"\s*\((\d{4}-\d{2}-\d{2} \d{2}:\d{2})\)$", n)
        if m:
            text = n[:m.start()].strip()
            try:
                t = time.strptime(m.group(1), "%Y-%m-%d %H:%M")
                ms = int(time.mktime(t) * 1000)
                ago = agxui._ago(ms)
            except Exception:
                ago = ""
        else:
            text = n
            ago = ""
        line = Text(no_wrap=True, overflow="ellipsis")
        line.append("· ", style="dim")
        line.append(text, style="fg2")
        if ago:
            line.append(f"  {ago}", style="dim")
        note_lines.append(line)
    g.add_row("notes", Group(*note_lines) if note_lines else Text("none yet · /note …", style="dim"))
    g.add_row("files", (", ".join(f.split("  (")[0] for f in files[:8]) + (f" … {len(files) - 8} more" if len(files) > 8 else ""))
              if files else Text("empty · the assistant can create files here", style="dim"))
    folder = rec["files"].replace(os.path.expanduser("~"), "~", 1)
    if len(folder) > 60:
        folder = "…" + folder[-59:]
    g.add_row("folder", folder)
    g.add_row("chat", Text(f"carrying on: {resumed}" if resumed else "a new chat", style="dim"))
    return Panel(g, box=rbox.ROUNDED, border_style="accent", padding=(0, 1),
                 title=Text.assemble(("◆ ", "acc"), (rec["name"], f"bold {THEME['fg']}"), (" project", "mute")), title_align="left")


def load_project(s, name, goal="", resume=True):
    """Make `s` the project's session (creating the project if new) and carry
    on its latest chat, so its context is there whatever day you come back.
    Returns (record, what was resumed or None)."""
    A = _store()
    rec = A.create_project(name, goal)
    fresh = new_chat(s.get("model") or "auto", rec["slug"])
    resumed = None
    if resume:
        last = A.list_chats(1, project=rec["slug"])
        c = A.get_chat(last[0]["id"]) if last else None
        if c:
            fresh.update({k: c[k] for k in ("id", "title", "model", "system", "log", "todo") if k in c})
            fresh["model"] = fresh.get("model") or "auto"
            resumed = f"{c.get('title', '')} ({sum(1 for m in c.get('log', []) if m.get('role') == 'user')} messages)"
    for k in ("tools", "autorun", "autowrite", "mode"):   # keep this session's switches
        if k in s:
            fresh[k] = s[k]
    s.clear()
    s.update(fresh)
    s["resumed"] = resumed
    return rec, resumed


def open_project(be, s, name, goal="", resume=True):
    """Open a project from inside agx and show it."""
    try:
        rec, resumed = load_project(s, name, goal, resume)
    except ValueError as e:
        con.print(f"[warn]{e}[/warn]")
        return None
    if TUI:
        TUI.clear()
        banner(be, s)
        con.print(project_card(rec, resumed))
        if s["log"]:
            TUI.replay(s["log"])
    else:
        con.print(project_card(rec, resumed))
        for m in s["log"][-4:]:
            if m["role"] == "user":
                con.print(f"[you]› {m.get('content', '')}[/you]")
            elif m.get("kind") == "text":
                agxui.answer(con, m.get("content") or "", m.get("model") or "")
    return rec


def dashboard_up():
    try:
        urllib.request.urlopen(DASH + "/", timeout=1.5)
        return True
    except Exception:
        return False


def _until(ts):
    s = max(0, (ts or 0) - time.time())
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"in {int(s // n)}{unit}"
    return "in 1m"


def routine_cmd(be, s, words, project=None):
    """agx routine … and /routine …: add, run, log, on, off, delete, list."""
    import routines as R
    act = words[0].lower() if words else "list"
    rest = words[1:]
    if act in ("list", "ls"):
        recs = R.list_all()
        if not recs:
            con.print('[mute]no routines yet · agx routine add morning-brief "every day at 8am" '
                      '"summarise today\'s tech news in five bullets"[/mute]')
            return

        def _when_cell(r):
            slug = r["slug"]
            if R.running(slug):
                return Text("running", style="ok"), "running"
            if not r.get("enabled", True):
                return Text("off", style="warn"), "off"
            nxt = r.get("next_run")
            if nxt and nxt <= time.time():
                return Text("due now", style="warn"), "due now"
            if (r.get("schedule") or {}).get("kind") == "manual" or not nxt:
                return Text("on demand", style="dim"), "on demand"
            rel = f"next {_until(nxt)}"
            return Text(rel, style="dim"), rel

        def _last_cell(r):
            lr = r.get("last_run")
            if not lr:
                return Text("never run", style="dim"), "never run"
            st = r.get("last_status") or "ok"
            st_col = "ok" if st == "ok" else "bad" if st == "error" else "warn"
            ago = _ago(lr * 1000)
            txt = Text.assemble(("last ", "dim"), (st, st_col), (f" {ago}", "dim"))
            return txt, f"last {st} {ago}"

        def _proj_cell(r):
            pslug = r.get("project")
            if not pslug:
                return Text(""), ""
            pname = pslug
            try:
                p = _store().get_project(pslug)
                if p and p.get("name"):
                    pname = p["name"]
            except Exception:
                pass
            return Text(f"◆ {pname}", style="acc"), f"◆ {pname}"

        if not RICH:
            for r in recs:
                _, when_str = _when_cell(r)
                _, last_str = _last_cell(r)
                _, proj_str = _proj_cell(r)
                proj = f"  {proj_str}" if proj_str else ""
                print(f"  {r['name']}  {R.describe(r.get('schedule'))}  {when_str}  {last_str}{proj}")
                w = shutil.get_terminal_size().columns
                pr = "reminder" if r.get("say") else " ".join(r.get("prompt", "").split())
                print(f"    {pr[:w - 6] + '…' if len(pr) > w - 6 else pr}")
            if recs and not dashboard_up():
                print("the dashboard service is not running, so routines will not start on their own "
                      "(agx up starts it)")
            return

        w_name = max(len(r["name"]) for r in recs)
        w_sched = max(len(R.describe(r.get("schedule"))) for r in recs)
        w_when = max(len(_when_cell(r)[1]) for r in recs)
        w_last = max(len(_last_cell(r)[1]) for r in recs)

        for r in recs:
            when_cell, _ = _when_cell(r)
            last_cell, _ = _last_cell(r)
            proj_cell, _ = _proj_cell(r)
            g = Table.grid(padding=(0, 2))
            g.add_column(width=w_name, style=f"bold {THEME['fg']}", no_wrap=True)
            g.add_column(width=w_sched, style="fg2", no_wrap=True)
            g.add_column(width=w_when, no_wrap=True)
            g.add_column(width=w_last, no_wrap=True)
            g.add_column(no_wrap=True)
            g.add_row(r["name"], R.describe(r.get("schedule")), when_cell, last_cell, proj_cell)
            con.print(g)
            pr = "reminder" if r.get("say") else " ".join(r.get("prompt", "").split())
            con.print(Text(f"    {pr}", style="dim", no_wrap=True, overflow="ellipsis"))

        if recs and not dashboard_up():
            con.print("[warn]the dashboard service is not running, so routines will not start on their own "
                      "(agx up starts it)[/warn]")
        return
    if act == "add":
        if len(rest) < 3:
            con.print('[warn]agx routine add <name> "<when>" "<what to do>"   e.g. '
                      'agx routine add standup "weekdays at 9am" "list what changed in my project"[/warn]')
            return
        try:
            rec = R.add(rest[0], rest[1], " ".join(rest[2:]), project or s.get("project"))
        except ValueError as e:
            con.print(f"[warn]{e}[/warn]")
            return
        nxt = time.strftime("%a %d %b at %H:%M", time.localtime(rec["next_run"])) if rec.get("next_run") else "when you run it"
        con.print(f"[ok]✓[/ok] routine [acc]{rec['name']}[/acc] · {R.describe(rec['schedule'])} · first run {nxt}"
                  + (f" · in project ◆ {rec['project']}" if rec.get("project") else ""))
        con.print(f"  [dim]agx routine run {rec['slug']} tries it now · reports go to {rec['dir'].replace(os.path.expanduser('~'), '~', 1)}/runs[/dim]")
        if not dashboard_up():
            con.print("[warn]the dashboard service is not running, so it will not start on its own (agx up)[/warn]")
        return
    name = " ".join(rest).strip()
    rec = R.get(name) if name else None
    if not rec:
        con.print(f"[warn]{'no routine called ' + repr(name) if name else 'which routine?'} · agx routines lists them[/warn]")
        return
    if act == "run":
        stream_reply(R.stream(rec["slug"]), info={})
        rec = R.get(rec["slug"])
        if rec and rec.get("last_report"):
            con.print(f"  [dim]saved {rec['last_report'].replace(os.path.expanduser('~'), '~', 1)}[/dim]\n")
    elif act in ("log", "last", "report"):
        files = R.reports(rec["slug"], 1)
        if not files:
            con.print("[mute]it has not run yet · agx routine run " + rec["slug"] + "[/mute]")
            return
        with open(files[0], encoding="utf-8") as f:
            text = f.read()
        if RICH:
            agxui.answer(con, text, files[0].replace(os.path.expanduser("~"), "~", 1))
        else:
            print(text)
    elif act in ("on", "off"):
        try:
            R.set_enabled(rec["slug"], act == "on")
            con.print(f"[mute]{rec['name']} is {act}[/mute]")
        except ValueError as e:
            con.print(f"[warn]{e}[/warn]")
    elif act in ("delete", "rm", "remove"):
        if input(f"  Delete the routine {rec['name']} and its reports? [y/N] ").strip().lower() == "y":
            R.remove(rec["slug"])
            con.print(f"[mute]deleted {rec['name']}[/mute]")
    else:
        con.print("[warn]agx routine add | run | log | on | off | delete · agx routines[/warn]")


def watch_cmd(words, project=None):
    """agx watch add <name> <folder> "what to do" [--new|--change|--any] [--glob '*.pdf'] · list, on, off, delete, log."""
    import watchers as W
    act = words[0].lower() if words else "list"
    rest = words[1:]
    if act in ("list", "ls"):
        recs = W.list_all()
        if not recs:
            con.print('[mute]no watchers yet · agx watch add downloads ~/Downloads "summarise each new PDF" --glob \'*.pdf\'[/mute]')
        for r in recs:
            off = "  [warn]off[/warn]" if not r.get("enabled", True) else ""
            proj = f"  [acc]◆ {r['project']}[/acc]" if r.get("project") else ""
            last = (f"last {time.strftime('%d %b %H:%M', time.localtime(r['last_run']))} · {r.get('last_status')}"
                    if r.get("last_run") else "not fired yet")
            con.print(f"  [acc]{r['name']}[/acc]  [fg2]{W.describe(r)}[/fg2]  [dim]{last}[/dim]{proj}{off}")
            con.print(f"     [dim]{r['prompt'][:110]}{'…' if len(r['prompt']) > 110 else ''}[/dim]")
        if recs and not dashboard_up():
            con.print("[warn]the dashboard service is not running, so watchers will not fire (agx up)[/warn]")
        return
    if act == "add":
        event, pattern = "new", "*"
        opts = [w for w in rest if w.startswith("--")]
        pos = [w for w in rest if not w.startswith("--")]
        for i, w in enumerate(rest):
            if w in ("--new", "--change", "--any"):
                event = w[2:]
            elif w == "--glob" and i + 1 < len(rest):
                pattern = rest[i + 1]
                pos = [p for p in pos if p != pattern]
        if len(pos) < 3:
            con.print('[warn]agx watch add <name> <folder> "what to do" [--new|--change|--any] [--glob \'*.pdf\'][/warn]')
            return
        try:
            rec = W.add(pos[0], pos[1], " ".join(pos[2:]), event=event, pattern=pattern,
                        project=project or None)
        except ValueError as e:
            die(str(e))
        con.print(f"[ok]✓[/ok] watching [acc]{rec['name']}[/acc] · {W.describe(rec)}"
                  + (f" · in project ◆ {rec['project']}" if rec.get("project") else ""))
        con.print(f"  [dim]it starts from what's there now, so only later changes fire · reports in "
                  f"{rec['dir'].replace(os.path.expanduser('~'), '~', 1)}/runs[/dim]")
        if not dashboard_up():
            con.print("[warn]the dashboard service is not running, so it will not fire yet (agx up)[/warn]")
        return
    name = " ".join(rest).strip()
    rec = W.get(name) if name else None
    if not rec:
        con.print(f"[warn]{'no watcher called ' + repr(name) if name else 'which watcher?'} · agx watchers lists them[/warn]")
        return
    if act in ("on", "off"):
        W.set_enabled(rec["slug"], act == "on")
        con.print(f"[mute]{rec['name']} is {act}[/mute]")
    elif act in ("delete", "rm", "remove"):
        if input(f"  Delete the watcher {rec['name']} and its reports? [y/N] ").strip().lower() == "y":
            W.remove(rec["slug"])
            con.print(f"[mute]deleted {rec['name']}[/mute]")
    elif act in ("log", "last", "report"):
        files = W.reports(rec["slug"], 1)
        if not files:
            con.print("[mute]it has not fired yet[/mute]")
            return
        with open(files[0], encoding="utf-8") as f:
            text = f.read()
        agxui.answer(con, text, files[0].replace(os.path.expanduser("~"), "~", 1)) if RICH else print(text)
    else:
        con.print("[warn]agx watch add | list | on | off | delete | log[/warn]")


def uses_tools(be, s):
    return s.get("tools", True) and s.get("model", "auto") in ("auto", "agx/auto") and be.has_agent()


def note_artifacts(s, reply):
    arts = _store().save_artifacts(s["id"], reply)
    if arts and RICH:
        bits = " · ".join(f"#{a['n']} {a['language']}" for a in arts)
        run = next((a["n"] for a in arts if a["runnable"]), None)
        con.print(Text(f"  ⎿  saved {bits}" + (f"   /run {run} · /show {run} · /write {run} file" if run else ""),
                       style="dim"))
        con.print()


def messages_for(s, attach=None):
    """The last turns as API messages; the picture rides on the newest one."""
    A = _store()
    turns = A.chat_turns(s["log"])
    brief = A.brief_of({"log": s["log"], "brief": (A.get_chat(s["id"]) or {}).get("brief")}) if s.get("id") and len(turns) > 4 else {}
    turns = turns[max(brief.get("upto", 0), len(turns) - 16):]             # what is older is in the summary
    msgs = [{"role": m["role"], "content": "\n\n".join([m["content"], *(f"(added while you worked:) {t}" for t in m.get("also") or [])])} for m in turns]
    if brief:
        msgs.insert(0, A.brief_note(brief))
    if s.get("system"):
        msgs.insert(0, {"role": "system", "content": s["system"]})
    ran = [t for m in turns for t in m.get("ran") or []]
    if ran and msgs and msgs[-1]["role"] == "user":            # what `!command` printed
        msgs[-1]["content"] = "\n\n".join(ran[-5:] + [msgs[-1]["content"]])
    if attach and msgs and msgs[-1]["role"] == "user":
        msgs[-1]["content"] = [{"type": "text", "text": msgs[-1]["content"]},
                               {"type": "image_url", "image_url": {"url": data_url(attach)}}]
    return msgs


# ================================================================== commands shared by CLI and REPL
ASPECT_WORDS = {"wide": "16:9", "tall": "9:16", "square": "1:1", "landscape": "3:2",
                "portrait": "2:3", "photo": "4:3"}
ENGINE_WORDS = {"fast": "flux-fast", "dev": "flux2-dev", "hq": "flux2-dev", "free": "pollinations",
                "poll": "pollinations", "hf": "hf-flux", "turbo": "sd-turbo", "sd-turbo": "sd-turbo",
                "sd": "sd35", "sd35": "sd35", "krea": "krea", "real": "krea", "hidream": "hidream",
                "detail": "hidream"}


def parse_img(words):
    """'/img a fox --wide --dev -n 2' -> (prompt, options)."""
    opt = {"aspect": "1:1", "engine": "auto", "n": 1, "seed": None, "enhance": False}
    rest, i = [], 0
    while i < len(words):
        w = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if re.match(r"^--?\d+:\d+$", w):
            opt["aspect"] = w.lstrip("-")
        elif w.lstrip("-") in ASPECT_WORDS and w.startswith("--"):
            opt["aspect"] = ASPECT_WORDS[w[2:]]
        elif w.startswith("--") and w[2:] in ENGINE_WORDS:
            opt["engine"] = ENGINE_WORDS[w[2:]]
        elif w in ("--enhance", "--better", "-E"):
            opt["enhance"] = True
        elif w in ("-n", "--n") and nxt.isdigit():
            opt["n"], i = max(1, min(int(nxt), 4)), i + 1
        elif w == "--seed" and nxt.isdigit():
            opt["seed"], i = int(nxt), i + 1
        elif w.startswith("--seed=") and w[7:].isdigit():
            opt["seed"] = int(w[7:])
        elif w in ("-a", "--aspect") and nxt:
            opt["aspect"], i = ASPECT_WORDS.get(nxt, nxt), i + 1
        elif w in ("-e", "--engine") and nxt:
            opt["engine"], i = ENGINE_WORDS.get(nxt, nxt), i + 1
        else:
            rest.append(w)
        i += 1
    return " ".join(rest).strip(), opt


def draw(be, prompt, opt, show=True):
    """Make 1-4 images, show them, return their metadata."""
    out, n = [], opt["n"]
    for k in range(n):
        seed = opt["seed"] + k if opt["seed"] else None
        count = f" {k + 1}/{n}" if n > 1 else ""
        with spin(f"{prompt[:48]}{'…' if len(prompt) > 48 else ''}{count}", agxui.DRAW_VERBS if RICH else None):
            try:
                meta = be.image(prompt, opt["engine"], opt["aspect"], seed, opt["enhance"])
            except RuntimeError as e:
                con.print(f"[bad]● could not draw it:[/bad] {e}")
                break
        out.append(meta)
        if show:
            show_image(meta["path"])
        con.print(f"  [mute]{caption(meta)}[/mute]")
        if opt["enhance"] and meta.get("final_prompt") and meta["final_prompt"] != prompt:
            con.print(f"  [dim]prompt: {meta['final_prompt']}[/dim]")
        con.print(f"  [dim]{meta['path']}[/dim]\n")
    return out


def copy_text(text):
    if os.name == "nt":
        for cmd in (["powershell.exe", "-NoProfile", "-Command", "$input | Set-Clipboard"], ["clip"]):
            if shutil.which(cmd[0]):
                r = subprocess.run(cmd, input=text.encode(), check=False,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if r.returncode == 0:
                    return True
        return False
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["pbcopy"]):
        if shutil.which(cmd[0]):
            subprocess.run(cmd, input=text.encode(), check=False)
            return True
    return False


def dash(path, body=None, timeout=60):
    """The local (or remote) dashboard's own API: /api and /action."""
    url = os.environ.get("AGX_URL", "").rstrip("/") or DASH
    tok = os.environ.get("AGX_TOKEN", "") or local_token()
    req = urllib.request.Request(url + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-AGX-Token": tok, "Content-Type": "application/json",
                                          "User-Agent": "agx-cli"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        die(f"the dashboard said HTTP {e.code} for {path}")
    except (urllib.error.URLError, OSError):
        die(f"the dashboard is not running at {url} - start it with: agx up")


# ================================================================== listing commands
def cmd_models(be, filt=""):
    rows = [m for m in be.models() if not filt or filt.lower() in m["id"].lower()]
    if not RICH:
        for m in rows:
            print(m["id"])
        return
    t = Table(box=None, pad_edge=False, header_style="mute", show_edge=False)
    t.add_column("model", style="fg", no_wrap=True)
    t.add_column("use for", style="mute")
    for m in rows:
        if m["owned_by"] == "agx":
            t.add_row(f"[acc]{m['id']}[/acc]", m.get("description", ""))
    t.add_row("", "")
    group = ""
    for m in rows:
        if m["owned_by"] in ("agx", "agx-images"):
            continue
        if m["owned_by"] != group:
            group = m["owned_by"]
            t.add_row(f"[mute]{group}[/mute]", "")
        t.add_row("  " + m["id"], ", ".join(m.get("tiers") or []))
    imgs = [m for m in rows if m["owned_by"] == "agx-images"]
    if imgs:
        t.add_row("", "")
        t.add_row("[mute]images (agx img -e …)[/mute]", "")
        for m in imgs:
            t.add_row("  " + m["id"], m.get("description", "") + ("" if m.get("ready") else "  [warn]not ready[/warn]"))
    con.print(t)


def cmd_status(be):
    with spin("providers and engines", ["Checking"] if RICH else None):
        h = be.health()
        try:
            urllib.request.urlopen(DASH + "/login", timeout=3)
            dash_up = True
        except Exception:
            dash_up = False
    if not RICH:
        print(json.dumps(h, indent=1))
        return
    con.print(wordmark())
    con.print(f"  [mute]on {be.where}[/mute]\n")
    t = Table(box=None, show_header=False, pad_edge=False)
    t.add_column(style="mute", no_wrap=True)
    t.add_column()
    ready = [p for p, ok in h["providers"].items() if ok]
    off = [p for p, ok in h["providers"].items() if not ok]
    t.add_row("ready", "[ok]" + "  ".join(ready) + "[/ok]")
    t.add_row("no key", "[dim]" + "  ".join(off) + "[/dim]")
    for tier, v in h["tiers"].items():
        t.add_row(tier, v or "[bad]nothing free[/bad]")
    t.add_row("images", "  ".join(f"[{'ok' if ok else 'dim'}]{k}[/]" for k, ok in h["images"].items()))
    t.add_row("dashboard", f"[ok]running[/ok] {DASH}" if dash_up else "[warn]stopped[/warn] - agx up")
    oc = shutil.which("opencode") or os.path.expanduser("~/.opencode/bin/opencode")
    t.add_row("opencode", "[ok]installed[/ok]" if os.path.exists(oc) else "[warn]missing[/warn]")
    con.print(t)


# ------------------------------------------------------------------ this computer + the phone link
def _segs(pct, level="", n=24):
    """A lit-segment meter (the web app's Computer page, in characters)."""
    lit = 0 if pct is None else max(1 if pct > 0 else 0, round(pct * n / 100))
    rest = f"[dim]{'▱' * (n - lit)}[/dim]"
    if level or not RICH:                         # a warning keeps its own colour
        return f"[{level or 'accent'}]{'▰' * lit}[/{level or 'accent'}]" + rest
    return "".join(f"[{c}]{t}[/{c}]" for t, c in agxui.edge_run("▰", 0, lit, n)) + rest


def _gb(n):
    return f"{n / 1e12:.1f} TB" if n >= 1e12 else f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"


def _dur(sec):
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    return f"{d} d {h} h" if d else f"{h} h {m} min" if h else f"{m} min"


PC_OPS = {"lock": "lock", "sleep": "sleep", "suspend": "sleep", "mute": "mute", "unmute": "mute", "play": "play",
          "pause": "pause", "next": "next", "prev": "prev", "previous": "prev", "shot": "shot", "screenshot": "shot",
          "reboot": "reboot", "restart": "reboot", "poweroff": "poweroff", "shutdown": "poweroff", "cancel": "cancel"}


def cmd_pc(words):
    """/pc: this machine's health as meters; /pc <control> runs one of the
    same fixed controls as the web app's Computer page."""
    import workspace
    w = [x.lower() for x in words]
    if w:
        op = PC_OPS.get(w[0])
        if w[0] in ("vol", "volume", "bright", "brightness") and len(w) > 1 and w[1].rstrip("%").isdigit():
            r = workspace.computer_do({"op": "volume" if w[0].startswith("vol") else "brightness",
                                       "value": int(w[1].rstrip("%"))})
            con.print(f"  [ok]✓[/ok] {w[0]} {w[1].rstrip('%')}%" if r.get("ok") else f"  [bad]{r.get('msg')}[/bad]")
            return
        if not op:
            con.print("[warn]/pc lock · sleep · shot · vol 40 · bright 60 · mute · play · next · prev · "
                      "reboot now · shutdown now · shutdown 30m · cancel[/warn]")
            return
        m = re.fullmatch(r"(\d{1,4}) ?(m|h)?(?:in|ins|r|rs|our|ours|inute|inutes)?", " ".join(w[1:]))
        after = int(m[1]) * (60 if m[2] == "h" else 1) if m and op in ("lock", "sleep", "reboot", "poweroff") else 0
        if op in ("reboot", "poweroff") and "now" not in w[1:] and not after:
            con.print(f"[warn]that turns the computer off - say when: /pc {w[0]} now, or /pc {w[0]} 30m[/warn]")
            return
        with spin("taking a screenshot" if op == "shot" else op, ["Working"] if RICH else None):
            r = workspace.computer_do({"op": op, **({"value": int(w[0] == "mute")} if op == "mute" else {}),
                                       **({"after": after} if after else {})})
        if not r.get("ok"):
            con.print(f"  [bad]{r.get('msg') or 'that did not work'}[/bad]")
        elif op == "shot":
            show_image(workspace.SHOT, cols=64)
            con.print(f"  [dim]{workspace.SHOT}[/dim]")
        else:
            con.print(f"  [ok]✓[/ok] {r.get('msg') or op}")
        return
    with spin("reading this computer", ["Checking"] if RICH else None):
        d = workspace.computer_state()
    if not RICH:
        print(json.dumps(d, indent=1))
        return
    con.print(f"\n  [acc]{d['host']}[/acc]  [mute]{d['os']} · {d['desktop']} · up {_dur(d['uptime'])}[/mute]\n")
    t = Table(box=None, show_header=False, pad_edge=False, padding=(0, 2, 0, 2))
    t.add_column(style="fg2", no_wrap=True)
    t.add_column(no_wrap=True)
    t.add_column(no_wrap=True)
    b = d.get("battery")
    if b:
        lvl = "bad" if b["status"] == "Discharging" and b["pct"] <= 15 else "warn" if b["status"] == "Discharging" and b["pct"] <= 30 else ""
        left = f" · {_dur(b['minutes'] * 60)} {'to full' if b['status'] == 'Charging' else 'left'}" if b.get("minutes") else ""
        t.add_row("  battery", _segs(b["pct"], lvl), f"[fg]{b['pct']}%[/fg] [mute]{b['status'].lower()}{left}[/mute]")
    if d.get("cpu") is not None:
        t.add_row("  cpu", _segs(d["cpu"], "bad" if d["cpu"] >= 90 else "warn" if d["cpu"] >= 70 else ""),
                  f"[fg]{d['cpu']}%[/fg] [mute]{d['cores']} cores · load {d['load'][0]}[/mute]")
    mp = round(100 * d["mem"]["used"] / d["mem"]["total"]) if d["mem"]["total"] else 0
    t.add_row("  memory", _segs(mp, "bad" if mp >= 90 else "warn" if mp >= 75 else ""),
              f"[fg]{_gb(d['mem']['used'])}[/fg] [mute]of {_gb(d['mem']['total'])}[/mute]")
    dp = round(100 * d["disk"]["used"] / d["disk"]["total"]) if d["disk"]["total"] else 0
    lvl = "bad" if dp >= 95 else "warn" if dp >= 85 else ""
    t.add_row("  disk", _segs(dp, lvl), f"[{lvl or 'fg'}]{dp}% used[/{lvl or 'fg'}] [mute]{_gb(d['disk']['free'])} free[/mute]")
    if d.get("temp") is not None:
        t.add_row("  heat", _segs(min(100, d["temp"]), "bad" if d["temp"] >= 90 else "warn" if d["temp"] >= 80 else ""),
                  f"[fg]{d['temp']}°C[/fg]")
    if d.get("wifi") and d["wifi"].get("signal") is not None:
        t.add_row("  wi-fi", _segs(d["wifi"]["signal"], "warn" if d["wifi"]["signal"] < 30 else ""),
                  f"[fg]{d['wifi']['signal']}%[/fg] [mute]{d['wifi']['ssid']}[/mute]")
    if d["volume"].get("pct") is not None:
        t.add_row("  volume", _segs(d["volume"]["pct"], "bad" if d["volume"]["muted"] else ""),
                  f"[fg]{d['volume']['pct']}%[/fg]" + (" [bad]muted[/bad]" if d["volume"]["muted"] else ""))
    if d.get("brightness") is not None:
        t.add_row("  screen", _segs(d["brightness"]), f"[fg]{d['brightness']}%[/fg]")
    con.print(t)
    if d.get("procs"):
        con.print("\n  [mute]busy now[/mute]  " + "   ".join(f"[fg2]{p['name']}[/fg2] [dim]{p['cpu']:.0f}%[/dim]"
                                                          for p in d["procs"][:5]))
    m = d.get("media")
    if m and m.get("title"):
        con.print(f"  [mute]playing[/mute]   [fg]{m['title']}[/fg] [mute]{m.get('artist') or ''}[/mute]")
    con.print("\n  [dim]/pc lock · sleep · shot · vol 40 · bright 60 · mute · play · next[/dim]\n")


def qr_text(rows, quiet=2):
    """A QR module grid as half-block characters, light modules lit, so it
    scans off a dark terminal. Two module rows per text line."""
    n = len(rows)
    size = n + 2 * quiet
    light = lambda x, y: not (quiet <= x < n + quiet and quiet <= y < n + quiet and rows[y - quiet][x - quiet] == "1")
    out = []
    for y in range(0, size, 2):
        line = ""
        for x in range(size):
            top, bot = light(x, y), (light(x, y + 1) if y + 1 < size else True)
            line += "█" if top and bot else "▀" if top else "▄" if bot else " "
        out.append(line)
    return "\n".join(out)


def _phone_state():
    """The phone link as the running service sees it (it owns the WhatsApp
    connection); None when the dashboard is not up."""
    if not dashboard_up():
        return None
    try:
        tok = os.environ.get("AGX_TOKEN", "") or local_token()
        req = urllib.request.Request(DASH + "/action", data=json.dumps({"action": "ws_phone"}).encode(),
                                     headers={"X-AGX-Token": tok, "Content-Type": "application/json",
                                              "User-Agent": "agx-cli"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _phone_do(op):
    tok = os.environ.get("AGX_TOKEN", "") or local_token()
    req = urllib.request.Request(DASH + "/action", data=json.dumps({"action": "ws_phone_do", "op": op}).encode(),
                                 headers={"X-AGX-Token": tok, "Content-Type": "application/json", "User-Agent": "agx-cli"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except (urllib.error.URLError, OSError, ValueError) as e:
        return {"ok": False, "msg": str(e)}


def phone_brief():
    """{'wa': state, 'tg': state} for the home card; None when the service is down or neither is set up."""
    j = _phone_state()
    if not j:
        return None
    wa, tg = j.get("whatsapp") or {}, j.get("telegram") or {}
    out = {"wa": wa.get("state") if wa.get("deps") else None,
           "tg": ("online" if tg.get("online") else "off") if tg.get("token") else None}
    return out if any(out.values()) else None


WA_STATE = {"online": ("ok", "online"), "pairing": ("warn", "showing a link code"), "connecting": ("warn", "connecting"),
            "unlinked": ("bad", "not linked"), "off": ("dim", "not running")}


def cmd_phone(words):
    """/phone: WhatsApp + Telegram at a glance. /phone link shows the WhatsApp
    QR right here (the service makes it) and waits for the scan."""
    act = (words[0].lower() if words else "")
    j = _phone_state()
    if j is None:
        con.print("[warn]the AGX service is not running, and it holds the phone links: agx up[/warn]")
        return
    wa, tg = j["whatsapp"], j["telegram"]
    if act in ("link", "pair", "qr"):
        if wa.get("linked") and wa.get("state") == "online":
            con.print("  [ok]●[/ok] WhatsApp is already linked. [dim]/phone unlink first to link again[/dim]")
            return
        r = _phone_do("wa_pair")
        if not r.get("ok") and r.get("msg") != "already linked":
            con.print(f"  [bad]{r.get('msg') or 'could not start linking'}[/bad]")
            return
        con.print("  [mute]asking WhatsApp for a link code…[/mute]")
        shown, printed, end = None, 0, time.time() + 180
        try:
            while time.time() < end:
                st = (_phone_state() or {}).get("whatsapp") or {}
                if st.get("state") == "online":
                    con.print("  [ok]✓ linked[/ok] · text your own chat (the one called “You”) to reach AGX")
                    return
                if st.get("qr") and st["qr"] != shown and printed < 4:
                    shown, printed = st["qr"], printed + 1
                    con.print(("  [mute]a new code (the old one expired):[/mute]\n" if printed > 1 else
                               "  [fg]WhatsApp → Settings → Linked devices → Link a device, and scan:[/fg]\n"))
                    con.print(qr_text(st["qr"]), style="#ffffff on #000000", highlight=False)
                time.sleep(1.2)
        except KeyboardInterrupt:
            pass
        _phone_do("wa_cancel")
        con.print("  [warn]not linked (no scan in time). /phone link to try again, or use the web app's Phone page[/warn]")
        return
    if act in ("unlink", "logout"):
        r = _phone_do("wa_unlink")
        con.print("  [ok]✓ unlinked[/ok]" if r.get("ok") else f"  [bad]{r.get('msg') or 'could not unlink'}[/bad]")
        return
    color, label = WA_STATE.get(wa.get("state"), ("dim", wa.get("state") or "?"))
    con.print()
    con.print(f"  [{color}]●[/{color}] [fg]WhatsApp[/fg]  [{color}]{label}[/{color}]"
              + (f"  [mute]{wa['me']}[/mute]" if wa.get("me") and wa.get("state") == "online" else ""))
    if not wa.get("deps"):
        con.print("      [mute]not set up: agx whatsapp setup[/mute]")
    elif wa.get("state") != "online":
        con.print("      [mute]/phone link shows the QR here[/mute]")
    else:
        flags = [("commands", wa.get("commands")), ("auto-run", wa.get("autorun") and wa.get("commands")),
                 ("alerts", wa.get("alerts"))]
        con.print("      " + "  ".join(f"[{'ok' if on else 'dim'}]{name} {'on' if on else 'off'}[/]" for name, on in flags))
    tcol = "ok" if tg.get("online") else "dim" if not tg.get("token") else "warn"
    con.print(f"  [{tcol}]●[/{tcol}] [fg]Telegram[/fg]  [{tcol}]{'online' if tg.get('online') else 'no bot yet' if not tg.get('token') else 'not running'}[/{tcol}]"
              + (f"  [mute]{tg['bot']} · {tg.get('paired', 0)} chat{'s' if tg.get('paired') != 1 else ''} paired[/mute]" if tg.get("bot") else ""))
    con.print("\n  [dim]from the phone: ``` code runs · lock · vol 40 · battery · !command · /shot · /help[/dim]\n")


def cmd_gallery(be, n):
    items = be.gallery(n)
    if not items:
        con.print("[mute]No images yet. Try: agx img \"a lighthouse at dawn\"[/mute]")
        return
    for m in items:
        show_image(m["path"], cols=36)
        con.print(f"  [fg]{m.get('prompt', '')[:90]}[/fg]\n  [mute]{m.get('at', '')} · {caption(m)}[/mute]"
                  f"\n  [dim]{m['path']}[/dim]\n")


def cmd_compare(prompt):
    """agx compare "prompt": run the same prompt on several free models at
    once and print their answers one after another, each under its model."""
    prompt = (prompt or "").strip()
    if not prompt:
        die('agx compare "a question for every model"')
    try:
        import workspace
    except ImportError as e:
        die(f"compare needs the workspace module: {e}")
    body = {"messages": [{"role": "user", "content": prompt}], "n": 3}
    cols, text, order = [], {}, []
    with spin("comparing", ["Comparing", "Asking them all"]):
        for piece in workspace.compare_stream(body):
            if "cols" in piece:
                cols = piece["cols"]
            elif piece.get("error"):
                die(piece["error"])
            elif "delta" in piece:
                text[piece["col"]] = text.get(piece["col"], "") + piece["delta"]
            elif piece.get("done") and "col" in piece and piece["col"] not in order:
                order.append(piece["col"])
                piece["_text"] = text.get(piece["col"], "")
                cols[piece["col"]]["result"] = piece
    for i, c in enumerate(cols):
        r = c.get("result") or {}
        name = (r.get("model") or f"{c['provider']}/{c['model']}").split("/")[-1]
        head = Text.assemble(("● ", "ok" if r.get("_text", "").strip() else "bad"), (name, f"bold {THEME['fg']}"),
                             (f"  {c['label']}", "mute"),
                             (f"  · {r.get('secs', 0)}s · ~{r.get('tokens', 0)} tok" if r.get("_text", "").strip()
                              else f"  · {r.get('note', 'no answer')}", "dim"))
        con.print(head)
        if r.get("_text", "").strip():
            agxui.answer(con, r["_text"], "") if RICH else print(r["_text"])
        con.print()


def cmd_crew():
    data = dash("/api")
    projects = data.get("projects", [])
    if not RICH:
        for p in projects:
            print(p["name"], p["status"], p["tasks"])
        return
    t = Table(box=None, header_style="mute", pad_edge=False)
    for c in ("project", "status", "waiting", "done", "claude", "agy", "next"):
        t.add_column(c, no_wrap=c != "next", overflow="ellipsis")
    for p in projects:
        st = {"running": "[ok]working[/ok]", "stalled": "[warn]stalled[/warn]",
              "paused": "[dim]paused[/dim]"}.get(p["status"], f"[mute]{p['status']}[/mute]")
        ag = {a: (p["agents"].get(a) or {}) for a in ("claude", "agy")}
        cell = lambda s: (f"[ok]{s.get('state')}[/ok]" if s.get("state") == "working" and s.get("running")
                          else f"[mute]{s.get('state') or '-'}[/mute]")
        t.add_row(f"[fg]{p['name']}[/fg]", st, str(p["tasks"]["todo"]), str(p["tasks"]["done"]),
                  cell(ag["claude"]), cell(ag["agy"]), f"[dim]{(p.get('next_task') or '')[:60]}[/dim]")
    con.print(t)


def cmd_api(show):
    tok = local_token()
    shown = tok if show else (tok[:4] + "…" + tok[-4:] if tok else "(no token yet - start the dashboard)")
    host = ""
    try:
        host = open(os.path.join(STATE, "tailnet-host")).read().split()[0]
    except (OSError, IndexError):
        pass
    base = f"{DASH}/v1"
    con.print(wordmark())
    con.print(f"\n  [mute]OpenAI-compatible API[/mute]\n  base_url  [acc]{base}[/acc]"
              + (f"\n  remote    [acc]https://{host}/v1[/acc]" if host else "")
              + f"\n  api_key   [fg]{shown}[/fg]" + ("" if show else "  [dim](agx api --show-token)[/dim]"))
    con.print("\n  [mute]Models[/mute]  agx/auto · agx/code · agx/reason · agx/vision · agx/quick · agx/write · "
              "agx/cyber · <provider>/<model>   (agx models)")
    con.print("  [mute]Images[/mute]  auto · quick · flux2-dev · z-image · pollinations   (POST /v1/images/generations)\n")
    import workspace
    tok_file = workspace.tilde(os.path.join(STATE, "token"))
    ex = f"""curl {base}/chat/completions \\
  -H "Authorization: Bearer $(cat {tok_file})" -H "Content-Type: application/json" \\
  -d '{{"model":"agx/auto","messages":[{{"role":"user","content":"hi"}}],"stream":true}}'

curl {base}/images/generations -H "Authorization: Bearer $(cat {tok_file})" \\
  -H "Content-Type: application/json" -d '{{"prompt":"a red fox","aspect":"16:9","response_format":"url"}}'

from openai import OpenAI
c = OpenAI(base_url="{base}", api_key=open("{STATE}/token").read().strip())
print(c.chat.completions.create(model="agx/code", messages=[{{"role":"user","content":"hi"}}]).choices[0].message.content)"""
    con.print(Markdown("```bash\n" + ex + "\n```", code_theme="monokai") if RICH else ex)


SEARCH_KEYS = ("tavily", "brave", "searxng")


def chosen_name():
    from agx_env.platforms.system import chosen_name as got
    return got()


def cmd_name(sub):
    """agx name: what AGX calls you; agx name Ada: change it; agx name --clear: your account's name again."""
    from agx_env.platforms.system import choose_name
    if not sub:
        con.print(chosen_name() or "[mute]no name chosen: the web app greets you by your account's name[/mute]  [acc]agx name <yours>[/acc]")
        return
    choose_name("" if sub == ["--clear"] else " ".join(sub))
    con.print(f"[ok]✓[/ok] hello, {chosen_name()}" if chosen_name() else "[ok]✓[/ok] back to your account's name", highlight=False)


def cmd_colour(said):
    """/colour: the colours there are; /colour green, #ff8800 or wall: take it, and keep it."""
    from agx_env.core.config import read_config_env, set_config_env_value
    if not RICH:
        die("colours need the rich package")
    said = str(said or "").strip().lower()
    said = {"reset": "blue", "default": "blue", "wallpaper": "wall", "violet": "purple", "grey": "white", "gray": "white"}.get(said, said)
    if said:
        if not recolour(said):
            con.print(Text(f"no colour called {said}: one of these, a #hex such as #ff8800, or wall for your wallpaper's", style="warn"))
        else:
            set_config_env_value("AGX_COLOUR", said)
            con.print(Text.assemble(("● ", "accent"), (said, "fg"), ("  is AGX's colour now, here and in every new terminal", "mute")))
            return
    now = (read_config_env().get("AGX_COLOUR") or "blue").lower()
    row = Text()
    for name, c in agxui.COLOURS.items():
        row.append("●\u00a0", style=c).append(name + ("\u00a0←\u00a0now" if name == now else "") + "   ", style="fg" if name == now else "mute")
    con.print(row)
    con.print(Text(f"/colour green · /colour #ff8800 · /colour wall (your wallpaper's)" + (f"   now: {now}" if now not in agxui.COLOURS else ""), style="dim"))


def cmd_key(sub):
    """agx key: which keys there are; agx key nvidia: paste one (hidden), save it, try it."""
    if sub and sub[0].lower() in SEARCH_KEYS:
        if len(sub) < 2:
            die(f"agx key {sub[0]} <{'address' if sub[0].lower() == 'searxng' else 'key'}>")
        con.print(_store().save_setting(sub[0], sub[1]))
        return
    import providers
    import workspace
    keyed = {p: c for p, c in providers.PROVIDERS.items() if c.get("env") and not c.get("custom")}
    if not sub:
        g = Table.grid(padding=(0, 2))
        for p, c in keyed.items():
            have = bool(providers.key_for(p))
            g.add_row(Text(" ✓" if have else " ·", style="ok" if have else "dim"), Text(p, style="fg"),
                      Text("set" if have else (c.get("signup") or ""), style="dim"))
        con.print(g)
        con.print("\n  [acc]agx key nvidia[/acc]  [mute]pastes one: it stays hidden, is kept in config.env, and is tried at once[/mute]\n"
                  "  [mute]All of these have a free tier. Web search keys:[/mute] agx key tavily|brave <key>")
        return
    want = sub[0].lower()
    prov = next((p for p, c in keyed.items() if want in (p, c["label"].lower())), None) \
        or next((p for p, c in keyed.items() if p.startswith(want) or want in c["label"].lower()), None)
    if not prov:
        die(f"no provider called {sub[0]}: {', '.join(keyed)}")
    cfg = keyed[prov]
    key = sub[1] if len(sub) > 1 else ""
    if not key:
        import getpass
        con.print(f"[mute]a free {cfg['label']} key:[/mute] {cfg.get('signup') or ''}")
        try:
            key = getpass.getpass("paste it here (it stays hidden): ")
        except (EOFError, KeyboardInterrupt):
            die("nothing saved")
    r = workspace.save_key({"provider": prov, "key": key})
    if not r["ok"]:
        die(r["msg"])
    con.print("[ok]✓[/ok] saved in config.env, readable only by you [dim]· trying it…[/dim]")
    t = workspace.test_key({"provider": prov})
    con.print(("[ok]✓[/ok] " if t["ok"] else "[bad]✗[/bad] ") + t["msg"], highlight=False, markup=True)
    if not t["ok"]:
        sys.exit(1)


def cmd_code(target):
    import providers
    exe = providers.opencode_bin()
    if not exe:
        die("opencode is not installed: curl -fsSL https://opencode.ai/install | bash")
    cfg = providers.opencode_config()
    model = providers.opencode_pick()
    cmd = [exe] + (["-m", model] if model else []) + ([target] if target else [])
    con.print(f"[mute]opencode · {model or 'its default model'} · {os.path.abspath(target or '.')}[/mute]")
    os.execvpe(exe, cmd, dict(os.environ, OPENCODE_CONFIG=cfg))


# ================================================================== the chat REPL
COMMANDS = {
    "/mode": "how much it may do alone: ask, auto (edits without asking) or plan (changes nothing) · shift+tab",
    "/todo": "the assistant's checklist for this chat · /todo clear",
    "/map": "a map of the code here: files with their classes and functions · /map <part of a path>",
    "/img": "draw: /img a fox in snow --wide --krea -n 2 --enhance (engines: --fast --turbo --krea --sd --dev --hidream)",
    "/remix": "edit a picture (FLUX Kontext keeps the scene): /remix [file|last] make it night",
    "/pc": "this computer: health meters · /pc lock · sleep · shot · vol 40 · bright 60 · mute · play · next",
    "/phone": "WhatsApp and Telegram: status · /phone link (shows the QR here) · /phone unlink",
    "/voice": "talk to AGX: a voice screen here in the terminal · /voice auto (hands free) · /voice status",
    "/see": "ask about a picture: /see shot.png what is wrong here?",
    "/attach": "attach a picture to your next message",
    "/drop": "remove the attached picture",
    "/model": "switch model: auto, code, reason, quick, small, opencode/big-pickle …",
    "/models": "list every model",
    "/system": "set this chat's instructions (empty clears)",
    "/new": "start a new chat (in the open project, if any)",
    "/project": "open or start a project: /project lab-records · /project close",
    "/projects": "your projects, newest first",
    "/routines": "work the assistant does on a schedule",
    "/routine": "/routine add name | every day at 8am | what to do · run · log · on · off · delete",
    "/goal": "set the open project's goal: /goal finish the DSA lab record",
    "/note": "add to the open project's notes (or list them): /note chose pandoc for the PDF",
    "/retry": "ask the last question again",
    "/copy": "copy the last answer (or /copy img for the last picture's path)",
    "/name": "what AGX calls you, here and in the web app: /name Ada · /name --clear",
    "/colour": "the terminal's colour: /colour green · #ff8800 · wall (your wallpaper's)",
    "/save": "save this chat as Markdown: /save [file.md]",
    "/history": "your recent chats, from here and the web app",
    "/load": "reopen a chat from /history: /load 2",
    "/resume": "pick up your last chat where you left off",
    "/artifacts": "code saved from this chat's answers",
    "/run": "run an artifact in the sandbox: /run 1 [input]",
    "/show": "print an artifact: /show 1",
    "/write": "copy an artifact to a file: /write 1 main.py",
    "/tools": "the assistant's tools on or off: /tools off",
    "/autorun": "run code without asking each time: /autorun on",
    "/undo": "take back the assistant's last file change (/undo list shows recent ones)",
    "/rewind": "go back to before one of your messages, files too: /rewind lists them · /rewind 2",
    "/init": "look at the project here and write AGENTS.md, which the assistant follows from then on",
    "/compact": "sum up this chat's older messages to make room (long chats do it by themselves)",
    "/context": "how much goes to the model with your next message",
    "/jobs": "commands running in the background, such as a dev server · /jobs stop 1",
    "/memory": "what AGX remembers about you",
    "/remember": "add to memory: /remember I use Arch and kitty",
    "/forget": "remove a memory: /forget 2",
    "/skills": "skills the assistant can load",
    "/skill": "use a skill in this chat: /skill code-review",
    "/browser": "the assistant's web browser: /browser show (watch it, sign in) · hide · open <url> · shot · close",
    "/rc": "remote control: carry on from your phone (Telegram or the web app) · /rc off",
    "/mcp": "outside tool servers (MCP) the assistant can use: /mcp · /mcp add <name> <command> [args]",
    "/search": "which web search is set up, and how to add one",
    "/gallery": "recent images",
    "/status": "providers, sizes and image engines",
    "/crew": "projects and agents",
    "/ctf": "solve a CTF challenge: paste it after /ctf, with its link and files · /ctf again · /ctf runs",
    "/web": "open the dashboard in the browser",
    "/code": "open the opencode coding agent here",
    "/help": "this list",
    "/exit": "leave (Ctrl+D)",
}
ALIASES = {"/imagine": "/img", "/draw": "/img", "/image": "/img", "/quit": "/exit", "/q": "/exit",
           "/clear": "/new", "/m": "/model", "/h": "/help", "/?": "/help", "/edit": "/remix"}


def next_mode(s):
    order = list(MODES)
    cur = s.get("mode") or "ask"
    return order[(order.index(cur) + 1) % len(order)] if cur in order else "ask"


def mode_line(s):
    m = s.get("mode") or "auto"
    return f"[acc]{m} mode[/acc] [mute]· {MODES[m]} · shift+tab switches[/mute]"


def make_completer(be):
    """Slash commands with what they do, model names after /model, and file
    paths after /see, /attach and /remix."""
    from prompt_toolkit.completion import Completer, Completion, PathCompleter
    from prompt_toolkit.document import Document
    paths = PathCompleter(expanduser=True)
    model_ids = []

    class C(Completer):
        def get_completions(self, doc, ev):
            text = doc.text_before_cursor
            if text.startswith("/") and " " not in text:
                for c, d in sorted(COMMANDS.items(), key=lambda x: not x[0].startswith(text)):
                    if text[1:] in c:                        # the ones that start with it first
                        yield Completion(c, -len(text), display_meta=d)
                try:
                    for name, sk in _store().skills().items():
                        if ("/" + name).startswith(text) and "/" + name not in COMMANDS:
                            yield Completion("/" + name, -len(text), display_meta="skill: " + sk["description"])
                except Exception:
                    pass
                return
            m = re.match(r"^/(model|m)\s+(\S*)$", text)
            if m:
                if not model_ids:
                    try:
                        model_ids.extend(x["id"] for x in be.models() if x["owned_by"] != "agx-images")
                    except Exception:
                        pass
                word = m.group(2)
                for x in ["auto"] + model_ids:
                    if word.lower() in x.lower():
                        yield Completion(x, -len(word))
                return
            m = re.match(r"^/(?:colou?r|theme)\s+(\S*)$", text)
            if m:
                for x in [*agxui.COLOURS, "wall"]:
                    if x.startswith(m.group(1).lower()):
                        yield Completion(x, -len(m.group(1)))
                return
            m = re.match(r"^/(see|attach|remix|edit)\s+(\S*)$", text)
            if m:
                yield from paths.get_completions(Document(m.group(2)), ev)
                return
            m = re.search(r"(?:^|\s)@([\w./~+-]*)$", text)      # @file pulls a file into the message
            if m:
                yield from paths.get_completions(Document(m.group(1)), ev)
    return C()


def make_box(be, s):
    """The bordered input box (agxui.InputBox), or None to fall back."""
    if not (RICH and sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("AGX_SIMPLE"):
        return None
    try:
        def title():
            att = f" · 📎 {os.path.basename(s['attach'])}" if s.get("attach") else ""
            m = s.get("mode") or "auto"
            mode = f" · {m} mode" if m != "ask" else ""
            return f"{s['model']}{att}{' · instructions set' if s.get('system') else ''}{mode}"

        def status():
            n = sum(1 for m in s["log"] if m["role"] == "user")
            return [("class:label", "  agx"), ("class:hint", f"  {n} message{'s' if n != 1 else ''} · "
                                                              f"{'remote ' + be.where if be.remote else 'local'}")]
        os.makedirs(STATE, exist_ok=True)
        return agxui.InputBox(os.path.join(STATE, "agx-history"), make_completer(be), title, status,
                              placeholder="Ask anything · /img to draw · drop a picture to ask about it")
    except Exception as e:                # an old prompt_toolkit: use the plain prompt
        err.print(f"[dim](simple prompt: {e})[/dim]")
        return None


def make_session(be, s):
    """A plain prompt_toolkit prompt with history, completion and a status
    bar, or None to fall back to input()."""
    if not sys.stdin.isatty():
        return None
    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
        from prompt_toolkit.formatted_text import HTML
        from prompt_toolkit.history import FileHistory
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.styles import Style
    except ImportError:
        return None

    kb = KeyBindings()

    @kb.add("escape", "enter")
    def _(e):
        e.current_buffer.insert_text("\n")

    @kb.add("c-j")
    def _(e):
        e.current_buffer.insert_text("\n")

    style = Style.from_dict({
        "bottom-toolbar": "noreverse bg:#0e1219 #8392a6", "bt.acc": THEME["acc"],
        "bt.fg": "#edf1f7", "bt.dim": "#586676", "prompt": THEME["acc"],
        "completion-menu.completion": "bg:#141922 #b9c3d2",
        "completion-menu.completion.current": f"bg:{agxui.PICKED} #ffffff",
        "completion-menu.meta.completion": "bg:#141922 #586676",
        "completion-menu.meta.completion.current": f"bg:{agxui.PICKED} #ffffff",
        "auto-suggestion": "#586676",
    })

    def toolbar():
        att = f"  <bt.fg>📎 {os.path.basename(s['attach'])}</bt.fg>" if s.get("attach") else ""
        sysm = "  <bt.dim>· instructions set</bt.dim>" if s.get("system") else ""
        return HTML(f" <bt.acc>AGX</bt.acc> <bt.fg>{s['model']}</bt.fg>{att}{sysm}"
                    f"   <bt.dim>Enter send · Alt+Enter new line · /img draw · /help</bt.dim>")

    os.makedirs(STATE, exist_ok=True)
    return PromptSession(history=FileHistory(os.path.join(STATE, "agx-history")),
                         auto_suggest=AutoSuggestFromHistory(), completer=make_completer(be),
                         complete_while_typing=True, key_bindings=kb, style=style,
                         bottom_toolbar=toolbar, message=HTML("<prompt>› </prompt>"),
                         enable_history_search=False, mouse_support=False)


def project_names(n=4):
    """The newest projects' names, for the home card."""
    try:
        return [r["name"] for r in _store().list_projects()[:n]]
    except Exception:
        return []


LOAD_N = 30     # how many chats /history lists and /load reaches, newest first


def recent_chats(s, n=LOAD_N):
    """The last chats other than this one, each with the number /load knows it by."""
    try:
        chats = list_chats(LOAD_N)
    except Exception:
        return []
    return [dict(c, n=i) for i, c in enumerate(chats, 1) if c.get("id") != s.get("id")][:n]


def banner(be, s):
    if TUI:
        recent = recent_chats(s)
        TUI.add_card({"model": s["model"], "where": be.where, "cwd": os.getcwd(), "version": VERSION, "name": chosen_name(),
                      "recent": recent, "projects": project_names()},
                     lambda: {"providers": be.ready(), "engines": be.engines(), "phone": phone_brief()})
        return
    if RICH and con.is_terminal:
        recent = recent_chats(s)
        info = {"model": s["model"], "where": be.where, "cwd": os.getcwd(), "version": VERSION, "name": chosen_name(), "recent": recent,
                "projects": project_names()}

        def fetch():
            return {"providers": be.ready(), "engines": be.engines(), "phone": phone_brief()}
        agxui.splash(con, info, fetch)
        if info.get("error"):
            con.print(f"  [bad]{info['error']}[/bad]")
        con.print()
        return
    con.print()
    con.print(wordmark())
    try:
        ready = be.ready()
    except Exception as e:
        ready = []
        con.print(f"  [bad]{e}[/bad]")
    names = {"nvidia": "NVIDIA", "opencode": "OpenCode", "openrouter": "OpenRouter", "ollama": "Ollama",
             "ovh": "OVH", "kilo": "Kilo", "huggingface": "Hugging Face", "github": "GitHub", "gemini": "Gemini",
             "groq": "Groq", "cerebras": "Cerebras", "mistral": "Mistral", "zai": "Z.ai",
             "chatanywhere": "ChatAnywhere"}
    con.print(f"  [mute]chat · images · vision · crew   on {be.where}[/mute]")
    if ready:
        con.print("  [dim]models from[/dim] [fg2]" + " · ".join(names.get(p, p) for p in ready) + "[/fg2]")
    con.print("  [dim]/img to draw · /see a picture · /model to switch · /help · Ctrl+D to leave[/dim]\n")


def ask(be, s, text, attach=None, skill=None):
    s["log"].append({"role": "user", "content": text, "kind": "text",
                     "image": attach, "at": time.strftime("%H:%M"), "t": time.time(), **({"ran": s.pop("ran")} if s.get("ran") else {})})
    try:
        msgs = messages_for(s, attach)
    except (OSError, RuntimeError) as e:
        con.print(f"[bad]{e}[/bad]")
        s["log"].pop()
        return
    if skill:                                   # /plan, /research ... for this message
        body = _store().skills().get(skill, {}).get("body", "")
        msgs.insert(0, {"role": "system", "content": f"Follow the '{skill}' skill for this request:\n{body}"})
    files = mentions(text, work_root(s)) if not be.remote else []
    if files and isinstance(msgs[-1].get("content"), str):
        msgs[-1]["content"] += "".join(f"\n\n<file path=\"{p}\">\n{body}\n</file>" for p, body in files)
        con.print("[dim]  ⎿  with " + ", ".join(f"@{p}" for p, _ in files) + "[/dim]")
    info, ctx = {}, agent_ctx(s)
    if TUI:
        ctx["inbox"] = lambda mine=s["log"][-1]: heard_meanwhile(s, mine)
    gen = (be.agent(msgs, approver(s), os.getcwd(), project=s.get("project"), mode=s.get("mode"), ctx=ctx)
           if uses_tools(be, s) else be.chat(msgs, s["model"]))
    rc = RC.get("client")
    if rc:                                      # remote control: the phone sees it happen
        import rc as rcmod
        rc.push(type="user", text=text, **{"from": s.pop("rc_from", "terminal")})
        gen = rcmod.tee(gen, rc)
    reply, model, error = stream_reply(gen, info=info)
    if ctx.get("todo") != (s.get("todo") or []):
        s["todo"] = ctx["todo"]
    s["log"].append({"role": "assistant", "content": reply or error, "kind": "text", "model": model,
                     "err": bool(error and not reply), "tools": info.get("tools") or None})
    save_chat(s)
    if reply and not be.remote:
        note_artifacts(s, reply)
        _store().brief_soon(s["id"])
    if reply and not error and s.get("mode") == "plan" and re.search(r"^\s*(\*\*)?\d+[.)]", reply, re.M) and (TUI or sys.stdin.isatty()):
        if (tui_confirm("Carry out this plan?", keys="yn") if TUI else input("  Carry out this plan? [y/N] ").strip().lower()[:1]) == "y":
            s["mode"] = "auto"
            if TUI:
                TUI.add_user(CARRY_OUT)
            ask(be, s, CARRY_OUT)


CARRY_OUT = "Carry out the plan."


def heard_meanwhile(s, entry):
    """What was typed while the assistant works: it hears it at its next step. A /command waits until it is done."""
    out = []
    while TUI and TUI.queue and TUI.queue[0].strip()[:1] not in ("/", "!"):
        line = TUI.queue.pop(0)
        entry.setdefault("also", []).append(line)
        out.append(line + "".join(f"\n\n<file path=\"{p}\">\n{body}\n</file>" for p, body in mentions(line, work_root(s))))
    return out


INIT = ("Get to know this project and write AGENTS.md for the coding assistants that will work in it. Look at the README, the build and "
        "test setup, the folders and a few of the main source files first. Keep it under 60 lines, facts only and nothing a look at the "
        "folder shows by itself: what the project is in a sentence, the exact commands to run, test (also a single test) and check it, how "
        "the parts fit together, and the rules the code follows that are easy to break. Try the commands you name. If there is an "
        "AGENTS.md already, improve it and keep what its author wrote. AGENTS.md is the only file you may write or change: a bug or a "
        "failing test you come across stays as it is, and you name it in your report.")


def cmd_rewind(s, arg):
    """Back to before one of your messages: the chat, and the files the assistant changed since."""
    A = _store()
    mine = [i for i, m in enumerate(s["log"]) if m["role"] == "user" and m.get("kind", "text") == "text"][-9:][::-1]
    if not mine:
        con.print("[mute]nothing to go back to yet[/mute]")
        return
    if not arg.isdigit() or not 1 <= int(arg) <= len(mine):
        for n, i in enumerate(mine, 1):
            m = s["log"][i]
            files = len(A.changed_since(s["id"], m["t"])) if m.get("t") else 0
            con.print(Text.assemble((f"  {n}", "acc"), f"  {' '.join(m['content'].split())[:70]}  ", (f"{files} file{'s' if files != 1 else ''} changed since" if files else "", "dim"))
                      if RICH else f"  {n}  {m['content'][:70]}")
        con.print("[dim]/rewind <number> goes back to before that message: the chat, and the files changed since[/dim]")
        return
    at = mine[int(arg) - 1]
    m = s["log"][at]
    files = A.changed_since(s["id"], m["t"]) if m.get("t") else []
    if files:
        names = ", ".join(os.path.relpath(f, work_root(s)) for f in files[:5]) + (f" and {len(files) - 5} more" if len(files) > 5 else "")
        q = f"Put back {names}?"
        if (tui_confirm(q, keys="yn") if TUI else input(f"  {q} [y/N] ").strip().lower()[:1]) in ("y", "a"):
            A.rewind_files(s["id"], m["t"])
        else:
            files = []
    del s["log"][at:]
    s["todo"] = []
    if s["log"]:
        save_chat(s)
    if TUI:
        TUI.clear()
        TUI.replay(s["log"])
        TUI.fill(m["content"])
    con.print(f"[ok]↶[/ok] back to before “{' '.join(m['content'].split())[:60]}”" + (f" · {len(files)} file{'s' if len(files) != 1 else ''} put back, /undo reverses it" if files else "")
              + "[dim] · what commands changed stays changed[/dim]")


def cmd_compact(s):
    A = _store()
    chat = {"log": s["log"], "brief": (A.get_chat(s["id"]) or {}).get("brief")}
    had = A.brief_of(chat).get("upto", 0)
    if len(A.chat_turns(s["log"])) - had < 5:
        con.print("[mute]this chat is short: nothing to sum up yet[/mute]")
        return
    with spin("summing up this chat", ["Compacting"]):
        b = A.make_brief(chat, keep=2, least=1)
    if b.get("upto", 0) <= had:
        con.print("[warn]no model could sum it up just now, the chat is as it was[/warn]")
        return
    A.save_chat({**(A.get_chat(s["id"]) or {}), "id": s["id"], "log": s["log"], "source": "cli", "brief": b})
    con.print(f"[ok]✓[/ok] {b['upto']} messages summed up in ~{len(b['text']) // 4} tokens [dim]· they stay in the chat, the assistant gets the summary[/dim]")


def cmd_context(be, s):
    """What goes to the model with your next message, estimated at 4 characters a token."""
    A = _store()
    msgs, root = messages_for(s), work_root(s)
    names = [t for t in A.TOOLS if t != "project_note" or s.get("project")]
    own = next((n for n in A.INSTRUCTION_FILES if os.path.isfile(os.path.join(root, n))), "")
    rows = [("instructions", len(A.system_prompt(root, names))), ("tools", len(json.dumps([A.TOOLS[t] for t in names]))),
            ("chat summary", sum(len(m["content"]) for m in msgs if m["role"] == "system")),
            (f"last {sum(m['role'] != 'system' for m in msgs)} messages", sum(len(str(m["content"])) for m in msgs if m["role"] != "system"))]
    total, room = sum(n for _, n in rows), A.CONTEXT_CHARS
    for name, n in rows:
        if n:
            con.print(f"  {name:18} ~{n // 4:>6,} tokens".replace(",", " "))
    con.print(f"  [acc]{'together':18} ~{total // 4:>6,}[/acc] of {room // 4:,} [dim]· older steps are summed up by themselves{' · with ' + own if own else ''}[/dim]".replace(",", " "))


def cmd_jobs(s, arg):
    import jobs
    word, _, n = arg.partition(" ")
    if word == "stop" and n.strip():
        got = jobs.stop(n.strip())
        con.print(f"[warn]{got['error']}[/warn]" if got.get("error") else f"[ok]✓[/ok] stopped {got['command'][:70]}")
        return
    rows = jobs.running()
    for j in rows:
        con.print(f"  [acc]{j['id']}[/acc]  {j['command'][:70]}  [dim]{j['seconds']} s[/dim]")
    con.print("[dim]/jobs stop <number> ends one[/dim]" if rows else "[mute]nothing runs in the background[/mute]")


def fullscreen_ok():
    return (RICH and sys.stdin.isatty() and sys.stdout.isatty() and not os.environ.get("AGX_INLINE")
            and not os.environ.get("AGX_SIMPLE") and os.environ.get("TERM", "") != "dumb")


def repl(be, s, inline=False):
    if not inline and fullscreen_ok():
        try:
            import agxtui
        except ImportError as e:              # an old prompt_toolkit: the inline prompt still works
            err.print(f"[dim](inline mode: {e})[/dim]")
        else:
            try:
                agxtui.run(sys.modules[__name__], be, s)
            finally:
                if RC.get("client"):
                    RC["client"].close()
                    RC["client"] = None
            n = sum(1 for m in s["log"] if m["role"] == "user")
            if n:
                con.print(f"[dim]  {s.get('title') or 'chat'} · {n} message{'s' if n != 1 else ''} · "
                          f"agx -c picks it back up[/dim]")
            return
    box = make_box(be, s)
    session = None if box else make_session(be, s)
    banner(be, s)
    if s.get("project"):
        rec = _store().get_project(s["project"])
        if rec:
            con.print(project_card(rec, s.get("resumed")))
    if s["log"]:
        con.print(f"[mute]carrying on: {s.get('title', '')} ({sum(m['role'] == 'user' for m in s['log'])} messages)[/mute]\n")
    while True:
        try:
            if box:
                line = box.ask()
                if line is None:
                    raise EOFError
            else:
                line = session.prompt() if session else input("› ")
        except KeyboardInterrupt:
            continue
        except EOFError:
            con.print("[dim]  see you · agx -c picks this chat back up[/dim]")
            return
        if process(be, s, line, echo=bool(box)) == "exit":
            return


def process(be, s, line, echo=True):
    """One message or command from the input box. Returns "exit" to leave."""
    line = line.strip()
    if not line:
        return None
    att = s.get("attach") if not line.startswith("/") else None
    if TUI:
        TUI.add_user(line, att)
    elif echo:
        agxui.you(con, line, att)
    if line.startswith("!"):
        return shell_line(s, line[1:])
    if line.startswith("/") and not as_image_path(line):
        return handle(be, s, line)
    # A picture dragged into the terminal arrives as its path.
    first, _, rest = line.partition(" ")
    pic = as_image_path(first) or as_image_path(line)
    if pic:
        s["attach"] = pic
        line = rest.strip() if pic == as_image_path(first) else ""
        if TUI:
            TUI.add_picture(pic, 28)
        if not line:
            con.print(f"[mute]📎 attached {os.path.basename(pic)} - ask about it[/mute]")
            return None
    attach, s["attach"] = s.get("attach"), None
    ask(be, s, line, attach)
    return None


def artifact_cmd(s, cmd, arg):
    A = _store()
    arts = A.artifacts(s["id"])
    if cmd == "/artifacts" or not arts:
        if not arts:
            con.print("[mute]no artifacts in this chat yet: code blocks in answers are saved here[/mute]")
        for a in arts:
            con.print(f"  [acc]#{a['n']}[/acc] {a['language']:10} [dim]{a['path']}[/dim]"
                      + ("  [ok]runnable[/ok]" if a["runnable"] else ""))
        return
    words = arg.split(" ", 2) if cmd == "/write" else arg.split(" ", 1)
    if not words or not words[0].lstrip("#").isdigit():
        con.print(f"[warn]{cmd} <number>[/warn]  [dim]/artifacts lists them[/dim]")
        return
    a = next((x for x in arts if x["n"] == int(words[0].lstrip("#"))), None)
    if not a:
        con.print("[warn]no artifact with that number[/warn]")
        return
    code = open(a["path"], encoding="utf-8").read()
    if cmd == "/show":
        if RICH:
            from rich.syntax import Syntax
            con.print(Syntax(code, a["language"], theme="monokai", line_numbers=True, word_wrap=True))
        else:
            print(code)
    elif cmd == "/write":
        if len(words) < 2:
            con.print("[warn]/write <number> <file>[/warn]")
            return
        dest = os.path.abspath(os.path.expanduser(words[1]))
        if os.path.exists(dest) and input(f"  {dest} exists. Overwrite? [y/N] ").strip().lower() != "y":
            return
        shutil.copy(a["path"], dest)
        con.print(f"[mute]wrote[/mute] {dest}")
    else:
        if not a["runnable"]:
            con.print(f"[warn]{a['language']} cannot run here (python, javascript, bash, c, cpp, java, go, rust can)[/warn]")
            return
        stdin = words[1] if len(words) > 1 else ""
        with spin(f"#{a['n']} {a['language']}", ["Compiling", "Running"] if RICH else None):
            r = A.run_code(a["language"], code, stdin)
        if r.get("error"):
            con.print(f"[bad]{r['error']}[/bad]")
        else:
            show_run(r)
            con.print(Text(f"  ⎿  {r['stage']} · exit {r['exit']} · {r['seconds']} s · sandboxed", style="dim"))


def handle(be, s, line):
    cmd, _, arg = line.partition(" ")
    cmd = ALIASES.get(cmd.lower(), cmd.lower())
    arg = arg.strip()
    if cmd == "/exit":
        return "exit"
    if cmd == "/help":
        t = Table(box=None, show_header=False, pad_edge=False) if RICH else None
        for c, d in COMMANDS.items():
            if t is not None:
                t.add_row(Text(c, style="acc"), Text(d, style="mute"))
            else:
                print(f"{c:10} {d}")
        try:
            for name, sk in _store().skills().items():
                if t is not None:
                    t.add_row(Text("/" + name, style="acc"), Text("skill: " + sk["description"], style="mute"))
        except Exception:
            pass
        if t is not None:
            con.print(t)
        con.print("[dim]Drop a picture into the terminal to attach it. Alt+Enter adds a line, !command runs a shell command, ? lists the keys.[/dim]\n")
    elif cmd == "/img":
        prompt, opt = parse_img(arg.split())
        if not prompt:
            con.print("[warn]describe the picture: /img a lighthouse at dawn --wide[/warn]")
            return
        s["log"].append({"role": "user", "content": f"/img {arg}", "kind": "image"})
        for meta in draw(be, prompt, opt):
            s["last_image"] = meta["path"]
            s["log"].append({"role": "assistant", "kind": "image", "content": prompt,
                             "image": meta["path"], "model": meta.get("model", "")})
        save_chat(s)
    elif cmd == "/remix":
        words = arg.split()
        src = None
        if words and (as_image_path(words[0]) or words[0] == "last"):
            src = s.get("last_image") if words[0] == "last" else as_image_path(words[0])
            words = words[1:]
        src = src or s.get("attach") or s.get("last_image")
        if not src:
            con.print("[warn]nothing to remix: /remix pic.jpg make it night (or draw one with /img first)[/warn]")
            return
        with spin(f"remixing {os.path.basename(src)}", ["Looking closely", "Describing it", "Redrawing"] if RICH else None):
            try:
                meta = be.remix(src, " ".join(words))
            except (RuntimeError, OSError) as e:
                con.print(f"[bad]● could not remix it:[/bad] {e}\n")
                return
        show_image(meta["path"])
        con.print(f"  [mute]{caption(meta)} · described by {meta.get('described_by', 'a vision model')}[/mute]"
                  f"\n  [dim]{meta['path']}[/dim]\n")
        s["last_image"], s["attach"] = meta["path"], None
    elif cmd in ("/see", "/attach"):
        words = arg.split(" ", 1)
        pic = as_image_path(words[0]) if words and words[0] else None
        if not pic:
            con.print("[warn]give a picture: /see ~/Pictures/shot.png what is this?[/warn]")
            return
        if cmd == "/attach" or len(words) == 1:
            s["attach"] = pic
            show_image(pic, cols=28)
            con.print(f"[mute]📎 attached {os.path.basename(pic)} - your next message is about it[/mute]\n")
        else:
            show_image(pic, cols=28)
            ask(be, s, words[1], pic)
    elif cmd == "/drop":
        s["attach"] = None
        con.print("[mute]picture removed[/mute]")
    elif cmd == "/model":
        if not arg:
            con.print(f"[mute]model now:[/mute] [acc]{s['model']}[/acc]   [dim]/model code · /model opencode/big-pickle · /models[/dim]")
            return
        try:
            be.check(arg)
        except Exception as e:
            con.print(f"[bad]{e}[/bad]")
            return
        s["model"] = arg
        con.print(f"[mute]model →[/mute] [acc]{arg}[/acc]")
    elif cmd == "/models":
        cmd_models(be, arg)
    elif cmd == "/system":
        s["system"] = arg
        con.print("[mute]instructions " + ("set" if arg else "cleared") + "[/mute]")
    elif cmd == "/new":
        keep = {k: s[k] for k in ("tools", "autorun", "autowrite") if k in s}
        fresh = new_chat(s.get("model") or "auto", s.get("project"))
        s.clear()
        s.update(fresh | keep)
        if TUI:
            TUI.clear()
        elif RICH and con.is_terminal:
            con.clear()
        banner(be, s)
    elif cmd == "/retry":
        while s["log"] and s["log"][-1]["role"] == "assistant":
            s["log"].pop()
        last = s["log"].pop() if s["log"] and s["log"][-1]["role"] == "user" else None
        if not last or last.get("kind") != "text":
            con.print("[warn]nothing to retry[/warn]")
            return
        ask(be, s, last["content"], last.get("image"))
    elif cmd == "/copy":
        if arg.startswith("img"):
            text = s.get("last_image") or ""
        else:
            text = next((m.get("copy") or m["content"] for m in reversed(s["log"])
                         if m["role"] == "assistant" and m.get("kind") == "text" and not m.get("err")), "")
        if text and copy_text(text):
            con.print("[mute]copied[/mute]")
        else:
            con.print("[warn]nothing to copy, or no clipboard tool (wl-copy)[/warn]")
    elif cmd == "/save":
        path = os.path.expanduser(arg or f"agx-chat-{s['id']}.md")
        with open(path, "w", encoding="utf-8") as f:
            for m in s["log"]:
                who = "You" if m["role"] == "user" else f"AGX ({m.get('model') or 'image'})"
                body = m.get("content") or ""
                if m.get("kind") == "image" and m["role"] == "assistant":
                    body = f"![{body}]({m.get('image')})"
                f.write(f"### {who}\n\n{body}\n\n")
        con.print(f"[mute]saved[/mute] {os.path.abspath(path)}")
    elif cmd == "/history":
        chats = _store().list_chats(LOAD_N, project=s.get("project")) if s.get("project") else list_chats(LOAD_N)
        if not chats:
            con.print("[mute]no saved chats yet[/mute]")
            return
        if RICH:                                  # grouped by day as in the web app, numbered for /load
            con.print(agxui.chat_list([dict(c, n=i) for i, c in enumerate(chats, 1)], hint=False))
        else:
            for i, c in enumerate(chats, 1):
                con.print(f"  {i:>2}  {(c.get('title') or '')[:64]}  {c.get('source') or 'web'}")
        con.print("[dim]/load <number> reopens one · chats from the web app and your phone are here too[/dim]")
    elif cmd in ("/load", "/resume"):
        chats = _store().list_chats(LOAD_N, project=s.get("project")) if s.get("project") else list_chats(LOAD_N)
        if cmd == "/resume":                     # the newest chat that is not this one
            other = [i for i, c in enumerate(chats, 1) if c.get("id") != s.get("id")]
            if not other:
                con.print("[mute]no earlier chat to pick up yet[/mute]")
                return
            arg = str(other[0])
        if not arg.isdigit() or not 1 <= int(arg) <= len(chats):
            con.print("[warn]/load <number from /history>[/warn]")
            return
        c = _store().get_chat(chats[int(arg) - 1]["id"]) or {}
        s.clear()
        s.update(new_chat())
        s.update({k: c[k] for k in ("id", "title", "model", "system", "log", "todo") if k in c})
        s["model"] = s.get("model") or "auto"
        s["attach"], s["project"] = None, c.get("project")
        if TUI:
            TUI.replay(s["log"])
            con.print(f"[mute]reopened: {c.get('title', '')}[/mute]")
            return
        for m in s["log"][-6:]:
            if m["role"] == "user":
                con.print(f"[you]› {m.get('content', '')}[/you]")
            elif m.get("kind") == "image" and m.get("image") and os.path.exists(m["image"]):
                show_image(m["image"], cols=28)
            else:
                con.print(Markdown(m.get("content") or "", code_theme="monokai") if RICH else m.get("content"))
        con.print(f"\n[mute]reopened: {c.get('title', '')}[/mute]\n")
    elif cmd == "/project":
        A = _store()
        if not arg:
            rec = A.get_project(s["project"]) if s.get("project") else None
            if rec:
                con.print(project_card(rec))
            else:
                con.print("[mute]no project open · /project <name> opens or starts one · /projects lists them[/mute]")
            return
        word, _, rest = arg.partition(" ")
        if word in ("close", "leave", "off"):
            if s.get("project"):
                con.print(f"[mute]left the project · its notes and files are kept[/mute]")
            s["project"] = None
            return
        if word == "delete" and rest.strip():
            rec = A.get_project(rest.strip())
            if not rec:
                con.print("[warn]no such project[/warn]")
            elif input(f"  Delete the project {rec['name']} with its notes and files? [y/N] ").strip().lower() == "y":
                A.delete_project(rec["slug"])
                if s.get("project") == rec["slug"]:
                    s["project"] = None
                con.print(f"[mute]deleted {rec['name']}[/mute]")
            return
        name, _, goal = arg.partition(":")               # /project lab-records: finish the DSA record
        open_project(be, s, name.strip(), goal.strip())
    elif cmd == "/rewind":
        cmd_rewind(s, arg)
    elif cmd == "/compact":
        cmd_compact(s)
    elif cmd == "/context":
        cmd_context(be, s)
    elif cmd == "/jobs":
        cmd_jobs(s, arg)
    elif cmd == "/init":
        ask(be, s, INIT + (f"\nThe user adds: {arg}" if arg else ""))
    elif cmd == "/undo":
        A = _store()
        if arg == "list":
            hist = A.undo_history(10)
            if not hist:
                con.print("[mute]nothing to undo[/mute]")
            for i, e in enumerate(hist, 1):
                when = time.strftime("%H:%M:%S", time.localtime(e["at"]))
                con.print(f"  [acc]{i:>2}[/acc]  {e['path'].replace(os.path.expanduser('~'), '~', 1)}  "
                          f"[dim]{when} · {'changed' if e['existed'] else 'created'}[/dim]")
            return
        done = A.undo_last()
        if not done:
            con.print("[mute]nothing to undo[/mute]")
        else:
            where = done["path"].replace(os.path.expanduser("~"), "~", 1)
            con.print(f"[ok]↶[/ok] {'restored' if done.get('restored') else 'removed (it was new)'} {where}")
    elif cmd in ("/routines", "/routine"):
        if cmd == "/routines" or not arg:
            routine_cmd(be, s, ["list"])
            return
        word, _, rest = arg.partition(" ")
        if word.lower() == "add":
            parts = [p.strip() for p in rest.split("|")]
            if len(parts) < 3:
                con.print("[warn]/routine add <name> | <when> | <what to do>   e.g. "
                          "/routine add news | every day at 8am | five bullets of today's tech news[/warn]")
                return
            routine_cmd(be, s, ["add", parts[0], parts[1], " | ".join(parts[2:])])
        else:
            routine_cmd(be, s, [word] + rest.split())
    elif cmd == "/name":
        cmd_name(arg.split())
    elif cmd in ("/colour", "/color", "/theme"):
        cmd_colour(arg)
    elif cmd == "/mode":
        want = arg.strip().lower()
        if want and want not in MODES:
            con.print("[warn]/mode ask | auto | plan[/warn]")
            return
        s["mode"] = want or next_mode(s)
        con.print(mode_line(s))
    elif cmd == "/todo":
        if arg.strip().lower() in ("clear", "reset", "done"):
            s["todo"] = []
            con.print("[mute]checklist cleared[/mute]")
            return
        panel = todo_panel(s.get("todo") or [])
        con.print(panel if panel is not None else
                  "[mute]no checklist yet · the assistant keeps one for tasks with several steps[/mute]")
    elif cmd == "/map":
        try:
            import repomap
        except ImportError:
            con.print("[warn]repo maps need repomap.py next to agx[/warn]")
            return
        got = repomap.repo_map(work_root(s), focus=arg.strip() or None)
        con.print(Text(got["map"] or "no source files here", style="fg2"))
        con.print(f"[dim]{got['files']} files · the assistant gets this with its repo_map tool[/dim]")
    elif cmd == "/projects":
        recs = _store().list_projects()
        if not recs:
            con.print("[mute]no projects yet · /project <name> starts one; its goal, notes, files and chats "
                      "stay together for next time[/mute]")
            return
        if not RICH:
            for r in recs:
                mark = "◆" if r["slug"] == s.get("project") else "·"
                goal = r.get("goal") or "no goal yet"
                n_notes = len(_store().project_notes(r["slug"]))
                files = _store().list_files(".", r["files"]).get("files", []) if r.get("files") else []
                ago = _ago(r.get("updated"))
                print(f"  {mark} {r['name']}  {goal}  {n_notes} note{'s' if n_notes != 1 else ''} · "
                      f"{len(files)} file{'s' if len(files) != 1 else ''}  {ago}")
            print("/project <name> opens one · its goal, notes and files carry over")
            return
        g = Table.grid(padding=(0, 2), expand=True)
        g.add_column(no_wrap=True)
        g.add_column(style=f"bold {THEME['fg']}", no_wrap=True)
        g.add_column(style="fg2", ratio=1, no_wrap=True, overflow="ellipsis")
        g.add_column(style="dim", no_wrap=True)
        g.add_column(style="dim", justify="right", no_wrap=True)
        for r in recs:
            mark = Text("◆", style="acc") if r["slug"] == s.get("project") else Text("·", style="dim")
            goal = Text(r.get("goal") or "no goal yet", style="fg2" if r.get("goal") else "dim")
            n_notes = len(_store().project_notes(r["slug"]))
            files = _store().list_files(".", r["files"]).get("files", []) if r.get("files") else []
            counts = f"{n_notes} note{'s' if n_notes != 1 else ''} · {len(files)} file{'s' if len(files) != 1 else ''}"
            ago = agxui._ago(r.get("updated"))
            g.add_row(mark, r["name"], goal, counts, ago)
        con.print(g)
        con.print("[dim]/project <name> opens one · its goal, notes and files carry over[/dim]")
    elif cmd in ("/goal", "/note"):
        A = _store()
        rec = A.get_project(s["project"]) if s.get("project") else None
        if not rec:
            con.print("[warn]open a project first: /project <name>[/warn]")
            return
        if cmd == "/goal":
            if arg:
                A.set_project_goal(rec["slug"], arg)
                con.print(f"[mute]goal set for {rec['name']}[/mute]")
            else:
                con.print(f"[mute]goal:[/mute] {rec.get('goal') or 'not set yet'}")
        elif arg:
            A.add_project_note(rec["slug"], arg)
            con.print("[mute]noted[/mute]")
        else:
            notes = A.project_notes(rec["slug"])
            for i, n in enumerate(notes[-20:], max(1, len(notes) - 19)):
                con.print(f"  [acc]{i:>2}[/acc]  {n}")
            if not notes:
                con.print("[mute]no notes yet · /note … or the assistant adds them as you work[/mute]")
    elif cmd in ("/artifacts", "/run", "/show", "/write"):
        artifact_cmd(s, cmd, arg)
    elif cmd == "/tools":
        s["tools"] = arg.lower() not in ("off", "no", "0")
        con.print(f"[mute]tools {'on: search, files, code, memory, skills' if s['tools'] else 'off: plain chat'}[/mute]")
    elif cmd == "/autorun":
        s["autorun"] = arg.lower() in ("on", "yes", "1")
        con.print(f"[mute]{'code runs without asking (still sandboxed)' if s['autorun'] else 'agx asks before running code'}[/mute]")
    elif cmd in ("/memory", "/remember", "/forget"):
        A = _store()
        if cmd == "/remember" and arg:
            A.remember(arg)
        elif cmd == "/forget" and arg.isdigit():
            if not A.forget(int(arg)):
                con.print("[warn]no memory with that number[/warn]")
        items = A.memory()
        if not items:
            con.print("[mute]no memories yet. Tell the assistant something to remember, or /remember it.[/mute]")
        for i, m in enumerate(items, 1):
            con.print(f"  [acc]{i:>2}[/acc]  {m}")
    elif cmd in ("/skills", "/skill"):
        A = _store()
        sk = A.skills()
        if cmd == "/skill" and arg:
            if arg not in sk:
                con.print(f"[warn]no skill {arg!r}[/warn]")
                return
            s["system"] = (s.get("system", "") + f"\n\nFollow the '{arg}' skill:\n" + sk[arg]["body"]).strip()
            con.print(f"[mute]using the {arg} skill in this chat[/mute]")
            return
        for k, v in sk.items():
            con.print(f"  [acc]{k:16}[/acc] [mute]{v['description']}[/mute]")
        con.print("[dim]  /skill <name> to use one; add your own in ~/.agx/skills/<name>/SKILL.md[/dim]")
    elif cmd == "/search":
        if arg in ("setup", "status"):
            cmd_search_setup(arg)
            return
        A = _store()
        con.print(f"  [mute]web search now uses[/mute] [acc]{A.search_backend()}[/acc]")
        if A.search_backend() == "Wikipedia":
            con.print("  [warn]only Wikipedia so far:[/warn] [acc]/search setup[/acc] [dim]starts your own search "
                      "engine (SearXNG in Podman or Docker, no key)[/dim]")
        con.print("  [dim]or a free key: agx key tavily <key> · agx key brave <key> · agx key searxng <url>[/dim]")
    elif cmd == "/browser":
        cmd_browser(arg.split())
    elif cmd == "/rc":
        cmd_rc(be, s, arg)
    elif cmd == "/mcp":
        cmd_mcp(arg.split())
    elif cmd == "/gallery":
        cmd_gallery(be, int(arg) if arg.isdigit() else 6)
    elif cmd == "/status":
        cmd_status(be)
    elif cmd in ("/pc", "/computer", "/sys"):
        cmd_pc(arg.split())
    elif cmd == "/phone":
        cmd_phone(arg.split())
    elif cmd == "/voice":
        if TUI is not None and not arg.strip():          # in the full-screen agx: the voice screen with the sphere
            TUI.voice_start()
            con.print("[mute]voice on: talk, space stops AGX, m mutes, esc leaves voice[/mute]")
        else:
            cmd_voice(arg.split())
    elif cmd == "/ctf":
        try:
            ctf_paste(be, s, arg)
        except ValueError:                        # only a command such as "again" is read as a shell line
            con.print("[warn]a quote is not closed[/warn]")
    elif cmd == "/crew":
        cmd_crew()
    elif cmd == "/web":
        from agx_env.platforms.desktop import open_url
        open_url(DASH)
        con.print(f"[mute]opening {DASH}[/mute]")
    elif cmd == "/code":
        import providers
        exe = providers.opencode_bin()
        if not exe:
            con.print("[bad]opencode is not installed[/bad]")
            return
        model = providers.opencode_pick()
        run = lambda: subprocess.call([exe] + (["-m", model] if model else []),
                                      env=dict(os.environ, OPENCODE_CONFIG=providers.opencode_config()))
        if TUI:
            TUI.external(run)
            return
        run()
        banner(be, s)
    else:
        sk = _store().skills()
        if cmd[1:] in sk:
            if not arg:
                con.print(f"[mute]{cmd} {sk[cmd[1:]]['description'][0].lower()}{sk[cmd[1:]]['description'][1:]}[/mute]"
                          f"  [dim]usage: {cmd} <what you want>[/dim]")
                return
            ask(be, s, arg, skill=cmd[1:])
            return
        import difflib
        near = difflib.get_close_matches(cmd, list(COMMANDS) + list(ALIASES), n=2, cutoff=0.6)
        con.print(f"[warn]unknown command {cmd}[/warn] [dim]- " +
                  (f"did you mean {' or '.join(near)}?" if near else "/help lists them") + "[/dim]")


def cmd_mcp(words):
    """agx mcp [list] | catalog | install <preset> | add <name> <command> [args] | remove <name>"""
    import mcpclient as M
    act = words[0].lower() if words else "list"
    try:
        if act == "catalog":
            for item in M.catalog(words[1] if len(words) > 1 else None):
                mark = "[ok]installed[/ok]" if item["installed"] else ("[acc]ready[/acc]" if item["runtime_ready"] else f"[warn]needs {item['command']}[/warn]")
                con.print(f"  [acc]{item['id']:20}[/acc] {mark:20} [dim]{item['blurb']}[/dim]")
            return
        if act == "install" and len(words) >= 2:
            spec = M.install_preset(words[1], cwd=words[2] if len(words) > 2 else None)
            con.print(f"  [ok]✓[/ok] installed preset [acc]{words[1]}[/acc] ({spec['command']} {' '.join(map(str, spec.get('args') or []))})")
            return
        if act == "add" and len(words) >= 3:
            with spin("connecting", ["Starting " + words[1], "Asking for its tools"]):
                M.add(words[1], words[2], words[3:])
                tools = M.server(words[1]).tools
            con.print(f"  [ok]✓[/ok] connected [acc]{words[1]}[/acc] · {len(tools)} tool{'s' if len(tools) != 1 else ''}: "
                      + ", ".join(t["name"] for t in tools[:12]) + (" …" if len(tools) > 12 else ""))
            con.print("  [dim]the assistant can use them now; it asks before each call unless the server marks a tool "
                      "read-only[/dim]")
        elif act in ("remove", "rm", "delete") and len(words) == 2:
            con.print("  [mute]removed[/mute]" if M.remove(words[1]) else f"  [warn]no server called {words[1]}[/warn]")
        elif act in ("list", "tools", "ls"):
            servers = M.load()
            if not servers:
                con.print("  [mute]no MCP servers connected yet[/mute]")
                con.print("  [dim]agx mcp add <name> <command> [args]   e.g. agx mcp add fs npx -y "
                          "@modelcontextprotocol/server-filesystem ~/Notes\n  (or paste a Claude Desktop "
                          f"\"mcpServers\" block into {M.CONFIG})[/dim]")
                return
            for name, spec in servers.items():
                try:
                    with spin(name, ["Starting"]):
                        tools = M.server(name).tools
                    con.print(f"  [acc]{name}[/acc] [dim]{spec['command']} {' '.join(map(str, spec.get('args') or []))}"
                              f"{' · trusted' if spec.get('trust') else ''}[/dim]")
                    for t in tools:
                        ro = (t.get("annotations") or {}).get("readOnlyHint")
                        first = (t.get("description") or "").strip().splitlines()[0][:70] if t.get("description") else ""
                        con.print(f"    {t['name']:26} [mute]{first}[/mute]" + ("  [dim]read-only[/dim]" if ro else ""))
                except M.MCPError as e:
                    con.print(f"  [acc]{name}[/acc] [bad]not working: {e}[/bad]")
        else:
            con.print("[warn]agx mcp [list] | add <name> <command> [args] | remove <name>[/warn]")
    except M.MCPError as e:
        con.print(f"[bad]{e}[/bad]")


RC_BLOCKED = ("/exit", "/quit", "/q", "/code", "/web")     # nothing that needs the keyboard here


def cmd_rc(be, s, arg):
    """/rc: carry on from your phone. /rc off ends it."""
    import rc as rcmod
    cur = RC.get("client")
    if arg in ("off", "stop", "end"):
        if cur:
            cur.close()
            RC["client"] = None
            con.print("  [mute]remote control is off[/mute]")
        else:
            con.print("  [mute]remote control was not on[/mute]")
        return
    if cur and not cur.closed.is_set():
        con.print("  [ok]remote control is on[/ok]" + (f" [warn]({cur.error})[/warn]" if cur.error else "")
                  + "  [dim]/rc off ends it[/dim]")
        return
    if not TUI:
        con.print("[warn]remote control needs the full-screen agx (run agx without --inline)[/warn]")
        return
    url = os.environ.get("AGX_URL", "").rstrip("/") or DASH
    tok = os.environ.get("AGX_TOKEN", "") or local_token()
    tui = TUI

    def on_message(text, frm):
        words = text.split()
        if not words or words[0].lower() in RC_BLOCKED:
            return
        s["rc_from"] = frm
        tui.toast("📱 message from your phone", secs=2.5)
        tui.submit(text)

    def on_answer(aid, ans):
        c = RC.get("client")
        if c and aid == getattr(c, "current", None) and tui.ask_state:
            tui.answer(ans if ans in tui.ask_state.get("keys", "yna") else "n")

    def on_stop():
        if tui.busy:
            tui.stop()

    name = s.get("title") or (s.get("project") or "") or os.path.basename(work_root(s)) or "agx"
    client = rcmod.Client(url, tok, name, work_root(s).replace(os.path.expanduser("~"), "~", 1),
                          on_message, on_answer, on_stop)
    try:
        client.start()
    except Exception as e:
        con.print(f"[bad]could not start remote control: {e}[/bad] [dim](is the dashboard running? agx up)[/dim]")
        return
    RC["client"] = client
    con.print("  [ok]✓ remote control is on[/ok] · what happens here shows up on your phone, its questions come "
              "with buttons there, and what you send from the phone is my next message.")
    try:
        import tgbot as tg
        st = tg.load()
        paired = bool(st.get("allowed"))
    except Exception:
        tg, paired = None, False
    if tg and tg.token() and paired:
        con.print("  [mute]Telegram: your bot has it now (send /rc there to switch back and forth)[/mute]")
    else:
        con.print("  [dim]Telegram is not set up yet: agx telegram setup <token>, then agx telegram pair[/dim]")
    con.print(f"  [mute]web: {url}/#/remote[/mute] [dim](from the phone over your tailnet: bash scripts/tailnet.sh link)[/dim]")


def cmd_search_setup(act):
    """agx search setup | status: your own SearXNG, in Podman or Docker."""
    import localsearch as L
    if act == "status":
        st = L.status()
        if st.get("error"):
            con.print(f"  [warn]{st['error']}[/warn]")
            return
        con.print(f"  SearXNG [acc]{st['container']}[/acc] at {st['url']} · "
                  + ("[ok]answering[/ok]" if st["answers"] else "[warn]not answering[/warn]")
                  + (" · in use" if st["in_use"] else " · [dim]not in use: agx search setup[/dim]"))
        return
    try:
        with spin("search engine", ["Setting up", "Starting SearXNG", "Waiting for it"]):
            url = L.setup(say=lambda m: con.print(f"  [dim]{m}[/dim]"))
    except L.SearchSetupError as e:
        con.print(f"[bad]{e}[/bad]")
        return
    con.print(f"  [ok]✓[/ok] web search now uses your own SearXNG at [acc]{url}[/acc] (Google, Bing, DuckDuckGo, "
              "Brave and more, no key). [dim]Restart the dashboard to use it there too: agx restart[/dim]")


def cmd_browser(words):
    """agx browser [status] | show | hide | open <url> | shot [--full] | close"""
    try:
        import browser as B
    except ImportError as e:
        con.print(f"[bad]the browser is not available: {e}[/bad]")
        return
    act = words[0].lower() if words else "status"
    why = B.available()
    if why and act != "status":
        con.print(f"[bad]{why}[/bad]")
        return
    try:
        if act == "hide" and not TUI:            # a hidden browser lives as long as the agx using it: this one ends now
            B.close()
            con.print("  [mute]closed the window; your sign-ins are kept, and the assistant opens it out of sight "
                      "next time it needs it[/mute]")
            return
        if act in ("show", "hide"):
            with spin("browser", ["Opening" if act == "show" else "Hiding"]):
                st = B.show(act == "show")
            if act == "show":
                con.print("  [ok]✓[/ok] the browser is on your screen. Sign in to the sites you want AGX to use; the "
                          "sign-ins are kept in ~/.agx/browser. [dim]/browser hide when you are done.[/dim]")
            else:
                con.print("  [mute]the browser works out of sight again[/mute]")
            for t in st.get("tabs") or []:
                con.print(f"  [dim]{t['tab']}.[/dim] {t['title'] or t['url']}")
        elif act == "open" and len(words) > 1:
            with spin("browser", ["Opening"]):
                r = B.act("open", url=words[1])
            if r.get("error"):
                con.print(f"[bad]{r['error']}[/bad]")
            else:
                con.print(f"  [acc]{r['title'] or r['url']}[/acc] [dim]{r['url']}[/dim]")
                con.print(Text(r["text"][:600], style="mute"))
        elif act in ("shot", "screenshot"):
            with spin("browser", ["Looking"]):
                r = B.act("screenshot", full="--full" in words)
            if r.get("error"):
                con.print(f"[bad]{r['error']}[/bad]")
            else:
                show_image(r["screenshot"])
                con.print(f"  [dim]{r['title']} · {r['screenshot']}[/dim]")
        elif act == "close":
            con.print("  [mute]closed the browser[/mute]" if B.close() else "  [mute]it was not running[/mute]")
        else:
            st = B.status()
            if st["available"] != "yes":
                con.print(f"  [warn]{st['available']}[/warn]")
                return
            state = "on your screen" if st["shown"] else "running out of sight" if st["running"] else "not running"
            con.print(f"  browser [acc]{state}[/acc] [dim]· profile {st['profile']}[/dim]")
            for t in st.get("tabs") or []:
                con.print(f"  [dim]{t['tab']}.[/dim] {'› ' if t['current'] else '  '}{t['title'] or t['url']}")
            con.print("  [dim]/browser show to watch it or sign in · /browser open <url> · /browser shot · "
                      "/browser close[/dim]")
    except B.BrowserError as e:
        con.print(f"[bad]{e}[/bad]")


# ================================================================== entry
def cmd_telegram(words):
    """agx telegram setup <token> | pair | status | unpair [chat] | run"""
    import tgbot as tg
    act = words[0] if words else "status"
    if act == "setup":
        if len(words) < 2:
            die("agx telegram setup <token from @BotFather>")
        try:
            me = tg.call("getMe", tok=words[1].strip(), timeout=15)
        except tg.TelegramError as e:
            die(f"Telegram did not accept that token: {e}")
        con.print(_store().save_setting("telegram", words[1].strip()))
        tg.set_profile(tok=words[1].strip())         # its menu of commands and its description
        con.print(f"[ok]✓[/ok] bot [acc]@{me.get('username')}[/acc] · now [acc]agx telegram pair[/acc] and send the "
                  "code to it. The dashboard service answers it (agx restart restarts it).")
    elif act == "commands":
        if len(words) > 1 and words[1].lower() in ("on", "off"):
            tg.set_commands(words[1].lower() == "on")
        if tg.commands_on():
            con.print("  [ok]commands from the phone are on[/ok]: the assistant may run commands on this computer "
                      "from Telegram, in your home folder, and each one waits for your tap (Yes / Always / No). "
                      "[dim]agx telegram commands off[/dim]")
        else:
            con.print("  [mute]commands from the phone are off[/mute] [dim]· agx telegram commands on[/dim]")
    elif act == "pair":
        if not tg.token():
            die("set the bot up first: agx telegram setup <token>")
        code = tg.new_code()
        con.print(f"Send this to your bot within {tg.PAIR_MINUTES} minutes:  [acc]{code}[/acc]")
        if not dashboard_up():
            con.print("[warn]the dashboard service is not running, so nothing will answer: agx up "
                      "(or agx telegram run)[/warn]")
    elif act == "status":
        st = tg.status()
        if not st["token"]:
            con.print("[mute]not set up · make a bot with @BotFather, then agx telegram setup <token>[/mute]")
            return
        con.print(f"bot [acc]{st.get('bot', '?')}[/acc]" + (f"  [bad]{st['error']}[/bad]" if st.get("error") else ""))
        for p in st["paired"]:
            con.print(f"  [ok]●[/ok] {p.get('name')}  [dim]chat {p['chat']} · since "
                      f"{time.strftime('%d %b', time.localtime(p.get('since', 0)))}[/dim]")
        if not st["paired"]:
            con.print("  [mute]no chats paired yet · agx telegram pair[/mute]")
        con.print(f"  [dim]answered by the dashboard service ({'running' if dashboard_up() else 'not running: agx up'})[/dim]")
    elif act == "unpair":
        gone = tg.unpair(words[1] if len(words) > 1 else None)
        con.print(f"[mute]unpaired {len(gone)} chat{'s' if len(gone) != 1 else ''}[/mute]")
    elif act == "run":
        con.print("[mute]answering Telegram here · Ctrl+C stops[/mute]")
        con.print(tg.serve())
    else:
        die("agx telegram setup <token> | pair | status | unpair [chat] | run")


def cmd_whatsapp(words):
    """agx whatsapp setup | pair | status | commands on|off | unpair [jid] | logout | run"""
    import wabot as wa
    act = words[0] if words else "status"
    if act == "setup":
        con.print("[mute]installing the WhatsApp helper (npm install in wa/)…[/mute]")
        ok, msg = wa.install_deps()
        if not ok:
            die(msg)
        con.print(f"[ok]✓[/ok] {msg} · now [acc]agx whatsapp pair[/acc] and scan the QR from your phone.")
    elif act == "commands":
        if len(words) > 1 and words[1].lower() in ("on", "off"):
            wa.set_commands(words[1].lower() == "on")
        if wa.commands_on():
            con.print("  [ok]commands from WhatsApp are on[/ok]: the assistant may run commands on this computer, in "
                      "your home folder, and each one waits for you to reply yes / always / no. "
                      "[dim]agx whatsapp commands off[/dim]")
            if wa.autorun_on():
                con.print("  [warn]auto-run is ON[/warn]: commands run with NO confirmation. [dim]agx whatsapp autorun off[/dim]")
        else:
            con.print("  [mute]commands from WhatsApp are off[/mute] [dim]· agx whatsapp commands on[/dim]")
    elif act == "autorun":
        if len(words) > 1 and words[1].lower() in ("on", "off"):
            on = words[1].lower() == "on"
            wa.set_autorun(on)
            if on:
                wa.set_commands(True)                    # autorun is meaningless without commands on
        if wa.autorun_on():
            con.print("  [warn]auto-run is ON[/warn]: WhatsApp commands run with NO confirmation — including rm, "
                      "shutdown, git. Anyone with your WhatsApp can control this computer. "
                      "[dim]turn it off: agx whatsapp autorun off[/dim]")
        else:
            con.print("  [mute]auto-run is off[/mute] [dim]· each command waits for your reply · agx whatsapp autorun on[/dim]")
    elif act == "alerts":
        if len(words) > 1 and words[1].lower() in ("on", "off"):
            wa.set_alerts(words[1].lower() == "on")
        con.print("  [ok]alerts are on[/ok]: AGX warns you on WhatsApp about low battery and a full disk. "
                  "[dim]agx whatsapp alerts off[/dim]" if wa.alerts_on()
                  else "  [mute]alerts are off[/mute] [dim]· agx whatsapp alerts on[/dim]")
    elif act == "pair":
        if not wa.deps_ready():
            die("install the helper first: agx whatsapp setup")
        if wa.linked() and dashboard_up():
            con.print("[warn]already linked. To re-link, run agx whatsapp logout first (the service is using the "
                      "current link).[/warn]")
            return
        con.print(f"[mute]opening WhatsApp… scan the QR below within {wa.PAIR_MINUTES} minutes "
                  "(WhatsApp → Settings → Linked devices → Link a device). Ctrl+C to stop.[/mute]")
        res = wa.pair_interactive()
        if res == "ready":
            con.print("[ok]✓ linked[/ok] · text your own chat (the one labelled “You”) to reach AGX."
                      + (" The service picks it up by itself." if dashboard_up() else
                         " Start the service so it answers:  [acc]agx up[/acc]"))
        elif res == "nodeps":
            die("install the helper first: agx whatsapp setup")
        else:
            con.print("[warn]not linked (no scan in time). Run agx whatsapp pair again.[/warn]")
    elif act == "code":
        if not wa.linked():
            die("link your device first: agx whatsapp pair")
        code = wa.new_code()
        con.print(f"To let another chat talk to your AGX, message this code from it within {wa.PAIR_MINUTES} "
                  f"minutes:  [acc]{code}[/acc]  [dim](your own “message yourself” chat already works)[/dim]")
        if not dashboard_up():
            con.print("[warn]the service is not running, so nothing will answer: agx up (or agx whatsapp run)[/warn]")
    elif act == "status":
        st = wa.status()
        if not st["deps"]:
            con.print("[mute]not set up · agx whatsapp setup, then agx whatsapp pair[/mute]")
            return
        if not st["linked"]:
            if st.get("unlinked_at"):
                con.print("[warn]WhatsApp unlinked this device[/warn] "
                          f"[dim]({time.strftime('%d %b %H:%M', time.localtime(st['unlinked_at']))})[/dim] · link it "
                          "again: web app → Phone, or [acc]agx whatsapp pair[/acc]")
            else:
                con.print("[mute]helper installed, but not linked yet · web app → Phone, or agx whatsapp pair[/mute]")
            return
        con.print(f"linked as [acc]{(st.get('me') or '?').split('@')[0].split(':')[0]}[/acc]  "
                  f"[dim]({'commands on' if st['commands'] else 'commands off'})[/dim]")
        con.print("  [ok]●[/ok] your “message yourself” chat")
        for p in st["paired"]:
            con.print(f"  [ok]●[/ok] {p['jid'].split('@')[0]}  [dim]since "
                      f"{time.strftime('%d %b', time.localtime(p.get('since', 0)))}[/dim]")
        con.print(f"  [dim]answered by the dashboard service ({'running' if dashboard_up() else 'not running: agx up'})[/dim]")
    elif act == "unpair":
        gone = wa.unpair(words[1] if len(words) > 1 else None)
        con.print(f"[mute]unpaired {len(gone)} extra chat{'s' if len(gone) != 1 else ''}[/mute] "
                  "[dim](to unlink the device itself, use agx whatsapp logout)[/dim]")
    elif act == "logout":
        con.print("[mute]unlinking the device…[/mute]")
        con.print("[ok]✓ unlinked[/ok]" if wa.logout() == "ok" else "[mute]was not linked[/mute]")
    elif act == "run":
        con.print("[mute]answering WhatsApp here · Ctrl+C stops[/mute]")
        con.print(wa.serve())
    else:
        die("agx whatsapp setup | pair | code | status | commands on|off | autorun on|off | alerts on|off | "
            "unpair [jid] | logout | run")


def _git(args):
    return subprocess.run(["git", "-C", HOME] + args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def _file_version():
    """VERSION as it stands in agx.py on disk (after a pull, the running process
    still holds the old constant)."""
    try:
        with open(os.path.join(CODE, "agx.py"), encoding="utf-8") as f:
            for line in f:
                m = re.match(r'VERSION\s*=\s*["\']([^"\']+)', line)
                if m:
                    return m.group(1)
    except OSError:
        pass
    return "?"


def cmd_upgrade(words):
    """agx upgrade [--check]: fetch the latest AGX, show what's new, fast-forward
    to it and restart the service. --check only reports whether one is waiting."""
    check_only = any(w in ("--check", "-n", "--dry-run") for w in words)
    if not shutil.which("git"):
        die("git is needed to upgrade.")
    if not os.path.isdir(os.path.join(HOME, ".git")):
        die("This AGX is not a git checkout, so it can't self-update. Re-run the installer:\n"
            "  curl -fsSL https://raw.githubusercontent.com/nithin2719-commits/AGX/main/install.sh | bash")
    con.print("[mute]checking for updates…[/mute]")
    f = _git(["fetch", "--quiet", "--tags", "origin"])
    if f.returncode != 0:
        die(f"could not reach origin: {f.stderr.strip()[:300]}")
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip() or "main"
    up = _git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"]).stdout.strip()
    if not up:
        up = f"origin/{branch}" if _git(["rev-parse", "--verify", f"origin/{branch}"]).returncode == 0 else "origin/main"
    local = _git(["rev-parse", "HEAD"]).stdout.strip()
    remote = _git(["rev-parse", up]).stdout.strip()
    if not remote:
        die(f"no upstream branch {up} to compare against.")
    ahead = int(_git(["rev-list", "--count", f"{remote}..{local}"]).stdout.strip() or 0)
    behind = int(_git(["rev-list", "--count", f"{local}..{remote}"]).stdout.strip() or 0)
    if behind == 0:
        con.print(f"[ok]✓[/ok] AGX is up to date [dim](v{VERSION})[/dim]"
                  + (f"  ·  you have [acc]{ahead}[/acc] unpushed commit(s)" if ahead else ""))
        return
    con.print(f"[acc]{behind}[/acc] new commit(s) on [acc]{up}[/acc]:")
    for line in _git(["log", "--oneline", "--no-decorate", f"{local}..{remote}"]).stdout.splitlines()[:15]:
        con.print(f"  [dim]•[/dim] {line}")
    changed = _git(["diff", "--name-only", f"{local}..{remote}"]).stdout
    if ahead > 0:
        con.print(f"[warn]you also have {ahead} local commit(s) not on origin, so a clean fast-forward isn't "
                  "possible. Push or rebase them first, then upgrade.[/warn]")
        return
    if check_only:
        con.print("[mute]run `agx upgrade` to apply.[/mute]")
        return
    if _git(["status", "--porcelain"]).stdout.strip():
        con.print("[warn]you have uncommitted changes; commit or stash them first, then `agx upgrade`.[/warn]")
        return
    p = _git(["merge", "--ff-only", remote])
    if p.returncode != 0:
        die(f"could not fast-forward: {p.stderr.strip()[:300]}")
    newver = _file_version()
    if "wa/package.json" in changed:
        con.print("[warn]the WhatsApp helper changed — run `agx whatsapp setup` to update its packages.[/warn]")
    if "install.sh" in changed:
        con.print("[dim]install.sh changed; re-run it if a new system dependency is needed.[/dim]")
    if dashboard_up():
        r = subprocess.run(["systemctl", "--user", "restart", "agent-dashboard"])
        con.print("[mute]dashboard restarted on the new code[/mute]" if r.returncode == 0
                  else "[warn]restart it yourself: agx restart[/warn]")
    tag = "" if newver == VERSION else f" [dim]v{VERSION} → v{newver}[/dim]"
    con.print(f"[ok]✓ upgraded[/ok]{tag}  ·  what changed is in CHANGELOG.md")


def cmd_ctf(be, words, s=None):
    """agx ctf <url|host:port|files|"description">: solve a CTF challenge (see
    ctfagent). `agx ctf models` lists the cyber models AGX
    has; `agx ctf models pull [name...]` pulls them from Ollama."""
    import ctf
    words = list(words)

    # ---- the cyber models ------------------------------------------------
    if words[:1] == ["models"]:
        rest = words[1:]
        if rest[:1] == ["pull"]:
            names = [w for w in rest[1:] if not w.startswith("--")]
            con.print("[mute]pulling cyber models from Ollama (large downloads; progress below)[/mute]")
            res = ctf.pull(names or None, verbose=lambda m: err.print(f"  [dim]{m}[/dim]"))
            for name, ok in res:
                con.print(("[ok]● [/ok]" if ok else "[bad]● [/bad]") + name)
            if any(ok for _, ok in res):
                ctf.ensure_alias(verbose=lambda m: con.print(f"[mute]{m}[/mute]"))
            elif not res:
                con.print("[warn]nothing pulled[/warn]")
            return
        rows = ctf.cyber_models()
        if not rows:
            con.print("[warn]no cyber model installed[/warn] [dim]- agx ctf models pull[/dim]")
            return
        con.print("[acc]cyber models (Ollama), strongest first[/acc]")
        b = ctf.brain()
        for name, meta in rows:
            drive = " [acc]· can drive[/acc]" if "tools" in (meta.get("caps") or []) else ""
            star = " [ok]· brain[/ok]" if name == b else ""
            con.print(f"  {name}  [dim]{meta.get('size_mb', 0)} MB[/dim]{drive}{star}")
        built = ctf.CYBER_ALIAS in ctf.installed()
        con.print(f"[dim]driver alias {ctf.CYBER_ALIAS}: "
                  f"{'built' if built else 'built on first solve'} (context {ctf.CYBER_CTX})[/dim]")
        return

    # ---- Daybreak engine subcommands (engine | runs | report | daybreak) --
    if words[:1] == ["engine"]:
        import ctfengine
        caps = ctfengine.capabilities()
        sbx = caps.get("sandbox") or {}
        con.print("[bold acc]⚑ Daybreak CTF engine capabilities[/bold acc]")
        con.print(f"  sandbox:   [ok]{sbx.get('backend')}[/ok] (os_namespace={sbx.get('os_namespace_sandbox')})")
        con.print(f"  ctf_venv:  {'[ok]ready[/ok] ' + caps['ctf_venv']['python'] if caps.get('ctf_venv', {}).get('ready') else '[warn]missing[/warn]'}")
        con.print(f"  cai:       {'[ok]ready[/ok] ' + caps['cai']['root'] if caps.get('cai', {}).get('ready') else '[warn]missing[/warn]'}")
        con.print(f"  installed: {caps.get('installed_count', 0)} Ollama models · escalation: {', '.join(caps.get('escalation') or []) or 'none pulled yet'}")
        con.print("[acc]routes & active MCPs[/acc]")
        for cat, picks in (caps.get("routes") or {}).items():
            amcp = ", ".join((caps.get("active_mcp") or {}).get(cat) or []) or "none"
            con.print(f"  {cat:<10} model=[ok]{picks[0] if picks else 'none'}[/ok]  mcp=[dim]{amcp}[/dim]")
        con.print(f"[dim]staged ({len(caps.get('staged_tools') or [])}): "
                  + ", ".join(t["id"] for t in (caps.get("staged_tools") or [])) + "[/dim]")
        return

    if words[:1] == ["auto"] and (len(words) == 1 or words[1] == "status" or re.match(r"https?://|[\w-]+(\.[\w-]+)+", words[1])):
        import agxctf
        return agxctf.auto(sys.modules[__name__], words[1:], be.remote)

    if words[:1] == ["runs"]:
        import ctfengine
        rows = ctfengine.list_runs(25)
        if not rows:
            con.print("[dim]no challenges yet: agx ctf \"the description\" file ...[/dim]")
            return
        g = Table.grid(padding=(0, 2))
        for r in rows:
            g.add_row(Text("✓" if r["solved"] else "·", style="ok" if r["solved"] else "dim"), Text(r["id"], style="fg"),
                      Text(f"{r['category']} · {r['steps']} commands", style="dim"),
                      Text(r["flag"], style="ok") if r["solved"] else Text("not solved", style="dim"))
        con.print(g)
        con.print("[dim]agx ctf again <name> goes on with one · agx ctf report <name> shows how it went[/dim]")
        return

    if words[:1] == ["setup"]:                               # everything a new computer needs to solve challenges
        import ctfagent
        import ctfengine
        import ctfnotes
        left = []
        if "--check" not in words:
            try:
                left = ctfengine.setup_python(say=lambda m: con.print(f"  [dim]{m}[/dim]"))
                if not ctfnotes.folders():
                    ctfnotes.get(say=lambda m: con.print(f"  [dim]{m}[/dim]"))
            except (RuntimeError, OSError) as e:
                con.print(f"  [bad]{e}[/bad]")
        else:
            left = ctfengine.missing_libs()
        from workspace import tilde
        ready = os.access(os.path.join(ctfengine.CTF_VENV, "bin", "python3"), os.X_OK)
        con.print((f"  [ok]✓[/ok] Python for scripts  [dim]{tilde(ctfengine.CTF_VENV)}[/dim]" if ready else "  [warn]·[/warn] no Python for scripts yet")
                  + (f"  [warn]without {', '.join(left)}[/warn]" if ready and left else ""))
        con.print("  [ok]✓[/ok] technique notes" if ctfnotes.folders() else "  [warn]·[/warn] no technique notes yet  [dim]agx ctf notes get[/dim]")
        from rich.markup import escape
        from agx_env.platforms import sandbox
        why = sandbox.problem()
        con.print(f"  [warn]·[/warn] no sandbox, so nothing can be solved yet: {escape(why)}" if why else "  [ok]✓[/ok] sandbox (bubblewrap)", soft_wrap=True)
        g, short = Table.grid(padding=(0, 2)), False
        for kind, have, gone in ctfagent.tools_here():
            short = short or len(have) * 2 < len(have) + len(gone)
            g.add_row(Text("  " + kind, style="fg"), Text(" ".join(have) or "nothing yet", style="ok" if have else "warn"),
                      Text(("not here: " + " ".join(gone)) if gone else "", style="dim"))
        con.print(g)
        get = next((c for m, c in ctfengine.CTF_PACKAGES.items() if shutil.which(m)), "")
        if short and get:
            con.print(f"\n  [mute]the usual tools:[/mute]  {get}", soft_wrap=True, highlight=False)
        return

    if words[:1] == ["notes"]:                               # what the solver looks techniques up in
        import ctfnotes
        if words[1:2] == ["get"]:
            ctfnotes.get(say=lambda m: con.print(f"  [dim]{m}[/dim]"))
        have = {n: d for n, d, _ in ctfnotes.folders()}
        for name, _, _ in ctfnotes.SOURCES:
            con.print(f"  [ok]✓[/ok] {name}  [dim]{have[name]}[/dim]" if name in have else f"  [dim]· {name}  not here[/dim]")
        con.print("[dim]agx ctf notes get downloads the public ones · your own go in ~/.local/share/agx/ctf-notes[/dim]")
        return

    if words[:1] == ["unload"]:
        import ctfengine
        dropped = ctfengine.unload_all()
        con.print(f"[ok]unloaded ({len(dropped)}):[/ok] " + (", ".join(dropped) or "VRAM already empty"))
        return

    if words[:1] == ["report"]:
        import ctfengine
        rid = words[1] if len(words) > 1 else ""
        txt = ctfengine.read_report(rid)
        if txt is None:
            die(f"report not found for run id: {rid!r}")
        con.print(txt)
        return

    if words[:1] == ["daybreak"]:
        import ctfengine, providers
        from rich.markup import escape as _esc
        rest = words[1:]
        mode, cat, cname, rx, steps, note, use_cloud, pos, i = "auto", "auto", "", ctfengine.DEFAULT_FLAG_RX, 24, "", False, [], 0
        while i < len(rest):
            w = rest[i]
            if w == "--mode" and i + 1 < len(rest):
                mode, i = rest[i + 1].lower(), i + 2
            elif w == "--cat" and i + 1 < len(rest):
                cat, i = rest[i + 1].lower(), i + 2
            elif w == "--name" and i + 1 < len(rest):
                cname, i = rest[i + 1], i + 2
            elif w == "--regex" and i + 1 < len(rest):
                rx, i = rest[i + 1], i + 2
            elif w == "--note" and i + 1 < len(rest):
                note, i = rest[i + 1], i + 2
            elif w == "--steps" and i + 1 < len(rest) and rest[i + 1].isdigit():
                steps, i = max(2, min(int(rest[i + 1]), 80)), i + 2
            elif w == "--cloud":
                use_cloud, i = True, i + 1
            elif w.startswith("--"):
                die(f"unknown option: {w}")
            else:
                pos.append(w); i += 1
        file_args = [os.path.expanduser(p) for p in pos if os.path.isfile(os.path.expanduser(p))]
        non_files = [p for p in pos if not os.path.isfile(os.path.expanduser(p))]
        target = " ".join(non_files).strip() if non_files else (os.path.basename(file_args[0]) if file_args else "")
        if not target and not file_args and not note:
            die('agx ctf daybreak <file...|url|host:port> [--mode auto|daybreak|race|cai] [--cat C] [--name N] [--regex R] [--note "..."] [--steps N] [--cloud]')
        if mode not in ("auto", "daybreak", "race", "cai"):
            die(f"invalid --mode {mode!r} (choose auto, daybreak, race, or cai)")
        files = file_args
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", (cname or os.path.basename(target) or cat))[:36].strip("_") or "chal"
        run = ctfengine.CTFRun(f"{slug}-{int(time.time()) % 100000}", category=cat,
                               description=note, target=target, flag_regex=rx,
                               files=files, max_steps=steps, name=(cname or slug))
        vb = lambda m: con.print(f"  [dim]{_esc(str(m))}[/dim]")
        cc = ctfengine.build_cloud_failover(run, verbose=vb) if use_cloud else None
        if cc:
            run.bb.model = "(cloud-failover)"
        res = ctfengine.autosolve(run, cloud_call=cc, mode=mode, verbose=vb)
        if res.get("solved"):
            con.print(f"[ok]⚑ VERIFIED FLAG:[/ok] {res['flag']}")
        else:
            con.print("[warn]not solved (no flag certified from evidence)[/warn]")
        con.print(f"[dim]report: {res.get('report')}[/dim]")
        return

    # ---- solve a challenge ----------------------------------------------
    import ctfagent
    import ctfengine
    if not RICH:
        die("agx ctf needs the rich package: pip install rich")
    import agxctf
    if be.remote:
        die("agx ctf works in this computer's sandbox: run it on this computer")
    if words[:1] == ["again"]:
        val, pos, i = {"--wrong": ""}, [], 1
        while i < len(words):
            if words[i] in val and i + 1 < len(words):
                val[words[i]], i = words[i + 1], i + 2
            else:
                pos.append(words[i]); i += 1
        runs = ctfengine.list_runs(1)
        got = ctfagent.reopen(pos[0] if pos else (runs[0]["id"] if runs else ""), val["--wrong"])
        if not got:
            die("no such run to go on with: agx ctf runs")
        run, opts = got
    else:
        val, pos, i = {}, [], 1 if words[:1] == ["solve"] else 0
        while i < len(words):
            w = words[i]
            if w in CTF_OPTS and i + 1 < len(words):
                val[w[2:]], i = words[i + 1], i + 2
            elif w == "--local":
                val["local"], i = True, i + 1
            elif w.startswith("--"):
                die(f"unknown option: {w}")
            else:
                pos.append(w); i += 1
        files = [os.path.expanduser(p) for p in pos if os.path.isfile(os.path.expanduser(p))]
        text = " ".join(p for p in pos if not os.path.isfile(os.path.expanduser(p)))
        if not (files or text or val.get("desc")):
            die('agx ctf <url|host:port|file ...|"the description"> [--desc "..."] [--cat web|pwn|rev|crypto|forensics|osint|misc]'
                '\n        [--format "flag{}"] [--local] [--model provider/name] [--solvers N]'
                '\n  or: agx ctf again [run] [--wrong "flag{...}"] · agx ctf runs · agx ctf report <run> · agx ctf models')
        run, opts = ctf_run(files, text, val)
    agxctf.work(sys.modules[__name__], run, opts, s)


CTF_OPTS = ("--desc", "--note", "--cat", "--format", "--name", "--model", "--solvers")


def ctf_run(files, text, val):
    """(run, solve options) for a new challenge: its files, what was written about it, and the options given."""
    import ctfengine
    plain = text and not re.fullmatch(r"\S+", text)              # a sentence is the description, one word the address
    target = "" if plain else text
    desc = "\n".join(t for t in (text if plain else "", val.get("desc"), val.get("note")) if t)
    name = val.get("name") or (desc.strip().splitlines()[0][:60] if desc.strip() else os.path.basename(files[0]) if files else target)
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", name)[:36].strip("_.") or "challenge"
    try:
        run = ctfengine.CTFRun(f"{slug}-{int(time.time() * 1000) % 100000000}", category=val.get("cat", "auto").lower(), description=desc,
                               target=target, flag_regex=val.get("format", ""), files=files, name=name)
    except re.error as e:
        die(f"that flag format is not valid: {e}")
    opts = {"local": bool(val.get("local")), "model": val.get("model", "")}
    if str(val.get("solvers", "")).isdigit():
        opts["lanes"] = int(val["solvers"])
    return run, opts


def ctf_paste(be, s, text):
    """/ctf and everything after it, as it was pasted."""
    if not RICH:
        return cmd_ctf(be, text.split(), s)
    import agxctf
    if not text.strip():
        return agxctf.guide(con)
    if agxctf.COMMAND.fullmatch(text.strip()):
        return cmd_ctf(be, shlex.split(text), s)
    if be.remote:
        die("agx ctf works in this computer's sandbox: run it on this computer")
    val, files, desc = agxctf.read(text)
    if not (files or desc):
        return agxctf.guide(con)
    if files:
        con.print("[mute]  with " + ", ".join(os.path.basename(f) for f in files).replace("[", "\\[") + "[/mute]")
    run, opts = ctf_run(files, desc, val)
    agxctf.work(sys.modules[__name__], run, opts, s, asked=text.strip()[:4000])


def cmd_exec(be, model, words):
    """agx exec "task": one task with no questions asked, for scripts and CI.
    On its own it reads, searches and answers but changes nothing; --auto
    lets it edit files, --yes also run commands; --plan only plans; --json
    prints the result as JSON. The task can also come on stdin."""
    flags = {w for w in words if w.startswith("--")}
    task = " ".join(w for w in words if not w.startswith("--")).strip()
    if not task and not sys.stdin.isatty():
        task = sys.stdin.read().strip()
    unknown = flags - {"--auto", "--yes", "--plan", "--json"}
    if not task or unknown:
        die('agx exec "what to do" [--auto | --yes] [--plan] [--json]'
            + (f"  (unknown: {' '.join(sorted(unknown))})" if unknown else ""))
    if be.remote:
        die("agx exec works on this machine's files: run it on the machine with the code")
    if not be.has_agent():
        die("no tool-capable model is ready (agx status)")
    edits, cmds = "--auto" in flags or "--yes" in flags, "--yes" in flags

    def approve(kind, args):
        if kind in ("edit_file", "write_file", "make_dir", "run_code"):
            return edits
        return cmds if kind in ("run_command", "browser", "mcp") else False
    s = new_chat(model)
    s["title"] = "exec: " + task[:70]
    s["log"].append({"role": "user", "content": task, "kind": "text", "at": time.strftime("%H:%M")})
    msgs = messages_for(s)
    files = mentions(task)
    if files:
        msgs[-1]["content"] += "".join(f"\n\n<file path=\"{p}\">\n{body}\n</file>" for p, body in files)
    ctx = {"todo": [], "trace": []}
    gen = be.agent(msgs, approve, os.getcwd(), mode="plan" if "--plan" in flags else None, ctx=ctx)
    if "--json" in flags:
        text, model, error, used = "", "", "", []
        for kind, val in gen:
            if kind == "delta":
                text += val
            elif kind == "model":
                model = val
            elif kind == "tool_done":
                used.append(val["summary"])
            elif kind == "error":
                error = val
        print(json.dumps({"text": text, "model": model, "tools": used, "todo": ctx.get("todo") or [],
                          "error": error or None}, ensure_ascii=False))
    else:
        info = {}
        text, model, error = stream_reply(gen, info=info)
        used = info.get("tools") or []
    s["todo"] = ctx.get("todo") or None
    s["log"].append({"role": "assistant", "content": text or error, "kind": "text", "model": model,
                     "err": bool(error and not text), "tools": used or None})
    save_chat(s)
    if error and not text:
        sys.exit(1)


def one_shot(be, model, question, attach=None):
    piped = "" if sys.stdin.isatty() else sys.stdin.read()
    if piped.strip():
        question = (f"{question}\n\n```\n{piped.strip()}\n```" if question else piped.strip())
    if not question and not attach:
        die("ask something: agx \"question\"")
    s = new_chat(model)
    s["log"].append({"role": "user", "content": question or "Describe this picture.", "kind": "text"})
    try:
        msgs = messages_for(s, attach)
    except (OSError, RuntimeError) as e:
        die(str(e))
    if attach and con.is_terminal:
        show_image(attach, cols=28)
    gen = be.agent(msgs, approver(s), os.getcwd()) if uses_tools(be, s) else be.chat(msgs, model)
    text, _, error = stream_reply(gen)
    if error and not text:
        sys.exit(1)


def _dashboard_pid_file():
    return os.path.join(STATE, "dashboard.pid")


def _dashboard_healthy():
    try:
        with urllib.request.urlopen(DASH + "/api/health", timeout=1.5) as r:
            return r.status == 200
    except Exception:
        return False


def _local_port_in_use():
    """The dashboard port if something already listens on it (127.0.0.1), else 0."""
    import socket
    try:
        port = int(os.environ.get("AGX_PORT", "8765"))
    except ValueError:
        return 0                                # let the dashboard report the bad value itself
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return port
    except OSError:
        return 0


def _dashboard_ui_missing():
    """True when the dashboard answers its page with 503: it could not find its web UI files."""
    try:
        with urllib.request.urlopen(DASH + "/", timeout=3) as r:
            return False
    except urllib.error.HTTPError as e:
        return e.code == 503
    except Exception:
        return False


def _read_dashboard_pid():
    pf = _dashboard_pid_file()
    if not os.path.isfile(pf):
        return None
    try:
        raw = open(pf, encoding="utf-8").read().strip()
        return int(raw) if raw.isdigit() else None
    except OSError:
        return None


def _python_dashboard_cmd(cmd):
    from agx_env.core.locks import is_pid_alive
    from agx_env.platforms.process import kill_tree, popen_kwargs

    pf = _dashboard_pid_file()
    if cmd == "status":
        pid = _read_dashboard_pid()
        alive = bool(pid and is_pid_alive(pid))
        healthy = _dashboard_healthy()
        print(json.dumps({"running": alive or healthy, "pid": pid if alive else None, "url": DASH, "healthy": healthy}))
        return
    if cmd in ("down", "stop", "restart"):
        pid = _read_dashboard_pid()
        if pid and is_pid_alive(pid):
            kill_tree(pid, timeout=3.0)
        try:
            if os.path.isfile(pf):
                os.remove(pf)
        except OSError:
            pass
        if cmd in ("down", "stop"):
            print("AGX dashboard stopped.")
            return
    if cmd in ("up", "start", "restart"):
        existing = _read_dashboard_pid()
        if existing and is_pid_alive(existing) and _dashboard_healthy():
            print(f"AGX dashboard already running (pid {existing}) -> {DASH}")
            return
        port_busy = _local_port_in_use()
        if port_busy:
            die(f"port {port_busy} is already in use by another program; set AGX_PORT to use another")
        os.makedirs(STATE, exist_ok=True)
        dash_script = os.path.join(CODE, "dashboard.py")
        launch_cmd = [sys.executable, dash_script] if os.path.isfile(dash_script) else [sys.executable, "-m", "dashboard"]
        proc = subprocess.Popen(
            launch_cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            **popen_kwargs(hide_window=True, new_group=True),
        )
        with open(pf, "w", encoding="utf-8") as fh:
            fh.write(str(proc.pid))
        deadline = time.time() + 5.0
        ready = False
        while time.time() < deadline:
            if _dashboard_healthy():
                ready = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.15)
        if not ready and proc.poll() is not None:
            try:
                os.remove(pf)                   # never leave a pid file pointing at a dead process
            except OSError:
                pass
            die(f"AGX dashboard exited immediately with code {proc.returncode}")
        print(f"AGX dashboard started (pid {proc.pid}) -> {DASH}")
        if ready and _dashboard_ui_missing():
            die("the dashboard is running (its API works), but its web UI files are missing. "
                f"Open {DASH} to see where it looked, then reinstall AGX from the file you installed it from "
                "or set AGX_WEB_DIR. `agx down` stops it.")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    g = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    g.add_argument("-m", "--model", default=os.environ.get("AGX_MODEL", "auto"))
    g.add_argument("-c", "--continue", dest="cont", action="store_true")
    g.add_argument("--inline", action="store_true")
    g.add_argument("-p", "--project")
    g.add_argument("--remote")
    g.add_argument("--token")
    g.add_argument("-h", "--help", action="store_true")
    args, rest = g.parse_known_args(argv)
    RELAUNCH[:] = [w for k in ("remote", "token") if getattr(args, k) for w in ("--" + k, getattr(args, k))]
    if RICH:
        from agx_env.core.config import read_config_env
        recolour(os.environ.get("AGX_COLOUR") or read_config_env().get("AGX_COLOUR") or "blue")
    if args.help or rest[:1] in (["help"], ["--help"]):
        print(__doc__.strip())
        return
    if rest[:1] in (["version"], ["--version"], ["-V"]):
        print(f"agx {VERSION}")
        return
    cmd = rest[0] if rest else ""
    sub = rest[1:]

    if cmd in ("up", "start", "down", "stop", "restart", "status"):
        posix_launcher = os.path.join(HOME, "agx")
        if os.name == "nt" or cmd == "status" or not os.path.isfile(posix_launcher):
            _python_dashboard_cmd(cmd)
            return
        os.execv("/bin/bash", ["bash", posix_launcher, cmd])
    if cmd in ("upgrade", "update", "self-update"):
        cmd_upgrade(sub)
        return
    if cmd == "web":
        from agx_env.platforms.desktop import open_url
        open_url(DASH)
        return
    if cmd == "diagnose":
        from concurrent.futures import ThreadPoolExecutor
        from agx_env.platforms import detect, gpu, sandbox, system
        import providers
        # The two slow probes are independent: the CUDA check may import torch (~1.5 s),
        # the provider inventory waits on HTTP and the opencode CLI. Run them side by side.
        with ThreadPoolExecutor(max_workers=2) as pool:
            cuda_job = pool.submit(gpu.has_cuda_runtime)
            status_job = pool.submit(providers.status)
            diag = {
                "version": VERSION,
                "platform": detect.platform_info(),
                "memory": system.memory_info(),
                "cpu": system.cpu_load(),
                "disk": system.disk_usage(HOME),
                "gpu": gpu.gpu_stats(),
                "cuda_runtime": cuda_job.result(),
                "sandbox": sandbox.sandbox_capabilities(),
                "offline": providers.is_offline(),
                "providers": {k: v for k, v in status_job.result().items()},
            }
        print(json.dumps(diag, indent=2, default=str))
        return
    if cmd == "api":
        cmd_api("--show-token" in sub)
        return
    if cmd == "crew":
        cmd_crew()
        return
    if cmd == "task":
        if len(sub) < 2:
            die('agx task <project> "what to do"')
        j = dash("/action", {"action": "add_task", "project": sub[0], "text": " ".join(sub[1:])})
        con.print(("[ok]● [/ok]" if j.get("ok") else "[bad]● [/bad]") + j.get("msg", ""))
        return
    if cmd == "run":
        if not sub:
            die("agx run <project> [claude|agy|both]")
        who = sub[1] if len(sub) > 1 else "both"
        if who not in ("claude", "agy", "both"):
            die("who runs: claude, agy or both")
        j = dash("/action", {"action": f"run_{who}", "project": sub[0]})
        con.print(("[ok]● [/ok]" if j.get("ok") else "[bad]● [/bad]") + j.get("msg", ""))
        return
    if cmd == "code":
        cmd_code(sub[0] if sub else "")
        return
    if cmd == "key":
        cmd_key(sub)
        return
    if cmd == "name":
        cmd_name(sub)
        return
    if cmd in ("colour", "color"):
        cmd_colour(" ".join(sub))
        return
    if cmd == "sandbox":
        if not sub or not os.path.isfile(sub[0]):
            die("agx sandbox <file.py|.js|.sh|.c|.cpp|.java|.go|.rs> [input]")
        ext = os.path.splitext(sub[0])[1].lstrip(".").lower()
        lang = {"py": "python", "js": "javascript", "sh": "bash", "c": "c", "cpp": "cpp", "cc": "cpp",
                "java": "java", "go": "go", "rs": "rust"}.get(ext)
        if not lang:
            die(f"cannot run .{ext} files")
        r = _store().run_code(lang, open(sub[0], encoding="utf-8").read(), " ".join(sub[1:]))
        if r.get("error"):
            die(r["error"])
        sys.stdout.write(r.get("stdout", ""))
        sys.stderr.write(r.get("stderr", ""))
        sys.exit(r.get("exit", 1))
    if cmd == "bundle":
        from agx_env.core import bundle
        if len(sub) == 2 and sub[0] == "export":
            with open(sub[1], "w", encoding="utf-8") as fh:
                json.dump(bundle.export_bundle(), fh, indent=2)
            b = bundle.export_bundle()
            print(f"wrote {sub[1]}: {len(b['skills'])} skills, {len(b['mcp_servers'])} tool servers (secret values left out)")
        elif len(sub) >= 2 and sub[0] == "import":
            try:
                with open(sub[1], encoding="utf-8") as fh:
                    data = json.load(fh)
                plan = bundle.preview(data)
            except (OSError, ValueError) as e:
                die(f"cannot read that bundle: {e}")
            for it in plan["items"]:
                print(f"{it['action']:8s} {it['kind']:6s} {it['name']:30s} {it.get('detail') or it.get('why', '')}")
            if "--apply" in sub:
                r = bundle.apply(data, replace="--replace" in sub)
                print(f"applied {len(r['applied'])}, left {len(r['left'])}" + (" (add --replace to overwrite the ones that exist)" if r["left"] else ""))
            else:
                print("nothing changed. Add --apply to do this (and --replace to overwrite ones that already exist).")
        else:
            die("usage: agx bundle export FILE | agx bundle import FILE [--apply] [--replace]")
        return
    if cmd == "skills" and sub[:1] == ["pack"]:
        from agx_env.agents import skillpack
        words = sub[1:]
        if len(words) >= 2 and words[0] == "list":
            rows = skillpack.scan(words[1])
            for r in rows:
                print(f"{r['plugin'][:28]:28s} {r['name'][:40]:40s} {'' if r['ok'] else '(cannot install: bad name, no description or too large)'}")
            print(f"{len(rows)} skills" if rows else "no skills found (expected <plugin>/skills/<name>/SKILL.md)")
        elif len(words) >= 3 and words[0] == "install":
            force = "--force" in words
            r = skillpack.install(words[1], [w for w in words[2:] if w != "--force"], force=force)
            if not r["ok"]:
                die(r["error"])
            print(f"installed {len(r['installed'])}: {', '.join(r['installed']) or '-'}"
                  + (f"\nkept your existing: {', '.join(r['kept'])} (use --force to replace)" if r["kept"] else "")
                  + (f"\nnot installed: {', '.join(r['refused'])}" if r["refused"] else "")
                  + f"\nin {r['dest']}; licence kept in THIRD_PARTY_NOTICES.md")
        else:
            die("usage: agx skills pack list FOLDER | agx skills pack install FOLDER NAME... [--force]")
        return
    if cmd in ("memory", "skills"):
        handle(None, new_chat(), "/" + cmd)
        return
    if cmd == "pc":
        cmd_pc(sub)
        return
    if cmd == "browser":
        cmd_browser(sub)
        return
    if cmd == "mcp":
        cmd_mcp(sub)
        return
    if cmd == "search" and sub[:1] in (["setup"], ["status"]):
        cmd_search_setup(sub[0])
        return
    if cmd == "search" and sub:
        r = _store().web_search(" ".join(sub))
        if r.get("error"):
            die(r["error"])
        con.print(f"[mute]{r['engine']}[/mute]")
        for x in r["results"]:
            con.print(f"  [fg]{x['title']}[/fg]\n  [acc]{x['url']}[/acc]\n  [dim]{x['snippet'][:200]}[/dim]\n")
        return

    if cmd == "compare":
        cmd_compare(" ".join(sub))
        return

    be = backend(args)
    if cmd == "demo":
        import agxctf
        sys.exit(agxctf.demo(sys.modules[__name__]))
    if cmd == "ctf":
        cmd_ctf(be, sub)
        return
    if cmd == "models":
        cmd_models(be, sub[0] if sub else "")
    elif cmd == "status":
        cmd_status(be)
    elif cmd == "gallery":
        p = argparse.ArgumentParser(prog="agx gallery")
        p.add_argument("-n", type=int, default=8)
        cmd_gallery(be, p.parse_args(sub).n)
    elif cmd in ("img", "image", "draw", "imagine"):
        prompt, opt = parse_img(sub)
        out = None
        if "-o" in prompt.split() or "--out" in prompt.split():
            words = prompt.split()
            k = words.index("-o") if "-o" in words else words.index("--out")
            out = words[k + 1] if k + 1 < len(words) else None
            prompt = " ".join(words[:k] + words[k + 2:])
        if not prompt:
            die('describe the picture: agx img "a lighthouse at dawn" -a 16:9')
        made = draw(be, prompt, opt, show=con.is_terminal)
        if out and made:
            for i, m in enumerate(made):
                dest = out if len(made) == 1 else re.sub(r"(\.\w+)?$", rf"-{i + 1}\1", out, count=1)
                shutil.copy(m["path"], dest)
                con.print(f"[mute]saved[/mute] {os.path.abspath(dest)}")
        if not con.is_terminal:
            for m in made:
                print(m["path"])
        if not made:
            sys.exit(1)
    elif cmd in ("remix", "edit"):
        if not sub or not os.path.exists(os.path.expanduser(sub[0])):
            die('agx remix <picture> "what to change"')
        with spin("remixing", ["Looking closely", "Describing it", "Redrawing"] if RICH else None):
            try:
                meta = be.remix(os.path.expanduser(sub[0]), " ".join(sub[1:]))
            except (RuntimeError, OSError) as e:
                die(str(e))
        show_image(meta["path"])
        con.print(f"  [mute]{caption(meta)}[/mute]\n  [dim]{meta['path']}[/dim]")
    elif cmd == "see":
        pic = as_image_path(sub[0]) if sub else None
        if not pic:
            die('agx see <picture> ["question"]')
        one_shot(be, args.model, " ".join(sub[1:]) or "Describe this picture in detail.", pic)
    elif cmd in ("routines", "routine"):
        routine_cmd(be, new_chat(args.model), ["list"] if cmd == "routines" else sub, project=args.project)
    elif cmd in ("watch", "watchers"):
        watch_cmd(["list"] if cmd == "watchers" else sub, project=args.project)
    elif cmd == "projects":
        recs = _store().list_projects()
        if not recs:
            con.print("[mute]no projects yet · agx project <name> starts one[/mute]")
        for r in recs:
            when = time.strftime("%d %b %H:%M", time.localtime((r.get("updated") or 0) / 1000))
            con.print(f"  [acc]◆ {r['name']}[/acc]  [fg2]{(r.get('goal') or '')[:70]}[/fg2]  [dim]{when}[/dim]")
    elif cmd == "project" or (args.project and not cmd):
        name = args.project or (sub[0] if sub else "")
        goal = " ".join(sub[1:] if cmd == "project" else sub)
        if not name:
            die('agx project <name> ["goal"]   (agx projects lists them)')
        s = new_chat(args.model)
        try:
            load_project(s, name, goal)
        except ValueError as e:
            die(str(e))
        if args.model != "auto":
            s["model"] = args.model
        repl(be, s, inline=args.inline)
    elif cmd == "chat" or (not cmd and sys.stdin.isatty()):
        again = carried()
        s = again or new_chat(args.model)
        if args.cont and not again:
            chats = list_chats(1)
            c = _store().get_chat(chats[0]["id"]) if chats else None
            if c:
                s.update({k: c[k] for k in ("id", "title", "model", "system", "log", "todo", "project") if k in c})
                s["model"] = s.get("model") or "auto"
                s["attach"] = None
        if args.model != "auto" and not again:
            s["model"] = args.model
        repl(be, s, inline=args.inline)
    elif cmd == "rc":                           # a chat that starts on remote control
        s = new_chat(args.model)
        s["start_with"] = "/rc"
        repl(be, s)
    elif cmd == "exec":
        cmd_exec(be, args.model, sub)
    elif cmd == "telegram":
        cmd_telegram(sub)
    elif cmd in ("whatsapp", "wa"):
        cmd_whatsapp(sub)
    elif cmd == "voice":
        cmd_voice(sub)
    elif cmd == "hud":
        if any(a in ("--gui", "--window", "-g") for a in sub):
            import subprocess
            venv_py = os.path.join(HOME, ".venv", "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python")
            py = venv_py if os.path.isfile(venv_py) else sys.executable
            subprocess.Popen([py, os.path.join(HOME, "scripts", "agx_hud_win.py")],
                             start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print("AGX Tactical HUD launched.")
        else:
            import hud
            print(json.dumps(hud.snapshot(), indent=2))
    elif cmd in ("plan", "supervise"):
        import agent as _ag
        import supervisor
        goal_txt = " ".join(sub).strip()
        if not goal_txt:
            die(f"usage: agx {cmd} <goal>")
        if cmd == "plan":
            print(json.dumps(supervisor.build_plan(goal_txt, project=args.project), indent=2))
        else:
            res = supervisor.supervise(
                goal_txt, project=args.project,
                approve=_unwatched_approve,
                execute=True,
            )
            print(json.dumps(res, indent=2))
    elif cmd == "inspect":
        import supervisor
        if not sub:
            print(json.dumps(supervisor.list_runs(limit=20), indent=2))
        else:
            print(json.dumps(supervisor.load_checkpoint(sub[0]) or {"error": "run not found"}, indent=2))
    elif cmd == "approve":
        import supervisor
        if not sub:
            die("usage: agx approve <run_id> [step_id]")
        print(json.dumps(supervisor.approve_step(sub[0], step_id=sub[1] if len(sub) > 1 else None), indent=2))
    elif cmd == "cancel":
        import supervisor
        if not sub:
            die("usage: agx cancel <run_id>")
        print(json.dumps(supervisor.cancel_run(sub[0], reason=" ".join(sub[1:]) or "cancelled via CLI"), indent=2))
    elif cmd == "recover":
        import supervisor
        print(json.dumps({"recovered": supervisor.recover_interrupted_runs()}, indent=2))
    elif cmd == "agents":
        import agentsys
        if sub[:1] == ["create"] and len(sub) >= 2:
            print(json.dumps(agentsys.create_agent(sub[1], base_template=sub[2] if len(sub) > 2 else "research"), indent=2))
        elif sub[:1] == ["history"]:
            print(json.dumps(agentsys.agent_history(agent_id=sub[1] if len(sub) > 1 else None), indent=2))
        else:
            print(json.dumps(agentsys.list_agents(), indent=2))
    elif cmd in ("workflow", "workflows"):
        import agent as _ag
        import workflows
        op = sub[0] if sub else "list"
        if op == "templates":
            print(json.dumps(workflows.list_templates(), indent=2))
        elif op == "plan" and len(sub) > 1:
            print(json.dumps(workflows.plan_from_nl(" ".join(sub[1:]), project=args.project), indent=2))
        elif op == "inspect" and len(sub) > 1:
            print(json.dumps(workflows.inspect_workflow(sub[1]), indent=2))
        elif op == "approve" and len(sub) > 1:
            print(json.dumps(workflows.approve_workflow(sub[1]), indent=2))
        elif op == "schedule" and len(sub) > 2:
            print(json.dumps(workflows.schedule_workflow(sub[1], " ".join(sub[2:]), project=args.project), indent=2))
        elif op == "history":
            print(json.dumps(workflows.workflow_history(wid=sub[1] if len(sub) > 1 else None), indent=2))
        elif op == "run" and len(sub) > 1:
            res = workflows.run_workflow(
                sub[1], goal=" ".join(sub[2:]), project=args.project,
                approve=_unwatched_approve,
            )
            print(json.dumps(res, indent=2))
        elif op == "delete" and len(sub) > 1:
            print(json.dumps(workflows.delete_workflow(sub[1]), indent=2))
        else:
            print(json.dumps({"templates": workflows.list_templates(), "saved": workflows.list_workflows()}, indent=2))
    elif cmd in ("workers", "wt"):
        from agx_env.agents import worktrees as wt
        words = list(sub)
        repo = os.getcwd()
        if "--repo" in words:
            i = words.index("--repo")
            repo = words[i + 1] if i + 1 < len(words) else die("--repo needs a folder")
            del words[i:i + 2]
        agent = ""
        if "--agent" in words:
            i = words.index("--agent")
            agent = words[i + 1] if i + 1 < len(words) else die("--agent needs a name (agx workers agents)")
            del words[i:i + 2]
        op = words[0] if words else "list"
        try:
            if op == "agents":
                from agx_env.agents import cli_agents
                sub2 = words[1] if len(words) > 1 else "list"
                if sub2 == "add" and len(words) == 4:
                    r = cli_agents.add(words[2], words[3])
                    print(f"added {words[2]}" + ("" if r["ok"] and r["found"] else " (that program was not found on this computer)") if r["ok"] else f"problem: {r['error']}")
                elif sub2 == "remove" and len(words) == 3:
                    r = cli_agents.remove(words[2])
                    print("removed" if r["ok"] else f"problem: {r['error']}")
                elif sub2 == "list":
                    rows = cli_agents.listing()
                    for a in rows:
                        print(f"{a['name']:16s} {'ok ' if a['found'] else 'MISSING'}  {a['command']}")
                    if not rows:
                        print("no command-line agents registered. Example:\n  agx workers agents add claude-code 'claude -p {task}'")
                else:
                    die('usage: agx workers agents [list | add NAME "COMMAND WITH {task}" | remove NAME]')
            elif op == "run":
                if len(words) < 2:
                    die('usage: agx workers run "task one" "task two" [--repo FOLDER]   (up to %d at once)' % wt.MAX_WORKERS)
                command = None
                if agent:
                    from agx_env.agents import cli_agents
                    try:
                        command = cli_agents.worker_command(agent)
                    except KeyError:
                        die(f"no agent called {agent!r} (agx workers agents)")
                if "--ultrawork" in words:
                    words.remove("--ultrawork")
                    if command is not None:
                        die("--ultrawork uses AGX's own models, so it cannot be combined with --agent")
                    command = [sys.executable, wt.WORKER_MAIN, "--ultrawork"]
                results = wt.run_workers(repo, words[1:], command=command)
                for r in results:
                    print(f"\n== {r.get('branch', '(not started)')}: {r['task'][:80]}")
                    if r.get("error"):
                        print(f"   problem: {r['error']}")
                    if r.get("stat"):
                        print("   " + r["stat"].replace("\n", "\n   "))
                    elif not r.get("error"):
                        print("   no files changed")
                    if r.get("answer"):
                        print("   " + r["answer"][:400].replace("\n", "\n   "))
                print("\nReview: agx workers diff <branch>   Keep: git merge <branch>   Discard: agx workers remove <branch>")
            elif op == "list":
                rows = wt.listing(repo)
                for w in rows:
                    print(f"{w['branch']:34s} {w['head']}  {w['path']}")
                if not rows:
                    print("no worker worktrees for this repository")
            elif op in ("diff", "remove") and len(words) > 1:
                match = [w for w in wt.listing(repo) if words[1] in (w["branch"], w["path"], w["branch"].replace(wt.BRANCH_PREFIX, ""))]
                if not match:
                    die(f"no worker branch {words[1]!r} (agx workers list)")
                if op == "remove":
                    wt.remove(repo, match[0]["path"])
                    print(f"removed {match[0]['branch']}")
                else:
                    base = wt._git(match[0]["path"], "merge-base", "HEAD", wt._git(repo, "rev-parse", "HEAD").strip()).strip()
                    print(wt.diff(repo, match[0]["path"], base)["patch"] or "no changes")
            else:
                die("usage: agx workers [run \"task\" ... | list | diff <branch> | remove <branch>] [--repo FOLDER]")
        except wt.WorktreeError as e:
            die(str(e))
    elif cmd == "workspace":
        import workspaces_os
        ws = (sub[0] if sub else "system").lower()
        if ws == "dev":
            print(json.dumps(workspaces_os.dev_overview(path=sub[1] if len(sub) > 1 else None, project=args.project), indent=2))
        elif ws == "research":
            print(json.dumps(workspaces_os.research_notes("list"), indent=2))
        elif ws == "cyber":
            print(json.dumps(workspaces_os.cyber_challenges("list"), indent=2))
        elif ws == "personal":
            print(json.dumps(workspaces_os.personal_overview(), indent=2))
        else:
            print(json.dumps(workspaces_os.system_overview(), indent=2))
    elif cmd == "proactive":
        import proactive
        if sub[:1] == ["off"]:
            print(json.dumps(proactive.set_config({"enabled": False}), indent=2))
        elif sub[:1] == ["on"]:
            print(json.dumps(proactive.set_config({"enabled": True}), indent=2))
        else:
            print(json.dumps(proactive.scan(), indent=2))
    elif cmd == "audit":
        import security
        print(json.dumps(security.audit_log(limit=50), indent=2))
    elif cmd == "usage":
        import providers
        print(json.dumps({"usage": providers.usage_summary(), "gpu": providers.gpu_stats(),
                          "offline": providers.is_offline()}, indent=2))
    elif cmd == "offline":
        import providers
        if sub[:1] == ["on"]:
            print(json.dumps(providers.set_offline(True), indent=2))
        elif sub[:1] == ["off"]:
            print(json.dumps(providers.set_offline(False), indent=2))
        else:
            print(json.dumps({"offline_mode": providers.is_offline()}, indent=2))
    else:
        one_shot(be, args.model, " ".join(rest))


def cmd_voice(words):
    """agx voice | /voice: talk to AGX using local Faster-Whisper + Kokoro + AGX agent."""
    import json
    import voice
    w = list(words or [])
    if w and w[0] == "status":
        st = voice.status()
        con.print(f"  STT:      {', '.join(st.get('stt_engines') or []) or '[warn]no STT backend (faster-whisper / LocalAI / GROQ_API_KEY)[/warn]'}")
        con.print(f"  TTS:      {', '.join(st['tts']) or '[warn]none[/warn]'} (kokoro={'ready' if st.get('kokoro_ready') else 'off'}, edge={st['edge_voice']})")
        con.print(f"  VAD/Wake: {st.get('vad')} · wake={st.get('wake_word')} ({', '.join(st.get('wake_words') or [])})")
        con.print(f"  Recorder: {st['recorder'] or '[warn]none[/warn]'} · Player: {st['player'] or '[warn]none[/warn]'}")
        gpu = st.get("gpu") or {}
        if gpu:
            con.print(f"  GPU/VRAM: {gpu.get('name')} ({gpu.get('vram_used_mb')}/{gpu.get('vram_total_mb')} MiB used, {gpu.get('vram_free_mb')} MiB free)")
        con.print(f"  HUD:      {st.get('hud_state', 'idle')} · offline={st.get('offline')}")
        return
    if w and w[0] == "health":
        con.print(json.dumps(voice.health_check(), indent=2, default=str))
        return
    if w and w[0] == "models":
        con.print(json.dumps(voice.model_status(), indent=2, default=str))
        return
    if w and w[0] == "warmup":
        con.print(json.dumps(voice.warmup_models(), indent=2, default=str))
        return
    if w and w[0] == "unload":
        con.print(json.dumps(voice.unload_models(), indent=2, default=str))
        return
    if w and w[0] == "config":
        updates = {}
        for tok in w[1:]:
            if "=" in tok:
                k, _, v = tok.partition("=")
                k = k.strip()
                if v.lower() in ("true", "1", "yes"):
                    updates[k] = True
                elif v.lower() in ("false", "0", "no"):
                    updates[k] = False
                else:
                    updates[k] = v
        res = voice.set_voice_config(updates) if updates else voice.voice_config()
        con.print(json.dumps(res, indent=2, default=str))
        return
    if w and w[0] == "say":
        text = " ".join(w[1:]).strip()
        if not text:
            die("usage: agx voice say <text>")
        voice.speak(text)
        return
    auto_vad = False
    once = False
    quiet = False
    wake = False
    duplex = True
    tts_engine = "auto"
    tts_voice = ""
    i = 0
    while i < len(w):
        arg = w[i]
        if arg in ("--auto", "auto", "--vad", "vad"):
            auto_vad = True
        elif arg in ("--wake", "wake"):
            wake = True
            auto_vad = True
        elif arg == "--no-duplex":
            duplex = False
        elif arg == "--once":
            once = True
        elif arg == "--quiet":
            quiet = True
        elif arg == "--tts" and i + 1 < len(w):
            i += 1
            tts_engine = w[i]
        elif arg == "--voice" and i + 1 < len(w):
            i += 1
            tts_voice = w[i]
        elif arg in ("-h", "--help", "help"):
            con.print("  agx voice [--auto] [--wake] [--no-duplex] [--once] [--tts auto|kokoro|piper|localai|edge|groq|espeak] [--voice <name>]")
            con.print("  agx voice status | health | models | warmup | unload | config [k=v ...] | say <text>")
            return
        i += 1
    try:
        voice.run_loop(auto_vad=auto_vad, tts_engine=tts_engine, voice=tts_voice,
                       once=once, quiet=quiet, wake=wake, duplex=duplex)
    except Exception as e:
        die(str(e))



if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit(130)
    except BrokenPipeError:
        pass
