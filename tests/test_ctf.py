"""Tests for ctf.py, the autonomous CTF solver's logic: how it classifies a
target, ranks cyber models by what fits the GPU, picks the brain and the
driver, pulls the flag out of a transcript, and builds the solve prompt.
Nothing here touches Ollama or the network - the model inventory and the VRAM
budget are stubbed."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import ctf


# A plausible local inventory: two tool-capable cyber models (one too big for an
# 8 GB card, one that fits), two completion-only ones, and some non-cyber models.
INVENTORY = {
    "WhiteRabbitNeo/WhiteRabbitNeo-V3-7B": {"caps": ["tools", "completion"], "size_mb": 14533},
    "CyberCrew/notmythos-8b": {"caps": ["tools", "completion"], "size_mb": 1926},
    "jimscard/whiterabbit-neo": {"caps": ["completion"], "size_mb": 8802},
    "monotykamary/whiterabbitneo-v1.5a": {"caps": ["completion"], "size_mb": 3894},
    "qwen2.5-coder:7b": {"caps": ["tools", "completion"], "size_mb": 4700},
    "agx-coder": {"caps": ["tools"], "size_mb": 18600},
}


class TestClassify(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(ctf.classify("https://ctf.example.com/chal/1"), "web")
        self.assertEqual(ctf.classify("http://127.0.0.1:8099"), "web")
        self.assertEqual(ctf.classify("10.10.10.5:1337"), "net")
        self.assertEqual(ctf.classify(__file__), "file")      # this test file exists
        self.assertEqual(ctf.classify("example.com"), "web")  # bare host -> try the web
        self.assertEqual(ctf.classify("just some words"), "other")


class TestFlags(unittest.TestCase):
    def test_extracts_and_dedupes(self):
        text = ("tried flag{this_is_not_it} first, then found the real one "
                "flag{playwright_instance_solved} and flag{playwright_instance_solved} again; "
                "also CTF{HeLLo-World} and picoCTF{y_123} and HTB{a_b_c}.")
        flags = ctf.find_flags(text)
        self.assertEqual(flags[0], "flag{this_is_not_it}")
        self.assertIn("flag{playwright_instance_solved}", flags)
        self.assertIn("CTF{HeLLo-World}", flags)
        self.assertIn("picoCTF{y_123}", flags)
        self.assertIn("HTB{a_b_c}", flags)
        # de-duplicated: the repeated flag appears once
        self.assertEqual(flags.count("flag{playwright_instance_solved}"), 1)

    def test_none(self):
        self.assertEqual(ctf.find_flags("no braces here, nothing to see"), [])
        self.assertEqual(ctf.find_flags(""), [])


class TestModelSelection(unittest.TestCase):
    def setUp(self):
        self._p1 = mock.patch.object(ctf, "installed", return_value=dict(INVENTORY))
        self._p1.start()
        self.addCleanup(self._p1.stop)

    def _budget(self, mb):
        p = mock.patch.object(ctf, "vram_budget_mb", return_value=mb)
        p.start()
        self.addCleanup(p.stop)

    def test_cyber_models_excludes_non_cyber_and_alias(self):
        self._budget(7424)
        names = [n for n, _ in ctf.cyber_models()]
        self.assertIn("WhiteRabbitNeo/WhiteRabbitNeo-V3-7B", names)
        self.assertNotIn("qwen2.5-coder:7b", names)
        self.assertNotIn(ctf.CYBER_ALIAS, names)

    def test_small_gpu_prefers_fitting_tool_model(self):
        # 8 GB card: the 15 GB V3 does not fit; the fitting tool-capable model wins.
        self._budget(7424)
        self.assertEqual(ctf.brain(), "CyberCrew/notmythos-8b")
        self.assertEqual(ctf.tool_cyber(), "CyberCrew/notmythos-8b")

    def test_big_gpu_prefers_strongest(self):
        # A 24 GB card fits everything: the strongest tool-capable cyber model wins.
        self._budget(24000)
        self.assertEqual(ctf.tool_cyber(), "WhiteRabbitNeo/WhiteRabbitNeo-V3-7B")

    def test_no_cyber_model(self):
        with mock.patch.object(ctf, "installed", return_value={"qwen2.5-coder:7b": {"caps": ["tools"], "size_mb": 4700}}):
            self.assertIsNone(ctf.brain())
            self.assertIsNone(ctf.tool_cyber())
            self.assertEqual(ctf.cyber_models(), [])


class TestDriverCandidates(unittest.TestCase):
    def setUp(self):
        for name, val in (("ensure_alias", "agx-cyber"), ("tool_cyber", "CyberCrew/notmythos-8b")):
            p = mock.patch.object(ctf, name, return_value=val)
            p.start()
            self.addCleanup(p.stop)
        import agent
        p = mock.patch.object(agent, "tool_models",
                              return_value=[("groq", "openai/gpt-oss-120b"), ("nvidia", "nemotron-3-ultra")])
        p.start()
        self.addCleanup(p.stop)

    def test_auto_puts_cloud_first_cyber_as_fallback(self):
        c = ctf.driver_candidates(mode="auto")
        self.assertEqual(c[0], ("groq", "openai/gpt-oss-120b"))
        self.assertIn(("ollama", "agx-cyber"), c)

    def test_local_only_is_all_ollama(self):
        c = ctf.driver_candidates(mode="local")
        self.assertTrue(c and all(p == "ollama" for p, _ in c))
        self.assertEqual(c[0], ("ollama", "agx-cyber"))

    def test_cloud_only_has_no_ollama(self):
        c = ctf.driver_candidates(mode="cloud")
        self.assertTrue(c and all(p != "ollama" for p, _ in c))


class TestBuildMessages(unittest.TestCase):
    def test_carries_target_brief_and_page(self):
        with mock.patch.object(ctf, "brain", return_value="CyberCrew/notmythos-8b"):
            msgs = ctf.build_messages(
                "http://127.0.0.1:8099",
                {"kind": "web", "url": "http://127.0.0.1:8099/", "text": "the flag is on the page"},
                "ATTACK PLAN: look at the page source",
                "/tmp/work")
        self.assertEqual(msgs[0]["role"], "system")
        self.assertIn("CTF", msgs[0]["content"])
        self.assertIn("ATTACK PLAN", msgs[0]["content"])        # brief folded into the system prompt
        user = msgs[1]["content"]
        self.assertIn("http://127.0.0.1:8099", user)
        self.assertIn("/tmp/work", user)                        # working folder named
        self.assertIn("the flag is on the page", user)          # first look included

    def test_tools_include_browser_and_mcp(self):
        self.assertIn("browser", ctf.CTF_TOOLS)
        self.assertIn("mcp", ctf.CTF_TOOLS)
        self.assertIn("run_command", ctf.CTF_TOOLS)


if __name__ == "__main__":
    unittest.main()
