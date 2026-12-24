"""Offline tests for compare mode (workspace.compare_stream): picking distinct
models, streaming several at once, per-column fallback and friendly errors.
providers.call_stream and the picker are faked, so nothing hits the network."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import providers
import workspace


def drain(body):
    """Run compare_stream to the end; return (cols, per-column text, dones)."""
    cols, text, done = None, {}, {}
    for piece in workspace.compare_stream(body):
        if "cols" in piece:
            cols = piece["cols"]
        elif piece.get("done") and "col" in piece:
            done[piece["col"]] = piece
        elif "delta" in piece:
            text[piece["col"]] = text.get(piece["col"], "") + piece["delta"]
    return cols, text, done


class Picking(unittest.TestCase):
    def setUp(self):
        mock.patch.object(workspace.providers, "ORDER", {"big": ["nvidia", "ovh", "openrouter", "groq"]}).start()
        self.picks = [("nvidia", "glm-5.3"), ("ovh", "gpt-oss-120b"), ("openrouter", "nvidia/x:free"),
                      ("groq", "llama-3.3")]

        def fake_pick(tier, exclude=(), fast=False):
            for p, m in self.picks:
                if p not in exclude:
                    return p, m
            return None, None
        mock.patch.object(workspace.providers, "pick", fake_pick).start()
        mock.patch.dict(workspace.PROVIDERS, {p: {"label": p.upper()} for p, _ in self.picks}, clear=False).start()

    def tearDown(self):
        mock.patch.stopall()

    def test_auto_picks_distinct_models(self):
        cols, tier = workspace._compare_models({"n": 3})
        self.assertEqual(tier, "big")
        self.assertEqual([(p, m) for p, m, _ in cols], self.picks[:3])
        self.assertTrue(all(auto for *_, auto in cols))

    def test_dedup_by_model_name_not_just_provider(self):
        # openrouter serves the same base model as nvidia -> it is skipped
        self.picks = [("nvidia", "nvidia/nemotron:free"), ("ovh", "nemotron"), ("openrouter", "qwen")]
        cols, _ = workspace._compare_models({"n": 3})
        names = [m for _, m, _ in cols]
        self.assertEqual(names, ["nvidia/nemotron:free", "qwen"])     # "nemotron" dropped as a duplicate

    def test_fewer_than_two_models_is_an_error(self):
        self.picks = [("nvidia", "only-one")]
        with self.assertRaises(ValueError):
            workspace._compare_models({"n": 3})

    def test_user_picks_are_marked_exact(self):
        def picked(value, image):
            p, _, m = value.partition("|")
            return (p, m) if p in ("nvidia", "ovh") else (None, "no")
        with mock.patch.object(workspace, "_picked", picked):
            cols, _ = workspace._compare_models({"picks": ["nvidia|glm-5.3", "ovh|gpt-oss-120b"], "n": 2})
        self.assertEqual([(p, m, auto) for p, m, auto in cols],
                         [("nvidia", "glm-5.3", False), ("ovh", "gpt-oss-120b", False)])


class Streaming(unittest.TestCase):
    def setUp(self):
        mock.patch.dict(workspace.PROVIDERS,
                        {"a": {"label": "Prov A"}, "b": {"label": "Prov B"}}, clear=False).start()
        workspace.providers.FIRST_WORD = 5

    def tearDown(self):
        mock.patch.stopall()

    def _compare(self, scripts, candidates=None):
        """scripts: {(prov, model): "text" | Exception}. Streams each as given."""
        def fake_call(prov, model, msgs, temperature=0.2, timeout=None):
            r = scripts.get((prov, model))
            if isinstance(r, Exception):
                raise r
            for ch in (r or "").split():
                yield ch + " "
        with mock.patch.object(workspace, "_compare_models",
                               return_value=([("a", "m1", False), ("b", "m2", True)], "big")), \
                mock.patch.object(workspace.providers, "call_stream", fake_call), \
                mock.patch.object(workspace.providers, "candidates", lambda p, t: (candidates or {}).get(p, [])):
            return drain({"messages": [{"role": "user", "content": "hi"}]})

    def test_two_models_both_answer(self):
        cols, text, done = self._compare({("a", "m1"): "answer one", ("b", "m2"): "answer two"})
        self.assertEqual(len(cols), 2)
        self.assertEqual(text[0].strip(), "answer one")
        self.assertEqual(text[1].strip(), "answer two")
        self.assertFalse(done[0]["empty"])
        self.assertEqual(done[0]["model"], "a/m1")

    def test_exact_pick_stays_blank_on_failure(self):
        cols, text, done = self._compare({("a", "m1"): providers.ProviderError("HTTP 402 no credits"),
                                          ("b", "m2"): "fine"},
                                         candidates={"a": ["m1", "m-backup"]})
        self.assertTrue(done[0]["empty"])                 # m1 is an exact pick: no fallback, stays empty
        self.assertFalse(done[1]["empty"])

    def test_auto_column_falls_through_to_a_working_model(self):
        cols, text, done = self._compare({("b", "m2"): providers.ProviderError("timed out"),
                                          ("b", "m-backup"): "recovered", ("a", "m1"): "ok"},
                                         candidates={"b": ["m2", "m-backup"]})
        self.assertEqual(text[1].strip(), "recovered")
        self.assertEqual(done[1]["model"], "b/m-backup")  # reports the model that actually answered
        self.assertFalse(done[1]["empty"])

    def test_friendly_error_notes(self):
        self.assertEqual(providers.short_error(providers.ProviderError("HTTP 402: no credits")), "out of free credits on this tier")
        self.assertEqual(providers.short_error(providers.ProviderError("HTTP 429 rate")), "rate limited right now")
        self.assertEqual(providers.short_error(providers.ProviderError("connection timed out")), "took too long to start")


if __name__ == "__main__":
    unittest.main()
