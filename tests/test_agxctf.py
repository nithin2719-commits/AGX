"""/ctf in the terminal: a pasted challenge is read as it is, nothing private is attached by accident, the card follows the
solvers, esc stops them, and the notes they look things up in are cut and found properly."""
import os, sys, tempfile, threading, time, types, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
try:
    from rich.console import Console
    from rich.theme import Theme
    import agx, agxctf
except ImportError as e:
    raise unittest.SkipTest(f"needs rich: {e}")
import ctfagent, ctfengine, ctfnotes


class Paste(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        for n in ("chal.zip", "my notes.txt", ".hidden.txt", "app.py"):
            with open(os.path.join(self.d, n), "w") as f:
                f.write("x")
        mock.patch.dict(os.environ, {"HOME": self.d}).start()
        self.addCleanup(mock.patch.stopall)

    def test_quotes_and_line_breaks_are_text(self):
        text = "Can you get the admin's cookie? It's \"easy\"\n\nhttp://h:1337/a?b='c'"
        self.assertEqual(agxctf.read(text), ({}, [], text))

    def test_options_at_either_end(self):
        self.assertEqual(agxctf.read("--local --cat web The shop's open --format 'KRAKEN{}'"),
                         ({"local": True, "cat": "web", "format": "KRAKEN{}"}, [], "The shop's open"))
        self.assertEqual(agxctf.read('What does the --format flag do? "no --cat"')[0], {})

    def test_paths_become_files(self):
        zip_, notes = os.path.join(self.d, "chal.zip"), os.path.join(self.d, "my notes.txt")
        self.assertEqual(agxctf.read(f"Baby RSA. {zip_}"), ({}, [zip_], "Baby RSA."))
        self.assertEqual(agxctf.read("Baby RSA. ~/chal.zip"), ({}, [zip_], "Baby RSA."))
        self.assertEqual(agxctf.read(f"look at '{notes}' first")[1], [notes])
        self.assertEqual(agxctf.read(notes.replace(" ", "\\ ") + " first")[1], [notes])
        self.assertEqual(agxctf.read(f"file://{zip_} go")[1], [zip_])
        self.assertEqual(agxctf.read(f"{zip_} h.example:1337"), ({}, [zip_], "h.example:1337"))

    def test_a_description_never_attaches_private_or_system_files(self):
        os.makedirs(os.path.join(self.d, ".ssh"))
        for n in (".ssh/id_rsa", ".bashrc"):
            with open(os.path.join(self.d, n), "w") as f:
                f.write("private")
        text = "read /etc/passwd, then ~/.ssh/id_rsa and ~/.bashrc; app.py is on the server"
        with mock.patch("os.getcwd", return_value=self.d):
            self.assertEqual(agxctf.read(text), ({}, [], text))

    def test_which_words_are_commands(self):
        for t in ("runs", "again", "again x-12 --wrong flag{a b}", "models pull a b", "report x-1"):
            self.assertTrue(agxctf.COMMAND.fullmatch(t), t)
        for t in ("again and again we see it", "models are hidden here", "runs on port 80", "report the bug to the admin"):
            self.assertFalse(agxctf.COMMAND.fullmatch(t), t)

    def test_the_category_a_challenge_names_wins(self):
        cat = lambda t: ctfengine.CTFRun._auto_category("", t)
        self.assertEqual(cat("Old photo\nCategory: Forensics\nhttp://x/y.png"), "forensics")
        self.assertEqual(cat("Reverse Engineering\nrun http://x"), "rev")
        self.assertEqual(cat("Baby RSA"), "crypto")


class Card(unittest.TestCase):
    def setUp(self):
        self.run = types.SimpleNamespace(id="r", _stop_ev=threading.Event(), bb=types.SimpleNamespace(
            name="Cookie shop", challenge_id="r", category="web", steps=2, how="", possible=[]))
        self.b = agxctf.Board(self.run)

    def text(self, **k):
        c = Console(width=90, theme=Theme(agx.THEME), record=True, file=open(os.devnull, "w"))
        c.print(self.b.card(90, **k))
        return c.export_text()

    def test_it_follows_what_the_solvers_say(self):
        for line in ("working on it with 2 solver(s); no step limit", "A · model nvidia/nemotron-super (nvidia)",
                     "B · model qwen/qwen4 (nvidia)", "A : The cookie is not signed.", "A · curl -s http://h/\n | head  [exit 0, 0.1s]",
                     "B · python s001.py: forge it  [killed after 60s, 60.0s]", "B * the key is 'shop'", "quick · base64",
                     "A · qwen resting 40s: HTTP 429", "A flag refused: flag{x} (a decoy)"):
            self.b.event(line)
        got = self.text()
        for word in ("Cookie shop", "web · 2 commands", "nemotron-super", "The cookie is not signed.", "✓ curl -s http://h/ | head",
                     "! python s001.py: forge it", "killed after 60s · 1 min 0 s", "★ the key is 'shop'", "not the flag: flag{x}",
                     "its model is busy"):
            self.assertIn(word, got)
        self.assertNotIn("no step limit", got)
        self.assertNotIn("HTTP 429", got)

    def test_the_end(self):
        self.b.event("A : idea")
        self.run.bb.how = "The cookie was not signed."
        self.b.end({"flag": "flag{forged}"})
        got = self.text(hint="ctrl+o")
        self.assertIn("flag{forged}", got)
        self.assertIn("The cookie was not signed.", got)
        self.assertNotIn("idea", got)
        self.assertIn("idea", self.text(full=True))
        v = self.b.version()
        time.sleep(1.1)
        self.assertEqual(self.b.version(), v)              # a finished card is not drawn again every second

    def test_no_flag(self):
        self.run.bb.possible = ["flag{maybe}"]
        self.b.end({})
        self.assertIn("flag{maybe}", self.text())
        self.run._stop_ev.set()
        self.assertIn("Stopped before", self.text())

    def test_square_brackets_in_output_are_not_markup(self):
        self.b.event("A : try [red]x[/red] and [/nope]")
        self.b.event("A · echo [bold]  [exit 0, 0.1s]")
        self.assertIn("[red]x[/red] and [/nope]", self.text())
        self.assertIn("echo [bold]", self.text())


class Working(unittest.TestCase):
    def work(self, solve, stop_after=None):
        run = types.SimpleNamespace(id="r-1", dir="/tmp/r-1", description="d", _stop_ev=threading.Event(), bb=types.SimpleNamespace(
            name="N", challenge_id="r-1", category="misc", steps=0, how="By hand.", possible=[]))
        run.stop = run._stop_ev.set
        ui = types.SimpleNamespace(stop_ev=threading.Event(), add_live=lambda b: setattr(ui, "board", b), status=None)
        con = Console(width=90, theme=Theme(agx.THEME), record=True, file=open(os.devnull, "w"))
        fake = types.SimpleNamespace(TUI=ui, con=con, save_chat=lambda s: saved.append(dict(s)))
        s, saved = {"log": []}, []
        ui.stop_ev.set()                                   # left over from an earlier stop: must not end this one
        if stop_after:
            threading.Timer(stop_after, ui.stop_ev.set).start()
        with mock.patch("ctfagent.solve", solve), mock.patch("agxctf._tell") as tell:
            out = agxctf.work(fake, run, {}, s, asked="the challenge")
        return out, s, saved, con.export_text(), tell

    def test_a_solve_becomes_part_of_the_chat_and_copy_takes_the_flag(self):
        out, s, saved, text, tell = self.work(lambda run, verbose, **k: (verbose("A : hm"), {"flag": "flag{y}"})[1])
        self.assertEqual(out["flag"], "flag{y}")
        self.assertEqual([m["role"] for m in s["log"]], ["user", "assistant"])
        self.assertEqual((s["log"][0]["content"], s["log"][1]["copy"]), ("the challenge", "flag{y}"))
        self.assertIn("By hand.", s["log"][1]["content"])
        self.assertTrue(saved)
        self.assertIn('/ctf again --wrong "flag{y}"', text)
        tell.assert_not_called()                           # it was quick: no notification

    def test_esc_stops_it(self):
        def solve(run, verbose, **k):
            run._stop_ev.wait(10)
            return {"flag": ""}
        t0 = time.time()
        out, s, _, text, _ = self.work(solve, stop_after=0.5)
        self.assertLess(time.time() - t0, 3)
        self.assertIn("/ctf again r-1", text)

    def test_a_crash_is_said(self):
        def solve(run, verbose, **k):
            raise RuntimeError("no sandbox")
        out, s, _, text, _ = self.work(solve)
        self.assertIn("no sandbox", out["error"])


class Notes(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        os.makedirs(self.d + "/notes/Web")
        with open(self.d + "/notes/Web/templates.md", "w") as f:
            f.write("# Template injection\n\nShort intro that is long enough to be kept as text.\n\n## Jinja2\n\n### Blocked underscore\n\n"
                    "Use the attr filter with an escaped name.\n```\n# not a heading\n{{ x|attr('y') }}\n```\n\n## Twig\n\n" + "Twig talks about filters. " * 200)
        with open(self.d + "/notes/crypto.md", "w") as f:
            f.write("# Padding oracle\n\nDecrypt a block by watching for padding errors, byte by byte from the end.\n")
        mock.patch.object(ctfnotes, "DB", self.d + "/x/notes.db").start()
        mock.patch.object(ctfnotes, "SOURCES", [("mine", [self.d + "/nowhere", self.d + "/notes"], 1.0)]).start()
        self.addCleanup(mock.patch.stopall)

    def test_the_right_piece_is_found_with_its_headings(self):
        hit = ctfnotes.search("jinja2 blocked underscores")[0]
        self.assertIn("Jinja2", hit["title"])
        self.assertIn("# not a heading", hit["text"])
        self.assertIn("Padding oracle", ctfnotes.search("how do I use a padding oracle?")[0]["title"])

    def test_long_sections_are_cut_and_nothing_is_lost(self):
        got = ctfnotes.pieces("# A\n\n" + "\n\n".join(f"paragraph {i} " + "x" * 90 for i in range(120)), "top")
        self.assertGreater(len(got), 3)
        self.assertTrue(all(len(b) <= ctfnotes.PIECE * 1.3 + 1 for _, b in got))
        self.assertEqual(sum(b.count("paragraph") for _, b in got), 120)

    def test_the_index_follows_the_folder(self):
        self.assertEqual(ctfnotes.search("zebra"), [])
        with open(self.d + "/notes/zoo.md", "w") as f:
            f.write("# Zebra\n\nThe zebra trick is written here for everyone to read.\n")
        os.utime(self.d + "/notes", (time.time() + 5, time.time() + 5))
        self.assertEqual(ctfnotes.search("zebra")[0]["title"], "zoo / Zebra")

    def test_nothing_to_search(self):
        self.assertEqual(ctfnotes.search("the of and"), [])
        self.assertIn("nothing", ctfnotes.answer("qqqqqqq"))
        with mock.patch.object(ctfnotes, "SOURCES", []):
            self.assertEqual(ctfnotes.search("jinja2"), [])
            self.assertFalse(ctfnotes.ready())
        for odd in ('"', "a\" OR b", "NEAR(", "*", "x" * 5000):
            ctfnotes.search(odd)


class Setup(unittest.TestCase):
    """agx ctf setup: a Python of its own with the usual libraries."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.venv = os.path.join(self.tmp.name, "venv")

    def test_where_it_is_kept(self):
        home = {"HOME": self.tmp.name, "USERPROFILE": self.tmp.name}
        with mock.patch.dict(os.environ, home):
            os.environ.pop("AGX_CTF_VENV", None)
            self.assertTrue(ctfengine._venv_place().endswith("ctf-venv"))
            os.makedirs(os.path.join(self.tmp.name, "tools", "venv"))
            self.assertTrue(ctfengine._venv_place().endswith("tools/venv"))          # one that is there already is kept
        with mock.patch.dict(os.environ, dict(home, AGX_CTF_VENV="~/mine")):
            self.assertEqual(ctfengine._venv_place(), os.path.expanduser("~/mine") if os.environ["HOME"] == self.tmp.name
                             else os.path.join(self.tmp.name, "mine"))

    def test_one_library_that_will_not_build_does_not_cost_the_rest(self):
        have, said = set(), []

        def run(cmd, **kw):
            r = mock.Mock(returncode=0, stdout="", stderr="")
            if cmd[1:3] == ["-m", "venv"]:
                os.makedirs(os.path.join(self.venv, "bin"))
                with open(os.path.join(self.venv, "bin", "python3"), "w") as f:
                    f.write("#!/bin/sh\n")
                os.chmod(os.path.join(self.venv, "bin", "python3"), 0o755)
            elif cmd[1:4] == ["-m", "pip", "install"]:
                libs = cmd[6:]
                r.returncode = int("gmpy2" in libs)                                  # a batch with it fails as a whole
                have.update([] if r.returncode else libs)
            else:
                r.stdout = " ".join(m for lib, m in ctfengine.CTF_LIBS.items() if lib not in have)
            return r
        with mock.patch.object(ctfengine, "CTF_VENV", self.venv), mock.patch("subprocess.run", side_effect=run):
            self.assertEqual(ctfengine.setup_python(said.append), ["gmpy2"])
        self.assertIn("gmpy2 did not install here", said)
        self.assertEqual(len(have), len(ctfengine.CTF_LIBS) - 1)

    def test_no_python_means_every_library_is_missing(self):
        with mock.patch.object(ctfengine, "CTF_VENV", self.venv):
            self.assertEqual(ctfengine.missing_libs(), list(ctfengine.CTF_LIBS))
            self.assertEqual(ctfengine.ctf_python(), "python3")

    def test_what_is_here_and_what_is_not(self):
        os.makedirs(self.venv)
        with open(os.path.join(self.venv, "sqlmap"), "w") as f:
            f.write("#!/bin/sh\n")
        os.chmod(os.path.join(self.venv, "sqlmap"), 0o755)
        kinds = {k: (have, gone) for k, have, gone in ctfagent.tools_here(self.venv)}
        self.assertEqual(kinds["web"][0], ["sqlmap"])
        self.assertIn("ffuf", kinds["web"][1])
        self.assertEqual(len({t for t, _ in ctfagent.KIT["misc"]}), len(ctfagent.KIT["misc"]))


if __name__ == "__main__":
    unittest.main()
