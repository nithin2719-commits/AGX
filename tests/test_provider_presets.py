"""Provider presets: a short list of common OpenAI-compatible endpoints, added in one step."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import providers


class Presets(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = (providers.STATE, providers.CONFIG)
        providers.STATE, providers.CONFIG = self.tmp.name, os.path.join(self.tmp.name, "config.env")
        self.addCleanup(lambda: setattr(providers, "STATE", self.old[0]) or setattr(providers, "CONFIG", self.old[1]))
        self.addCleanup(lambda: [providers.remove_custom_provider(p["id"]) for p in providers.PRESETS])
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ("TOGETHER_API_KEY",)])

    def test_every_preset_is_well_formed_and_does_not_clash_with_a_built_in_provider(self):
        ids = [p["id"] for p in providers.PRESETS]
        self.assertEqual(len(ids), len(set(ids)))
        for p in providers.PRESETS:
            self.assertTrue(p["url"].startswith(("http://127.0.0.1", "https://")), p)
            self.assertEqual(p["local"], p["url"].startswith("http://127.0.0.1"), p)
            self.assertTrue(p["local"] or p.get("env"), f"{p['id']} needs a key name")
            self.assertNotIn(p["id"], [k for k, v in providers.PROVIDERS.items() if not v.get("custom")])

    def test_adding_a_local_preset_needs_no_key_and_marks_it_added(self):
        self.assertFalse(next(p for p in providers.presets() if p["id"] == "lmstudio")["added"])
        self.assertTrue(providers.add_preset("lmstudio")["ok"])
        row = next(p for p in providers.presets() if p["id"] == "lmstudio")
        self.assertTrue(row["added"] and row["key_ready"])
        self.assertEqual(providers.custom_providers()["lmstudio"]["url"], "http://127.0.0.1:1234/v1")
        self.assertTrue(providers.custom_providers()["lmstudio"]["local"])

    def test_a_cloud_preset_keeps_its_key_in_the_config_file_and_never_in_the_list(self):
        r = providers.add_preset("together", api_key="tk-secret-1234567890")
        self.assertTrue(r["ok"] and r["env"] == "TOGETHER_API_KEY")
        self.assertNotIn("tk-secret", repr(providers.custom_providers()) + repr(providers.presets()))
        with open(providers.CONFIG) as fh:
            self.assertIn("TOGETHER_API_KEY", fh.read())
        self.assertTrue(next(p for p in providers.presets() if p["id"] == "together")["key_ready"])

    def test_an_unknown_preset_is_refused(self):
        self.assertFalse(providers.add_preset("nope")["ok"])


if __name__ == "__main__":
    unittest.main()
