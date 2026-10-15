#!/usr/bin/env python3
"""agx - AGX in your terminal: every free model, images, vision and the crew.

  agx                          chat (Enter sends, Alt+Enter new line, Ctrl+D leaves)
  agx -c                       carry on the last chat
  agx "question"               one answer, streamed; piped text is added:
                                 git diff | agx "review this"
  agx -m code "question"       pick the model: auto, a kind of work (code reason
                               cyber quick write), a size (small big vision) or an
                               exact model such as opencode/big-pickle
  agx img "prompt" [-a 16:9] [-e flux-dev] [-n 2] [--enhance] [-o out.jpg]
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
  agx web | up | down          open the dashboard, start it, stop it

Remote (another machine on your tailnet):
  AGX_URL=https://<machine>.<tailnet>.ts.net AGX_TOKEN=<token> agx
"""
import argparse, base64, io, json, os, re, shutil, subprocess, sys, time
import urllib.error, urllib.request

HOME = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HOME)
STATE = os.path.join(HOME, "state")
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
         "markdown.link": "#4f8cff", "markdown.h1": "bold #edf1f7", "markdown.h2": "bold #edf1f7"}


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


def stream_reply(gen, label="AGX"):
    """Show a reply as it streams, then print it whole as Markdown.
    Returns (text, model, error). Ctrl+C stops it."""
    text, model, error, t0 = "", "", "", time.time()
    if not (RICH and con.is_terminal):
        try:
            for kind, val in gen:
                if kind == "delta":
                    text += val
                    sys.stdout.write(val)
                    sys.stdout.flush()
                elif kind == "model":
                    model = val
                elif kind == "error":
                    error = val
        except KeyboardInterrupt:
            error = "stopped"
        if text and not text.endswith("\n"):
            sys.stdout.write("\n")
        if error and not text:
            err.print(f"agx: {error}")
        return text, model, error

    sh = agxui.Shimmer(detail=lambda: short_model(model))

    def view():
        if not text:
            return sh
        sh.verb = "Writing"
        h = max(6, con.size.height - 5)
        body = Markdown(_fit_tail(text, h, con.size.width - 4), code_theme="monokai")
        g = Table.grid(padding=0)
        g.add_column(width=2)
        g.add_column(ratio=1)
        g.add_row(Text("● ", style="dim"), body)
        return Group(g, Text(""), sh)
    stopped = False
    from rich.live import Live
    with Live(console=con, transient=True, refresh_per_second=24, vertical_overflow="crop",
              get_renderable=view):
        try:
            for kind, val in gen:
                if kind == "model":
                    model = val
                elif kind == "delta":
                    text += val
                elif kind == "error":
                    error = val
        except KeyboardInterrupt:
            stopped = True
            try:
                gen.close()
            except Exception:
                pass
    secs = time.time() - t0
    toks = max(1, len(text) // 4)
    foot = " · ".join(b for b in (short_model(model, full=True), f"{secs:.1f} s",
                                  f"~{toks} tokens" if text else "") if b)
    if text:
        agxui.answer(con, text, foot)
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
    if not (RICH and con.is_terminal):
        yield
        return
    from rich.live import Live
    sh = agxui.Shimmer(verbs=verbs or ["Working"], detail=label, hint="")
    with Live(console=con, transient=True, refresh_per_second=24, get_renderable=lambda: sh):
        yield


# ================================================================== chats on disk
def chat_path(cid):
    return os.path.join(CHATS, f"{cid}.json")


def save_chat(s):
    if not any(m["role"] == "user" for m in s["log"]):
        return
    os.makedirs(CHATS, exist_ok=True)
    first = next((m["content"] for m in s["log"] if m["role"] == "user" and m.get("content")), "image chat")
    s["title"] = re.sub(r"\s+", " ", first)[:70]
    s["at"] = time.strftime("%Y-%m-%d %H:%M")
    with open(chat_path(s["id"]) + ".tmp", "w", encoding="utf-8") as f:
        json.dump(s, f, indent=1)
    os.replace(chat_path(s["id"]) + ".tmp", chat_path(s["id"]))


def list_chats(n=15):
    try:
        names = sorted((x for x in os.listdir(CHATS) if x.endswith(".json")), reverse=True)
    except OSError:
        return []
    out = []
    for x in names[:n]:
        try:
            out.append(json.load(open(os.path.join(CHATS, x), encoding="utf-8")))
        except (OSError, ValueError):
            pass
    return out


def new_chat(model="auto"):
    return {"id": time.strftime("%Y%m%d-%H%M%S"), "model": model, "system": "", "log": [],
            "attach": None, "last_image": None}


def messages_for(s, attach=None):
    """The last turns as API messages; the picture rides on the newest one."""
    turns = [m for m in s["log"] if m.get("kind", "text") == "text" and m.get("content") and not m.get("err")]
    msgs = [{"role": m["role"], "content": m["content"]} for m in turns[-16:]]
    if s.get("system"):
        msgs.insert(0, {"role": "system", "content": s["system"]})
    if attach and msgs and msgs[-1]["role"] == "user":
        msgs[-1]["content"] = [{"type": "text", "text": msgs[-1]["content"]},
                               {"type": "image_url", "image_url": {"url": data_url(attach)}}]
    return msgs


# ================================================================== commands shared by CLI and REPL
ASPECT_WORDS = {"wide": "16:9", "tall": "9:16", "square": "1:1", "landscape": "3:2",
                "portrait": "2:3", "photo": "4:3"}
ENGINE_WORDS = {"fast": "flux-fast", "dev": "flux-dev", "hq": "flux-dev", "free": "pollinations",
                "poll": "pollinations", "hf": "hf-flux"}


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


def cmd_gallery(be, n):
    items = be.gallery(n)
    if not items:
        con.print("[mute]No images yet. Try: agx img \"a lighthouse at dawn\"[/mute]")
        return
    for m in items:
        show_image(m["path"], cols=36)
        con.print(f"  [fg]{m.get('prompt', '')[:90]}[/fg]\n  [mute]{m.get('at', '')} · {caption(m)}[/mute]"
                  f"\n  [dim]{m['path']}[/dim]\n")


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
    con.print("  [mute]Images[/mute]  flux-fast · flux-dev · pollinations · hf-flux   (POST /v1/images/generations)\n")
    ex = f"""curl {base}/chat/completions \\
  -H "Authorization: Bearer $(cat ~/agent-team/state/token)" -H "Content-Type: application/json" \\
  -d '{{"model":"agx/auto","messages":[{{"role":"user","content":"hi"}}],"stream":true}}'

curl {base}/images/generations -H "Authorization: Bearer $(cat ~/agent-team/state/token)" \\
  -H "Content-Type: application/json" -d '{{"prompt":"a red fox","aspect":"16:9","response_format":"url"}}'

from openai import OpenAI
c = OpenAI(base_url="{base}", api_key=open("{STATE}/token").read().strip())
print(c.chat.completions.create(model="agx/code", messages=[{{"role":"user","content":"hi"}}]).choices[0].message.content)"""
    con.print(Markdown("```bash\n" + ex + "\n```", code_theme="monokai") if RICH else ex)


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
    "/img": "draw: /img a fox in snow --wide --dev -n 2 --enhance",
    "/remix": "redraw a picture: /remix [file|last] make it night",
    "/see": "ask about a picture: /see shot.png what is wrong here?",
    "/attach": "attach a picture to your next message",
    "/drop": "remove the attached picture",
    "/model": "switch model: auto, code, reason, quick, small, opencode/big-pickle …",
    "/models": "list every model",
    "/system": "set this chat's instructions (empty clears)",
    "/new": "start a new chat",
    "/retry": "ask the last question again",
    "/copy": "copy the last answer (or /copy img for the last picture's path)",
    "/save": "save this chat as Markdown: /save [file.md]",
    "/history": "your recent chats",
    "/load": "reopen a chat from /history: /load 2",
    "/gallery": "recent images",
    "/status": "providers, sizes and image engines",
    "/crew": "projects and agents",
    "/web": "open the dashboard in the browser",
    "/code": "open the opencode coding agent here",
    "/help": "this list",
    "/exit": "leave (Ctrl+D)",
}
ALIASES = {"/imagine": "/img", "/draw": "/img", "/image": "/img", "/quit": "/exit", "/q": "/exit",
           "/clear": "/new", "/m": "/model", "/h": "/help", "/?": "/help", "/edit": "/remix"}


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
                for c, d in list(COMMANDS.items()):
                    if c.startswith(text):
                        yield Completion(c, -len(text), display_meta=d)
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
            m = re.match(r"^/(see|attach|remix|edit)\s+(\S*)$", text)
            if m:
                yield from paths.get_completions(Document(m.group(2)), ev)
    return C()


def make_box(be, s):
    """The bordered input box (agxui.InputBox), or None to fall back."""
    if not (RICH and sys.stdin.isatty() and sys.stdout.isatty()) or os.environ.get("AGX_SIMPLE"):
        return None
    try:
        def title():
            att = f" · 📎 {os.path.basename(s['attach'])}" if s.get("attach") else ""
            return f"{s['model']}{att}{' · instructions set' if s.get('system') else ''}"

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
        "bottom-toolbar": "noreverse bg:#0e1219 #8392a6", "bt.acc": "bold #4f8cff",
        "bt.fg": "#edf1f7", "bt.dim": "#586676", "prompt": "bold #4f8cff",
        "completion-menu.completion": "bg:#141922 #b9c3d2",
        "completion-menu.completion.current": "bg:#4f8cff #ffffff",
        "completion-menu.meta.completion": "bg:#141922 #586676",
        "completion-menu.meta.completion.current": "bg:#3b6fe0 #ffffff",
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


def banner(be, s):
    if RICH and con.is_terminal:
        con.print()
        agxui.intro(con)
        try:
            ready, engines = be.ready(), be.engines()
        except Exception as e:
            ready, engines = [], []
            con.print(f"  [bad]{e}[/bad]")
        agxui.welcome(con, be.where, ready, engines, s["model"])
        return
    con.print()
    con.print(wordmark())
    try:
        ready = be.ready()
    except Exception as e:
        ready = []
        con.print(f"  [bad]{e}[/bad]")
    names = {"nvidia": "NVIDIA", "opencode": "OpenCode", "openrouter": "OpenRouter", "ollama": "Ollama",
             "ovh": "OVH", "huggingface": "Hugging Face", "github": "GitHub", "gemini": "Gemini",
             "groq": "Groq", "cerebras": "Cerebras", "mistral": "Mistral", "zai": "Z.ai",
             "chatanywhere": "ChatAnywhere"}
    con.print(f"  [mute]chat · images · vision · crew   on {be.where}[/mute]")
    if ready:
        con.print("  [dim]models from[/dim] [fg2]" + " · ".join(names.get(p, p) for p in ready) + "[/fg2]")
    con.print("  [dim]/img to draw · /see a picture · /model to switch · /help · Ctrl+D to leave[/dim]\n")


def ask(be, s, text, attach=None):
    s["log"].append({"role": "user", "content": text, "kind": "text",
                     "image": attach, "at": time.strftime("%H:%M")})
    try:
        msgs = messages_for(s, attach)
    except (OSError, RuntimeError) as e:
        con.print(f"[bad]{e}[/bad]")
        s["log"].pop()
        return
    reply, model, error = stream_reply(be.chat(msgs, s["model"]))
    s["log"].append({"role": "assistant", "content": reply or error, "kind": "text", "model": model,
                     "err": bool(error and not reply)})
    save_chat(s)


def repl(be, s):
    box = make_box(be, s)
    session = None if box else make_session(be, s)
    banner(be, s)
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
        line = line.strip()
        if not line:
            continue
        if box:
            agxui.you(con, line, s.get("attach") if not line.startswith("/") else None)
        if line.startswith("/"):
            if handle(be, s, line) == "exit":
                return
            continue
        # A picture dragged into the terminal arrives as its path.
        first, _, rest = line.partition(" ")
        pic = as_image_path(first) or as_image_path(line)
        if pic:
            s["attach"] = pic
            line = rest.strip() if pic == as_image_path(first) else ""
            if not line:
                con.print(f"[mute]📎 attached {os.path.basename(pic)} - ask about it[/mute]")
                continue
        attach, s["attach"] = s.get("attach"), None
        ask(be, s, line, attach)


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
        if t is not None:
            con.print(t)
        con.print("[dim]Drop a picture into the terminal to attach it. Alt+Enter adds a line.[/dim]\n")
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
        s.clear()
        s.update(new_chat(s.get("model") or "auto"))
        if RICH and con.is_terminal:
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
            text = next((m["content"] for m in reversed(s["log"])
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
        chats = list_chats()
        if not chats:
            con.print("[mute]no saved chats yet[/mute]")
        for i, c in enumerate(chats, 1):
            con.print(f"  [acc]{i:>2}[/acc]  [fg]{c.get('title', '')[:70]}[/fg]  [dim]{c.get('at', '')} · "
                      f"{sum(m['role'] == 'user' for m in c.get('log', []))} messages[/dim]")
        if chats:
            con.print("[dim]  /load <number> to reopen one[/dim]")
    elif cmd == "/load":
        chats = list_chats()
        if not arg.isdigit() or not 1 <= int(arg) <= len(chats):
            con.print("[warn]/load <number from /history>[/warn]")
            return
        c = chats[int(arg) - 1]
        s.clear()
        s.update(new_chat())
        s.update(c)
        s["attach"] = None
        for m in s["log"][-6:]:
            if m["role"] == "user":
                con.print(f"[you]› {m.get('content', '')}[/you]")
            elif m.get("kind") == "image" and m.get("image") and os.path.exists(m["image"]):
                show_image(m["image"], cols=28)
            else:
                con.print(Markdown(m.get("content") or "", code_theme="monokai") if RICH else m.get("content"))
        con.print(f"\n[mute]reopened: {c.get('title', '')}[/mute]\n")
    elif cmd == "/gallery":
        cmd_gallery(be, int(arg) if arg.isdigit() else 6)
    elif cmd == "/status":
        cmd_status(be)
    elif cmd == "/crew":
        cmd_crew()
    elif cmd == "/web":
        subprocess.Popen(["xdg-open", DASH], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        con.print(f"[mute]opening {DASH}[/mute]")
    elif cmd == "/code":
        import providers
        exe = providers.opencode_bin()
        if not exe:
            con.print("[bad]opencode is not installed[/bad]")
            return
        model = providers.opencode_pick()
        subprocess.call([exe] + (["-m", model] if model else []),
                        env=dict(os.environ, OPENCODE_CONFIG=providers.opencode_config()))
        banner(be, s)
    else:
        con.print(f"[warn]unknown command {cmd}[/warn] [dim]- /help lists them[/dim]")


# ================================================================== entry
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
    text, _, error = stream_reply(be.chat(msgs, model))
    if error and not text:
        sys.exit(1)


def main(argv):
    g = argparse.ArgumentParser(add_help=False)
    g.add_argument("-m", "--model", default=os.environ.get("AGX_MODEL", "auto"))
    g.add_argument("-c", "--continue", dest="cont", action="store_true")
    g.add_argument("--remote")
    g.add_argument("--token")
    g.add_argument("-h", "--help", action="store_true")
    args, rest = g.parse_known_args(argv)
    if args.help or rest[:1] in (["help"], ["--help"]):
        print(__doc__.strip())
        return
    cmd = rest[0] if rest else ""
    sub = rest[1:]

    if cmd in ("up", "down"):
        r = subprocess.run(["systemctl", "--user", "start" if cmd == "up" else "stop", "agent-dashboard"])
        con.print(f"[mute]dashboard {'started' if cmd == 'up' else 'stopped'}[/mute]" if r.returncode == 0
                  else "[bad]systemctl failed[/bad]")
        return
    if cmd == "web":
        subprocess.Popen(["xdg-open", DASH], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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

    be = backend(args)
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
    elif cmd == "chat" or (not cmd and sys.stdin.isatty()):
        s = new_chat(args.model)
        if args.cont:
            chats = list_chats(1)
            if chats:
                s.update(chats[0])
                s["attach"] = None
        if args.model != "auto":
            s["model"] = args.model
        repl(be, s)
    else:
        one_shot(be, args.model, " ".join(rest))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit(130)
    except BrokenPipeError:
        pass
