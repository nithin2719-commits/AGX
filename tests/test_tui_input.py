"""The terminal app's input box and drawing: long pastes, ! commands, ctrl+r, esc esc, folding, and that a long chat costs
no more to draw than a short one. Runs the real application on a pipe; no terminal and no model."""
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
try:
    from prompt_toolkit.application import create_app_session
    from prompt_toolkit.input import create_pipe_input
    from prompt_toolkit.output import DummyOutput
    import agx
    import agxtui
except ImportError as e:
    raise unittest.SkipTest(f"needs prompt_toolkit and rich: {e}")


class App(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        mock.patch.object(agx, "STATE", self.tmp.name).start()
        mock.patch("prompt_toolkit.output.defaults.create_output", return_value=DummyOutput()).start()
        self.addCleanup(mock.patch.stopall)
        self.s = {"id": "t", "model": "auto", "mode": "auto", "log": [], "attach": None}
        be = types.SimpleNamespace(remote=False, where="here", models=lambda: [])
        self.sent = []
        pipe = create_pipe_input()
        self.keys = pipe.__enter__()
        self.addCleanup(pipe.__exit__, None, None, None)
        with create_app_session(input=self.keys, output=DummyOutput()):
            self.ui = agxtui.TUI(agx, be, self.s)
        self.ui.submit = self.sent.append
        self.loop = threading.Thread(target=lambda: self.ui.app.run(handle_sigint=False), daemon=True)
        self.loop.start()
        self.until(lambda: self.ui.app.is_running)
        self.addCleanup(self.stop)

    def stop(self):
        try:
            self.ui.app.loop.call_soon_threadsafe(self.ui.app.exit)
        except Exception:
            pass
        self.loop.join(3)

    def until(self, ready, secs=4):
        end = time.time() + secs
        while time.time() < end:
            if ready():
                return
            time.sleep(0.02)
        self.fail("it did not happen in time")

    def type(self, text):
        self.keys.send_text(text)

    def test_a_long_paste_is_a_marker_in_the_box_and_whole_when_sent(self):
        body = "\n".join(f"line {i}" for i in range(40))
        self.type("fix this: \x1b[200~" + body + "\x1b[201~")
        self.until(lambda: "Pasted #1" in self.ui.ta.text)
        self.assertEqual(self.ui.ta.text, "fix this: [Pasted #1 · 40 lines]")
        self.type("\r")
        self.until(lambda: self.sent)
        self.assertEqual(self.sent, ["fix this: " + body])
        self.type("\x1b[200~short\x1b[201~")
        self.until(lambda: self.ui.ta.text == "short")

    def test_a_home_taller_than_the_window_is_read_from_its_top(self):
        """It stood somewhere in the middle of the card, without the logo."""
        ui = self.ui
        self.stop()                              # or the app draws the same view at its own size in between
        ui.items = [agxtui.Card({"recent": [], "model": "auto"})]
        ui.top = None
        seen = lambda: (ui.view.create_content(44, 8), ui.view_top)[1]
        self.assertEqual(seen(), 0)
        self.assertGreater(ui.total, 8)
        ui.scroll(3)
        self.assertEqual(seen(), 3)
        ui.scroll(999)
        self.assertEqual(seen(), ui.total - 8, "it stays at the end, and does not jump back")
        ui.scroll(-999)
        self.assertEqual(seen(), 0)
        ui.items.append(agxtui.User("hello"))
        self.assertEqual(seen(), ui.total - 8, "a chat follows its newest line")

    def test_ctrl_r_finds_an_earlier_message(self):
        for t in ("draw a red fox", "explain quicksort"):
            self.type(t + "\r")
            self.until(lambda: t in self.sent)
        self.type("\x12fox")
        self.until(lambda: self.ui.ta.buffer.complete_state and len(self.ui.ta.buffer.complete_state.completions) == 1)
        self.type("\r")
        self.until(lambda: self.ui.ta.text == "draw a red fox")
        self.assertFalse(self.ui.finding)
        self.assertEqual(len(self.sent), 2)                      # taken, not sent

    def test_esc_twice_brings_the_last_message_back(self):
        self.ui.add_user("what is 2+2")
        self.s["log"] += [{"role": "user", "content": "what is 2+2", "kind": "text"}, {"role": "assistant", "content": "5"}]
        self.type("\x1b")
        time.sleep(0.3)
        self.assertEqual(len(self.s["log"]), 2)                  # one esc changes nothing
        self.type("\x1b")
        self.until(lambda: self.ui.ta.text == "what is 2+2")
        self.assertEqual(self.s["log"], [])

    def test_esc_stops_a_reply_at_once(self):
        self.ui.busy = True
        t0 = time.time()
        self.type("\x1b")
        self.until(self.ui.stop_ev.is_set)
        self.assertLess(time.time() - t0, 0.5)

    def screen(self):
        """What the window shows, row by row."""
        got = self.ui.app.renderer.last_rendered_screen
        rows = max(got.data_buffer) + 1 if got else 0
        return ["".join(got.data_buffer[y][x].char for x in range(80)).rstrip() for y in range(rows)]

    def test_the_command_list_sits_above_the_box_and_marks_what_enter_takes(self):
        self.type("/mo")
        self.until(lambda: any("› /mode" in r for r in self.screen()))
        got = self.screen()
        at = next(i for i, r in enumerate(got) if "› /mode" in r)
        names = [r.split()[0] for r in got[at + 1:] if r.strip().startswith("/mo")]
        self.assertEqual(names[:2], ["/model", "/models"])
        keys = next(i for i, r in enumerate(got) if "↑↓ choose" in r)
        self.assertIn("1 of", got[keys])
        self.assertEqual(got[keys + 1].strip()[0], "╭")          # the box's own edge is not covered
        self.assertIn("› /mo", got[keys + 2])
        self.type("\x1b[B\x1b[B")                                 # down, down: the second one
        self.until(lambda: any("› /model " in r and "2 of" in " ".join(self.screen()) for r in self.screen()))
        self.type("\r")
        self.until(lambda: self.ui.ta.text == "/model ")
        self.until(lambda: not any(r.strip().startswith(("/mo", "› /model ")) and "list every" in r for r in self.screen()))
        self.assertEqual(self.sent, [])                          # taken, not sent: it now waits for a model's name

    def test_the_list_keeps_clear_of_a_tall_message(self):
        self.type("one\x1b\rtwo\x1b\rthree\x1b\r/im")            # alt+enter: new lines
        self.until(lambda: self.ui.ta.text.count("\n") == 3)
        self.ui.ta.buffer.start_completion()
        time.sleep(0.4)
        got = self.screen()
        top = max(i for i, r in enumerate(got) if r.strip().startswith("╭"))
        self.assertIn("one", got[top + 1])
        self.assertIn("three", got[top + 3])

    def test_question_mark_opens_the_keys_only_in_an_empty_box(self):
        self.type("?")
        self.until(lambda: self.ui.keys_open)
        self.type("?")
        self.until(lambda: not self.ui.keys_open)
        self.type("why?")
        self.until(lambda: self.ui.ta.text == "why?")


class Drawing(unittest.TestCase):
    def test_a_finished_reply_is_drawn_once_and_again_when_it_changes(self):
        ui = types.SimpleNamespace(lock=threading.RLock(), expanded=False, agx=agx, n=0)

        def render(x, width):
            ui.n += 1
            return [[("", str(x))]]
        ui.render = render
        r = agxtui.Reply()
        r.write("hello")
        first = r.lines(ui, 80)
        self.assertIs(r.lines(ui, 80), first)
        self.assertEqual(ui.n, 1)
        r.write(" there")
        self.assertIsNot(r.lines(ui, 80), first)
        r.footer = "done"
        self.assertIn("done", r.lines(ui, 80)[-1][0][1])

    def test_long_output_folds_and_ctrl_o_opens_it(self):
        res = {"exit": 0, "stdout": "\n".join(f"row {i}" for i in range(60)), "seconds": 1}
        from rich.console import Console
        def text(full):
            c = Console(width=80, record=True, file=open(os.devnull, "w"), theme=__import__("rich.theme").theme.Theme(agx.THEME))
            c.print(agx.run_panel(res, full=full, width=80))
            return c.export_text()
        self.assertNotIn("row 30", text(False))
        self.assertIn("48 more lines", text(False))
        self.assertIn("row 59", text(False))              # the end stays: that is where a program says how it went
        self.assertIn("row 30", text(True))


class Shell(unittest.TestCase):
    def setUp(self):
        mock.patch.object(agx, "TUI", None).start()
        self.shown = mock.patch.object(agx, "show_run").start()
        self.addCleanup(mock.patch.stopall)
        self.s = {"id": "t", "log": [], "model": "auto"}

    def test_the_output_reaches_the_next_message_and_stays_with_it(self):
        agx.shell_line(self.s, "echo $((40+2)); exit 3")
        self.assertEqual(self.shown.call_args[0][0]["exit"], 3)
        self.s["log"].append({"role": "user", "kind": "text", "content": "why?", "ran": self.s.pop("ran")})
        msg = agx.messages_for(self.s)[-1]["content"]
        self.assertIn("42", msg)
        self.assertTrue(msg.endswith("why?"))

    def test_cd_moves_and_a_phone_cannot_use_the_shell(self):
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        agx.shell_line(self.s, "cd /")
        self.assertEqual(os.getcwd(), "/")
        with tempfile.TemporaryDirectory() as d:
            self.s["rc_from"] = "phone"
            agx.shell_line(self.s, f"touch {d}/x")
            self.assertEqual(os.listdir(d), [])


if __name__ == "__main__":
    unittest.main()
