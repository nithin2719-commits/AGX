"""The first minutes of somebody who just installed AGX: no key, nothing local. The terminal and the page say what to do,
"Add a key" leads to a key field, and `agx key` lists, hides, saves and tries keys."""
import io
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import providers
import workspace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NothingYet(unittest.TestCase):
    def setUp(self):
        self.keys, self.shared = {}, []                   # shared: what the endpoint without a key offers; nothing: out of reach
        real = providers.models

        def models(prov, refresh=False):
            if not providers.PROVIDERS[prov].get("hourly"):
                return real(prov, refresh)
            if not self.shared:
                raise providers.ProviderError("unreachable")
            return self.shared
        for name, value in (("key_for", lambda p: self.keys.get(p, "")), ("opencode_bin", lambda: None), ("models", models),
                            ("ollama_up", lambda *a: False), ("localai_up", lambda *a: False), ("is_offline", lambda: False)):
            mock.patch.object(providers, name, value).start()
        self.addCleanup(mock.patch.stopall)

    def test_it_says_what_to_do(self):
        self.assertIn("agx key", providers.first_steps())

    def test_one_key_is_enough(self):
        self.keys["groq"] = "gsk_x"
        self.assertEqual(providers.first_steps(), "")

    def test_no_key_is_enough_while_the_shared_models_answer(self):
        self.shared = ["nvidia/nemotron-3-ultra-550b-a55b:free"]
        with mock.patch.object(providers, "cooling", lambda p: 0):
            self.assertEqual((providers.first_steps(), providers.guest()), ("", True))
            self.keys["groq"] = "gsk_x"
            self.assertEqual((providers.first_steps(), providers.guest()), ("", False))
        self.keys.clear()
        with mock.patch.object(providers, "cooling", lambda p: 900):          # this hour's requests are used up
            self.assertIn("agx key", providers.first_steps())
            self.assertIn("back in about 15 min", providers.first_steps())
            self.assertFalse(providers.guest())

    def test_opencode_is_enough(self):
        with mock.patch.object(providers, "opencode_bin", lambda: "/usr/bin/opencode"):
            self.assertEqual(providers.first_steps(), "")

    def test_ollama_counts_once_it_has_a_model(self):
        with mock.patch.object(providers, "ollama_up", lambda *a: True):
            with mock.patch.object(providers, "models", lambda p, **k: []):
                self.assertTrue(providers.first_steps())
            with mock.patch.object(providers, "models", lambda p, **k: ["qwen3:8b"]):
                self.assertEqual(providers.first_steps(), "")

    def test_the_terminal_has_no_phone_part_before_a_phone_is_set_up(self):
        import agx
        for state, want in (({"whatsapp": {"deps": False}, "telegram": {}}, None), (None, None),
                            ({"whatsapp": {"deps": True, "state": "online"}, "telegram": {}}, {"wa": "online", "tg": None})):
            with mock.patch.object(agx, "_phone_state", lambda: state):
                self.assertEqual(agx.phone_brief(), want)

    def test_offline_mode_is_not_asked_for_a_key(self):
        with mock.patch.object(providers, "is_offline", lambda: True):
            self.assertIn("offline mode", providers.first_steps())
            self.assertNotIn("key", providers.first_steps())


class KeyCommand(unittest.TestCase):
    def setUp(self):
        try:
            import agx
        except ImportError as e:
            self.skipTest(f"needs rich: {e}")
        self.agx = agx
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config = os.path.join(self.tmp.name, "config.env")
        mock.patch.object(workspace, "CONFIG", self.config).start()
        mock.patch.dict(os.environ).start()
        os.environ.pop("GROQ_API_KEY", None)
        self.tried = mock.patch.object(workspace, "test_key", return_value={"ok": True, "msg": "Groq: it answered"}).start()
        self.addCleanup(mock.patch.stopall)

    def run_key(self, *words):
        out = io.StringIO()
        with redirect_stdout(out):
            self.agx.con.file = out
            try:
                self.agx.cmd_key(list(words))
            finally:
                self.agx.con.file = None
        return out.getvalue()

    def test_a_pasted_key_is_saved_tried_and_never_printed(self):
        key = "gsk_" + "a1B2" * 12
        with mock.patch("getpass.getpass", return_value=key):
            said = self.run_key("groq")
        with open(self.config) as f:
            self.assertIn(f'GROQ_API_KEY="{key}"', f.read())
        self.assertNotIn(key, said)
        self.assertIn("it answered", said)
        self.tried.assert_called_once()
        if os.name == "posix":
            self.assertEqual(os.stat(self.config).st_mode & 0o777, 0o600)

    def test_a_wrong_one_is_not_saved(self):
        with mock.patch("getpass.getpass", return_value="hello there"), self.assertRaises(SystemExit):
            self.run_key("groq")
        self.assertFalse(os.path.exists(self.config))
        with self.assertRaises(SystemExit):
            self.run_key("no-such-provider")

    def test_the_list_names_where_to_get_one(self):
        said = self.run_key()
        self.assertIn("groq", said)
        self.assertIn("console.groq.com", said)


class Styles(unittest.TestCase):
    def test_no_escape_swallows_the_letter_after_it(self):
        """\\00a0error is the letter U+0A0E and "rror": a hex digit after a four-digit escape needs a space between."""
        with open(os.path.join(ROOT, "web", "app.css"), encoding="utf-8") as f:
            self.assertEqual(re.findall(r"\\[0-9a-fA-F]{4}[0-9a-fA-F]", f.read()), [])


if __name__ == "__main__":
    unittest.main()
