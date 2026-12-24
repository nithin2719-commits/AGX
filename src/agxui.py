"""Terminal visuals for agx: the dancing logo, the shimmering spinner, the
welcome screen, the streaming reply renderer and the bordered input box.

The renderer works the way terminal assistants do: a finished paragraph,
code line or list item is written once into the terminal's own scrollback,
at the full width of the window, and only the part still being written and
the status line are redrawn, in synchronized frames. Nothing taller than the
window is ever redrawn, so nothing is cut off, nothing jumps and nothing is
reprinted when the answer ends.

Everything degrades: no colour without a terminal, no animation with
AGX_NO_ANIM=1 or a narrow window, and a plain prompt without prompt_toolkit.
"""
import math, os, random, re, shutil, sys, threading, time

if sys.platform == "win32":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    try:
        import ctypes
        _k32 = ctypes.windll.kernel32
        _h = _k32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        if _h:
            _mode = ctypes.c_uint32()
            if _k32.GetConsoleMode(_h, ctypes.byref(_mode)):
                _k32.SetConsoleMode(_h, _mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    except Exception:
        pass

from rich.cells import cell_len
from rich.color import ColorType
from rich.console import Group
from rich.markdown import CodeBlock, Heading, HorizontalRule, Markdown
from rich.panel import Panel
from rich.segment import Segment
from rich.style import Style
from rich.syntax import Syntax
from rich.table import Table
from rich.text import Text
from rich import box as rbox

# The palette, shared with the web dashboard.
FG, FG2, MUTE, DIM, LINE = "#edf1f7", "#b9c3d2", "#8392a6", "#586676", "#334257"
# The one accent, light and deep. /colour repaints it (paint(), below); the names stay BLUE.
BLUE, BLUE_HI, BLUE_LO = "#4f8cff", "#8ab6ff", "#3d74e6"
SHADE, PICKED, TINT, PALE = "#2b4c8f", "#1b2a45", "#141b27", "#9ecbff"      # the logo's shadow, a chosen row, your words' ground, code

# "ANSI Shadow" letters. Solid blocks take the colour, the box-drawing
# strokes are the shadow.
LETTERS = {
    "A": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "G": [" ██████╗ ", "██╔════╝ ", "██║  ███╗", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "X": ["██╗  ██╗", "╚██╗██╔╝", " ╚███╔╝ ", " ██╔██╗ ", "██╔╝ ██╗", "╚═╝  ╚═╝"],
}
# The same three letters in half blocks, for a window too short for the big ones.
SMALL = {
    "A": ["▄▀▀▄", "█▄▄█", "█  █"],
    "G": ["▄▀▀▀", "█ ▀█", "▀▄▄█"],
    "X": ["▀▄ ▄▀", "  █  ", "▄▀ ▀▄"],
}
ORDER = ["A", "G", "X"]
SOLID = "█▀▄"

# Thinking verbs, rotated while a model works.
VERBS = ["Thinking", "Routing", "Reasoning", "Weaving", "Distilling", "Untangling",
         "Cross-checking", "Composing", "Decoding", "Synthesizing", "Mulling", "Calibrating",
         "Sketching", "Wiring it up", "Connecting dots", "Brewing"]
DRAW_VERBS = ["Drawing", "Sketching", "Painting", "Lighting the scene", "Mixing colours", "Framing"]
# AGX in one character, and the spinner: a dot that opens into it and closes again.
MARK = "Λ"
GLYPHS = ["·", "˄", "∧", "Λ", "A", "Λ", "∧", "˄"]
# Slows the intro for recording it (AGX_ANIM_SPEED=0.25 plays it at quarter speed).
SPEED = max(0.05, float(os.environ.get("AGX_ANIM_SPEED", "1") or 1))


def animate():
    # the real terminal: the full-screen app captures sys.stdout while it runs
    return (sys.__stdout__ is not None and sys.__stdout__.isatty() and not os.environ.get("AGX_NO_ANIM")
            and os.environ.get("TERM", "") != "dumb")


def color_depth():
    """True colour where the terminal has it. prompt_toolkit assumes 256
    colours otherwise, which shifts every colour of the palette a little."""
    from prompt_toolkit.output import ColorDepth
    env = ColorDepth.from_env()
    if env:
        return env
    term = os.environ.get("TERM", "")
    if os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit") or any(
            k in term for k in ("kitty", "ghostty", "wezterm", "alacritty", "foot", "direct")):
        return ColorDepth.DEPTH_24_BIT
    return None


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    t = max(0.0, min(1.0, t))
    x, y = _hex(a), _hex(b)
    return "#%02x%02x%02x" % tuple(round(x[i] + (y[i] - x[i]) * t) for i in range(3))


# The lit edge: a box goes from the light to the deep blue of the logo's X, and the logo comes together out of the same two.
EDGE = (BLUE_HI, BLUE_LO)
GLITCH = "▓▒░▚▞▟▙╳/\\<>#=+01"

# ------------------------------------------------------------------ the colour (/colour)
COLOURS = {"blue": "#4f8cff", "cyan": "#22c7e8", "teal": "#2dd4bf", "green": "#4ade80", "lime": "#a3e635", "yellow": "#facc15",
           "orange": "#fb923c", "red": "#f8716f", "pink": "#f472b6", "purple": "#a78bfa", "white": "#dfe5ee"}


def colour_of(said):
    """The accent for a name, a #hex or "wall" (the wallpaper's own colour); None when it is none of these. One that would not
    show on a dark terminal is made lighter."""
    said = str(said or "").strip().lower()
    if said == "wall":
        try:
            import workspace
            said = "#" + (workspace.wall_state().get("palette") or {})["accent"]
        except Exception:
            return None
    c = COLOURS.get(said, said if said.startswith("#") else "#" + said)
    if re.fullmatch(r"#[0-9a-fA-F]{3}", c):
        c = "#" + "".join(x * 2 for x in c[1:])
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", c):
        return None
    light = lambda x: sum(w * v for w, v in zip((.3, .59, .11), _hex(x)))
    while light(c) < 105:
        c = _mix(c, "#ffffff", .12)
    return c.lower()


def paint(accent):
    """Everything blue takes this accent, here and in the modules that draw with it."""
    import sys
    if accent == COLOURS["blue"]:
        new = {"BLUE": accent, "BLUE_HI": "#8ab6ff", "BLUE_LO": "#3d74e6", "SHADE": "#2b4c8f", "PICKED": "#1b2a45", "TINT": "#141b27", "PALE": "#9ecbff"}
    else:
        new = {"BLUE": accent, "BLUE_HI": _mix(accent, "#ffffff", .36), "BLUE_LO": _mix(accent, "#000000", .16), "SHADE": _mix(accent, "#0b0f16", .56),
               "PICKED": _mix(accent, "#0c1017", .78), "TINT": _mix(accent, "#10151e", .91), "PALE": _mix(accent, "#ffffff", .5)}
    new["EDGE"] = (new["BLUE_HI"], new["BLUE_LO"])
    here = sys.modules[__name__]
    for m in [here] + [m for m in list(sys.modules.values()) if getattr(m, "agxui", None) is here]:
        for k, v in new.items():
            if hasattr(m, k):
                setattr(m, k, v)


def edge(x, width, lit=1.0):
    """The colour of column x of a box this wide; lit 0 is a plain line, 1 fully lit."""
    c = _mix(EDGE[0], EDGE[1], round(24 * x / max(1, width - 1)) / 24)
    return c if lit >= 1 else _mix(LINE, c, lit)


def edge_run(ch, x0, n, width, lit=1.0, spark=None, power=1.0):
    """[(text, colour)] for n characters of a horizontal edge from column x0; spark is a column where a passing
    light is, with its tail behind it (to the left, or to the right when it is negative); power dims that light."""
    out = []
    for x in range(x0, x0 + n):
        c = edge(x, width, lit)
        if spark is not None:
            d = (spark - x) if spark >= 0 else (x + spark)
            if 0 <= d < 14:
                c = _mix(c, "#ffffff", (1 - d / 14) * power)
        if out and out[-1][1] == c:
            out[-1][0] += ch
        else:
            out.append([ch, c])
    return [(t, c) for t, c in out]


# ------------------------------------------------------------------ the logo
GHOST = 0.46          # seconds a letter takes to come together out of its two colours


def _colour(ch, letter, row, glow, rows=6):
    """Colour of one character of the logo, in this row of so many; glow 0..1 brightens it."""
    if ch == " ":
        return None
    solid = ch in SOLID
    if letter == "X":
        base = _mix(BLUE_HI, BLUE_LO, row / (rows - 1)) if solid else SHADE
    else:
        base = FG if solid else "#3a4658"
    return _mix(base, "#ffffff", glow * (0.85 if solid else 0.6)) if glow else base


class Logo:
    """The AGX wordmark. With t set it plays the intro, as in the first agx:
    the letters jump in from below one after another, bob in a wave that dies
    away, and a light sweeps across. Each arrives as noise, split into the two
    edge colours, and comes together as it lands. With idle set (seconds into
    an idle beat) the wave and the light play again, after a short slip of the
    same split, so the home screen stays alive."""
    DURATION = 1.7
    IDLE = 1.3                            # one idle beat
    W = 28

    SMALL_W = 17

    def __init__(self, t0=None, headroom=1, small=False):
        self.t0, self.headroom = t0, headroom
        self.letters, self.gap = (SMALL, 2) if small else (LETTERS, 1)
        if small:
            self.W = self.SMALL_W

    def solid(self):
        """[(row, column, which letter)] of the filled cells, at rest: where the pixels of the opening land."""
        x, out = 0, []
        for i, name in enumerate(ORDER):
            art = self.letters[name]
            out += [(self.headroom + r, x + c, i) for r, ln in enumerate(art) for c, ch in enumerate(ln) if ch in SOLID]
            x += len(art[0]) + self.gap
        return out

    @staticmethod
    def wave(t, i, amp=1.2, span=1.0):
        """The bob: a wave across the letters that fades out over `span` seconds."""
        decay = max(0.0, 1 - t / span)
        return round(-math.sin(t * 9 - i * 1.1) * amp * decay)

    def frame(self, t, idle=None):
        hr, tall = self.headroom, len(self.letters["A"])
        rows = hr + tall + 1                 # headroom above, the letters, one row below
        grid = [[(" ", None)] * self.W for _ in range(rows)]
        band = None
        if t is not None and 0.45 < t < 1.6:
            band = (t - 0.45) / 1.1 * 40 - 6
        elif idle is not None:
            band = idle / self.IDLE * 40 - 6
        x = 0
        for i, name in enumerate(ORDER):
            art = self.letters[name]
            w = len(art[0])
            off, visible = 0, True
            if t is not None:
                dt = t - 0.09 * i
                if dt < 0:
                    visible = False
                elif dt < 0.28:           # jump in from below
                    off = round(2 * (1 - dt / 0.28))
                else:                     # bob in a wave that dies away
                    off = self.wave(t - 0.3, i)
            elif idle is not None:
                off = self.wave(idle, i, amp=1.2, span=1.1)
            if visible:
                noise = max(0.0, 1 - dt / GHOST) if t is not None else 0.0
                split = round(3 * noise + 0.4) if noise else 1 if idle is not None and idle < 0.16 else 0
                tear = [random.choice((-1, 1)) if split and random.random() < 0.18 + 0.3 * noise else 0 for _ in art]
                for r, line in enumerate(art):
                    rr = hr + r + off
                    if not 0 <= rr < rows:
                        continue
                    for side, col in ((-split, EDGE[0]), (split, EDGE[1])) if split else ():
                        for c, ch in enumerate(line):
                            xx = x + c + side
                            if ch in SOLID and max(0, x - 1) <= xx <= min(self.W - 1, x + w):
                                grid[rr][xx] = (ch, _mix("#0b0f16", col, 0.45 + 0.4 * noise))
                    for c, ch in enumerate(line):
                        glow, xx = 0.0, x + c + tear[r]
                        if ch == " " and split or not x <= xx < x + w:
                            continue                      # the two colours show through the gaps
                        if band is not None:
                            glow = max(0.0, 1 - abs((x + c) - band - r * 0.6) / 3.2)
                        if noise and ch != " " and random.random() < 0.75 * noise:
                            grid[rr][xx] = (random.choice(GLITCH), _mix(EDGE[c % 2], FG, 1 - noise))
                        else:
                            grid[rr][xx] = (ch, _colour(ch, name, r, glow, tall))
            x += w + self.gap
        return grid

    def render(self, t=None, idle=None, indent=2):
        out = []
        for row in self.frame(t, idle):
            line = Text(" " * indent)
            for ch, col in row:
                line.append(ch, style=col or "")
            out.append(line)
        return Text("\n").join(out)

    def __rich_console__(self, console, options):
        t = None if self.t0 is None else (time.time() - self.t0) * SPEED
        yield self.render(t)


def small_mark():
    t = Text(" ")
    t.append("AG", style=f"bold {FG}")
    t.append("X", style=f"bold {BLUE}")
    return t


def intro(con):
    """Play the dancing logo once, then leave it on screen."""
    if cols() < 34:
        con.print(small_mark())
        return
    if not animate():
        con.print(Logo().render(None))
        return
    area, t0 = LiveArea(con.file), time.time()
    try:
        area.cursor(False)
        while (time.time() - t0) * SPEED < Logo.DURATION:
            area.write([], render(con, Logo().render((time.time() - t0) * SPEED), cols() - 1))
            time.sleep(1 / 40)
    except KeyboardInterrupt:
        pass
    finally:
        area.write(render(con, Logo().render(None), cols() - 1), [])
        area.cursor(True)


# ------------------------------------------------------------------ spinner
class Shimmer:
    """A status line: an X glyph that morphs, a verb with a light running
    through it, and quiet details. Re-rendered by Live on every refresh."""

    def __init__(self, verbs=None, detail=None, hint="ctrl+c to stop"):
        self.t0 = time.time()
        self.verbs = list(verbs or VERBS)
        random.shuffle(self.verbs)
        self.verb = None
        self.detail = detail              # callable -> str, or str
        self.hint = hint

    def line(self):
        t = time.time() - self.t0
        g = GLYPHS[int(t / 0.09) % len(GLYPHS)]
        pulse = (math.sin(t * 5) + 1) / 2
        out = Text()
        out.append(g + " ", style=f"bold {_mix(BLUE_LO, BLUE_HI, pulse)}")
        verb = self.verb or self.verbs[int(t / 2.6) % len(self.verbs)]
        word = verb + "…"
        band = (t * 16) % (len(word) + 10) - 4
        for i, ch in enumerate(word):
            d = abs(i - band)
            out.append(ch, style=_mix(_mix(BLUE, MUTE, .4), "#eef3ff", max(0.0, 1 - d / 3)))
        bits = [f"{int(t)}s"]
        d = self.detail() if callable(self.detail) else self.detail
        if d:
            bits.insert(0, d)
        if self.hint:
            bits.append(self.hint)
        out.append("  " + " · ".join(bits), style=DIM)
        return out

    def __rich_console__(self, console, options):
        yield self.line()


# ------------------------------------------------------------------ boxes
class Frame:
    """A rounded box with a title at the left of its top edge and a note at the right. lit > 0 lights its edges.
    light 0..1 is how far a passing light has come: along the top, then back along the bottom, where it fades."""

    def __init__(self, body, title=None, note=None, width=None, lit=0.0, colour=None, light=None):
        self.body, self.title, self.note, self.width, self.lit, self.colour = body, title, note, width, lit, colour
        self.light = light

    def __rich_console__(self, console, options):
        w = max(12, min(self.width or options.max_width, options.max_width))
        style = lambda c: Style(color=c)
        over, under, power = None, None, 1.0
        if self.light is not None:
            at, power = self.light * (2 * w + 13), min(1.0, (1 - self.light) / 0.2)
            over, under = (at, None) if at < w + 14 else (None, at - 2 * w - 14)
        run = lambda ch, x, n, spark=over: [Segment(t, style(self.colour or c)) for t, c in
                                            edge_run(ch, x, n, w, self.lit, spark, power)] if n > 0 else []
        segs = lambda t: [x for x in console.render(t, options.update(width=w, no_wrap=True)) if x.text != "\n"]
        note = self.note.copy() if self.note else None
        used = 5 + (cell_len(note.plain) + 2 if note else 0)
        if note and used + 8 > w:
            note, used = None, 5
        top, x = run("╭", 0, 1) + run("─", 1, 1), 2
        if self.title:
            title = self.title.copy()
            title.truncate(max(4, w - used - 3), overflow="ellipsis")
            top += [Segment(" ")] + segs(title) + [Segment(" ")]
            x += cell_len(title.plain) + 2
        end = w - 2 - (cell_len(note.plain) + 2 if note else 0)
        top += run("─", x, end - x)
        if note:
            top += [Segment(" ")] + segs(note) + [Segment(" ")]
        yield from top + run("─", w - 2, 1) + run("╮", w - 1, 1)
        yield Segment.line()
        left, right = run("│", 0, 1, None), run("│", w - 1, 1, None)
        for ln in console.render_lines(self.body, options.update(width=w - 4, height=None), pad=True):
            yield from left + [Segment(" ")] + ln + [Segment(" ")] + right
            yield Segment.line()
        yield from run("╰", 0, 1, under) + run("─", 1, w - 2, under) + run("╯", w - 1, 1, under)
        yield Segment.line()


def secs(x):
    """0.04 s · 12.3 s · 2 min 5 s"""
    x = max(0.01, float(x or 0))
    return f"{int(x // 60)} min {int(x % 60)} s" if x >= 60 else f"{x:.2f} s" if x < 1 else f"{x:.1f} s"


def clean_output(text):
    """Program output as it would look on a screen: a line redrawn with \\r shows its last state."""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\\\)", "", text or "").replace("\r\n", "\n")
    lines = [ln.rstrip("\r").rsplit("\r", 1)[-1].expandtabs(4) for ln in text.rstrip().split("\n")]
    return ["".join(c for c in ln if c >= " ") for ln in lines] if text.strip() else []


def fold_lines(lines, head, tail, full=False, hint=""):
    """(first lines, "… N more lines", last lines): the ends of a long output, where a program says what it did."""
    if full or len(lines) <= head + tail + 2:
        return lines, "", []
    return lines[:head], f"… {len(lines) - head - tail} more lines{hint}", lines[-tail:]


def output_card(what, lines, ok=True, note="", full=False, width=None, hint="", room=(3, 9)):
    """What a command printed, under the command itself."""
    title = Text.assemble(("✓ " if ok else "! ", "bold #4ade80" if ok else "bold #f87171"), (" ".join(what.split()), FG2))
    note = Text(note, style=DIM if ok else "#f87171")
    if not lines:
        title.append("  ·  no output" + (f" · {note.plain}" if note.plain else ""), style=DIM if ok else "#f87171")
        return title
    a, more, b = fold_lines(lines, *room, full=full, hint=hint)
    body = Text("\n".join(a), style=MUTE)
    if more:
        body.append("\n" + more, style=DIM)
        body.append("\n" + "\n".join(b), style=MUTE)
    return Frame(body, title, note, width=width, colour=LINE if ok else "#7a3540")


ADD_BG, DEL_BG = "#0e2a1d", "#33161d"
_HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def diff_rows(diff):
    """[(sign, line number, text)] of a unified diff; ("…", 0, "") stands between two places in the file."""
    rows, old, new = [], 0, 0
    for ln in diff.split("\n"):
        m = _HUNK.match(ln)
        if m:
            if rows:
                rows.append(("…", 0, ""))
            old, new = int(m.group(1)), int(m.group(2))
        elif not old and not new or not ln or ln.startswith("\\"):
            continue                                       # the header, and "No newline at end of file"
        elif ln[0] == "-":
            rows.append(("-", old, ln[1:])); old += 1
        elif ln[0] == "+":
            rows.append(("+", new, ln[1:])); new += 1
        else:
            rows.append((" ", new, ln[1:])); old += 1; new += 1
    return rows


def _highlight(path, texts):
    """These lines of a file, coloured as its language."""
    src = "\n".join(t.expandtabs(4) for t in texts)
    try:
        lexer = Syntax.guess_lexer(path, src[:4000])
        done = Syntax("", lexer, theme="monokai", background_color="default").highlight(src).split("\n", allow_blank=True)
    except Exception:
        done = []
    return [done[i] if i < len(done) and done[i].plain == t.expandtabs(4) else Text(t.expandtabs(4), style=FG2)
            for i, t in enumerate(texts)]


class Code:
    """Numbered lines of a file: rows are (sign, number, text), and + and - rows are tinted across the box."""

    def __init__(self, path, rows):
        self.rows = rows
        new, old = [i for i, r in enumerate(rows) if r[0] in " +"], [i for i, r in enumerate(rows) if r[0] == "-"]
        self.text = dict(zip(new, _highlight(path, [rows[i][2] for i in new])))
        self.text.update(zip(old, _highlight(path, [rows[i][2] for i in old])))
        self.signs = any(r[0] in "+-" for r in rows)

    def __rich_console__(self, console, options):
        num = max([len(str(r[1])) for r in self.rows] + [2])
        gut, w = num + (3 if self.signs else 2), options.max_width
        for i, (sign, n, _) in enumerate(self.rows):
            if sign == "…":
                yield Text(" " * (num - 1) + "⋯", style=DIM)
                continue
            bg = {"+": ADD_BG, "-": DEL_BG}.get(sign)
            col = {"+": "#4ade80", "-": "#f87171"}.get(sign, DIM)
            line = self.text[i].copy()
            line.no_wrap, line.end = False, ""
            for j, part in enumerate(line.wrap(console, max(8, w - gut), overflow="fold") or [Text("")]):
                part.rstrip()
                row = Text.assemble((f"{n if not j else '':>{num}} ", col if bg else DIM),
                                    *([(f"{sign if not j else ' '} ", col)] if self.signs else [" "]), part)
                row.append(" " * max(0, w - cell_len(row.plain)))
                row.no_wrap = True
                if bg:
                    row.stylize(f"on {bg}")
                yield row


def diff_card(path, diff, note="", ok=True, full=False, width=None, hint="", room=24):
    """An edit: the lines that changed, numbered, red and green, in the file's own colours."""
    rows = diff_rows(diff)
    more = 0 if full or len(rows) <= room + 2 else len(rows) - room
    plus, minus = sum(r[0] == "+" for r in rows), sum(r[0] == "-" for r in rows)
    title = Text.assemble(("± ", f"bold {BLUE_HI}"), (path, FG2))
    tail = Text.assemble((f"+{plus}", "#4ade80"), " ", (f"−{minus}", "#f87171"), (f" · {note}" if note else "", DIM if ok else "#f87171"))
    body = Code(path, rows[:room] if more else rows)
    return Frame(Group(body, Text(f"… {more} more lines{hint}", style=DIM)) if more else body, title, tail, width=width)


def file_card(path, content, note="", ok=True, full=False, width=None, hint="", room=10):
    """A file that was just written: how it starts."""
    lines = (content or "").rstrip("\n").split("\n")
    more = 0 if full or len(lines) <= room + 2 else len(lines) - room
    title = Text.assemble(("+ ", "bold #4ade80"), (path, FG2), ("  new file", DIM))
    tail = Text.assemble((f"{len(lines)} line{'s' if len(lines) != 1 else ''}", DIM), (f" · {note}" if note else "", DIM if ok else "#f87171"))
    body = Code(path, [(" ", i, t) for i, t in enumerate(lines[:room] if more else lines, 1)])
    return Frame(Group(body, Text(f"… {more} more lines{hint}", style=DIM)) if more else body, title, tail, width=width)


# ------------------------------------------------------------------ welcome
NAMES = {"nvidia": "NVIDIA", "opencode": "OpenCode", "openrouter": "OpenRouter", "ollama": "Ollama",
         "ovh": "OVH", "kilo": "Kilo", "huggingface": "Hugging Face", "github": "GitHub", "gemini": "Gemini",
         "groq": "Groq", "cerebras": "Cerebras", "mistral": "Mistral", "zai": "Z.ai",
         "chatanywhere": "ChatAnywhere"}
TIPS = [("/img", "draw a picture"), ("/see", "ask about an image"), ("/project", "goal, notes and files"),
        ("/routine", "work on a schedule"), ("/model", "pick a model"), ("/help", "skills and the rest")]


def _ago(at):
    """How long ago, for the last week; after that the date, which reads better than "40d ago"."""
    s = max(0, time.time() - (at or 0) / 1000)
    if s >= 7 * 86400:
        return time.strftime("%d %b", time.localtime((at or 0) / 1000)).lstrip("0")
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= n:
            return f"{int(s // n)}{unit} ago"
    return "just now"


SOURCE = {"cli": "terminal", "web": "web", "whatsapp": "WhatsApp", "telegram": "Telegram"}


def _chat_label(c):
    """A phone chat runs on and is titled by its first message ("hi"): the latest thing asked says more."""
    title = " ".join((c.get("title") or "").split())
    last = c.get("last") or ""
    if last and (c.get("source") in ("whatsapp", "telegram") or len(title) <= 4):
        return last
    return title or last or "untitled"


def _pick_up(first, width):
    """How to get back into a chat, as much of it as fits: a command cut in half helps nobody."""
    line = Text(no_wrap=True, overflow="ellipsis")
    for i, (cmd, what) in enumerate((("/resume", "the last one"), (f"/load {first}", "any of these"), ("/history", "all"))):
        part = Text.assemble((" · " if i else "", DIM), (cmd, FG2), (" " + what, DIM))
        if i and line.cell_len + part.cell_len > width:
            break
        line.append_text(part)
    return line


class PickUp:
    """The same line where the width is only known once it is drawn (inside a card's column)."""
    def __init__(self, first):
        self.first = first

    def __rich_console__(self, console, options):
        yield _pick_up(self.first, options.max_width)

    def __rich_measure__(self, console, options):
        from rich.measure import Measurement
        return Measurement(min(12, options.max_width), min(60, options.max_width))


def recent_rows(recent, width, n=5):
    """Your last chats, numbered as /load knows them, so picking one up is one short command away."""
    rows = []
    for c in recent[:n]:
        num = str(c.get("n") or len(rows) + 1)
        meta = f"  {SOURCE.get(c.get('source'), c.get('source') or 'web')} · {_ago(c.get('at'))}"
        room = max(12, width - len(meta) - 6)
        title = _chat_label(c)
        title = title if len(title) <= room else title[:room - 1] + "…"
        rows.append(Text.assemble((f"{num:>2} ", f"bold {BLUE}"), (title, FG2), (meta, DIM), overflow="ellipsis", no_wrap=True))
    first = str(recent[0].get("n") or 1) if recent else "1"
    rows.append(Text.assemble("   ", _pick_up(first, width - 3), overflow="ellipsis", no_wrap=True))
    return rows


def _day(at):
    """The web app's sidebar groups: Today, Yesterday, This week, Earlier."""
    d = time.localtime((at or 0) / 1000)
    now = time.localtime()
    days = (time.mktime(now[:3] + (0, 0, 0, 0, 0, -1)) - time.mktime(d[:3] + (0, 0, 0, 0, 0, -1))) // 86400
    return "Today" if days <= 0 else "Yesterday" if days == 1 else "This week" if days < 7 else "Earlier"


def fold(chats):
    """A run of chats with one name on one day (a routine, a test run again and again) as one entry and
    how many there are; the first of the run keeps its number."""
    out = []
    for c in chats:
        key, day = _chat_label(c), _day(c.get("at"))
        if out and out[-1][0] == key and out[-1][1] == day:
            out[-1][3] += 1
        else:
            out.append([key, day, c, 1])
    return [(c, n) for _, _, c, n in out]


def chat_list(chats, rows=None, hint=True, brief=False):
    """Chats grouped as the web app's sidebar groups them, each with the number /load knows it by, what it
    was about, where and when, the last two in columns that line up down the whole list. `rows` caps the
    height (group names and the hint line included). `brief` leaves out where, for a narrow column."""
    budget = (rows - (2 if hint else 0)) if rows else 10 ** 6
    out, day, used, table = [], None, 0, None
    for c, n in fold(chats):
        d = _day(c.get("at"))
        need = 1 + (d != day) * (1 + (day is not None))     # a group starts with a blank line and its name
        if used + need > budget:
            break
        if d != day:
            if day is not None:
                out.append(Text(""))
            out.append(Text(d, style=MUTE))
            table = Table.grid(padding=(0, 1), expand=True)
            table.add_column(width=2, justify="right", no_wrap=True)
            table.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
            table.add_column(no_wrap=True)                 # ×10: never cut off with a long title
            if not brief:
                table.add_column(width=8, no_wrap=True)
            table.add_column(width=8, justify="right", no_wrap=True)
            out.append(table)
            day = d
        title = Text(_chat_label(c), style=FG2, no_wrap=True, overflow="ellipsis")
        where = [] if brief else [Text(SOURCE.get(c.get("source"), c.get("source") or "web"), style=DIM)]
        table.add_row(Text(str(c.get("n") or ""), style=f"bold {BLUE}"), title, Text(f"×{n}" if n > 1 else "", style=DIM),
                      *where, Text(_ago(c.get("at")), style=DIM))
        used += need
    if hint and chats:
        first = str(chats[0].get("n") or 1)
        out.append(Text(""))
        out.append(PickUp(first))
    return Group(*out)


def pack(names, width):
    """Names joined with " · " into lines of at most `width` cells, breaking
    only between names (Rich would also break inside "Hugging Face")."""
    lines, cur = [], ""
    for n in names:
        nxt = f"{cur} · {n}" if cur else n
        if cur and cell_len(nxt) > width:
            lines.append(cur)
            nxt = n
        cur = nxt
    return "\n".join(lines + [cur] if cur else lines)


def _capped(names, room, lines):
    """pack(), but at most `lines` lines: what does not fit becomes "+N more"."""
    if not lines:
        return pack(names, room)
    for k in range(len(names), 0, -1):
        rest = len(names) - k
        got = pack(names[:k] + ([f"+{rest} more"] if rest else []), room)
        if got.count("\n") < lines:
            return got
    return pack(names[:1], room)


def ready(info, width, lines=None):
    """What is ready, as label / value rows; `width` is the room for the
    whole block (the card's right column: width minus its borders, padding
    and left column). A long value goes on under itself, not under its label;
    with `lines` a list stops there and says how many more there are."""
    if info.get("pending"):
        return Text("checking models and keys…", style=DIM)
    g = Table.grid(padding=(0, 2))
    label = 8 if info.get("projects") else 6
    g.add_column(style=MUTE, no_wrap=True, width=label)
    g.add_column(style=FG2, no_wrap=True, overflow="ellipsis")
    room = max(16, width - label - 2)
    prov = [NAMES.get(p, p) for p in info.get("providers") or []]
    if prov:
        g.add_row("models", _capped(prov, room, lines))
    else:
        g.add_row("models", Text("no keys yet · agx key or agx status", style="#f87171"))
    if info.get("engines"):
        g.add_row("images", _capped(info["engines"], room, lines))
    if info.get("projects"):
        line = " · ".join(info["projects"][:4])
        g.add_row("projects", line if cell_len(line) <= room else line[:room - 1].rstrip(" ·") + "…")
    return g


DIVIDER = rbox.Box("    \n  │ \n    \n  │ \n    \n    \n  │ \n    \n")


def welcome_card(con, info, t=None, width=None):
    """The welcome screen as one full-width card, like the opening screen of
    a terminal assistant: the logo and where you are on the left, how to
    start, what is ready and recent chats on the right. `t` animates the logo."""
    width = width or cols() - 1
    where = (info.get("cwd") or os.getcwd()).replace(os.path.expanduser("~"), "~", 1)
    remote = info.get("where") not in (None, "this machine")
    left = Group(
        Logo().render(t),
        Text(""),
        Text.assemble(("  Welcome to ", FG), ("AGX", f"bold {FG}"), *([(", ", FG), (info["name"], f"bold {BLUE}")] if info.get("name") else [])),
        Text.assemble(("  " + info.get("model", "auto"), f"bold {BLUE}"),
                      (f" · {'remote ' + info['where'] if remote else 'local'}", MUTE)),
        Text("  " + where, style=DIM, overflow="ellipsis", no_wrap=True),
    )
    right = Table.grid(padding=0)
    right.add_column()
    head = lambda s: Text(s, style=f"bold {BLUE}")
    right.add_row(head("Start here"))
    for k, v in TIPS:
        right.add_row(Text.assemble((k, FG2), ("  " + v, DIM)))
    right.add_row(Text(""))
    right.add_row(head("Ready"))
    right.add_row(ready(info, width - 43 if width >= 84 else width - 6))
    phone = info.get("phone")
    if phone:                                         # the phone links, so a dropped WhatsApp is seen at once
        right.add_row(Text(""))
        right.add_row(head("Phone"))
        bits = []
        for name, state in (("WhatsApp", phone.get("wa")), ("Telegram", phone.get("tg"))):
            if not state:
                continue
            col = {"online": "#4ade80", "unlinked": "#f87171"}.get(state, "#fbbf24" if state != "off" else DIM)
            bits += [("● ", col), (name + " ", FG2), (state + ("  /phone link" if state == "unlinked" else ""), DIM), ("   ", "")]
        right.add_row(Text.assemble(*bits[:-1], overflow="ellipsis", no_wrap=True))
    recent = info.get("recent") or []
    if recent:
        right.add_row(Text(""))
        right.add_row(head("Your chats"))
        right.add_row(chat_list(recent, rows=12))
    title = Text.assemble((f" {MARK} ", f"bold {BLUE}"), ("AGX", f"bold {FG}"),
                          (f" {info['version']} " if info.get("version") else " ", MUTE))
    if width >= 84:
        # one vertical rule between the columns, as tall as the taller one
        g = Table(box=DIVIDER, show_header=False, show_edge=False, padding=(0, 1), expand=True,
                  border_style=LINE)
        g.add_column(width=34)
        g.add_column(ratio=1)
        g.add_row(left, right)
        body = g
    else:
        body = Group(left, Text(""), right)
    return Panel(body, box=rbox.ROUNDED, border_style=LINE, padding=(0, 1), width=width,
                 title=title, title_align="left")


HOME_FIXED = 13      # the logo (8), the welcome line and a blank, the card's two edges, the line under it


def _ready_rows(info, width, lines):
    if info.get("pending"):
        return 1
    rows = 0
    for key in ("providers", "engines"):
        names = [NAMES.get(p, p) for p in info.get(key) or []] if key == "providers" else info.get(key) or []
        rows += (_capped(names, max(16, width - 8), lines).count("\n") + 1) if names else key == "providers"
    return rows + bool(info.get("projects"))


# ------------------------------------------------------------------ the time, the battery and the song
# Three rows of half blocks for each digit.
DIGITS = {"0": ("█▀█", "█ █", "▀▀▀"), "1": ("▄█ ", " █ ", "▀▀▀"), "2": ("▀▀█", "█▀▀", "▀▀▀"), "3": ("▀▀█", " ▀█", "▀▀▀"), "4": ("█ █", "▀▀█", "  ▀"),
          "5": ("█▀▀", "▀▀█", "▀▀▀"), "6": ("█▀▀", "█▀█", "▀▀▀"), "7": ("▀▀█", "  █", "  ▀"), "8": ("█▀█", "█▀█", "▀▀▀"), "9": ("█▀█", "▀▀█", "▀▀▀"),
          ":": ("▄", "▄", " ")}
TURN = 0.9                    # seconds the glitch takes when the minute turns
BARS = "▁▂▃▄▅▆▇█"


def _noise(text, left):
    """The text with as much of it turned to code as is left of a glitch (1 to 0)."""
    return "".join(random.choice(GLITCH) if ch != " " and random.random() < left else ch for ch in text)


def big_time(hm, old=None, g=None):
    """Three rows of [(style, text)] with the time. g (0 to 1) is how far the glitch is: the digits that changed since `old`
    run through code, and the rows jump apart."""
    left = 0 if g is None else max(0.0, 1 - g)
    out = []
    for r in range(3):
        jump = random.choice((0, 0, 1, 2)) if left > 0.35 else 0
        row = [("", " " * (2 - jump))]
        for i, ch in enumerate(hm):
            text, new = DIGITS[ch][r], bool(left) and (not old or old[i:i + 1] != ch)
            row.append((f"fg:{_mix(FG, random.choice(EDGE), left if new else left * .6)}", _noise(text, left if new else left * .15)))
            row.append(("", " "))
        row[-1] = ("", " " * jump)
        out.append(row)
    return out


def battery(b, t=0.0, cells=8):
    """[(style, text)]: cells as full as the battery, with a light running through them while it charges."""
    n, charging = max(1, math.ceil(b["pct"] / 100 * cells)), b.get("status") == "Charging"
    low = b.get("status") == "Discharging" and b["pct"] <= 15
    out = []
    for i in range(cells):
        lit = charging and int(t * 4) % (cells + 3) == i
        out.append(("fg:" + (FG if lit else "#f87171" if low else edge(i, cells) if i < n else LINE), "▮" if i < n or lit else "▯"))
    return out + [(f"fg:{'#f87171' if low else FG2}", f" {b['pct']}%")]


def bars(t, playing, n=5):
    """The bars beside the song: moving while it plays, flat when it is paused."""
    return "".join(BARS[int(3.5 + 3.5 * math.sin(t * (2.3 + i * .9) + i * 1.7))] if playing else BARS[0] for i in range(n))


def song_name(m, room):
    text = m["title"] + (" · " + m["artist"] if m.get("artist") else "")
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    if cell_len(text) > room:
        while text and cell_len(text) > room - 1:
            text = text[:-1]
        text = text.rstrip() + "…"
    return text


def deck(live, hm, t, old=None, g=None, song_g=None, room=44):
    """What stands at the top right of the home: the time, under it the battery and the processor, then the song that is on.
    Rows of [(style, text)], each as wide as `room`."""
    out = big_time(hm, old, g) + [[]]
    row, b, cpu = [], live.get("battery"), live.get("cpu") or []
    if b:
        row += battery(b, t)
    if cpu:
        row += [("", "   ")] * bool(row) + [(f"fg:{BLUE}", "".join(BARS[min(7, int(c / 100 * 8))] for c in cpu)), (f"fg:{FG2}", f" {cpu[-1]}%")]
    m = live.get("song")
    song = []
    if m:
        name, left = song_name(m, room - 7), 0 if song_g is None else max(0.0, 1 - song_g)
        song = [(f"fg:{BLUE}", bars(t, m.get("status") == "Playing")), ("", " "), (f"fg:{FG if m.get('status') == 'Playing' else DIM}", _noise(name, left))]
    out += [r for r in (row, song) if r]
    return [[("", " " * max(0, room - sum(cell_len(x) for _, x in r)))] + r for r in out]


def home_fit(info, width, height):
    """(which logo: "big", "small" or "mark", is there room only for the start and the chats, rows of the left side)
    for a home this wide that may fill `height` rows."""
    wide = width >= 84
    rw = 38 if wide else width - 6
    # a small window has no room for everything one under the other: how to start and your chats are what stays
    tight = bool(not wide and height and height < HOME_FIXED - 6 + 9 + _ready_rows(info, rw, 2) + 2 + 9)
    rows = 1 + len(TIPS) + 2 + (0 if tight else 2 + _ready_rows(info, rw, 2)) + (3 if info.get("phone") and not tight else 0)
    big = not height or height >= HOME_FIXED + rows + (0 if wide else 8)
    return "mark" if width < 40 else "big" if big else "small", tight, rows


def _tips(rows=None, wrap=True):
    """How to start, in at most `rows` rows; /help, which leads to the rest, is the last to go."""
    tips = TIPS + [("drop a file", "attach a picture"), ("esc", "stop a reply")]
    if rows is not None and rows < len(tips):
        help_ = next(x for x in TIPS if x[0] == "/help")
        tips = [x for x in tips if x is not help_][:max(0, rows - 1)] + [help_]
    g = Table.grid(padding=(0, 2))
    g.add_column(style=FG2, no_wrap=True)
    g.add_column(style=DIM, no_wrap=not wrap, overflow="ellipsis")
    for k, v in tips:
        g.add_row(k if wrap else " " + k, v)
    return g


def home(info, t=None, idle=None, width=100, height=None, light=None):
    """The full-screen home, as in the first agx: the bouncing logo at the top left, a welcome line, then a
    full-width card. Its left side is how to start and what is ready; its right side is your chats, grouped
    as the web app's sidebar groups them, as many as `height` (the rows the home may fill) has room for. A window too
    short for that logo gets it small, with the welcome and where you are beside it, and a card with fewer rows: it is
    never taller than `height`, so its lower edge is always there. `light` runs round the card."""
    if width < 40:
        room = max(0, height - 2) if height else 0
        return Group(small_mark(), Text(""), *([_tips(room, wrap=False)] if room else []))
    kind, tight, left_rows = home_fit(info, width, height)
    logo = Logo(headroom=1, small=kind == "small").render(t, idle, indent=1)
    name = info.get("name") or ""
    hello = [(" Welcome to ", FG2), ("AGX", f"bold {FG}"), *([(", ", FG2), (name, f"bold {BLUE}")] if name else [])]
    tag = Text.assemble(*hello,
                        ("  ·  every free model, images and your crew in one terminal" if width >= 84
                         else "  ·  free models in one terminal", MUTE), no_wrap=True, overflow="ellipsis")
    fixed = HOME_FIXED - (6 if kind == "small" else 0)
    inner = (height - fixed) if height else 0         # the rows between the card's edges
    # in a short window what does not fit under each other goes side by side, from 70 columns on
    cw, wide = width, width >= 84 or (tight and width >= 70)
    tight = tight or bool(height and wide and left_rows > inner)
    head = lambda x: Text(x, style=f"bold {BLUE}")
    rw = 38 if wide else cw - 6
    left = [head("Start here"), _tips(inner - 1 if height else None)]
    if not tight:
        left += [Text(""), head("Ready"), ready(info, rw, lines=2)]
    phone = None if tight else info.get("phone")
    if phone:                                         # the phone links, so a dropped WhatsApp is seen at once
        bits = []
        for name, state in (("WhatsApp", phone.get("wa")), ("Telegram", phone.get("tg"))):
            if not state:
                continue
            col = {"online": "#4ade80", "unlinked": "#f87171"}.get(state, "#fbbf24" if state != "off" else DIM)
            bits += [("● ", col), (name + " ", FG2), (state + ("  /phone link" if state == "unlinked" else ""), DIM), ("   ", "")]
        left += [Text(""), head("Phone"), Text.assemble(*bits[:-1], overflow="ellipsis", no_wrap=True)]
    recent = info.get("recent") or []
    if not height:
        rows = 8 if wide else 6
    else:                                             # under the "Your chats" heading; stacked, under the left side's rows too
        rows = inner - 1 if wide else inner - left_rows - 2
    right = [head("Your chats"), chat_list(recent, rows=rows, hint=rows >= 5, brief=cw < 84)] if recent else \
        [head("Your chats"), Text("Nothing yet." if rows < 4 else "Nothing yet. What you ask here and in the web app shows up here.", style=DIM)]
    title = Text.assemble((f"{MARK} ", f"bold {BLUE}"), ("AGX", f"bold {FG}"),
                          (f" {info['version']}" if info.get("version") else "", MUTE))
    if wide:
        body = Table(box=DIVIDER, show_header=False, show_edge=False, padding=(0, 1), expand=True, border_style=LINE)
        body.add_column(width=40 if cw >= 84 else 35)
        body.add_column(ratio=1)
        body.add_row(Group(*left), Group(*right))
    else:
        body = Group(*left, *([Text(""), *right] if rows >= 2 else []))       # no room for a chat: no heading over nothing
    card = Frame(body, title, width=cw, lit=0.75, light=light)
    where = (info.get("cwd") or os.getcwd()).replace(os.path.expanduser("~"), "~", 1)
    remote = info.get("where") not in (None, "this machine")
    beside = Logo.SMALL_W + 4 if kind == "small" else 0
    room = cw - beside - len(info.get("model", "auto")) - len("remote " + info["where"] if remote else "local") - 8
    if len(where) > room > 10:
        where = "…" + where[-(room - 1):]
    foot = Text.assemble((" " + info.get("model", "auto"), f"bold {BLUE}"),
                         (f" · {'remote ' + info['where'] if remote else 'local'} · {where}", DIM))
    if beside:
        head = Table.grid(padding=0)
        head.add_column(width=beside, no_wrap=True)
        head.add_column(width=cw - beside, no_wrap=True, overflow="ellipsis")      # the words beside it give way, never the logo
        say = Text.assemble((" every free model, images and your crew in one terminal" if width >= 80 else " free models in one terminal", MUTE))
        head.add_row(logo, Group(Text(""), Text.assemble(*hello), say, foot))
        return Group(head, card) if not height or inner >= 3 else head
    return Group(logo, tag, Text(""), card, foot)


def splash(con, info, fetch=None):
    """Play the logo inside the welcome card while `fetch` (which returns a
    dict merged into info) runs, then leave the card on screen."""
    if cols() < 40:
        con.print(small_mark())
        if fetch:
            info.update(fetch())
        return
    if not animate():
        if fetch:
            info.update(fetch())
        con.print(welcome_card(con, info))
        return
    box = {}
    if fetch:
        info["pending"] = True

        def run():
            try:
                box.update(fetch())
            except Exception as e:                 # a bad remote: show the card anyway
                box["error"] = str(e)
            box["done"] = True
        threading.Thread(target=run, daemon=True).start()
    area, t0 = LiveArea(con.file), time.time()
    area.cursor(False)
    try:
        while True:
            t = (time.time() - t0) * SPEED
            if box.get("done") and info.get("pending"):
                info.pop("pending")
                info.update({k: v for k, v in box.items() if k != "done"})
            if t >= Logo.DURATION and (not fetch or box.get("done")) or time.time() - t0 > 12:
                break
            area.write([], render(con, welcome_card(con, info, t if t < Logo.DURATION else None), cols()))
            time.sleep(1 / 40)
    except KeyboardInterrupt:
        pass
    finally:
        info.pop("pending", None)
        area.write(render(con, welcome_card(con, info), cols()), [])
        area.cursor(True)


def you(con, text, attach=None):
    """Echo what was sent, the way it will read back later: a blue › and the
    message, wrapped to the full width with a hanging indent."""
    t = Text(text, style=FG)
    if attach:
        t.append(f"  📎 {os.path.basename(attach)}", style=MUTE)
    lines = render(con, t, cols() - 3)
    mark = Style(color=BLUE, bold=True).render("› ", color_system=con._color_system)
    out = [(mark + a, w + 2) if i == 0 else ("  " + a, w + 2) for i, (a, w) in enumerate(lines)]
    LiveArea(con.file).write(out + [("", 0)], [])


def answer(con, text, footer):
    """A whole reply at once (no streaming), drawn like a streamed one."""
    view = StreamView(con, None)
    view.feed(text)
    view.finish()
    if footer:
        con.print(Text("  ⎿  " + footer, style=DIM))
    con.print()


# ------------------------------------------------------------------ rendering
SYNC_ON, SYNC_OFF = "\x1b[?2026h", "\x1b[?2026l"   # synchronized output: a frame shows whole or not at all


def _size():
    for fd in (1, 2, 0):
        try:
            return os.get_terminal_size(fd)
        except OSError:
            continue
    return os.terminal_size((100, 30))


def cols():
    return max(20, _size().columns)


def rows():
    return max(8, _size().lines)


def _plain(style):
    return style is None or style.bgcolor is None or style.bgcolor.type == ColorType.DEFAULT


def _line(con, segs):
    """One rendered line as (escape codes, width in cells). Trailing blank space
    is dropped so the terminal can rewrap the line cleanly if the window
    narrows later, instead of leaving half-empty rows behind."""
    segs = [x for x in segs if not x.control]
    while segs and _plain(segs[-1].style) and not segs[-1].text.strip():
        segs.pop()
    if segs and _plain(segs[-1].style):
        segs[-1] = Segment(segs[-1].text.rstrip(), segs[-1].style)
    cs = getattr(con, "_color_system", None)
    text = "".join(x.style.render(x.text, color_system=cs) if (x.style and cs) else x.text for x in segs)
    return text, sum(cell_len(x.text) for x in segs)


def render(con, renderable, width):
    """Render anything Rich can draw to a list of (escape codes, width) lines."""
    opts = con.options.update(width=max(10, width), height=None)
    return [_line(con, ln) for ln in con.render_lines(renderable, opts, pad=False)]


class _Code(CodeBlock):
    """Code without a background box (it would turn into stripes when the
    window narrows), behind a thin rule so it still stands apart from prose."""

    def __rich_console__(self, console, options):
        code = str(self.text).rstrip("\n")
        syn = Syntax(code, self.lexer_name, theme=self.theme, word_wrap=True, padding=0,
                     background_color="default")
        bar = Segment("│ ", Style(color=LINE))
        for ln in console.render_lines(syn, options.update(width=max(10, options.max_width - 2)), pad=False):
            yield bar
            yield from ln
            yield Segment.line()


class _Heading(Heading):
    LEVEL_ALIGN = {f"h{i}": "left" for i in range(1, 7)}


class _Rule(HorizontalRule):
    def __rich_console__(self, console, options):
        yield Text("─" * max(1, options.max_width), style=LINE)


def _cite(m):
    before, url = m.group(1) or "", m.group(2)
    host = re.sub(r"^www\.", "", url.split("/")[2]) if url.count("/") >= 2 else url
    return (before + " " if before else "") + f"[{host}]({url})"


class MD(Markdown):
    """Rich's Markdown with code, headings and rules drawn the agx way.
    Citations some models write as 【https://…】 become short links."""
    elements = {**Markdown.elements, "fence": _Code, "code_block": _Code, "heading_open": _Heading, "hr": _Rule}

    def __init__(self, markup, *a, **k):
        markup = re.sub(r"(\S)?【\s*(https?://[^\s】]+)\s*】", _cite, markup)
        super().__init__(markup, *a, **k)


def trim(lines):
    """Drop blank rendered lines at both ends of a block (Rich starts some
    lists with one, which left the reply's ● alone on its own line)."""
    while lines and not _text_of(lines[0]).strip():
        lines = lines[1:]
    while lines and not _text_of(lines[-1]).strip():
        lines = lines[:-1]
    return lines


def _text_of(line):
    """The visible text of a rendered line: an (escapes, width) pair from
    render(), or a list of prompt_toolkit (style, text) fragments."""
    if isinstance(line, tuple):
        return re.sub(r"\x1b\[[0-9;:]*m|\x1b\]8;[^\x1b]*\x1b\\", "", line[0])
    return "".join(t for _, t in line)


_PARSER = None


def blocks(text):
    """Top-level Markdown blocks as (first line, end line, kind, item starts)."""
    global _PARSER
    if _PARSER is None:
        from markdown_it import MarkdownIt
        _PARSER = MarkdownIt().enable("strikethrough").enable("table")
    toks = _PARSER.parse(text)
    out = []
    for i, t in enumerate(toks):
        if t.level == 0 and t.nesting >= 0 and t.map:
            items = []
            if t.type in ("bullet_list_open", "ordered_list_open"):
                for u in toks[i + 1:]:
                    if u.level == 0:
                        break
                    if u.type == "list_item_open" and u.level == 1 and u.map:
                        items.append(u.map[0])
            out.append((t.map[0], t.map[1], t.type, items))
    return out


class LiveArea:
    """The few lines at the bottom that are redrawn: it remembers how wide
    each line it drew was, so it can climb back over them even after the
    terminal has rewrapped them for a narrower window, and erase from there."""

    def __init__(self, out):
        self.out, self.widths = out, []

    def _home(self):
        if not self.widths:
            return ""
        c = cols()
        up = sum(max(1, -(-w // c)) for w in self.widths) - 1
        return "\r" + (f"\x1b[{up}A" if up > 0 else "") + "\x1b[J"

    def write(self, perm, frame):
        """Print `perm` lines for good, then draw `frame` as the live part."""
        s = SYNC_ON + self._home()
        if perm:
            s += "\n".join(a for a, _ in perm) + "\n"
        s += "\n".join(a for a, _ in frame) + SYNC_OFF
        self.out.write(s)
        self.out.flush()
        self.widths = [w for _, w in frame]

    def cursor(self, show):
        self.out.write("\x1b[?25h" if show else "\x1b[?25l")
        self.out.flush()


class StreamView:
    """Shows a reply while it streams. Every finished top-level block goes
    into the scrollback once, rendered at the final width; inside an open code
    block every finished line does, and inside a list every finished item.
    Only the unfinished rest and the status line are live. Prints from
    elsewhere (con.print) while it runs are put above the live part."""

    def __init__(self, con, shimmer, fps=20):
        self.con, self.sh, self.fps = con, shimmer, fps
        self.area = LiveArea(con.file)
        self.lock = threading.RLock()
        self.stop_ev = threading.Event()
        self.thread = None
        self.text, self.done, self.part, self.started = "", 0, (None, 0), False

    # -- the text
    def feed(self, delta):
        with self.lock:
            self.text += delta

    def _width(self):
        return cols() - 3                       # the "● " gutter and one spare column

    def _lines(self, rendered, gap, live=False):
        out = []
        if gap and self.started and rendered:
            out.append(("", 0))
        for i, (a, w) in enumerate(rendered):
            if i == 0 and not self.started:
                dot = Style(color=BLUE if not live else MUTE, bold=True).render("● ", color_system=self.con._color_system)
                out.append((dot + a, w + 2))
            else:
                out.append(("  " + a, w + 2))
        if rendered and not live:
            self.started = True
        return out

    def _update(self, final):
        """Returns (lines to print for good, lines still live)."""
        lines = self.text.split("\n")
        base = self.done
        rest = "\n".join(lines[base:])
        found = [(a + base, b + base, k, [x + base for x in it]) for a, b, k, it in blocks(rest)] if rest.strip() else []
        W = self._width()
        complete, last = (found, None) if final else (found[:-1], found[-1] if found else None)
        perm = []
        for a, b, kind, _ in complete:
            r = trim(render(self.con, MD("\n".join(lines[a:b]), code_theme="monokai"), W))
            start, k = self.part
            skip = k if start == a else 0
            perm += self._lines(r[skip:], gap=skip == 0)
            self.done, self.part = b, (None, 0)
        live = []
        if last:
            a, b, kind, items = last
            start, k = self.part
            k = k if start == a else 0
            upto = None
            if kind in ("fence", "code_block") and len(lines) - 1 > a + 1:
                upto = len(lines) - 1               # every finished line of code
            elif len(items) > 1:
                upto = items[-1]                    # every finished list item
            if upto:
                r = trim(render(self.con, MD("\n".join(lines[a:upto]), code_theme="monokai"), W))
                if len(r) > k:
                    perm += self._lines(r[k:], gap=k == 0)
                    k = len(r)
            self.part = (a, k)
            full = trim(render(self.con, MD("\n".join(lines[a:]), code_theme="monokai"), W))
            live = self._lines(full[k:], gap=k == 0, live=True)
        return perm, live

    def _frame(self, live):
        if self.sh is None:
            return []
        status = self.sh.line()
        status.no_wrap, status.overflow = True, "ellipsis"
        room = max(1, rows() - 4)
        live = live[-room:]
        return live + ([("", 0)] if live else []) + render(self.con, status, cols() - 1)[:1]

    def _draw(self, final=False):
        with self.lock:
            perm, live = self._update(final)
            self.area.write(perm, [] if final else self._frame(live))

    # -- running
    def _run(self):
        while not self.stop_ev.wait(1 / self.fps):
            try:
                self._draw()
            except Exception:
                pass                                # never let drawing break a reply

    def start(self):
        if self.thread:
            return
        self.area.cursor(False)
        self.con.push_render_hook(self)
        self.stop_ev.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        self._draw()

    def stop(self):
        """Pause: clear the live part (for a question), keep what was printed."""
        if not self.thread:
            return
        self.stop_ev.set()
        self.thread.join()
        self.thread = None
        self.con.pop_render_hook()
        with self.lock:
            perm, _ = self._update(False)
            self.area.write(perm, [])
        self.area.cursor(True)

    def end_text(self):
        """The model stopped writing (it is calling a tool): print the rest of
        what it wrote and start a fresh paragraph for what comes after."""
        with self.lock:
            perm, _ = self._update(True)
            self.text, self.done, self.part, self.started = "", 0, (None, 0), False
            self.area.write(perm, self._frame([]) if self.thread else [])

    def note(self, *renderables):
        """Print lines (a tool step, program output) above the live part."""
        with self.lock:
            perm = []
            for r in renderables:
                perm += render(self.con, r, cols() - 1)
            self.area.write(perm, self._frame([]) if self.thread else [])

    def finish(self):
        if self.thread:
            self.stop_ev.set()
            self.thread.join()
            self.thread = None
            self.con.pop_render_hook()
        with self.lock:
            perm, _ = self._update(True)
            self.area.write(perm, [])
        self.area.cursor(True)

    # -- Rich calls this for every con.print while the view runs
    def process_renderables(self, renderables):
        with self.lock:
            perm = []
            for r in renderables:
                perm += render(self.con, r, cols() - 1)
            perm_text, live = self._update(False)
            self.area.write(perm_text + perm, self._frame(live))
        return []


# ------------------------------------------------------------------ input box
def _reflow_app():
    from prompt_toolkit.application import Application

    class ReflowApp(Application):
        """kitty, foot and others rewrap lines when a window narrows. The box's
        long border lines then take two rows each, and prompt_toolkit, which
        erases by the row count it drew, leaves the top of the old box behind
        (seen when a kitty tab bar or split changes the window). Before the
        usual erase, climb the extra rows the rewrap created."""

        def _on_resize(self):
            try:
                r = self.renderer
                old, new = r._last_size, self.output.get_size()
                scr, cy = r._last_screen, r._cursor_pos.y
                if old and scr and new.columns < old.columns and cy > 0:
                    extra = 0
                    for y in range(cy):
                        row = scr.data_buffer.get(y) or {}
                        used = 1 + max((x for x, ch in row.items() if ch.char not in (" ", "")), default=-1)
                        extra += max(0, -(-used // new.columns) - 1)
                    if extra:
                        self.output.cursor_up(extra)
                        self.output.flush()
            except Exception:
                pass                          # never let cosmetics break input
            super()._on_resize()
    return ReflowApp


_ReflowApp = None


class InputBox:
    """A bordered, rounded input box under the conversation, like a chat
    app: Enter sends, Alt+Enter or Ctrl+J adds a line, / opens commands,
    Up/Down walk history, Ctrl+C clears (twice on empty quits)."""

    def __init__(self, history, completer, title, status, placeholder="Ask anything"):
        global _ReflowApp
        _ReflowApp = _ReflowApp or _reflow_app()
        from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
        from prompt_toolkit.filters import Condition, has_completions
        from prompt_toolkit.formatted_text import FormattedText
        from prompt_toolkit.history import FileHistory
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.layout import HSplit, Layout, VSplit, Window
        from prompt_toolkit.layout.controls import FormattedTextControl
        from prompt_toolkit.layout.dimension import Dimension
        from prompt_toolkit.layout.menus import CompletionsMenu
        from prompt_toolkit.layout.processors import AfterInput, ConditionalProcessor
        from prompt_toolkit.styles import Style
        from prompt_toolkit.widgets import TextArea

        self.title, self.status = title, status
        self.last_cc = 0.0
        self.note = ""
        empty = Condition(lambda: not self.ta.text)
        self.ta = TextArea(
            multiline=True, wrap_lines=True, completer=completer, complete_while_typing=True,
            history=FileHistory(history), auto_suggest=AutoSuggestFromHistory(),
            height=Dimension(min=1, max=12), dont_extend_height=True, prompt=[("class:arrow", "› ")],
            input_processors=[ConditionalProcessor(AfterInput(placeholder, style="class:placeholder"), empty)],
            style="class:input", focus_on_click=True)
        kb = KeyBindings()
        no_args = {"/help", "/new", "/models", "/status", "/history", "/crew", "/web", "/exit",
                   "/retry", "/copy", "/drop", "/gallery", "/code", "/clear", "/quit", "/undo", "/routines", "/projects"}

        @kb.add("enter")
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
            e.app.exit(result=text)

        @kb.add("escape", "enter")
        @kb.add("c-j")
        def _(e):
            e.current_buffer.insert_text("\n")

        @kb.add("c-c")
        def _(e):
            if self.ta.text:
                self.ta.buffer.reset()
                return
            if time.time() - self.last_cc < 2.0:
                e.app.exit(result=None)
            else:
                self.last_cc = time.time()
                self.note = "press ctrl+c again to quit"

        @kb.add("c-d")
        def _(e):
            if not self.ta.text:
                e.app.exit(result=None)

        # Borders and the hint bar are built from windows the layout sizes, never
        # from a measured terminal width: when the window resizes (a kitty tab
        # bar appearing, a split) the old box is erased instead of left behind.
        def hints_left():
            if self.note and time.time() - self.last_cc < 2.0:
                return [("class:warn", "  " + self.note)]
            self.note = ""
            return self.status()

        def hints_right():
            out = []
            for k, v in (("enter", "send"), ("alt+enter", "newline"), ("/", "commands"), ("ctrl+c", "clear")):
                out += [("class:key", k), ("class:hint", f" {v}  ")]
            return out

        def label():
            # ╭─ Λ model ──╮ with the mark breathing while the box waits
            g = GLYPHS[int(time.time() / 0.16) % len(GLYPHS)] if animate() else MARK
            return [("class:border", "╭─"), ("class:glyph", f" {g}"), ("class:label", f" {self.title()} ")]

        line = lambda ch, **k: Window(char=ch, height=1, style="class:border", **k)
        fixed = lambda fn: Window(FormattedTextControl(fn), height=1, dont_extend_width=True)
        side = lambda: Window(char="│", width=1, style="class:border")
        # every row keeps one free column on the right, so a window one column
        # narrower cannot wrap the box onto a second line
        gap = lambda: Window(width=1, height=1)
        frame = HSplit([
            VSplit([fixed(label), line("─"), line("╮", width=1), gap()]),
            VSplit([side(), Window(width=1), self.ta, Window(width=1), side(), Window(width=1)]),
            VSplit([line("╰", width=1), line("─"), line("╯", width=1), gap()]),
        ])
        menu = CompletionsMenu(max_height=9, scroll_offset=1)
        try:                                   # as tall as its matches, no more
            from prompt_toolkit.filters import to_filter
            menu.content.dont_extend_height = to_filter(True)
        except Exception:
            pass
        layout = Layout(HSplit([
            frame,
            menu,
            VSplit([fixed(hints_left), Window(height=1), fixed(hints_right), gap()], style="class:bar"),
        ]), focused_element=self.ta)
        style = Style.from_dict({
            "border": LINE, "glyph": f"bold {BLUE}", "label": FG2,
            "arrow": f"bold {BLUE}", "input": FG, "placeholder": DIM, "bar": MUTE, "hint": DIM, "key": FG2,
            "warn": "#fbbf24", "auto-suggestion": DIM,
            "completion-menu": "bg:#0e1219", "completion-menu.completion": f"bg:#0e1219 {FG2}",
            "completion-menu.completion.current": f"bg:{PICKED} #ffffff bold",
            "completion-menu.meta.completion": f"bg:#0e1219 {DIM}",
            "completion-menu.meta.completion.current": f"bg:{PICKED} {FG2}",
            "scrollbar.background": "bg:#141922", "scrollbar.button": "bg:#334257",
        })
        self.app = _ReflowApp(layout=layout, key_bindings=kb, style=style, full_screen=False,
                              erase_when_done=True, mouse_support=False, color_depth=color_depth(),
                              refresh_interval=0.16 if animate() else None)

    def ask(self):
        self.ta.text = ""
        self.last_cc = 0.0
        return self.app.run()


# ---------------------------------------------------------------- the dust sphere
class DustSphere:
    """A globe of dust drawn with braille dots (2 x 4 to a character cell): points on a turning sphere that swell
    with `level`, loose dust that drifts off it, and a mode that sets the colour and the motion:
    thinking (amber, twisting, dust drawn in), writing (blue-teal, swelling), tool (violet), error (red).
    `frame` gives lines of (style, text) fragments for prompt_toolkit. Nothing here reads the clock or a
    random source on its own, so the same arguments draw the same picture."""
    TONES = {"thinking": (255, 194, 102), "writing": (56, 189, 248), "tool": (167, 139, 250), "error": (248, 113, 113),
             "idle": (150, 178, 255), "listening": (92, 224, 255), "speaking": (118, 178, 255), "muted": (120, 128, 150),
             "transcribing": (255, 194, 102)}
    BITS = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))      # braille dot for (row in cell, column in cell)

    def __init__(self, points=520, dust=60, seed=7, globe=False):
        import math, random
        self._m = math
        rnd = random.Random(seed)
        g = math.pi * (3 - math.sqrt(5))
        self.globe = globe
        self.pts = []
        if globe:
            # a globe of dotted lines (five parallels, twelve meridians): it keeps its shape at terminal sizes, where
            # loose dots read as noise. The fourth value is the latitude, so the voice ripples from pole to pole.
            for lat in (-60, -30, 0, 30, 60):
                f = math.radians(lat)
                n = int(150 * math.cos(f)) + 24
                for i in range(n):
                    a = i / n * 6.283
                    self.pts.append((math.cos(f) * math.cos(a), math.sin(f), math.cos(f) * math.sin(a), f))
            for k in range(12):
                a = k / 12 * 6.283
                for i in range(61):                               # stop short of the poles, where they would crowd
                    f = -1.31 + i / 60 * 2.62
                    self.pts.append((math.cos(f) * math.cos(a), math.sin(f), math.cos(f) * math.sin(a), f))
        for i in range(0 if globe else points):
            y = 1 - 2 * (i + .5) / points
            r = math.sqrt(1 - y * y)
            self.pts.append((math.cos(i * g) * r, y, math.sin(i * g) * r, rnd.random() * 6.283))
        self.dust = [(rnd.random() * 6.283, math.acos(2 * rnd.random() - 1), rnd.random()) for _ in range(dust)]
        self.ring = [(rnd.random() * 6.283, 1.32 + rnd.random() * .12, .5 + rnd.random() * .3) for _ in range(max(40, points // 6))]

    def frame(self, t, level=0.0, mode="writing", cols=22, rows=9, scale=.36):
        m = self._m
        level = max(0.0, min(1.0, level))
        W, H = cols * 2, rows * 4
        R = min(W, H) * scale
        think = mode in ("thinking", "transcribing")
        ay, ax = t * (1.3 if think else .3 + level * .9), .42
        cy, sy, cx_, sx = m.cos(ay), m.sin(ay), m.cos(ax), m.sin(ax)
        depth = [[-9.0] * W for _ in range(H)]

        def plot(x, y, z, bright):
            k = 2.8 / (2.8 - z)
            px, py = int(W / 2 + x * R * k * 1.0), int(H / 2 + y * R * k * .5 * 2)        # a cell is about twice as tall as wide
            if 0 <= px < W and 0 <= py < H and z + bright > depth[py][px]:
                depth[py][px] = z + bright

        for x, y, z, ph in self.pts:
            if think:
                tw = m.sin(t * 1.4) * y * 1.1
                x, z = x * m.cos(tw) - z * m.sin(tw), x * m.sin(tw) + z * m.cos(tw)
            if self.globe:                                         # breathe as a whole, a soft wave running through
                sw = 1 + level * (.1 + .07 * m.sin(ph * 3 + t * 7)) + .015 * m.sin(t * 1.2)
            else:
                sw = 1 + level * .26 * m.sin(ph + t * (3 + level * 6)) * (.5 + .5 * m.sin(ph * 3.1)) + .025 * m.sin(t * 1.3 + ph)
            x, y, z = x * sw, y * sw, z * sw
            X, Z0 = x * cy + z * sy, -x * sy + z * cy
            plot(X, y * cx_ - Z0 * sx, y * sx + Z0 * cx_, 0.0)
        for a, b, seed in self.dust:                                   # loose dust: out from the surface (in, when thinking)
            life = (t * .55 + seed) % 1.0
            rad = (1.9 - .9 * life) if think else (1.02 + life * (.2 + level * .75))
            if not think and level < .08 and seed > .25:
                continue
            x, y, z = m.sin(b) * m.cos(a + life * .6) * rad, m.cos(b) * rad, m.sin(b) * m.sin(a + life * .6) * rad
            X, Z0 = x * cy + z * sy, -x * sy + z * cy
            plot(X, y * cx_ - Z0 * sx, y * sx + Z0 * cx_, -.15)
        if think:                                                       # a tilted ring of dust going round
            ct, st = m.cos(.55), m.sin(.55)
            for a0, rad, v in self.ring:
                a = a0 + t * v
                x, z0 = m.cos(a) * rad, m.sin(a) * rad
                y, z = -z0 * st, z0 * ct
                X, Z0 = x * cy + z * sy, -x * sy + z * cy
                plot(X, y * cx_ - Z0 * sx, y * sx + Z0 * cx_, -.1)
        tone = self.TONES.get(mode, self.TONES["writing"])
        out = []
        for r in range(rows):
            line, run, style = [], "", None
            for c in range(cols):
                bits, d = 0, -9.0
                for dr in range(4):
                    for dc in range(2):
                        v = depth[r * 4 + dr][c * 2 + dc]
                        if v > -9:
                            bits |= self.BITS[dr][dc]
                            d = max(d, v)
                ch = chr(0x2800 + bits) if bits else " "
                if bits:
                    k = max(.25, min(1.0, (d + 1.3) / 2.3))
                    st = "fg:#%02x%02x%02x" % tuple(int(v * k + 12 * (1 - k)) for v in tone)
                else:
                    st = ""
                if st != style and run:
                    line.append((style or "", run))
                    run = ""
                style = st
                run += ch
            if run:
                line.append((style or "", run))
            out.append(line)
        return out
