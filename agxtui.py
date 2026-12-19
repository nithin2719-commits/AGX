"""The full-screen agx: the conversation fills the terminal window and
scrolls inside it, the input box stays at the bottom, and the whole screen is
redrawn from the conversation itself on every change, so resizing the window,
switching tabs or a reply longer than the screen never leaves anything
behind.

    ┌──────────────────────────────────────────────────────────┐
    │ welcome card · messages · replies · tool steps · output  │  scrolls: wheel, PgUp/PgDn
    │                                                          │
    │ ✕ Writing…  model · 3s · esc to stop                     │  status
    │ ╭─ ✕ auto ───────────────────────────────────────────╮   │
    │ │ › message                                          │   │  input
    │ ╰────────────────────────────────────────────────────╯   │
    │  agx  2 messages · local          enter send · / cmds    │  hints
    └──────────────────────────────────────────────────────────┘

agx.py stays in charge of what happens; this module only draws it. Output
that agx prints with Rich while the app runs is captured into the
conversation, and the work for each message runs in a thread so the screen
keeps drawing, scrolling and taking input (a message typed while a reply is
still coming is queued).
"""
import asyncio, io, math, os, queue, random, re, shutil, subprocess, sys, threading, time

from prompt_toolkit.application import Application, get_app
from prompt_toolkit.data_structures import Point
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import ANSI, to_formatted_text
from prompt_toolkit.history import FileHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import ConditionalContainer, Float, FloatContainer, HSplit, Layout, VSplit, Window
from prompt_toolkit.layout.controls import FormattedTextControl, UIContent, UIControl
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.menus import CompletionsMenu
from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
from prompt_toolkit.layout.utils import explode_text_fragments
from prompt_toolkit.mouse_events import MouseButton, MouseEventType
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.styles import Style
from prompt_toolkit.widgets import TextArea
from rich.color import ColorType
from rich.console import Console, Group
from rich.padding import Padding
from rich.syntax import Syntax
from rich.text import Text
from rich.theme import Theme

import agxui
from agxui import BLUE, DIM, FG, FG2, LINE, MUTE

MARGIN = 1                       # columns left of everything in the conversation
_STYLES = {}


def pt_style(st):
    """A Rich style as a prompt_toolkit style string (cached)."""
    if st is None:
        return ""
    got = _STYLES.get(st)
    if got is not None:
        return got
    parts = []
    if st.color is not None and st.color.type != ColorType.DEFAULT:
        parts.append("fg:" + st.color.get_truecolor().hex)
    if st.bgcolor is not None and st.bgcolor.type != ColorType.DEFAULT:
        parts.append("bg:" + st.bgcolor.get_truecolor(foreground=False).hex)
    for flag in ("bold", "italic", "underline", "strike", "reverse"):
        if getattr(st, flag):
            parts.append(flag)
    _STYLES[st] = out = " ".join(parts)
    return out


# ------------------------------------------------------------------ items
class Item:
    """One thing in the conversation. lines(ui, width) returns fragment lines;
    most items cache them per width, so only what changed is re-rendered."""
    gap = True                   # a blank line after it

    def __init__(self):
        self.cache = {}

    def lines(self, ui, width):
        got = self.cache.get(width)
        if got is None:
            got = self.cache[width] = self.build(ui, width)
        return got

    def build(self, ui, width):
        return []


class Card(Item):
    """The home screen: the logo bounces in, then hops under a passing light
    every few seconds while nothing else is on the screen."""
    EVERY = 6.0

    def __init__(self, info):
        super().__init__()
        self.info, self.t0 = info, time.time()

    def _t(self):
        return (time.time() - self.t0) * agxui.SPEED

    def animating(self):
        return agxui.animate() and self._t() < agxui.Logo.DURATION

    def idle(self, ui):
        """Seconds into an idle beat, or None between beats and once chatting."""
        if not agxui.animate() or len(ui.items) != 1:
            return None
        p = self._t() - agxui.Logo.DURATION - 2.5
        if p < 0:
            return None
        p %= self.EVERY
        return p if p < agxui.Logo.IDLE else None

    def lines(self, ui, width):
        idle = self.idle(ui)
        if self.animating() or idle is not None or self.info.get("pending"):
            t = self._t()
            return ui.render(agxui.home(self.info, t if t < agxui.Logo.DURATION else None, idle, width), width)
        return super().lines(ui, width)

    def build(self, ui, width):
        return ui.render(agxui.home(self.info, width=width), width)


class User(Item):
    """What you sent: a soft band across the width with a blue ›."""

    def __init__(self, text, attach=None):
        super().__init__()
        self.text, self.attach = text, attach

    def build(self, ui, width):
        t = Text.assemble(("› ", f"bold {BLUE}"), (self.text, FG))
        if self.attach:
            t.append(f"  📎 {os.path.basename(self.attach)}", style=MUTE)
        return ui.render(Padding(t, (0, 1), style="on #141b27", expand=True), width)


class Ansi(Item):
    """Output agx printed (a table, a list, a message), kept as it was drawn."""

    def __init__(self):
        super().__init__()
        self.rows = []

    def add(self, text):
        text = re.sub(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)", "", text)        # links
        text = re.sub(r"\x1b\[\?[0-9;]*[hl]|\x1b\[[0-9;]*[ABCDJKH]", "", text)  # cursor moves
        line = []
        for style, frag in to_formatted_text(ANSI(text)):
            parts = frag.split("\n")
            for i, p in enumerate(parts):
                if i:
                    self.rows.append(line)
                    line = []
                if p:
                    line.append((style, p))
        if line:
            self.rows.append(line)
        self.cache.clear()

    def build(self, ui, width):
        return list(self.rows)


def kitty_images():
    """Full-resolution pictures inside the app: kitty draws an image wherever
    its Unicode placeholder characters are, so they scroll and redraw with the
    text. Needs kitty and its `kitten` helper; otherwise half blocks."""
    t = os.environ.get("TERM", "")
    return bool(not os.environ.get("TMUX") and not os.environ.get("AGX_NO_IMAGES") and shutil.which("kitten")
                and (os.environ.get("KITTY_WINDOW_ID") or "kitty" in t))


def window_pixels():
    """(columns, rows, width px, height px) of the real terminal, or None."""
    try:
        import fcntl, struct, termios
        r, c, w, h = struct.unpack("HHHH", fcntl.ioctl(sys.__stdout__.fileno(), termios.TIOCGWINSZ, b"\0" * 8))
        return (c, r, w, h) if w and h else None
    except Exception:
        return None


def kitty_place(path, cols, max_rows):
    """Upload a picture to kitty once and return (upload codes, placeholder
    rows as fragments), or None. Each row is ordinary text whose colour
    carries the image id, so prompt_toolkit can draw it like any other line."""
    size = window_pixels()
    if not size:
        return None
    iid = random.randint(1 << 16, (1 << 24) - 1)
    try:
        out = subprocess.run(["kitten", "icat", "--unicode-placeholder", "--use-window-size", ",".join(map(str, size)),
                              "--transfer-mode=stream", "--stdin=no", f"--place={cols}x{max_rows}@0x0",
                              f"--image-id={iid}", path],
                             capture_output=True, timeout=30, stdin=subprocess.DEVNULL).stdout.decode("utf-8", "replace")
    except Exception:
        return None
    end = out.rfind("\x1b\\")
    if end < 0 or "\x1b_G" not in out:
        return None
    upload, rest = out[:end + 2].lstrip("\r"), out[end + 2:]
    m = re.search(r"\x1b\[38[:;]2[:;](\d+)[:;](\d+)[:;](\d+)m", rest)
    colour = "fg:#%02x%02x%02x" % tuple(int(x) for x in m.groups()) if m else "fg:#%06x" % iid
    rows = []
    for ln in rest.split("\n"):
        text = re.sub(r"\x1b\[[0-9;:?]*[A-Za-z]|\x1b[78]|\r", "", ln)
        if text.strip():
            rows.append([("", "  "), (colour, text)])
    return (upload, rows, iid) if rows else None


class Picture(Item):
    """A picture: full resolution in kitty, half blocks anywhere else."""

    def __init__(self, path, cols=None):
        super().__init__()
        self.path, self.cols = path, cols
        self.kitty, self.sent = None, False

    def prepare(self, ui, width):
        """Upload it to kitty now (in the worker), so drawing never waits."""
        if ui.kitty:
            cols = max(16, min(self.cols or 72, width - 4))
            self.kitty = kitty_place(self.path, cols, max(6, int(ui.view_h * 0.7)))
            if self.kitty:
                ui.images.append(self.kitty[2])

    def build(self, ui, width):
        if self.kitty:
            upload, rows, _ = self.kitty
            if not self.sent:                    # the upload never moves the cursor, so it can go out mid-frame
                ui.app.output.write_raw(upload)
                self.sent = True
            return rows
        try:
            from PIL import Image
            im = Image.open(self.path).convert("RGB")
        except Exception:
            return [[("fg:" + DIM, f"  [picture: {self.path}]")]]
        w = max(8, min(self.cols or 80, width - 4))
        h = max(2, int(im.height * w / im.width / 2) * 2)
        im = im.resize((w, h))
        px = im.load()
        rows = []
        for y in range(0, h, 2):
            line = [("", "  ")]
            for x in range(w):
                a, b = px[x, y], px[x, y + 1]
                line.append((f"fg:#{a[0]:02x}{a[1]:02x}{a[2]:02x} bg:#{b[0]:02x}{b[1]:02x}{b[2]:02x}", "▀"))
            rows.append(line)
        return rows


class Reply(Item):
    """An answer as it streams: text, tool steps and program output in the
    order they happened. Finished Markdown blocks are rendered once."""

    def __init__(self):
        super().__init__()
        self.parts = []          # ["md", text] or ["note", renderable]
        self.footer = None
        self.blocks = {}         # (source, width) -> lines

    def write(self, delta):
        if self.parts and self.parts[-1][0] == "md":
            self.parts[-1][1] += delta
        else:
            self.parts.append(["md", delta])

    def note(self, renderable):
        self.parts.append(["note", renderable])

    def todo(self, renderable):
        """The checklist: one copy, moved down to where the work is now."""
        self.parts = [p for p in self.parts if p[0] != "todo"] + [["todo", renderable]]

    def _md(self, ui, text, width, first):
        out, lines = [], text.split("\n")
        found = agxui.blocks(text) if text.strip() else []
        for i, (a, b, kind, _) in enumerate(found):
            src = "\n".join(lines[a:b if i < len(found) - 1 else len(lines)])
            key = (src, width)
            got = self.blocks.get(key) if i < len(found) - 1 else None
            if got is None:
                got = agxui.trim(ui.render(agxui.MD(src, code_theme="monokai"), width - 2))
                if i < len(found) - 1:
                    self.blocks[key] = got
            if out:
                out.append([])
            out += got
        dot = [("fg:" + BLUE + " bold", "● ")]
        return [(dot if (first and j == 0) else [("", "  ")]) + ln for j, ln in enumerate(out)]

    def lines(self, ui, width):
        out, first = [], True
        with ui.lock:                            # the worker is still writing to it
            parts = [list(p) for p in self.parts]
        for kind, val in parts:
            if kind == "md":
                got = self._md(ui, val, width, first)
                if got:
                    if out:
                        out.append([])
                    out += got
                    first = False
            else:
                out += ui.render(val, width)
        if self.footer:
            out.append([("fg:" + DIM, "  ⎿  " + self.footer)])
        return out


# ------------------------------------------------------------------ captured output
class Capture(io.TextIOBase):
    """Stands in for stdout/stderr while the app runs: whole lines become
    an Ansi item in the conversation instead of being written over it."""

    def __init__(self, ui):
        self.ui, self.buf, self.lock = ui, "", threading.Lock()

    def writable(self):
        return True

    def isatty(self):
        return False

    def write(self, s):
        with self.lock:                          # the worker and helper threads may print at once
            self.buf += s
            if "\n" not in self.buf:
                return len(s)
            done, _, self.buf = self.buf.rpartition("\n")
        self.ui.add_output(done + "\n")
        return len(s)

    def flush(self):
        with self.lock:
            text, self.buf = self.buf, ""
        if text:
            self.ui.add_output(text + "\n")

    def fileno(self):
        raise io.UnsupportedOperation("captured")


# ------------------------------------------------------------------ the view
PLACEHOLDER = "\U0010eeee"                     # a cell of a kitty picture
SELECTED = " bg:#2b4f8a"


def cells(line):
    """(style, char, column, width) for each character of a fragment line."""
    out, col = [], 0
    for frag in explode_text_fragments(line):
        style, ch = frag[0], frag[1]
        w = get_cwidth(ch)
        out.append((style, ch, col, w))
        col += w
    return out


class ChatView(UIControl):
    """The scrolling conversation. `ui.top` is None while following the
    newest line, or the first line shown once you scroll up.

    The app takes the mouse (for the wheel), so the terminal cannot select
    text itself; this does it instead: drag to select, double-click for a
    word, triple-click for a line, and the text is copied on release."""

    def __init__(self, ui):
        self.ui = ui
        self.sel = None                          # [anchor, head], each (line, column) in the whole conversation
        self.dragging = False
        self.clicks = (0.0, None, 0)             # time, place and count of the last click
        self.lines = []

    def _range(self):
        a, b = self.sel
        return (a, b) if a <= b else (b, a)

    def _mark(self, n, line):
        lo, hi = self._range()
        return [(st + SELECTED if lo <= (n, col) <= hi else st, ch) for st, ch, col, w in cells(line)]

    def selected_text(self):
        lo, hi = self._range()
        out = []
        for n in range(lo[0], min(hi[0], len(self.lines) - 1) + 1):
            text, after_pic = "", False
            for st, ch, col, w in cells(self.lines[n]):
                if ch == PLACEHOLDER:
                    after_pic = True
                    continue
                if after_pic and w == 0:         # the picture's row and column marks
                    continue
                after_pic = False
                if lo <= (n, col) <= hi:
                    text += ch
            start_col = lo[1] if n == lo[0] else 0
            if start_col <= MARGIN + 3:          # the line's start: drop the reply gutter and the code rule
                text = re.sub(r"^ ?(?:● |  )?(?:│ ?)?", "", text)
            out.append(text.rstrip())
        return "\n".join(out).strip("\n")

    def _word(self, n, col):
        row = cells(self.lines[n]) if 0 <= n < len(self.lines) else []
        idx = next((i for i, c in enumerate(row) if c[2] <= col < c[2] + max(1, c[3])), None)
        if idx is None:
            return None
        word = lambda c: c[1].isalnum() or c[1] in "_-./:~@#%+="
        if not word(row[idx]):
            return [(n, row[idx][2]), (n, row[idx][2])]
        i = j = idx
        while i > 0 and word(row[i - 1]):
            i -= 1
        while j < len(row) - 1 and word(row[j + 1]):
            j += 1
        return [(n, row[i][2]), (n, row[j][2])]

    def copy(self):
        text = self.selected_text()
        if not text.strip():
            return
        ui = self.ui

        def run():
            ok = False
            try:
                ok = ui.agx.copy_text(text)
            except Exception:
                pass
            if not ok:                           # no clipboard tool: ask the terminal to copy it (OSC 52)
                import base64
                ui.app.output.write_raw("\x1b]52;c;" + base64.b64encode(text.encode()).decode() + "\x07")
                ui.app.output.flush()
            ui.toast(f"copied {len(text)} character{'s' if len(text) != 1 else ''}")
        threading.Thread(target=run, daemon=True).start()

    def is_focusable(self):
        return False

    def create_content(self, width, height):
        ui = self.ui
        ui.view_h = height
        lines = ui.all_lines(width)
        total = len(lines)
        ui.total = total
        top = max(0, total - height) if ui.top is None else max(0, min(ui.top, max(0, total - height)))
        if ui.top is not None and top >= total - height:
            ui.top = None                       # back at the bottom: follow again
        ui.home_shown = top < ui.home_rows
        ui.view_top, self.lines = top, lines
        shown = lines[top:top + height]
        if self.sel:
            lo, hi = self._range()
            shown = [self._mark(top + i, ln) if lo[0] <= top + i <= hi[0] else ln for i, ln in enumerate(shown)]
        return UIContent(get_line=lambda i: shown[i], line_count=len(shown), show_cursor=False)

    def mouse_handler(self, ev):
        ui, kind = self.ui, ev.event_type
        if kind == MouseEventType.SCROLL_UP:
            ui.scroll(-3)
            return None
        if kind == MouseEventType.SCROLL_DOWN:
            ui.scroll(3)
            return None
        y = max(0, min(ev.position.y, ui.view_h - 1))
        here = (min(ui.view_top + y, max(0, len(self.lines) - 1)), max(0, ev.position.x))
        if kind == MouseEventType.MOUSE_DOWN and ev.button == MouseButton.LEFT:
            t, where, count = self.clicks
            count = count + 1 if time.time() - t < 0.45 and where == here else 1
            self.clicks = (time.time(), here, count)
            if count == 2:                       # a word
                self.sel, self.dragging = self._word(*here), False
                self.copy()
            elif count >= 3:                     # the whole line
                self.sel, self.dragging = [(here[0], 0), (here[0], 10 ** 6)], False
                self.copy()
            else:
                self.sel, self.dragging = [here, here], True
        elif kind == MouseEventType.MOUSE_MOVE and self.dragging and self.sel:
            if ev.position.y <= 0:               # dragging past the edge scrolls
                ui.scroll(-1)
            elif ev.position.y >= ui.view_h - 1:
                ui.scroll(1)
            self.sel[1] = here
        elif kind == MouseEventType.MOUSE_UP:
            if self.dragging:
                self.dragging = False
                if self.sel and self.sel[0] != self.sel[1]:
                    self.copy()
                else:
                    self.sel = None              # a plain click clears the selection
        else:
            return NotImplemented
        ui.refresh()
        return None


class VoiceMode:
    """Talking to AGX in the terminal: listen (voice activity), transcribe, send it through the normal chat (so the
    same models, tools and approvals apply), and speak the reply as it streams in.

    The sphere follows real sound: the microphone's loudness while listening, and while speaking the loudness of
    the very clip being played (its envelope, read from the audio before it plays). A clip that cannot be read
    (not WAV) gives a steady pulse instead. One thing at a time: AGX does not listen while it speaks; space stops it.
    `io` holds the pieces that touch hardware, so the loop can be tested without a microphone or speakers."""
    EXIT_WORDS = ("exit", "quit", "stop voice", "goodbye", "leave voice")

    def __init__(self, ui, io=None):
        self.ui = ui
        self.io = io or self.default_io()
        self.state, self.you, self.said, self.note = "connecting", "", "", ""
        self.mic, self.muted, self.active, self.pulse = 0.0, False, False, False
        self.env = None                          # (start time, seconds a step, [levels]) of the clip playing
        self.speaker = None
        self.thread = None

    @staticmethod
    def default_io():
        import voice
        return {"status": voice.status, "record": voice.record_vad, "transcribe": voice.transcribe_file,
                "speaker": lambda play: voice.StreamingSpeaker(play_fn=play), "play": voice.play_audio,
                "stop": voice.stop_speaking}

    # -- the sound level the sphere shows
    def level(self, now=None):
        now = time.time() if now is None else now
        if self.state == "listening":
            return self.mic
        if self.state == "speaking":
            if self.env:
                t0, step, env = self.env
                i = int((now - t0) / step)
                return env[i] if 0 <= i < len(env) else 0.0
            if self.pulse:
                return .2 + .1 * math.sin(now * 5)
        return 0.0

    @staticmethod
    def envelope(data, ext, step=.03):
        """Loudness of a WAV clip every `step` seconds, 0..1 (its own peak is 1); None for anything else."""
        if ext != "wav" or not data:
            return None
        import array, wave
        try:
            with wave.open(io.BytesIO(data)) as w:
                if w.getsampwidth() != 2:
                    return None
                rate, ch = w.getframerate(), w.getnchannels()
                pcm = array.array("h", w.readframes(w.getnframes()))
        except (wave.Error, EOFError):
            return None
        n = max(1, int(rate * step) * ch)
        out = []
        for i in range(0, len(pcm), n):
            part = pcm[i:i + n]
            out.append(math.sqrt(sum(v * v for v in part) / len(part)) if part else 0.0)
        top = max(out) if out else 0
        return [min(1.0, v / top) for v in out] if top else None

    def _on_mic(self, rms):
        self.mic = min(1.0, rms / 2200.0)

    def _play(self, data, ext="wav", epoch=None):
        env = self.envelope(data, ext)
        self.pulse = env is None
        self.state = "speaking"
        self.env = (time.time(), .03, env) if env else None
        try:
            return self.io["play"](data, ext=ext, epoch=epoch)
        finally:
            self.env, self.pulse = None, False

    # -- the conversation
    def start(self):
        if self.active:
            return
        self.active = True
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def leave(self):
        self.active = False
        self.interrupt()

    def toggle_mute(self):
        self.muted = not self.muted

    def interrupt(self):
        """Stop AGX: the reply that is coming and the voice that is speaking."""
        sp = self.speaker
        if sp is not None:
            try:
                sp.abort()
            except Exception:
                pass
        try:
            self.io["stop"]()
        except Exception:
            pass
        if self.ui.busy:
            self.ui.stop_ev.set()

    def loop(self):
        import tempfile
        try:
            st = self.io["status"]()
        except Exception as e:
            st = {"recorder": None, "error": str(e)}
        if not st.get("recorder"):
            self.state, self.note = "error", "No microphone recorder found: install pipewire (pw-record) or alsa-utils (arecord)."
            return
        wav = os.path.join(tempfile.gettempdir(), f"agx-voice-{os.getpid()}.wav")
        while self.active:
            if self.muted:
                self.state, self.mic = "muted", 0.0
                time.sleep(.15)
                continue
            self.state, self.mic = "listening", 0.0        # a note ("didn't catch that") stays until the next words
            try:
                got = self.io["record"](wav, on_level=self._on_mic, stop=lambda: not self.active or self.muted)
            except Exception as e:
                self.state, self.note = "error", f"The microphone stopped: {e}"
                return
            if not self.active:
                break
            if not got:
                continue
            self.state, self.mic, self.note = "transcribing", 0.0, ""
            try:
                text = (self.io["transcribe"](got) or "").strip()
            except Exception as e:
                text, self.note = "", f"Could not turn that into text: {e}"
            finally:
                try:
                    os.unlink(got)
                except OSError:
                    pass
            if not text:
                self.note = self.note or "I didn't catch that. Say it again."
                continue
            if text.lower().strip(" .!?,") in self.EXIT_WORDS:
                self.active = False
                break
            self.you, self.said, self.state = text, "", "thinking"
            self.speaker = self.io["speaker"](self._play)
            self.ui.voice_turn(text)                     # the normal chat; blocks until the reply is in
            sp, self.speaker = self.speaker, None
            if sp is not None and self.active:
                try:
                    sp.finish()                          # until the last word has been spoken
                except Exception:
                    pass
        self.state = "off"
        self.ui.voice_left()

    # -- what the reply streams in
    def heard(self, text):
        self.said = (self.said + text)[-600:]
        sp = self.speaker
        if sp is not None:
            sp.feed(text)


class TUI:
    def __init__(self, agx, be, s):
        self.agx, self.be, self.s = agx, be, s
        self.items, self.lock = [], threading.RLock()
        self.top, self.view_h, self.total = None, 20, 0
        self.busy, self.status, self.queue = False, None, []
        self.ask_state = None                    # a question waiting for y/n/a
        self.reply = None                        # the reply streaming in now
        self.home_rows, self.home_shown = 0, True    # the home card's height, and whether any of it is on screen
        self.kitty, self.images, self.width = kitty_images(), [], 100
        self.toast_msg, self.view_top = None, 0
        self.stop_ev = threading.Event()
        self.last_cc = 0.0
        self.note_text = ""
        self.out_item = None                     # the Ansi item output is going into
        self.sphere, self.flow, self.flow_t, self.orb_lvl = agxui.DustSphere(), 0.0, 0.0, 0.0
        self.voice, self.big_sphere, self.voice_lvl = None, None, 0.0
        self.rcon = Console(file=io.StringIO(), force_terminal=True, color_system="truecolor",
                            theme=Theme(agx.THEME), highlight=False, width=100)
        self.app = self._build()

    # -- the dust sphere: shown while a reply is being worked on, where the window is wide enough not to cover text
    ORB_COLS, ORB_ROWS, ORB_MIN_COLS, ORB_MIN_ROWS = 22, 9, 128, 24

    def note_flow(self, n):
        """Text arriving: the sphere swells with how fast it comes (characters a second, smoothed), not with a made-up wave."""
        now = time.time()
        self.flow = self.flow * math.exp(-(now - self.flow_t) / .6) + n
        self.flow_t = now

    def orb(self):
        """(mode, level) for the sphere, or None when nothing is going on."""
        sh = self.status
        if not self.busy or sh is None:
            return None
        verb = sh.verb
        if verb == "Writing":
            rate = self.flow * math.exp(-(time.time() - self.flow_t) / .6) / .6
            return "writing", min(1.0, rate / 90)
        if verb and verb in self.agx.TOOL_VERB.values():
            return "tool", .2
        return "thinking", 0.0

    # -- voice: the conversation by voice, with a big sphere in the middle of the terminal
    VOICE_WORDS = {"connecting": "Starting", "listening": "Listening", "transcribing": "Catching that", "thinking": "Thinking",
                   "speaking": "Speaking", "muted": "Microphone off", "error": "Voice stopped", "off": "Voice off"}

    def voicing(self):
        return self.voice is not None and self.voice.active or (self.voice is not None and self.voice.state == "error")

    def voice_start(self, io=None):
        if self.voice is not None and self.voice.active:
            return
        self.voice = VoiceMode(self, io)
        self.big_sphere = self.big_sphere or agxui.DustSphere(points=1600, dust=70)
        self.voice.start()
        self.refresh()

    def voice_stop(self):
        if self.voice is not None:
            self.voice.leave()
            if self.voice.state == "error":
                self.voice = None
        self.refresh()

    def voice_left(self):
        """The voice loop ended (by a spoken goodbye, or esc)."""
        if self.voice is not None and self.voice.state != "error":
            self.voice = None
        self.refresh()

    def voice_turn(self, text):
        """Send what was said as a message, as if typed, and wait for the reply to finish."""
        self.top = None
        self.submit(text)
        while self.busy:
            time.sleep(.05)

    def voice_fragments(self):
        v = self.voice
        if v is None:
            return []
        try:
            size = get_app().output.get_size()
            cols, rows = size.columns, size.rows
        except Exception:
            cols, rows = 100, 32
        h = max(12, rows - 3)
        sr = max(6, min(h - 9, 24))
        sc = min(cols - 4, int(sr * 2.3))
        want = v.level()
        self.voice_lvl += (want - self.voice_lvl) * (.5 if want > self.voice_lvl else .12)
        mode = {"connecting": "idle", "off": "idle"}.get(v.state, v.state)
        art = self.big_sphere.frame(time.time(), self.voice_lvl, mode, sc, sr, scale=.3)
        tone = "#%02x%02x%02x" % agxui.DustSphere.TONES.get(mode, agxui.DustSphere.TONES["idle"])
        width = min(cols - 6, 72)

        def wrap(text, n):
            words, lines, cur = text.split(), [], ""
            for w in words:
                if cur and len(cur) + 1 + len(w) > width:
                    lines.append(cur)
                    cur = w
                else:
                    cur = (cur + " " + w).strip()
            if cur:
                lines.append(cur)
            return lines[-n:]
        below = []
        if v.you and v.state in ("thinking", "speaking", "transcribing"):
            below += [[("fg:" + MUTE, line)] for line in wrap("You: " + v.you, 1)]
        if v.note:
            below += [[("#fbbf24", line)] for line in wrap(v.note, 2)]
        elif v.said and v.state in ("thinking", "speaking"):
            below += [[("fg:" + FG + " bold", line)] for line in wrap(v.said.replace("\n", " "), 2)]
        word = self.VOICE_WORDS.get(v.state, v.state)
        below += [[("", "")], [("fg:" + tone, word)], [("", "")]]
        keys = [("space", "stop"), ("m", "unmute" if v.muted else "mute"), ("esc", "leave voice")] if v.state != "error" else [("esc", "close")]
        hint = []
        for k, label in keys:
            hint += [("class:key", k), ("class:hint", f" {label}   ")]
        below.append(hint)
        block = len(art) + 1 + len(below)
        out = [("", "\n" * max(0, (h - block) // 2))]
        for line in art:
            out += [("", " " * max(0, (cols - sc) // 2))] + line + [("", "\n")]
        out.append(("", "\n"))
        for line in below:
            n = sum(get_cwidth(t) for _, t in line)
            out += [("", " " * max(0, (cols - n) // 2))] + line + [("", "\n")]
        return out

    def orb_visible(self):
        try:
            size = get_app().output.get_size()
        except Exception:
            return False
        return (self.orb() is not None and agxui.animate() and not self.ask_state and not self.voicing()
                and size.columns >= self.ORB_MIN_COLS and size.rows >= self.ORB_MIN_ROWS)

    def orb_fragments(self):
        got = self.orb()
        if got is None:
            return []
        mode, lvl = got
        self.orb_lvl += (lvl - self.orb_lvl) * (.5 if lvl > self.orb_lvl else .12)
        out = []
        for i, line in enumerate(self.sphere.frame(time.time(), self.orb_lvl, mode, self.ORB_COLS, self.ORB_ROWS)):
            out += line + ([("", "\n")] if i < self.ORB_ROWS - 1 else [])
        return out

    # -- drawing helpers
    def render(self, renderable, width):
        opts = self.rcon.options.update(width=max(10, width), height=None)
        out = []
        for ln in self.rcon.render_lines(renderable, opts, pad=False):
            # no-break spaces only steer wrapping; prompt_toolkit would underline them
            frags = [(pt_style(x.style), x.text.replace("\xa0", " ")) for x in ln if not x.control]
            while frags and not frags[-1][1].strip() and "bg:" not in frags[-1][0]:
                frags.pop()
            out.append(frags)
        return out

    def all_lines(self, width):
        self.width = width
        inner = max(1, width - MARGIN - 1)
        self.agx.con.width = self.agx.err.width = inner
        pad = [("", " " * MARGIN)]
        out = []
        with self.lock:
            items = list(self.items)
        for it in items:
            try:
                got = it.lines(self, inner)
            except Exception as e:                # never let one item break the screen
                got = [[("fg:#f87171", f"  (could not draw this: {e})")]]
            if it is items[0]:
                self.home_rows = len(got) if isinstance(it, Card) else 0
            out += [pad + ln for ln in got]
            if it.gap and got:
                out.append([])
        return out

    def scroll(self, n):
        if self.top is None:
            if n >= 0:
                return
            self.top = max(0, self.total - self.view_h)
        self.top = max(0, self.top + n)
        if self.top >= self.total - self.view_h:
            self.top = None
        self.app.invalidate()

    def toast(self, text, secs=2.0):
        """A short note in the status line, e.g. after copying."""
        self.toast_msg = (text, time.time() + secs)
        self.refresh()
        try:
            self.app.loop.call_soon_threadsafe(self.app.loop.call_later, secs + 0.1, self.refresh)
        except Exception:
            pass

    def refresh(self):
        try:
            self.app.invalidate()
        except Exception:
            pass

    # -- the conversation
    def add(self, item):
        with self.lock:
            self.items.append(item)
            self.out_item = None
        self.refresh()
        return item

    def add_output(self, text):
        with self.lock:
            if self.out_item is None or not self.items or self.items[-1] is not self.out_item:
                self.out_item = Ansi()
                self.items.append(self.out_item)
            self.out_item.add(text)
        self.refresh()

    def note(self, renderable):
        """Put something in the reply being written (the code the assistant
        wants to run, so it sits right above that code's output)."""
        with self.lock:
            if self.reply is not None:
                self.reply.note(renderable)
            else:
                r = Reply()
                r.note(renderable)
                self.items.append(r)
                self.out_item = None
        self.refresh()

    def add_user(self, text, attach=None):
        self.add(User(text, attach))

    def add_picture(self, path, cols=None):
        pic = Picture(path, cols)
        pic.prepare(self, max(20, self.width - MARGIN - 1))
        self.add(pic)

    def add_card(self, info, fetch=None):
        card = self.add(Card(info))
        if fetch:
            info["pending"] = True

            def run():
                try:
                    info.update(fetch())
                except Exception as e:
                    info["error"] = str(e)
                info.pop("pending", None)
                card.cache.clear()
                self.refresh()
            threading.Thread(target=run, daemon=True).start()

    def clear(self):
        with self.lock:
            self.items, self.out_item, self.top = [], None, None
        self.refresh()

    def replay(self, log, n=8):
        """Show the end of a reopened chat."""
        for m in log[-n:]:
            if m["role"] == "user":
                self.add_user(m.get("content", ""), m.get("image"))
            elif m.get("kind") == "image" and m.get("image") and os.path.exists(m["image"]):
                self.add_picture(m["image"], 40)
            else:
                r = Reply()
                r.write(m.get("content") or "")
                r.footer = self.agx.short_model(m["model"], full=True) if m.get("model") else None
                self.add(r)

    # -- questions from the worker
    def confirm(self, question, keys="yna", explicit=False):
        """Ask a y/n(/a) question at the bottom and wait for the key. `explicit`: Enter is not a yes."""
        ev = threading.Event()
        self.ask_state = {"q": question, "ev": ev, "ans": "n", "keys": keys, "explicit": explicit}
        self.refresh()
        while not ev.wait(0.5) and not getattr(self, "done", False):
            pass
        ans = self.ask_state["ans"]
        self.ask_state = None
        self.refresh()
        return ans

    def answer(self, key):
        st = self.ask_state
        if st:
            st["ans"] = key
            st["ev"].set()

    # -- a reply streaming in (called from agx.stream_reply in the worker)
    def stream(self, gen, info=None):
        agx = self.agx
        text, model, error, t0, used = "", "", "", time.time(), []
        if info is not None:
            info["tools"] = used
        reply = self.reply = self.add(Reply())
        sh = agxui.Shimmer(detail=lambda: agx.short_model(model), hint="esc to stop")
        self.status = sh
        q = queue.Queue()
        self.stop_ev.clear()
        dropped = threading.Event()

        def pump():                               # read the stream next to us, so esc stops at once
            try:
                for ev in gen:
                    if dropped.is_set():
                        break
                    q.put(ev)
            except Exception as e:
                q.put(("error", str(e)))
            finally:
                q.put(None)
                if dropped.is_set():
                    try:
                        gen.close()
                    except Exception:
                        pass
        threading.Thread(target=pump, daemon=True).start()
        stopped = False
        while True:
            if self.stop_ev.is_set():
                stopped = True
                dropped.set()
                break
            try:
                ev = q.get(timeout=0.05)
            except queue.Empty:
                continue
            if ev is None:
                break
            kind, val = ev
            if kind == "model":
                model = val
            elif kind == "delta":
                text += val
                self.note_flow(len(val))
                if self.voice is not None and self.voice.active:
                    self.voice.heard(val)
                sh.verb = "Writing"
                with self.lock:
                    reply.write(val)
            elif kind == "tool":
                sh.verb = agx.TOOL_VERB.get(val["name"], "Working")
                arg = val["args"].get("query") or val["args"].get("url") or val["args"].get("path") or ""
                sh.detail = (lambda a=arg: a[:60])
            elif kind == "tool_done":
                sh.verb, sh.detail = None, (lambda: agx.short_model(model))
                used.append(val["summary"])
                res = val.get("result") or {}
                failed = isinstance(res.get("check"), dict) and not res["check"].get("ok")
                with self.lock:
                    panel = agx.todo_panel(res.get("items")) if val["name"] == "todo" else None
                    if panel is not None:                 # the checklist says it all, once
                        reply.todo(panel)
                    else:
                        reply.note(Text("  ⎿  " + val["summary"],
                                        style="#f87171" if val.get("error") else "#fbbf24" if failed else DIM))
                    if val["name"] in ("run_code", "run_command"):
                        panel = agx.run_panel(val.get("result") or {})
                        if panel is not None:
                            reply.note(panel)
            elif kind == "error":
                error = val
            self.refresh()
        self.status, self.reply = None, None
        secs = time.time() - t0
        bits = [agx.short_model(model, full=True), f"{secs:.1f} s", f"~{max(1, len(text) // 4)} tokens" if text else "",
                f"{len(used)} tool{'s' if len(used) != 1 else ''}" if used else ""]
        with self.lock:
            if text:
                reply.footer = " · ".join(b for b in bits if b)
            if stopped:
                reply.note(Text("  ⎿  stopped", style="#fbbf24"))
                error = error or "stopped"
            elif error:
                reply.note(Text(f"  ⎿  {'cut off: ' if text else ''}{error}", style="#f87171"))
        self.refresh()
        return text, model, error

    def spinning(self, label, verbs):
        ui = self

        class _Spin:
            def __enter__(self):
                ui.status = agxui.Shimmer(verbs=verbs or ["Working"], detail=label, hint="")
                ui.refresh()

            def __exit__(self, *a):
                ui.status = None
                ui.refresh()
        return _Spin()

    def external(self, fn):
        """Run something that needs the real terminal (opencode), then come back."""
        from prompt_toolkit.application import in_terminal

        async def run():
            async with in_terminal():
                fn()
        asyncio.run_coroutine_threadsafe(run(), self.app.loop).result()

    def stop(self):
        """Stop the reply that is coming; anything queued goes back into the
        input box to edit or send, instead of being lost or sent anyway."""
        self.stop_ev.set()
        if self.queue:
            waiting = "\n".join(self.queue)
            self.queue.clear()
            if not self.ta.text:
                self.ta.text = waiting
                self.ta.buffer.cursor_position = len(waiting)
        self.refresh()

    # -- sending
    def submit(self, line):
        if self.busy:
            self.queue.append(line)
            self.refresh()
            return
        self.busy = True
        threading.Thread(target=self._work, args=(line,), daemon=True).start()

    def _work(self, line):
        agx = self.agx
        try:
            while True:
                try:
                    if agx.process(self.be, self.s, line) == "exit":
                        self.app.exit()
                        return
                except Exception as e:
                    self.add_output(f"\x1b[38;2;248;113;113magx: {e}\x1b[0m\n")
                finally:
                    sys.stdout.flush()
                    self.status = None
                if not self.queue:
                    break
                line = self.queue.pop(0)
        finally:
            self.busy = False
            self.refresh()

    # -- the application
    def _build(self):
        agx, s = self.agx, self.s
        asking = Condition(lambda: self.ask_state is not None)
        voicing = Condition(self.voicing)
        empty = Condition(lambda: not self.ta.text)
        self.ta = TextArea(
            multiline=True, wrap_lines=True, completer=agx.make_completer(self.be), complete_while_typing=True,
            history=FileHistory(os.path.join(agx.STATE, "agx-history")),
            height=Dimension(min=1, max=10), dont_extend_height=True, prompt=[("class:arrow", "› ")],
            input_processors=[ConditionalProcessor(
                AfterInput("Ask anything · /img to draw · / for commands", style="class:placeholder"), empty)],
            style="class:input")
        try:
            from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
            self.ta.buffer.auto_suggest = AutoSuggestFromHistory()
        except Exception:
            pass
        kb = KeyBindings()
        no_args = {"/help", "/new", "/models", "/status", "/history", "/crew", "/web", "/exit", "/retry",
                   "/copy", "/drop", "/gallery", "/code", "/clear", "/quit", "/artifacts", "/memory", "/skills",
                   "/undo", "/routines", "/projects", "/todo", "/map", "/mode",
                   "/search", "/tools", "/browser", "/rc", "/mcp"}

        @kb.add("enter", filter=~asking)
        def _(e):
            buf = self.ta.buffer
            cs = buf.complete_state
            if cs and cs.completions:
                comp = cs.current_completion or cs.completions[0]
                buf.apply_completion(comp)
                word = buf.text.strip()
                if not (word.startswith("/") and word in no_args):
                    if not buf.text.endswith(" ") and word.startswith("/") and " " not in word:
                        buf.insert_text(" ")
                    return
            text = buf.text
            if not text.strip():
                return
            buf.append_to_history()
            buf.reset()
            self.top = None
            self.submit(text)

        @kb.add("escape", "enter", filter=~asking)
        @kb.add("c-j", filter=~asking)
        def _(e):
            self.ta.buffer.insert_text("\n")

        @kb.add("s-tab", filter=~asking)
        def _(e):                                 # ask -> auto -> plan, like other coding agents
            s["mode"] = agx.next_mode(s)
            self.toast(f"{s['mode']} mode · {agx.MODES[s['mode']]}", secs=2.5)

        for key in ("y", "n", "a"):
            @kb.add(key, filter=asking)
            def _(e, key=key):
                if key in self.ask_state["keys"]:
                    self.answer(key)

        @kb.add("enter", filter=asking)
        def _(e):
            if not (self.ask_state or {}).get("explicit"):
                self.answer("y")

        @kb.add("escape", filter=asking, eager=True)
        def _(e):
            self.answer("n")

        @kb.add("escape", filter=~asking)
        def _(e):
            if self.busy:
                self.stop()
            elif self.ta.buffer.complete_state:
                self.ta.buffer.cancel_completion()
            elif self.view.sel:
                self.view.sel = None

        @kb.add("c-c")
        def _(e):
            if self.ask_state:
                self.answer("n")
                return
            if self.busy:
                self.stop()
                return
            if self.ta.text:
                self.ta.buffer.reset()
                return
            if time.time() - self.last_cc < 2.0:
                e.app.exit()
            else:
                self.last_cc = time.time()
                self.note_text = "press ctrl+c again to quit"
                e.app.loop.call_later(2.1, self.refresh)

        @kb.add("escape", filter=voicing & ~asking, eager=True)
        def _(e):
            self.voice_stop()

        @kb.add(" ", filter=voicing & ~asking)
        def _(e):
            if self.voice is not None:
                self.voice.interrupt()

        @kb.add("m", filter=voicing & ~asking)
        def _(e):
            if self.voice is not None:
                self.voice.toggle_mute()
                self.refresh()

        @kb.add("c-d")
        def _(e):
            if not self.ta.text and not self.busy:
                e.app.exit()

        @kb.add("pageup")
        def _(e):
            self.scroll(-max(3, self.view_h - 3))

        @kb.add("pagedown")
        def _(e):
            self.scroll(max(3, self.view_h - 3))

        @kb.add("c-home")
        def _(e):
            self.top = 0
            self.refresh()

        @kb.add("c-end")
        def _(e):
            self.top = None
            self.refresh()

        @kb.add("c-l")
        def _(e):
            e.app.renderer.clear()

        def status_line():
            if self.ask_state:
                q = self.ask_state["q"]
                keys = self.ask_state["keys"]
                opts = [("y", "yes"), ("n", "no")] + ([("a", "always")] if "a" in keys else [])
                out = [("class:warn", " ? "), ("class:fg", q + "  ")]
                for k, v in opts:
                    out += [("class:key", f" {k} "), ("class:hint", f"{v} ")]
                return out
            if self.status is not None:
                out = [("", " ")] + [(pt_style(x.style), x.text)
                                     for x in self.rcon.render(self.status.line()) if not x.control and x.text != "\n"]
                if self.queue:
                    out.append(("class:warn", f"  · {len(self.queue)} queued"))
                return out
            if self.toast_msg and time.time() < self.toast_msg[1]:
                return [("class:ok", " ✓ " + self.toast_msg[0])]
            if self.queue:
                return [("class:hint", f" {len(self.queue)} message{'s' if len(self.queue) != 1 else ''} queued · esc to drop")]
            if self.top is not None:
                below = max(0, self.total - self.view_h - self.top)
                return [("class:hint", f" ↓ {below} more line{'s' if below != 1 else ''} below · PgDn or ctrl+end to follow")]
            return []

        def label():
            g = agxui.GLYPHS[int(time.time() / 0.09) % len(agxui.GLYPHS)] if self.busy and agxui.animate() else "✕"
            att = f" · 📎 {os.path.basename(s['attach'])}" if s.get("attach") else ""
            mode = s.get("mode") or "auto"
            cols = get_app().output.get_size().columns
            tail = (len(f" ─ {mode} mode ⇧tab ") if mode != "ask" else 0) + 10
            mid = f"{s.get('model', 'auto')}{att}{' · instructions set' if s.get('system') else ''}"
            max_mid = max(8, cols - tail)
            if len(mid) > max_mid:
                mid = mid[:max_mid - 1] + "…"
            return [("class:border", "╭─"), ("class:glyph", f" {g}"), ("class:label", f" {mid} ")] + (
                [("class:border", "─ "), (f"class:mode-{mode}", f"{mode} mode "),
                 ("class:hint", "⇧tab ")] if mode != "ask" else [])

        names = {}

        def project_name():
            """The open project by its name (s keeps the slug)."""
            slug = s.get("project")
            if slug and slug not in names:
                rec = agx._store().get_project(slug)
                names[slug] = rec["name"] if rec else slug
            return names.get(slug, "")

        def hints_left():
            if self.note_text and time.time() - self.last_cc < 2.0:
                return [("class:warn", "  " + self.note_text)]
            self.note_text = ""
            n = sum(1 for m in s.get("log") or [] if m.get("role") == "user")
            where = "remote " + self.be.where if self.be.remote else "local"
            proj = [("class:brandx", "  ◆ "), ("class:label", project_name())] if s.get("project") else []
            return [("class:label", "  agx")] + proj + [("class:hint", f"  {n} message{'s' if n != 1 else ''} · {where}")]

        def hints_right():
            if self.voicing():                   # the voice screen shows its own keys
                return []
            pairs = ([("esc", "stop"), ("pgup", "scroll"), ("enter", "queue")] if self.busy else
                     [("enter", "send"), ("alt+enter", "newline"), ("/", "commands"), ("@", "file"), ("⇧tab", "mode"),
                      ("drag", "copy"), ("pgup", "scroll")])
            # drop hints from the end rather than run into the left side
            room = get_app().output.get_size().columns - sum(get_cwidth(t) for _, t in hints_left()) - 3
            while pairs and sum(len(k) + len(v) + 3 for k, v in pairs) > room:
                pairs = pairs[:-1]
            out = []
            for k, v in pairs:
                out += [("class:key", k), ("class:hint", f" {v}  ")]
            return out

        line = lambda ch, **k: Window(char=ch, height=1, style="class:border", **k)
        fixed = lambda fn: Window(FormattedTextControl(fn), height=1, dont_extend_width=True)
        side = lambda: Window(char="│", width=1, style="class:border")
        box = HSplit([
            VSplit([Window(width=MARGIN), fixed(label), line("─"), line("╮", width=1), Window(width=1)]),
            VSplit([Window(width=MARGIN), side(), Window(width=1), self.ta, Window(width=1), side(), Window(width=1)]),
            VSplit([Window(width=MARGIN), line("╰", width=1), line("─"), line("╯", width=1), Window(width=1)]),
        ])
        self.view = ChatView(self)

        def header():
            # ✕ AGX at the top left once the big logo has scrolled away; the
            # X morphs while a reply is coming, like the spinner
            t = time.time()
            g = agxui.GLYPHS[int(t / 0.09) % len(agxui.GLYPHS)] if self.busy and agxui.animate() else "✕"
            out = [("", " " * (MARGIN + 1)), ("class:glyph", g + " "), ("class:brand", "AG"), ("class:brandx", "X")]
            if s.get("project"):
                out += [("class:hint", "  ·  "), ("class:brandx", "◆ "), ("class:label", project_name())]
            title = (s.get("title") or "").strip()
            if title:
                out += [("class:hint", "  ·  "), ("class:label", title[:70] + ("…" if len(title) > 70 else ""))]
            return out

        def header_right():
            return [("class:hint", f"{s.get('model', 'auto')} · {time.strftime('%H:%M')}  ")]

        body = HSplit([
            ConditionalContainer(VSplit([fixed(header), Window(height=1), fixed(header_right)]),
                                 filter=Condition(lambda: not self.home_shown)),
            ConditionalContainer(Window(self.view, wrap_lines=False, always_hide_cursor=True), filter=~voicing),
            ConditionalContainer(Window(FormattedTextControl(self.voice_fragments), wrap_lines=False, always_hide_cursor=True),
                                 filter=voicing),
            Window(FormattedTextControl(status_line), height=1),
            ConditionalContainer(box, filter=~asking & ~voicing),
            VSplit([fixed(hints_left), Window(height=1), fixed(hints_right), Window(width=1)], style="class:bar"),
        ])
        orb = ConditionalContainer(Window(FormattedTextControl(self.orb_fragments), width=self.ORB_COLS, height=self.ORB_ROWS,
                                          dont_extend_width=True, dont_extend_height=True),
                                   filter=Condition(self.orb_visible))
        root = FloatContainer(content=body, floats=[
            Float(bottom=6, right=3, content=orb),
            Float(xcursor=True, ycursor=True, content=CompletionsMenu(max_height=12, scroll_offset=1))])
        style = Style.from_dict({
            "border": LINE, "glyph": f"bold {BLUE}", "label": FG2, "fg": FG,
            "brand": f"bold {FG}", "brandx": f"bold {BLUE}",
            "arrow": f"bold {BLUE}", "input": FG, "placeholder": DIM, "bar": MUTE, "hint": DIM, "key": FG2,
            "warn": "#fbbf24 bold", "ok": "#4ade80", "auto-suggestion": DIM,
            "mode-auto": "#fbbf24 bold", "mode-plan": "#6cc6ff bold",
            "completion-menu": "bg:#0e1219", "completion-menu.completion": f"bg:#0e1219 {FG2}",
            "completion-menu.completion.current": "bg:#1b2a45 #ffffff bold",
            "completion-menu.meta.completion": f"bg:#0e1219 {DIM}",
            "completion-menu.meta.completion.current": f"bg:#1b2a45 {FG2}",
            "scrollbar.background": "bg:#141922", "scrollbar.button": "bg:#334257",
        })
        from prompt_toolkit.output.defaults import create_output
        app = Application(layout=Layout(root, focused_element=self.ta), key_bindings=kb, style=style,
                          full_screen=True, mouse_support=True, output=create_output(stdout=sys.__stdout__),
                          color_depth=agxui.color_depth())
        app.ttimeoutlen = 0.05                  # esc acts at once
        return app

    def _ticker(self):
        """Redraw for animation only while something moves."""
        was = True
        while not self.done:
            moving = self.busy or self.status is not None or self.voicing() or any(
                isinstance(it, Card) and (it.animating() or it.info.get("pending") or it.idle(self) is not None)
                for it in self.items[:2])
            if moving or was:                    # and once more after it stops, to draw the still frame
                self.refresh()
            was = moving
            time.sleep(1 / 24 if moving else 0.25)

    def run(self):
        agx = self.agx
        old = sys.stdout, sys.stderr, agx.con, agx.err, getattr(agx, "input", None)
        cap = Capture(self)
        mk = lambda: Console(file=cap, force_terminal=True, color_system="truecolor", theme=Theme(agx.THEME),
                             highlight=False, width=100)
        agx.con, agx.err = mk(), mk()
        sys.stdout = sys.stderr = cap
        agx.input = lambda q="": {"y": "y"}.get(self.confirm(q.strip(), keys="yn"), "n")
        self.done = False
        threading.Thread(target=self._ticker, daemon=True).start()
        try:
            self.app.run()
        finally:
            self.done = True
            for iid in self.images:              # free the pictures kitty is holding for us
                sys.__stdout__.write(f"\x1b_Ga=d,d=I,i={iid},q=2\x1b\\")
            sys.__stdout__.flush()
            sys.stdout, sys.stderr, agx.con, agx.err = old[:4]
            if old[4] is None:
                agx.__dict__.pop("input", None)
            else:
                agx.input = old[4]


def run(agx, be, s):
    ui = TUI(agx, be, s)
    agx.TUI = ui
    try:
        agx.banner(be, s)
        if s.get("project"):
            rec = agx._store().get_project(s["project"])
            if rec:
                ui.note(agx.project_card(rec, s.get("resumed")))
        if s["log"]:
            ui.replay(s["log"])
        if s.get("start_with"):                   # e.g. `agx rc` starts with /rc
            threading.Timer(0.8, ui.submit, args=(s.pop("start_with"),)).start()
        ui.run()
    finally:
        agx.TUI = None
