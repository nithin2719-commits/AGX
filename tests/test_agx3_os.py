#!/usr/bin/env python3
"""Unit tests for AGX 3.0 intelligence, autonomy, reliability, and integration upgrades."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

import providers  # noqa: E402
import router     # noqa: E402
import security   # noqa: E402


class TestAGX3PhaseAProvidersAndSecurity(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agx3_p1_")
        self.old_state = providers.STATE
        self.old_settings = providers.SETTINGS
        self.old_env = os.environ.get("AGX_STATE_DIR")
        providers.STATE = os.path.join(self.tmp.name, "state")
        providers.SETTINGS = os.path.join(self.tmp.name, "settings.json")
        os.environ["AGX_STATE_DIR"] = providers.STATE
        os.makedirs(providers.STATE, exist_ok=True)
        providers.reset_circuit_breakers()

    def tearDown(self):
        providers.reset_circuit_breakers()
        providers.STATE = self.old_state
        providers.SETTINGS = self.old_settings
        if self.old_env is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.old_env
        self.tmp.cleanup()

    def test_vram_budget_uses_actual_ollama_size_mb(self):
        tags = {
            "models": [
                {"name": "agx-coder:latest", "size": 17697 * 1024 * 1024, "capabilities": ["completion", "tools"], "details": {"parameter_size": "30.5B"}},
                {"name": "agx-coder-fast:latest", "size": 4466 * 1024 * 1024, "capabilities": ["completion", "tools"], "details": {"parameter_size": "7.6B"}},
            ]
        }
        with mock.patch("providers._http", return_value=tags), \
             mock.patch("providers.ollama_loaded", return_value=[]), \
             mock.patch("providers.gpu_stats", return_value={"name": "RTX 3070 Ti", "vram_total_mb": 8192, "vram_free_mb": 7800, "vram_used_mb": 392, "util_pct": 1, "temp_c": 50}):
            self.assertFalse(providers.vram_budget_ok("agx-coder"))
            self.assertTrue(providers.vram_budget_ok("agx-coder-fast"))

    def test_circuit_breaker_opens_and_blocks_provider(self):
        with mock.patch("providers._ollama_chat", side_effect=providers.ProviderError("connection refused")):
            for _ in range(3):
                with self.assertRaises(providers.ProviderError):
                    providers.call("ollama", "llama3.2", [{"role": "user", "content": "hi"}])
        self.assertTrue(providers.circuit_open("ollama"))
        health = providers.provider_health()
        self.assertEqual(health["ollama"]["circuit"], "open")
        with self.assertRaises(providers.ProviderError):
            providers.call("ollama", "llama3.2", [{"role": "user", "content": "hi"}])
        # Verify pick skips ollama while circuit is open
        with mock.patch("providers.ready", side_effect=lambda p: p in ("ollama", "nvidia")), \
             mock.patch("providers.candidates", side_effect=lambda p, t: ["m1"]):
            prov, model = providers.pick("small")
            self.assertEqual(prov, "nvidia")
            self.assertEqual(model, "m1")

    def test_pick_for_task_respects_agent_preference_and_router_api(self):
        providers.set_agent_model("coding", prov="groq", model="openai/gpt-oss-20b")
        with mock.patch("providers.ready", side_effect=lambda p: p in ("groq", "ollama")), \
             mock.patch("providers.cooling", return_value=0), \
             mock.patch("providers.resting", return_value=False):
            prov, model, reason = router.pick_model(task="coding", prompt_chars=1200, agent_role="coding")
            self.assertEqual(prov, "groq")
            self.assertEqual(model, "openai/gpt-oss-20b")
            self.assertIn("coding", reason)

    def test_security_cancel_timeout_and_os_events(self):
        security.clear_cancel("run_1")
        self.assertFalse(security.is_cancelled("run_1"))
        q = security.subscribe_os_events()
        try:
            security.request_cancel("run_1", reason="stop test")
            self.assertTrue(security.is_cancelled("run_1"))
            self.assertEqual(security.cancel_reason("run_1"), "stop test")
            ev = q.get(timeout=1.0)
            self.assertEqual(ev["kind"], "run.cancel_requested")
            self.assertEqual(ev["run_id"], "run_1")
            hist = security.recent_os_events(limit=10, run_id="run_1")
            self.assertTrue(any(e["kind"] == "run.cancel_requested" for e in hist))
        finally:
            security.unsubscribe_os_events(q)
            security.clear_cancel("run_1")

        with self.assertRaises(TimeoutError):
            security.run_with_timeout(lambda: time.sleep(0.25), timeout_s=0.05)


if __name__ == "__main__":
    unittest.main()
