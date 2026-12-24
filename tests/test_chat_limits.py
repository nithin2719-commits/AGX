"""What one chat send may carry, and which models the chat offers by name. No browser, no network."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import providers
import workspace


class Limits(unittest.TestCase):
    """The page sizes its trimming and its meter from these numbers (ws_state reports them), so the
    server's own checks must be the very same ones."""

    def msgs(self, *sizes):
        return [{"role": "user" if i % 2 == 0 else "assistant", "content": "x" * n} for i, n in enumerate(sizes)]

    def test_state_reports_the_numbers_the_server_enforces(self):
        with mock.patch.object(workspace, "PROVIDERS", {}), mock.patch.object(workspace.images, "engines", lambda: []), \
                mock.patch.object(workspace.images, "gallery", lambda n: []), \
                mock.patch.object(workspace.providers, "pick", lambda *a, **k: (None, None)), \
                mock.patch.object(workspace.providers, "recommend", lambda t: (None, None, "")):
            lim = workspace.state()["limits"]
        self.assertEqual(lim, {"turns": workspace.TURNS, "message_chars": workspace.MSG_CHARS,
                               "total_chars": workspace.TOTAL_CHARS})

    def test_only_the_last_turns_are_kept(self):
        kept = workspace._clean_messages(self.msgs(*([5] * 40)) + [{"role": "user", "content": "last"}])
        self.assertEqual(len(kept), workspace.TURNS)
        self.assertEqual(kept[-1]["content"], "last")

    def test_one_message_is_cut_at_its_limit_not_refused(self):
        out = workspace._clean_messages([{"role": "user", "content": "y" * (workspace.MSG_CHARS + 500)}])
        self.assertEqual(len(out[0]["content"]), workspace.MSG_CHARS)

    def test_the_whole_conversation_is_refused_over_its_limit(self):
        per = workspace.MSG_CHARS
        n = workspace.TOTAL_CHARS // per + 1
        sizes = [per] * (n + (n % 2 == 0))                      # ends on a user turn
        with self.assertRaises(ValueError):
            workspace._clean_messages(self.msgs(*sizes))
        workspace._clean_messages(self.msgs(*([per] * (workspace.TOTAL_CHARS // per - 1)), 10))   # just under is fine

    def test_the_last_message_must_be_the_users(self):
        with self.assertRaises(ValueError):
            workspace._clean_messages([{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}])


class Picker(unittest.TestCase):
    """choices() is what the chat's model picker lists. A local OpenAI-compatible endpoint (LM Studio,
    llama.cpp, vLLM, any custom one) is not Ollama: holding its models to Ollama's capability list
    dropped every one of them from the picker."""

    TIERS = {"small": [r".*"], "big": [r".*"], "vision": [r".*"]}

    def offered(self, spec, ollama):
        with mock.patch.dict(workspace.PROVIDERS, {"zz": dict({"label": "Z", "tiers": self.TIERS}, **spec)}, clear=True), \
                mock.patch.object(providers, "ready", lambda p: True), \
                mock.patch.object(providers, "models", lambda p: ["model-a", "model-b"]), \
                mock.patch.object(providers, "resting", lambda p, m: 0), \
                mock.patch.object(providers, "ollama_models", lambda: ollama):
            return sorted({c["model"] for c in workspace.choices()})

    def test_a_custom_local_endpoint_lists_its_models(self):
        self.assertEqual(self.offered({"local": True, "openai_local": True, "custom": True}, {}), ["model-a", "model-b"])

    def test_a_local_openai_server_lists_its_models(self):
        self.assertEqual(self.offered({"local": True, "openai_local": True}, {}), ["model-a", "model-b"])

    def test_ollama_still_lists_only_models_that_can_complete(self):
        caps = {"model-a": ["completion"], "model-b": ["embedding"]}
        self.assertEqual(self.offered({"local": True}, caps), ["model-a"])

    def test_a_cloud_provider_is_not_filtered_by_ollama(self):
        self.assertEqual(self.offered({}, {}), ["model-a", "model-b"])


if __name__ == "__main__":
    unittest.main()
