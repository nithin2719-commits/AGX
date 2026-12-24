"""Every model call the assistant makes goes in the usage record, however it ends, and the tokens are marked as
counted by the provider or estimated."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import providers


class UsageRecord(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._rec, self._raw = providers.record_usage, agent._stream_tools_raw
        providers.record_usage = lambda *a, **k: self.calls.append((a, k))
        self.addCleanup(lambda: (setattr(providers, "record_usage", self._rec), setattr(agent, "_stream_tools_raw", self._raw)))

    def feed(self, items, boom=None):
        def raw(*a, **k):
            yield from items
            if boom:
                raise boom
        agent._stream_tools_raw = raw

    MSGS = [{"role": "user", "content": "x" * 400}]

    def test_a_finished_call_is_recorded_with_estimated_tokens(self):
        self.feed([("delta", "y" * 80)])
        self.assertEqual(list(agent._stream_tools("nvidia", "m", self.MSGS, [])), [("delta", "y" * 80)])
        (a, k), = self.calls
        self.assertEqual(a[:2], ("nvidia", "m"))
        self.assertGreaterEqual(a[2], 100)                      # the 400 characters sent, about 4 to a token
        self.assertEqual(a[3], 20)
        self.assertTrue(k["ok"] and k["estimated"])

    def test_what_the_provider_counted_is_used_and_not_passed_on(self):
        self.feed([("usage", {"prompt_tokens": 123, "completion_tokens": 45}), ("delta", "hi")])
        self.assertEqual(list(agent._stream_tools("nvidia", "m", self.MSGS, [])), [("delta", "hi")])
        (a, k), = self.calls
        self.assertEqual(a[2:4], (123, 45))
        self.assertFalse(k["estimated"])

    def test_a_tool_call_counts_as_output(self):
        self.feed([("calls", [{"id": "1", "name": "read_file", "arguments": '{"path": "a.py"}'}])])
        list(agent._stream_tools("nvidia", "m", self.MSGS, []))
        self.assertGreater(self.calls[0][0][3], 0)

    def test_a_failed_call_is_recorded_as_failed_and_still_raises(self):
        self.feed([], boom=agent.ProviderError("timed out"))
        with self.assertRaises(agent.ProviderError):
            list(agent._stream_tools("nvidia", "m", self.MSGS, []))
        self.assertFalse(self.calls[0][1]["ok"])

    def test_a_call_the_caller_abandons_is_recorded_as_not_finished(self):
        self.feed([("delta", "a"), ("delta", "b")])
        g = agent._stream_tools("nvidia", "m", self.MSGS, [])
        next(g)
        g.close()
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.calls[0][1]["ok"])

    def test_local_models_are_free_and_cloud_ones_have_no_price(self):
        self.feed([("delta", "a")])
        list(agent._stream_tools("ollama", "m", self.MSGS, []))
        self.assertEqual(self.calls[0][1]["cost_usd"], 0.0)
        self.feed([("delta", "a")])
        list(agent._stream_tools("nvidia", "m", self.MSGS, []))
        self.assertIsNone(self.calls[1][1]["cost_usd"])

    def test_a_broken_record_never_breaks_the_answer(self):
        def bad(*a, **k):
            raise OSError("disk full")
        providers.record_usage = bad
        self.feed([("delta", "still here")])
        self.assertEqual(list(agent._stream_tools("nvidia", "m", self.MSGS, [])), [("delta", "still here")])


class RealRecord(unittest.TestCase):
    def test_counted_tokens_are_kept_apart_from_estimates(self):
        with tempfile.TemporaryDirectory() as d:
            old = providers.STATE
            providers.STATE = d                                 # read when the module loads, so set it on the module
            try:
                providers.record_usage("p", "m", 10, 5, estimated=True)
                providers.record_usage("p", "m", 100, 50, estimated=False)
                m = providers.usage_summary()["by_model"]["p/m"]
                self.assertEqual((m["prompt_tokens"], m["completion_tokens"], m["counted_tokens"], m["requests"]), (110, 55, 150, 2))
            finally:
                providers.STATE = old


if __name__ == "__main__":
    unittest.main()
