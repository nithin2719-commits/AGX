"""Offline tests for agxtui.py: nothing here touches the network, a model,
a terminal or a prompt_toolkit Application.

Run:  python3 -m unittest discover -s tests -v
"""
import io
import threading, os, struct, sys, unittest, zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from rich.console import Console
from rich.style import Style
from rich.text import Text
from rich.theme import Theme

import agxui
import agxtui
from agxtui import pt_style, _STYLES, Ansi, User, Reply, Picture, Capture


# ------------------------------------------------------------------ helpers
def _make_ui():
    """A minimal object that quacks enough like TUI for Item.build / .lines:
    it has a render(renderable, width) that mirrors TUI.render and an
    add_output(text) that records calls."""

    class FakeUI:
        def __init__(self):
            self.rcon = Console(file=io.StringIO(), force_terminal=True,
                                color_system="truecolor", highlight=False,
                                width=120)
            self.outputs = []
            self.lock = threading.RLock()

        def render(self, renderable, width):
            opts = self.rcon.options.update(width=max(10, width), height=None)
            out = []
            for ln in self.rcon.render_lines(renderable, opts, pad=False):
                frags = [(pt_style(x.style), x.text) for x in ln if not x.control]
                while frags and not frags[-1][1].strip() and "bg:" not in frags[-1][0]:
                    frags.pop()
                out.append(frags)
            return out

        def add_output(self, text):
            self.outputs.append(text)

    return FakeUI()


def _png(w, h):
    """A tiny valid PNG."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    raw = b"".join(b"\x00" + b"\x00\x00\x00" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBB B", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class TestUpdate(unittest.TestCase):
    """An open terminal goes on as the new version, in the same chat."""

    def ui(self, **over):
        from types import SimpleNamespace as N
        u = N(busy=False, queue=[], asking=lambda: False, voice=None, ta=N(text=""), s={}, agx=N(RC={}))
        u.__dict__.update(over)
        return u

    def test_only_at_a_quiet_moment(self):
        from types import SimpleNamespace as N
        quiet = agxtui.TUI.quiet
        self.assertTrue(quiet(self.ui()))
        for over in ({"busy": True}, {"queue": ["x"]}, {"asking": lambda: True}, {"voice": object()}, {"ta": N(text="half")}, {"s": {"attach": "a.png"}},
                     {"agx": N(RC={"client": object()})}):
            self.assertFalse(quiet(self.ui(**over)), over)

    def test_the_chat_goes_over_to_the_new_one(self):
        import agx
        from unittest import mock
        log = [{"role": "user", "content": "hi"}]
        s = {**agx.new_chat("big"), "id": "20260101-000000", "mode": "plan", "log": log, "autorun": True}
        with mock.patch.object(os, "execve") as ex, mock.patch("atexit._run_exitfuncs"), mock.patch.object(agx, "RELAUNCH", ["--remote", "x"]):
            agx.start_again(s)
        exe, argv, env = ex.call_args[0]
        self.assertEqual(argv[1:], [os.path.abspath(agx.__file__), "--remote", "x"])
        self.assertNotIn("hi", env["AGX_CARRY"])
        store = mock.Mock(get_chat=lambda cid: {"id": cid, "title": "t", "log": log})
        with mock.patch.dict(os.environ, {"AGX_CARRY": env["AGX_CARRY"]}), mock.patch.object(agx, "_store", lambda: store):
            new = agx.carried()
            self.assertNotIn("AGX_CARRY", os.environ)
            self.assertIsNone(agx.carried())
        self.assertEqual({k: new[k] for k in ("id", "model", "mode", "log", "autorun")}, {k: s[k] for k in ("id", "model", "mode", "log", "autorun")})


# ================================================================== pt_style
class TestPtStyle(unittest.TestCase):

    def setUp(self):
        _STYLES.clear()

    def tearDown(self):
        _STYLES.clear()

    def test_none_returns_empty(self):
        self.assertEqual(pt_style(None), "")

    def test_bold(self):
        s = Style(bold=True)
        out = pt_style(s)
        self.assertIn("bold", out)

    def test_fg_colour(self):
        s = Style(color="#ff0000")
        out = pt_style(s)
        self.assertTrue(out.startswith("fg:"))

    def test_bg_colour(self):
        s = Style(bgcolor="#00ff00")
        out = pt_style(s)
        self.assertIn("bg:", out)

    def test_fg_and_bg(self):
        s = Style(color="#112233", bgcolor="#aabbcc")
        out = pt_style(s)
        self.assertIn("fg:", out)
        self.assertIn("bg:", out)

    def test_cached(self):
        s = Style(italic=True)
        first = pt_style(s)
        second = pt_style(s)
        self.assertIs(first, second)
        self.assertIn(s, _STYLES)


# ================================================================== Ansi
class TestAnsi(unittest.TestCase):

    def test_split_lines(self):
        a = Ansi()
        a.add("hello\nworld\n")
        self.assertTrue(len(a.rows) >= 2)

    def test_plain_fragments(self):
        a = Ansi()
        a.add("just text")
        # every fragment is (style_str, text)
        for row in a.rows:
            for style, text in row:
                self.assertIsInstance(style, str)
                self.assertIsInstance(text, str)

    def test_coloured_fragments(self):
        a = Ansi()
        a.add("\x1b[31mred\x1b[0m plain")
        flat = "".join(t for row in a.rows for _, t in row)
        self.assertIn("red", flat)
        self.assertIn("plain", flat)

    def test_drops_osc8_links(self):
        a = Ansi()
        a.add("\x1b]8;;https://example.com\x07link\x1b]8;;\x07")
        flat = "".join(t for row in a.rows for _, t in row)
        self.assertNotIn("https://example.com", flat)
        self.assertIn("link", flat)

    def test_drops_cursor_movement(self):
        a = Ansi()
        a.add("\x1b[2Ahello\x1b[3B")
        flat = "".join(t for row in a.rows for _, t in row)
        self.assertIn("hello", flat)
        self.assertNotIn("[2A", flat)


# ================================================================== User
class TestUser(unittest.TestCase):

    def test_build_returns_lines(self):
        ui = _make_ui()
        u = User("hello world")
        lines = u.build(ui, 60)
        self.assertIsInstance(lines, list)
        self.assertTrue(len(lines) >= 1)

    def test_contains_marker(self):
        ui = _make_ui()
        u = User("test message")
        lines = u.build(ui, 80)
        flat = "".join(t for row in lines for _, t in row)
        self.assertIn("›", flat)

    def test_width_respected(self):
        ui = _make_ui()
        u = User("short")
        narrow = u.build(ui, 30)
        wide = u.build(ui, 120)
        # both render successfully
        self.assertTrue(len(narrow) >= 1)
        self.assertTrue(len(wide) >= 1)


# ================================================================== Reply
class TestReply(unittest.TestCase):

    def test_write_appends_to_last_md(self):
        r = Reply()
        r.write("hello ")
        r.write("world")
        self.assertEqual(len(r.parts), 1)
        self.assertEqual(r.parts[0], ["md", "hello world"])

    def test_note_starts_new_part(self):
        r = Reply()
        r.write("text")
        r.note(Text("a tool step"))
        self.assertEqual(len(r.parts), 2)
        self.assertEqual(r.parts[0][0], "md")
        self.assertEqual(r.parts[1][0], "note")

    def test_write_after_note_starts_new_md(self):
        r = Reply()
        r.write("first")
        r.note(Text("step"))
        r.write("second")
        self.assertEqual(len(r.parts), 3)
        self.assertEqual(r.parts[2], ["md", "second"])

    def test_lines_blue_dot_on_first_line(self):
        ui = _make_ui()
        r = Reply()
        r.write("hello world")
        lines = r.lines(ui, 80)
        self.assertTrue(len(lines) >= 1)
        # the first fragment of the first line should contain the blue dot
        first_row = lines[0]
        first_text = "".join(t for _, t in first_row)
        self.assertIn("●", first_text)
        # if there is a second text line, it should NOT have the dot
        text_lines = [ln for ln in lines if ln]  # skip blanks
        if len(text_lines) > 1:
            second_text = "".join(t for _, t in text_lines[1])
            self.assertNotIn("●", second_text)

    def test_footer(self):
        ui = _make_ui()
        r = Reply()
        r.write("ok")
        r.footer = "gpt-4 · 1.2 s"
        lines = r.lines(ui, 80)
        flat = "".join(t for row in lines for _, t in row)
        self.assertIn("gpt-4", flat)

    def test_finished_block_cached(self):
        ui = _make_ui()
        r = Reply()
        r.write("paragraph one\n\nparagraph two\n\nthird paragraph")
        _ = r.lines(ui, 60)
        # completed blocks should be cached in r.blocks
        self.assertTrue(len(r.blocks) > 0)


# ================================================================== Picture
class TestPicture(unittest.TestCase):

    def test_missing_file_fallback(self):
        ui = _make_ui()
        p = Picture("/no/such/file.png")
        lines = p.build(ui, 80)
        self.assertEqual(len(lines), 1)
        flat = "".join(t for _, t in lines[0])
        self.assertIn("picture", flat.lower())

    def test_pil_image_renders(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("PIL not installed")
        import tempfile
        im = Image.new("RGB", (16, 16), color=(100, 150, 200))
        path = os.path.join(tempfile.gettempdir(), "_test_agxtui_pic.png")
        try:
            im.save(path)
            ui = _make_ui()
            p = Picture(path, cols=20)
            lines = p.build(ui, 40)
            # rows = h/2 where h is the scaled height (>= 2), so at least 1 row
            self.assertTrue(len(lines) >= 1)
            for row in lines:
                # every row starts with a 2-space indent then half-block characters
                texts = "".join(t for _, t in row)
                self.assertTrue(len(texts) > 0)
            # width of pixel characters should match the requested cols (clamped)
            pixel_chars = sum(1 for _, t in lines[0] if "▀" in t)
            self.assertTrue(pixel_chars > 0)
        finally:
            if os.path.exists(path):
                os.unlink(path)


# ================================================================== Capture
class TestCapture(unittest.TestCase):

    def test_whole_lines_forwarded(self):
        ui = _make_ui()
        cap = Capture(ui)
        cap.write("hello\n")
        self.assertEqual(len(ui.outputs), 1)
        self.assertIn("hello", ui.outputs[0])

    def test_partial_line_buffered(self):
        ui = _make_ui()
        cap = Capture(ui)
        cap.write("no newline yet")
        self.assertEqual(len(ui.outputs), 0)
        self.assertEqual(cap.buf, "no newline yet")

    def test_flush_sends_partial(self):
        ui = _make_ui()
        cap = Capture(ui)
        cap.write("partial")
        cap.flush()
        self.assertEqual(len(ui.outputs), 1)
        self.assertIn("partial", ui.outputs[0])
        self.assertEqual(cap.buf, "")

    def test_multiline_split(self):
        ui = _make_ui()
        cap = Capture(ui)
        cap.write("aaa\nbbb\nccc")
        # "aaa\nbbb\n" sent, "ccc" kept
        self.assertEqual(len(ui.outputs), 1)
        self.assertIn("aaa", ui.outputs[0])
        self.assertIn("bbb", ui.outputs[0])
        self.assertEqual(cap.buf, "ccc")


# ================================================================== agxui.blocks
class TestBlocks(unittest.TestCase):

    def test_paragraph_fence_list(self):
        text = "Hello world.\n\n```python\nprint(1)\n```\n\n- one\n- two\n"
        found = agxui.blocks(text)
        self.assertTrue(len(found) >= 3)
        kinds = [k for _, _, k, _ in found]
        self.assertIn("paragraph_open", kinds)
        self.assertIn("fence", kinds)
        self.assertIn("bullet_list_open", kinds)

    def test_each_block_has_line_range(self):
        text = "A paragraph.\n\n> a quote\n"
        found = agxui.blocks(text)
        for a, b, kind, items in found:
            self.assertIsInstance(a, int)
            self.assertIsInstance(b, int)
            self.assertTrue(b > a)


# ================================================================== agxui.Logo
class TestLogo(unittest.TestCase):

    def test_frame_size_t_none(self):
        logo = agxui.Logo(headroom=1)
        grid = logo.frame(t=None)
        self.assertEqual(len(grid), 1 + 6 + 1)   # headroom + 6 letter rows + 1 below
        self.assertEqual(len(grid[0]), agxui.Logo.W)

    def test_frame_size_t_half(self):
        logo = agxui.Logo(headroom=1)
        grid = logo.frame(t=0.5)
        self.assertEqual(len(grid), 1 + 6 + 1)
        self.assertEqual(len(grid[0]), 28)

    def test_frame_size_idle(self):
        logo = agxui.Logo(headroom=1)
        grid = logo.frame(t=None, idle=0.3)
        self.assertEqual(len(grid), 1 + 6 + 1)
        self.assertEqual(len(grid[0]), 28)

    def test_frame_t_zero_only_a_has_started(self):
        # A starts its jump at t=0 (two rows low, so only its top shows);
        # G and X start 0.09 s and 0.18 s later, so their columns are blank
        grid = agxui.Logo(headroom=1).frame(t=0)
        g_and_x = range(9, agxui.Logo.W)
        for row in grid:
            for c in g_and_x:
                self.assertEqual(row[c][0], " ")
        self.assertTrue(any(ch != " " for row in grid for ch, _ in row[:8]))

    def test_headroom_affects_rows(self):
        for hr in (0, 2, 4):
            logo = agxui.Logo(headroom=hr)
            grid = logo.frame(t=None)
            self.assertEqual(len(grid), hr + 7)


# ================================================================== agxui.home
class TestHome(unittest.TestCase):

    def _info(self):
        return {"model": "test-model", "version": "0.1", "cwd": "/tmp",
                "providers": ["openrouter"], "recent": []}

    def test_renders_wide(self):
        r = agxui.home(self._info(), width=100)
        # should be a Rich Group renderable; rendering it must not raise
        ui = _make_ui()
        lines = ui.render(r, 100)
        self.assertTrue(len(lines) > 0)

    def test_renders_narrow(self):
        r = agxui.home(self._info(), width=30)
        ui = _make_ui()
        lines = ui.render(r, 30)
        self.assertTrue(len(lines) > 0)

    def test_very_narrow_returns_small_mark(self):
        # width < 40 triggers the small_mark() path
        r = agxui.home(self._info(), width=35)
        ui = _make_ui()
        lines = ui.render(r, 35)
        self.assertTrue(len(lines) >= 1)


if __name__ == "__main__":
    unittest.main()


class TestSelection(unittest.TestCase):
    """Selecting text in the conversation with the mouse."""

    def view(self, lines, sel):
        v = agxtui.ChatView(None)
        v.lines, v.sel = lines, sel
        return v

    def test_copy_strips_reply_gutter_and_code_rule_but_keeps_indentation(self):
        lines = [[("", " "), ("fg:#4f8cff", "● "), ("", "Here is code:")],
                 [("", " "), ("", "  "), ("fg:#334257", "│ "), ("", "def f():")],
                 [("", " "), ("", "  "), ("fg:#334257", "│ "), ("", "    return 1")]]
        v = self.view(lines, [(0, 0), (2, 200)])
        self.assertEqual(v.selected_text(), "Here is code:\ndef f():\n    return 1")

    def test_copy_part_of_one_line(self):
        v = self.view([[("", " "), ("", "  hello wide world")]], [(0, 9), (0, 12)])
        self.assertEqual(v.selected_text(), "wide")

    def test_selection_backwards_is_the_same(self):
        v = self.view([[("", " "), ("", "  hello wide world")]], [(0, 12), (0, 9)])
        self.assertEqual(v.selected_text(), "wide")

    def test_picture_cells_are_not_copied(self):
        pic = agxtui.PLACEHOLDER + "̅̅"
        v = self.view([[("", "  "), ("fg:#001092", pic * 3)], [("", " "), ("", "  caption")]], [(0, 0), (1, 100)])
        self.assertEqual(v.selected_text(), "caption")

    def test_mark_highlights_only_the_selected_cells(self):
        v = self.view([[("", "abcdef")]], [(0, 2), (0, 3)])
        marked = v._mark(0, v.lines[0])
        self.assertEqual([ch for st, ch in marked if agxtui.selected() in st], ["c", "d"])

    def test_double_click_selects_a_word(self):
        v = self.view([[("", " "), ("", "  run agx --inline now")]], None)
        self.assertEqual(tuple(v._word(0, 8)), ((0, 7), (0, 9)))      # agx
        self.assertEqual(tuple(v._word(0, 13)), ((0, 11), (0, 18)))   # --inline, dashes included



class DustSphereTests(unittest.TestCase):
    """The braille dust sphere: deterministic, inside its box, and honest about level and mode."""

    @staticmethod
    def flat(frame):
        return "\n".join("".join(t for _, t in line) for line in frame)

    def test_same_arguments_draw_the_same_picture_and_it_fits_its_box(self):
        a = agxui.DustSphere().frame(2.0, .5, "writing", 22, 9)
        b = agxui.DustSphere().frame(2.0, .5, "writing", 22, 9)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 9)
        for line in a:
            self.assertEqual(sum(len(t) for _, t in line), 22)

    def test_it_is_a_round_cluster_of_dots_and_turns_with_time(self):
        s = agxui.DustSphere()
        one, two = self.flat(s.frame(0.0, 0, "writing")), self.flat(s.frame(1.7, 0, "writing"))
        self.assertGreater(sum(1 for ch in one if "\u2801" <= ch <= "\u28ff"), 70)
        self.assertNotEqual(one, two)
        rows = one.split("\n")
        self.assertTrue(rows[0].strip(" \u2800") == "" or len(rows[0].strip()) < 8)      # the top and bottom are narrower than the middle
        self.assertGreater(len(rows[4].strip()), len(rows[0].strip()))

    def test_a_louder_level_reaches_farther_and_sheds_more_dust(self):
        s = agxui.DustSphere()

        def reach(level):
            rows = self.flat(s.frame(3.1, level, "writing", 30, 12)).split("\n")
            cols = [i for r in rows for i, ch in enumerate(r) if "\u2801" <= ch <= "\u28ff"]
            dots = sum(bin(ord(ch) - 0x2800).count("1") for r in rows for ch in r if "\u2801" <= ch <= "\u28ff")
            return max(cols) - min(cols), dots
        quiet, loud = reach(0.0), reach(1.0)
        self.assertGreater(loud[0], quiet[0])
        self.assertGreater(loud[1], quiet[1])

    def test_modes_have_their_own_colour(self):
        s = agxui.DustSphere()

        def tone(mode):
            frags = [st for line in s.frame(1.0, .3, mode) for st, t in line if st.startswith("fg:#")]
            hexes = [f[4:] for f in frags]
            r = sum(int(h[0:2], 16) for h in hexes) / len(hexes)
            g = sum(int(h[2:4], 16) for h in hexes) / len(hexes)
            b = sum(int(h[4:6], 16) for h in hexes) / len(hexes)
            return r, g, b
        r, g, b = tone("thinking")
        self.assertGreater(r, b * 2)                       # amber
        r, g, b = tone("writing")
        self.assertGreater(b, r * 2)                       # blue
        r, g, b = tone("error")
        self.assertGreater(r, g * 2)                       # red

    def test_the_level_is_clamped_and_odd_sizes_do_not_crash(self):
        s = agxui.DustSphere()
        self.assertEqual(s.frame(1, 5, "writing"), s.frame(1, 1, "writing"))
        self.assertEqual(s.frame(1, -3, "writing"), s.frame(1, 0, "writing"))
        self.assertEqual(len(s.frame(1, .5, "tool", 3, 2)), 2)
        self.assertEqual(len(s.frame(1, .5, "nonsense", 40, 14)), 14)


class NoReplyOrbTests(unittest.TestCase):
    """The chat screen stays as it was: no picture floats over the conversation while a reply is written.
    The sphere lives only in the voice screen (/voice)."""

    def test_the_chat_screen_has_no_floating_sphere(self):
        self.assertFalse(hasattr(agxtui.TUI, "orb_fragments"))
        self.assertFalse(hasattr(agxtui.TUI, "orb_visible"))


