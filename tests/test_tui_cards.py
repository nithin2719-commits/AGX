"""The terminal's cards (a command and its output, an edit, a new file), the lit edges, the opening and the command list."""
import io, os, sys, threading, types, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

try:
    from rich.cells import cell_len
    from rich.console import Console
    from rich.text import Text
    from rich.theme import Theme
    import agx, agxtui, agxui
except ImportError:
    agx = None

DIFF = """--- a/calc.py
+++ b/calc.py
@@ -1,2 +1,2 @@
 def add(a, b):
-    return a - b
+    return a + b
@@ -40,2 +40,3 @@
 class X:
+    \"\"\"Doc.\"\"\"
     y = 1
\\ No newline at end of file
"""


def lines(thing, width=60):
    con = Console(width=width, force_terminal=True, color_system="truecolor", theme=Theme(agx.THEME), file=open(os.devnull, "w"))
    return ["".join(s.text for s in ln) for ln in con.render_lines(thing, con.options.update(width=width), pad=False)]


@unittest.skipIf(agx is None, "needs rich and prompt_toolkit")
class Cards(unittest.TestCase):
    def test_a_box_is_exactly_as_wide_as_asked_whatever_is_in_its_edge(self):
        long = "python -c 'print(1)' && " * 8
        for w in (12, 20, 41, 60, 120):
            for title, note in (("ls", ""), ("ls", "0.01 s"), (long, "exit 1 · 2 min 5 s"), ("日本語のコマンド", "0.01 s"), (None, None)):
                got = lines(agxui.Frame(Text("日本 body " * 9), Text(title) if title else None, Text(note) if note else None), w)
                self.assertEqual({cell_len(x) for x in got if x}, {w}, (w, title, note))
                self.assertEqual((got[0][0], got[0].rstrip()[-1]), ("╭", "╮"))

    def test_a_command_is_said_once_with_its_output_below(self):
        got = "\n".join(lines(agx.run_panel({"exit": 0, "stdout": "hi\n", "seconds": .04, "what": "echo hi"}, width=60)))
        self.assertEqual((got.count("echo hi"), got.count("\n") + 1), (1, 3))
        self.assertIn("0.04 s", got)
        self.assertNotIn("exit", got)
        bad = "\n".join(lines(agx.run_panel({"exit": 2, "stdout": "", "stderr": "nope", "seconds": 61, "what": "x"}, width=60)))
        self.assertIn("exit 2 · 1 min 1 s", bad)
        self.assertIn("nope", bad)

    def test_a_silent_command_takes_one_line(self):
        got = lines(agx.run_panel({"exit": 0, "stdout": " \n", "seconds": 0, "what": "mkdir x"}, width=60))
        self.assertEqual(len([x for x in got if x.strip()]), 1)
        self.assertIn("no output", got[0])

    def test_a_progress_bar_shows_its_last_state_and_control_codes_are_dropped(self):
        self.assertEqual(agxui.clean_output("10%\r50%\r100%\r\n\x1b[31mred\x1b[0m\x07\n\tx\n\n"), ["100%", "red", "    x"])
        self.assertEqual(agxui.clean_output(""), [])
        self.assertEqual(agxui.clean_output(None), [])

    def test_an_edit_is_numbered_as_the_file_is(self):
        self.assertEqual([r[:2] for r in agxui.diff_rows(DIFF)],
                         [(" ", 1), ("-", 2), ("+", 2), ("…", 0), (" ", 40), ("+", 41), (" ", 42)])
        got = "\n".join(lines(agx.tool_card("edit_file", {"path": "calc.py"}, {"path": "calc.py", "diff": DIFF, "check": {"check": "python", "ok": True}}, width=70)))
        for word in ("calc.py", "+2 −1 · python ok", " 2 -     return a - b", " 2 +     return a + b", "41 + "):
            self.assertIn(word, got)
        for word in ("---", "+++", "@@", "No newline"):
            self.assertNotIn(word, got)

    def test_lines_that_look_like_a_header_are_still_lines(self):
        rows = agxui.diff_rows("--- a/q.sql\n+++ b/q.sql\n@@ -3,2 +3,2 @@\n--- old note\n+++ new note\n x\n")
        self.assertEqual(rows, [("-", 3, "-- old note"), ("+", 3, "++ new note"), (" ", 4, "x")])

    def test_a_long_line_wraps_inside_the_box(self):
        d = "--- a/x.txt\n+++ b/x.txt\n@@ -1 +1 @@\n-a\n+" + "word " * 40 + "\n"
        got = lines(agxui.diff_card("x.txt", d, width=50), 50)
        self.assertEqual({cell_len(x) for x in got if x}, {50})
        self.assertGreater(len(got), 5)

    def test_a_cut_or_odd_diff_does_not_break_the_card(self):
        for d in ("", "garbage", DIFF[:70], "@@ -1 +1 @@\n", "@@ -1 +1 @@\n+\t日本\x00\n"):
            lines(agxui.diff_card("x", d, width=40), 40)

    def test_a_new_file_shows_how_it_starts(self):
        text = "\n".join(f"line_{i} = {i}" for i in range(40))
        card = lambda full: "\n".join(lines(agx.tool_card("write_file", {"path": "a.py", "content": text}, {"path": "a.py"}, full=full, width=70)))
        self.assertIn("new file", card(False))
        self.assertIn("30 more lines", card(False))
        self.assertNotIn("line_39", card(False))
        self.assertIn("line_39", card(True))

    def test_other_tools_and_failures_keep_their_line(self):
        self.assertIsNone(agx.tool_card("read_file", {"path": "a"}, {"text": "x"}))
        self.assertIsNone(agx.tool_card("edit_file", {"path": "a"}, {"error": "not found"}))
        self.assertIsNone(agx.tool_card("run_command", {"command": "x"}, {"error": "refused"}))
        self.assertIsNone(agx.tool_card("run_command", {"command": "x"}, None))

    def test_an_edit_shown_above_its_question_is_not_drawn_twice(self):
        agx.LIVE["seen"] = "src/a.py"
        self.assertFalse(agx.already_shown("run_command", {"command": "ls"}))
        self.assertTrue(agx.already_shown("edit_file", {"path": "./src/a.py"}))
        self.assertFalse(agx.already_shown("edit_file", {"path": "src/a.py"}))

    def test_a_card_is_drawn_once_while_the_answer_streams_on(self):
        ui = types.SimpleNamespace(lock=threading.RLock(), expanded=False, agx=agx, n=0)

        def render(x, width):
            ui.n += 1
            return [[("", "x")]]
        ui.render = render
        r = agxtui.Reply()
        r.tool("run_command", {"command": "ls"}, {"exit": 0, "stdout": "a"})
        r.lines(ui, 80)
        n = ui.n
        r.note(Text("one"))
        r.lines(ui, 80)
        self.assertEqual(ui.n, n + 1)              # the note only; the card is not drawn again
        ui.expanded = True
        r.lines(ui, 80)
        self.assertEqual(ui.n, n + 3)


@unittest.skipIf(agx is None, "needs rich and prompt_toolkit")
class TheTimeAndTheSong(unittest.TestCase):
    LIVE = {"battery": {"pct": 76, "status": "Charging"}, "cpu": [3, 50, 100], "song": {"title": "日本 " * 20, "artist": "Some\x1b[31mbody", "status": "Playing"}}

    def test_every_row_is_as_wide_as_asked_also_in_the_glitch(self):
        for g in (None, 0, .2, .5, .99):
            for live in ({}, self.LIVE, {"battery": {"pct": 4, "status": "Discharging"}}, {"song": {"title": "x", "artist": "", "status": "Paused"}}):
                rows = agxui.deck(live, "23:59", 1.3, "23:58", g, g, 44)
                self.assertEqual({sum(cell_len(x) for _, x in r) for r in rows}, {44}, (g, live))

    def test_the_time_is_still_when_nothing_changes_and_only_new_digits_run_through_code(self):
        self.assertEqual(agxui.big_time("12:34"), agxui.big_time("12:34"))
        plain = ["".join(x for _, x in r) for r in agxui.big_time("12:34")]
        self.assertEqual(plain[0].strip(), "▄█  ▀▀█ ▄ ▀▀█ █ █")

    def test_a_name_from_a_player_cannot_send_codes_to_the_terminal(self):
        self.assertNotIn("\x1b", agxui.song_name({"title": "a\x1b]0;b\x07", "artist": "c\x1b[2J"}, 40))
        self.assertLessEqual(cell_len(agxui.song_name(self.LIVE["song"], 20)), 20)

    def test_a_new_minute_and_a_new_song_start_the_glitch(self):
        from unittest import mock
        import workspace
        desk = agxtui.Desk()
        with mock.patch.object(agxui, "animate", return_value=True), mock.patch.object(agxtui.time, "strftime", side_effect=["10:00", "10:01"]):
            desk.now(), desk.now()
        self.assertEqual((desk.old, desk.hm), ("10:00", "10:01"))
        self.assertIsNotNone(desk.glitch(desk.turned))
        said = ["Playing\tA\tOne", "Playing\tA\tOne", "Paused\tA\tTwo", ""]
        with mock.patch.object(agxtui.shutil, "which", return_value="/usr/bin/playerctl"), mock.patch.object(workspace, "_run", side_effect=said), \
                mock.patch.object(workspace, "_cpu_pct", return_value=None), mock.patch.object(workspace, "_battery", return_value=None):
            desk.read()
            desk.sang = 0
            desk.read()
            self.assertEqual(desk.sang, 0, "the same song is no news")
            desk.read()
            self.assertGreater(desk.sang, 0)
            self.assertIn("Two", "".join(x for _, x in desk.line(60)))
            desk.read()
        self.assertNotIn("song", desk.data)
        self.assertEqual("".join(x for _, x in desk.line(60)), desk.hm, "nothing to read: the time alone")


class SmallHome(unittest.TestCase):
    def test_a_narrow_window_cuts_the_words_beside_the_logo_never_the_logo(self):
        for w in (40, 44, 52, 60, 80):
            got = lines(agxui.home({"recent": [], "model": "auto", "cwd": "/a/rather/long/folder/name"}, width=w, height=12), w)
            self.assertNotIn("…", "".join(ln[:agxui.Logo.SMALL_W + 3] for ln in got[:5]), w)
            self.assertEqual("".join(got[:5]).count("▀▄ ▄▀"), 1, w)


    RECENT = [{"id": f"c{i}", "title": f"Chat number {i} with a title of some length", "source": "cli", "at": 1766500000000 - i * 9 * 3600 * 1000, "n": i} for i in range(1, 9)]

    def test_the_card_always_ends_inside_the_window(self):
        """In a tiled window (83 x 19) the card ran under the input box: no lower edge, and your chats out of sight."""
        for recent in ([], self.RECENT):
            info = {"recent": recent, "model": "auto", "version": "1", "cwd": "/w", "providers": ["groq", "nvidia"], "engines": ["FLUX"], "phone": {"wa": "online"}}
            for w in (40, 58, 69, 70, 81, 83, 84, 98, 118, 160):
                for h in range(6, 50):
                    got = lines(agxui.home(info, width=w, height=h), w)
                    text = "\n".join(got)
                    self.assertLessEqual(len(got), max(5, h), (w, h))
                    self.assertEqual((text.count("╭"), text.count("╰")), (int(h >= 10),) * 2, (w, h))
                    self.assertLessEqual(max(map(agxui.cell_len, got)), w, (w, h))
                    if h >= 10:
                        self.assertIn("/help", text, (w, h))
        self.assertIn("Chat number 1", "\n".join(lines(agxui.home({"recent": self.RECENT, "cwd": "/w"}, width=81, height=13), 81)))

    def test_the_narrowest_window_says_how_to_start(self):
        for h in range(2, 12):
            got = lines(agxui.home({"recent": []}, width=36, height=h), 36)
            self.assertLessEqual(len(got), max(2, h))
            self.assertTrue(got[0].startswith(" AGX"))
        self.assertIn("/help", "\n".join(got))

    def test_a_resize_keeps_the_place_you_were_reading(self):
        old, new = [(0, 10), (10, 4), (14, 20)], [(0, 10), (10, 8), (18, 60)]
        self.assertEqual([agxtui.moved(t, old, new) for t in (3, 10, 12, 14, 24)], [3, 10, 14, 18, 48])
        self.assertEqual(agxtui.moved(99, old, new), 99)
        self.assertEqual(agxtui.moved(12, old, new[:1]), 12)


class Light(unittest.TestCase):
    def test_the_boxes_and_the_opening_wear_the_logos_colours(self):
        """White and blue, whatever the wallpaper is: borrowed from it, they were pink beside a blue logo."""
        self.assertEqual((agxui.edge(0, 80), agxui.edge(79, 80)), (agxui.BLUE_HI, agxui.BLUE_LO))
        seen = {c for t in range(0, 170, 3) for row in agxui.Logo().frame(t / 100) for _, c in row if c}
        seen |= {c for t in range(0, 130, 5) for row in agxui.Logo().frame(None, idle=t / 100) for _, c in row if c}
        self.assertEqual([c for c in seen if agxui._hex(c)[0] > agxui._hex(c)[2]], [])        # nowhere more red than blue

    def test_an_edge_run_is_as_long_as_asked_with_and_without_the_light(self):
        for spark in (None, 0, 30, 500, -10, -200):
            self.assertEqual(sum(len(t) for t, _ in agxui.edge_run("─", 5, 70, 80, spark=spark)), 70)
        self.assertIn("#ffffff", [c for _, c in agxui.edge_run("─", 0, 80, 80, spark=40)])

    def test_the_opening_never_changes_the_height_and_ends_as_the_still_screen(self):
        still = [[("", "logo")], [], [("", " Welcome to AGX")], [("", "a b c")], [("", "╰──╯")]]
        for t in (0, .3, .5, .8, 1.2, 1.25):
            self.assertEqual(len(agxtui.unfold(still, t, 40)), len(still))
        self.assertEqual(agxtui.unfold(still, 0, 40)[2:], [[], [], []])
        self.assertEqual(agxtui.unfold(still, 9, 40), still)
        for ln, was in zip(agxtui.unfold(still, .8, 40), still):
            self.assertIn(sum(len(f[1]) for f in ln), (0, sum(len(f[1]) for f in was)))

    def test_the_small_logo_fits_its_grid_and_comes_to_rest(self):
        for i in range(-40, 200):
            grid = agxui.Logo(small=True).frame(i / 100)
            self.assertTrue(len(grid) == 5 and all(len(r) == agxui.Logo.SMALL_W and all(len(c[0]) == 1 for c in r) for r in grid))
        rest = [[c[0] for c in r] for r in agxui.Logo(small=True).frame(None)]
        self.assertEqual([[c[0] for c in r] for r in agxui.Logo(small=True).frame(agxui.Logo.DURATION)], rest)

    def test_a_window_of_any_height_gets_a_logo_that_moves(self):
        """The big logo needs about 37 rows; under that there was only a still "AGX", so a tiled window had no opening."""
        info = {"version": "1", "phone": {"wa": "online"}, "recent": [], "providers": ["groq"]}
        for width in (40, 78, 110, 200):
            for height in range(18, 60):
                kind = agxui.home_fit(info, width, height)[0]
                self.assertIn(kind, ("small", "big"))
                self.assertTrue(any(ch in agxui.SOLID for row in agxui.Logo(small=kind == "small").frame(None) for ch, _ in row))
        self.assertEqual(agxui.home_fit(info, 39, 50)[0], "mark")

    def test_the_flying_pixels_never_cover_what_can_be_read(self):
        lines = [[], [("", "Welcome to AGX")], [("", "chat   with   gaps")], [("", "日本語")], []]
        for small in (True, False):
            for i in range(-40, 80):
                got = agxtui.gather(lines, i / 100, 60, small)
                self.assertEqual(len(got), len(lines))
                self.assertEqual(got[3], lines[3], "a row with wide characters is left alone: its columns would shift")
                for new, old in zip(got, lines):
                    a, b = "".join(t for _, t in new), "".join(t for _, t in old)
                    self.assertLessEqual(len(a), max(60, len(b)))
                    self.assertTrue(all(x == y for x, y in zip(a, b) if y != " "))
            self.assertEqual(agxtui.gather(lines, 3, 60, small), lines, "nothing is left when they have landed")

    def test_the_light_runs_round_a_box_without_changing_its_shape(self):
        def draw(light):
            con = Console(width=60, file=io.StringIO(), color_system="truecolor", force_terminal=True)
            rows = con.render_lines(agxui.Frame(Text("hello"), Text("AGX"), width=60, lit=.75, light=light))
            return ["".join(s.text for s in r) for r in rows], {s.style.color.name for r in rows for s in r if s.style and s.style.color}
        still, _ = draw(None)
        for i in range(0, 100, 3):
            self.assertEqual(draw(i / 100)[0], still)
        self.assertTrue(draw(.3)[1] - draw(None)[1], "the light can be seen on the way")

    def test_every_logo_frame_fits_its_grid(self):
        for i in range(0, 200):
            grid = agxui.Logo().frame(i / 100)
            self.assertTrue(len(grid) == 8 and all(len(r) == agxui.Logo.W and all(len(c[0]) == 1 for c in r) for r in grid))
        plain = [[c[0] for c in r] for r in agxui.Logo().frame(None)]
        self.assertEqual([[c[0] for c in r] for r in agxui.Logo().frame(agxui.Logo.DURATION)], plain)


if __name__ == "__main__":
    unittest.main()
