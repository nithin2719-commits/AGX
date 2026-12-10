"""Reliability and failure-injection tests for AI runtime, providers, API, and dashboard."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import agent
import api
import providers
from agx_env.core.resilience import CircuitState


class TestRuntimeResilience(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_state = providers.STATE
        self.old_env = os.environ.get("AGX_STATE_DIR")
        os.environ["AGX_STATE_DIR"] = os.path.join(self.tmp.name, "state")
        providers.STATE = os.environ["AGX_STATE_DIR"]
        os.makedirs(providers.STATE, exist_ok=True)
        providers.reset_circuit_breakers()
        providers.LIMIT_LEARNER.clear()

    def tearDown(self):
        providers.reset_circuit_breakers()
        providers.STATE = self.old_state
        if self.old_env is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.old_env
        self.tmp.cleanup()

    def test_call_stream_early_close_releases_half_open_probe(self):
        cb = providers.provider_breaker("groq")
        # Force OPEN then advance clock via internal timestamp so next state is HALF_OPEN
        cb.record_failure()
        cb.record_failure()
        cb.record_failure()
        self.assertEqual(cb.state, CircuitState.OPEN)
        cb._opened_at = cb._clock() - 120.0
        self.assertEqual(cb.state, CircuitState.HALF_OPEN)

        def fake_stream(*_a, **_kw):
            yield "first token"
            yield "second token"

        with mock.patch.object(providers, "_stream_iter", side_effect=fake_stream), \
             mock.patch.object(providers, "key_for", return_value="gsk_fake1234567890123456"):
            gen = providers.call_stream("groq", "llama-3.1-8b-instant", [{"role": "user", "content": "hi"}])
            first = next(gen)
            self.assertEqual(first, "first token")
            gen.close()  # Early GeneratorExit abort while HALF_OPEN

        # Another caller MUST NOT stay stuck on CircuitOpenError forever
        cb.allow()
        cb.record_success()
        self.assertEqual(cb.state, CircuitState.CLOSED)

    def test_chat_stream_no_midstream_fallback_concatenation(self):
        def partial_then_rate_limited(*_a, **_kw):
            yield "Partial "
            raise providers.RateLimited("upstream 429", retry_after=30)

        with mock.patch.object(providers, "pick", side_effect=[("groq", "m1"), ("openai", "m2")]), \
             mock.patch.object(providers, "call_stream", side_effect=[partial_then_rate_limited(), iter(["Fallback "])]):
            evts = list(providers.chat_stream([{"role": "user", "content": "hello"}]))

        types = [e[0] for e in evts]
        self.assertEqual(types.count("model"), 1)
        self.assertEqual(types[-1], "error")
        self.assertNotIn(("delta", "Fallback "), evts)

    def test_stream_tools_trips_circuit_breaker(self):
        providers.reset_circuit_breakers()
        fake_req = mock.MagicMock()
        with mock.patch.object(providers, "key_for", return_value="sk-fake1234567890123456"), \
             mock.patch.object(providers, "_request", return_value=fake_req), \
             mock.patch("urllib.request.urlopen", side_effect=OSError("connection refused")):
            for _ in range(3):
                with self.assertRaises(providers.ProviderError):
                    list(agent._stream_tools("groq", "m1", [], []))
        self.assertTrue(providers.circuit_open("groq"))

    def test_api_health_truthful_degraded_and_unavailable(self):
        with mock.patch.object(providers, "ready", return_value=False), \
             mock.patch.object(providers, "pick", return_value=("", "")):
            h = api.health()
            self.assertFalse(h["ok"])
            self.assertEqual(h["status"], "unavailable")

        cb = providers.provider_breaker("groq")
        cb.record_failure()
        cb.record_failure()
        cb.record_failure()
        with mock.patch.object(providers, "ready", side_effect=lambda p: p == "groq"), \
             mock.patch.object(providers, "pick", return_value=("groq", "m1")):
            h2 = api.health()
            self.assertFalse(h2["ok"])
            self.assertEqual(h2["status"], "degraded")

    def test_custom_provider_atomic_secret_storage(self):
        old_cfg = providers.CONFIG
        providers.CONFIG = os.path.join(self.tmp.name, "config.env")
        try:
            res = providers.add_custom_provider(
                "localvllm",
                "Local vLLM",
                "http://127.0.0.1:8000/v1",
                api_key="sk-testsecret999\nINJECTED=evil",
                local=True,
            )
            self.assertTrue(res["ok"])
            with open(providers.CONFIG, encoding="utf-8") as fh:
                content = fh.read()
            self.assertNotIn("\nINJECTED=evil", content)
            if os.name != "nt":
                self.assertEqual(os.stat(providers.CONFIG).st_mode & 0o777, 0o600)
        finally:
            providers.remove_custom_provider("localvllm")
            providers.CONFIG = old_cfg


if __name__ == "__main__":
    unittest.main()
