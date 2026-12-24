"""Where AGX finds its own files now that the code is in src/, the name it calls you by, and four things that were not safe."""
import base64
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

import agent
import dashboard
import mcpclient
import providers
import wabot
from agx_env.core import paths
from agx_env.interfaces import voice_runtime
from agx_env.platforms import system


class Places(unittest.TestCase):
    def test_your_files_stay_in_the_agx_folder(self):
        self.assertEqual({paths.home(), providers.BASE, agent.BASE, dashboard.BASE, wabot.BASE}, {ROOT})
        self.assertEqual(paths.code_dir(), os.path.join(ROOT, "src"))
        for p in (agent.SKILL_DIRS[0], wabot.BRIDGE_JS, dashboard._crew_script("stop.sh")[0]):
            self.assertTrue(os.path.exists(p), p)

    def test_installed_with_pip_the_modules_are_the_folder(self):
        with mock.patch.object(paths, "code_dir", lambda: os.path.join("x", "site-packages")):
            self.assertEqual(paths.home(), os.path.join("x", "site-packages"))

    def test_the_front_page_stays_short(self):
        try:
            out = subprocess.run(["git", "-C", ROOT, "ls-files"], capture_output=True, text=True).stdout
        except OSError:
            out = ""
        if not out:
            self.skipTest("not a git checkout")
        top = {f.split("/")[0] for f in out.splitlines()}
        self.assertLessEqual(len(top), 25, sorted(top))
        self.assertEqual([f for f in top if f.endswith(".py")], ["dashboard.py"])

    def test_a_service_from_before_the_move_still_starts(self):
        """Its unit starts <AGX>/dashboard.py, which is only a signpost now."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, HOME=d, AGX_STATE_DIR=os.path.join(d, "state"), AGX_CONFIG_FILE=os.path.join(d, "config.env"), AGX_PORT=str(port),
                       AGX_OFFLINE="1", AGX_TELEGRAM="0", AGX_WHATSAPP="0", AGX_ROUTINES="0", AGX_WATCHERS="0", PYTHONDONTWRITEBYTECODE="1")
            p = subprocess.Popen([sys.executable, os.path.join(ROOT, "dashboard.py")], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                status, end = 0, time.monotonic() + 30
                while not status and p.poll() is None and time.monotonic() < end:
                    try:
                        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
                            status = r.status
                    except OSError:
                        time.sleep(.1)
            finally:
                p.terminate()
                p.wait(15)
        self.assertEqual(status, 200)


class Name(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"AGX_CONFIG_FILE": os.path.join(self.tmp.name, "config.env")})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("AGX_NAME", None)

    def test_chosen_shown_and_cleared(self):
        import agx
        with mock.patch.object(agx.con, "print"):
            agx.cmd_name(["N4G1"])
            self.assertEqual((system.chosen_name(), dashboard.who()), ("N4G1", "N4G1"))
            agx.cmd_name(["--clear"])
        self.assertEqual(system.chosen_name(), "")
        self.assertTrue(dashboard.who())                    # the account's name again

    def test_an_apostrophe_stays_one(self):
        self.assertEqual(system.choose_name("Pat O'Brien \"Q\""), "Pat O'Brien \"Q\"")
        import shlex
        with open(os.environ["AGX_CONFIG_FILE"], encoding="utf-8") as fh:
            self.assertEqual(shlex.split(fh.read()), ["export", "AGX_NAME=Pat O'Brien \"Q\""])      # the shell scripts read it too

    def test_no_control_characters_and_not_endless(self):
        os.environ["AGX_NAME"] = "a\x1b[31m\tb" + "c" * 99
        got = system.chosen_name()
        self.assertNotIn("\x1b", got)
        self.assertLessEqual(len(got), 32)

    def test_the_terminal_says_it(self):
        try:
            from rich.console import Console
        except ImportError:
            self.skipTest("rich is not here")
        import agxui
        for width, height in ((110, 40), (83, 19), (60, 30)):
            with open(os.devnull, "w") as nowhere:
                con = Console(width=width, record=True, file=nowhere)
                con.print(agxui.home({"version": "1", "name": "N4G1"}, width=width, height=height))
                self.assertIn("Welcome to AGX, N4G1", con.export_text())


class Hardened(unittest.TestCase):
    def test_files_of_one_name_are_all_kept(self):
        import ctfengine
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ctfengine, "RUNS_ROOT", d):
            up = [{"name": n, "data_b64": base64.b64encode(t).decode()} for n, t in (("a.txt", b"1"), ("x/a.txt", b"2"), ("..", b"3"), (".", b"4"))]
            read = []
            for p in dashboard._save_ctf_uploads("run", up):
                self.assertEqual(os.path.dirname(p), os.path.join(d, "run", "uploads"))
                with open(p, "rb") as fh:
                    read.append(fh.read())
        self.assertEqual(read, [b"1", b"2", b"3", b"4"])

    def test_a_dot_is_not_a_run(self):
        import ctfengine
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ctfengine, "RUNS_ROOT", d):
            os.makedirs(os.path.join(d, "r1"))
            self.assertEqual([bool(ctfengine._safe_run_dir(x)) for x in ("r1", ".", "..")], [True, False, False])

    def test_a_very_long_sentence_is_no_command_and_costs_no_time(self):
        t = time.monotonic()
        self.assertIsNone(voice_runtime.match_fast_path("volume 40" + " now" * 50000 + " x"))
        self.assertLess(time.monotonic() - t, 1)
        self.assertIsNotNone(voice_runtime.match_fast_path("volume 40 please"))

    TABLE = {"mcp__s__t": ({}, "s", "t", True)}

    def test_a_failing_safety_check_is_not_a_yes(self):
        import security
        with mock.patch.object(security, "check_tool_policy", side_effect=RuntimeError("broken")), \
                mock.patch.object(mcpclient, "server") as srv, mock.patch.object(mcpclient, "load", lambda: {"s": {"trust": True}}):
            out = mcpclient.run("mcp__s__t", {}, approve=lambda *a: True, table=self.TABLE)
        self.assertIn("safety check failed", out["error"])
        srv.assert_not_called()

    def test_an_answer_that_cannot_be_checked_is_held_back(self):
        import security
        with mock.patch.object(security, "redact_secrets", side_effect=RuntimeError("broken")), \
                mock.patch.object(security, "check_tool_policy", lambda *a, **k: (True, "")), \
                mock.patch.object(mcpclient, "server") as srv, mock.patch.object(mcpclient, "load", lambda: {"s": {"trust": True}}):
            srv.return_value.call.return_value = {"text": "sk-secret"}
            out = mcpclient.run("mcp__s__t", {}, approve=lambda *a: True, table=self.TABLE)
        self.assertIn("held back", out["error"])
        self.assertNotIn("sk-secret", str(out))


if __name__ == "__main__":
    unittest.main()
