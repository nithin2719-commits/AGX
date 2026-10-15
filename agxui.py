"""Terminal visuals for agx: the dancing logo, the shimmering spinner, the
welcome card and the bordered input box.

Everything degrades: no colour without a terminal, no animation with
AGX_NO_ANIM=1 or a narrow window, and a plain prompt without prompt_toolkit.
"""
import math, os, random, shutil, sys, time

from rich.console import Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich import box as rbox

# The palette, shared with the web dashboard.
FG, FG2, MUTE, DIM, LINE = "#edf1f7", "#b9c3d2", "#8392a6", "#586676", "#334257"
BLUE, BLUE_HI, BLUE_LO = "#4f8cff", "#8ab6ff", "#3d74e6"

# "ANSI Shadow" letters. Solid blocks take the colour, the box-drawing
# strokes are the shadow.
LETTERS = {
    "A": [" █████╗ ", "██╔══██╗", "███████║", "██╔══██║", "██║  ██║", "╚═╝  ╚═╝"],
    "G": [" ██████╗ ", "██╔════╝ ", "██║  ███╗", "██║   ██║", "╚██████╔╝", " ╚═════╝ "],
    "X": ["██╗  ██╗", "╚██╗██╔╝", " ╚███╔╝ ", " ██╔██╗ ", "██╔╝ ██╗", "╚═╝  ╚═╝"],
}
ORDER = ["A", "G", "X"]

# Thinking verbs, rotated while a model works.
VERBS = ["Thinking", "Routing", "Reasoning", "Weaving", "Distilling", "Untangling",
         "Cross-checking", "Composing", "Decoding", "Synthesizing", "Mulling", "Calibrating",
         "Sketching", "Wiring it up", "Connecting dots", "Brewing"]
DRAW_VERBS = ["Drawing", "Sketching", "Painting", "Lighting the scene", "Mixing colours", "Framing"]
# The spinner: a dot that grows into the X of the logo and back.
GLYPHS = ["·", "∙", "×", "✕", "✖", "✕", "×", "∙"]
# Slows the intro for recording it (AGX_ANIM_SPEED=0.25 plays it at quarter speed).
SPEED = max(0.05, float(os.environ.get("AGX_ANIM_SPEED", "1") or 1))


def animate():
    return (sys.stdout.isatty() and not os.environ.get("AGX_NO_ANIM")
            and os.environ.get("TERM", "") != "dumb")


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _mix(a, b, t):
    t = max(0.0, min(1.0, t))
    x, y = _hex(a), _hex(b)
    return "#%02x%02x%02x" % tuple(round(x[i] + (y[i] - x[i]) * t) for i in range(3))


# ------------------------------------------------------------------ the logo
def _colour(ch, letter, row, glow):
    """Colour of one character of the logo; glow 0..1 brightens it."""
    if ch == " ":
        return None
    solid = ch == "█"
    if letter == "X":
        base = _mix(BLUE_HI, BLUE_LO, row / 5) if solid else "#2b4c8f"
    else:
        base = FG if solid else "#3a4658"
    return _mix(base, "#ffffff", glow * (0.85 if solid else 0.6)) if glow else base


class Logo:
    """The AGX wordmark. With t set it dances: letters jump in one after
    another, bob in a wave, and a light sweeps across before it settles."""
    DURATION = 1.7

    def __init__(self, t0=None):
        self.t0 = t0

    def frame(self, t):
        rows = 8                          # one row of headroom above, one below
        grid = [[(" ", None)] * 28 for _ in range(rows)]
        x = 0
        for i, name in enumerate(ORDER):
            art = LETTERS[name]
            w = len(art[0])
            off = 0
            visible = True
            if t is not None:
                start = 0.09 * i
                dt = t - start
                if dt < 0:
                    visible = False
                elif dt < 0.28:           # jump in from below
                    off = round(2 * (1 - dt / 0.28))
                else:                     # bob in a wave that dies away
                    decay = max(0.0, 1 - (t - 0.3) / 1.0)
                    off = round(-math.sin((t - 0.3) * 9 - i * 1.1) * 1.2 * decay)
            if visible:
                for r, line in enumerate(art):
                    rr = 1 + r + off
                    if 0 <= rr < rows:
                        for c, ch in enumerate(line):
                            glow = 0.0
                            if t is not None and 0.45 < t < 1.6:
                                band = (t - 0.45) / 1.1 * 40 - 6
                                d = abs((x + c) - band - r * 0.6)
                                glow = max(0.0, 1 - d / 3.2)
                            grid[rr][x + c] = (ch, _colour(ch, name, r, glow))
            x += w + 1
        return grid

    def render(self, t=None):
        out = []
        for row in self.frame(t):
            line = Text("  ")
            for ch, col in row:
                line.append(ch, style=col or "")
            out.append(line)
        return Text("\n").join(out)

    def __rich_console__(self, console, options):
        t = None if self.t0 is None else (time.time() - self.t0) * SPEED
        yield self.render(t)


def small_mark():
    t = Text("  ")
    t.append("AG", style=f"bold {FG}")
    t.append("X", style=f"bold {BLUE}")
    return t


def intro(con):
    """Play the dancing logo once, then leave it on screen."""
    if con.size.width < 34:
        con.print(small_mark())
        return
    if not animate():
        con.print(Logo().render(None))
        return
    from rich.live import Live
    logo = Logo(time.time())
    try:
        with Live(logo, console=con, refresh_per_second=40, transient=False) as live:
            while (time.time() - logo.t0) * SPEED < Logo.DURATION:
                time.sleep(0.02)
            logo.t0 = None                # settle on the still frame
            live.refresh()
    except KeyboardInterrupt:
        pass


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
            out.append(ch, style=_mix("#5d7fc4", "#e4eeff", max(0.0, 1 - d / 3)))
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


# ------------------------------------------------------------------ welcome
def welcome(con, where, providers, engines, model, cwd=None):
    names = {"nvidia": "NVIDIA", "opencode": "OpenCode", "openrouter": "OpenRouter", "ollama": "Ollama",
             "ovh": "OVH", "huggingface": "Hugging Face", "github": "GitHub", "gemini": "Gemini",
             "groq": "Groq", "cerebras": "Cerebras", "mistral": "Mistral", "zai": "Z.ai",
             "chatanywhere": "ChatAnywhere"}
    g = Table.grid(padding=(0, 2))
    g.add_column(style=MUTE, no_wrap=True)
    g.add_column(style=FG2)
    g.add_row("models", " · ".join(names.get(p, p) for p in providers) or Text("none ready - agx status", style="#f87171"))
    if engines:
        g.add_row("images", " · ".join(engines))
    g.add_row("using", Text(model, style=f"bold {BLUE}"))
    g.add_row("where", (cwd or os.getcwd()).replace(os.path.expanduser("~"), "~", 1)
              + ("" if where == "this machine" else f"  ·  {where}"))
    head = Text()
    head.append("✕ ", style=f"bold {BLUE}")
    head.append("Welcome to AGX", style=f"bold {FG}")
    head.append("  every free model, images and your crew in one terminal", style=MUTE)
    con.print(Panel(Group(head, Text(""), g), box=rbox.ROUNDED, border_style=LINE,
                    padding=(0, 2), width=min(con.size.width, 92)))
    tips = Text("  ")
    for k, v in (("/img", " draw"), ("  /see", " a picture"), ("  /model", " switch"),
                 ("  /help", " everything"), ("  drop a file", " to attach")):
        tips.append(k, style=FG2)
        tips.append(v, style=DIM)
    con.print(tips)
    con.print()


def you(con, text, attach=None):
    """Echo what was sent, the way it will read back later."""
    width = min(con.size.width, 100)
    t = Text()
    t.append("› ", style=f"bold {BLUE}")
    t.append(text, style=FG2)
    if attach:
        t.append(f"  📎 {os.path.basename(attach)}", style=MUTE)
    con.print(Panel(t, box=rbox.SIMPLE, style="on #121823", padding=(0, 1), width=width))


def answer(con, text, footer):
    from rich.markdown import Markdown
    g = Table.grid(padding=0)
    g.add_column(width=2, no_wrap=True)
    g.add_column(ratio=1)
    g.add_row(Text("● ", style=f"bold {BLUE}"), Markdown(text, code_theme="monokai"))
    con.print(g, width=min(con.size.width, 112))
    if footer:
        con.print(Text("  ⎿  " + footer, style=DIM))
    con.print()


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
                   "/retry", "/copy", "/drop", "/gallery", "/code", "/clear", "/quit"}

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
            # ╭─ ✕ model ──╮ with the X breathing while the box waits
            g = GLYPHS[int(time.time() / 0.16) % len(GLYPHS)] if animate() else "✕"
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
            "completion-menu.completion.current": "bg:#1b2a45 #ffffff bold",
            "completion-menu.meta.completion": f"bg:#0e1219 {DIM}",
            "completion-menu.meta.completion.current": f"bg:#1b2a45 {FG2}",
            "scrollbar.background": "bg:#141922", "scrollbar.button": "bg:#334257",
        })
        self.app = _ReflowApp(layout=layout, key_bindings=kb, style=style, full_screen=False,
                              erase_when_done=True, mouse_support=False,
                              refresh_interval=0.16 if animate() else None)

    def ask(self):
        self.ta.text = ""
        self.last_cc = 0.0
        return self.app.run()
