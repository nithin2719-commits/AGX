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

    def test_dashboard_api_health_http_all_states(self):
        import http.server
        import json
        import threading
        import urllib.request
        import dashboard
        from agx_env.core.lifecycle import LIFECYCLE

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.H)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            def _fetch():
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            # 1. Local Ollama ready -> healthy
            with mock.patch.object(providers, "ready", side_effect=lambda p: p == "ollama"), \
                 mock.patch.object(providers, "models", side_effect=lambda p: ["qwen2.5-coder:7b"] if p == "ollama" else []):
                h_loc = _fetch()
                self.assertEqual(h_loc["status"], "healthy")
                self.assertTrue(h_loc["ok"])
                self.assertIn("ollama", h_loc["local_ready"])
                self.assertEqual(h_loc["providers_ready"], 1)
                self.assertIn("providers", h_loc["subsystems"])
                self.assertIn("memory_db", h_loc["subsystems"])

            # 2. Cloud provider ready -> healthy
            with mock.patch.object(providers, "ready", side_effect=lambda p: p == "groq"), \
                 mock.patch.object(providers, "models", side_effect=lambda p: ["llama-3.3-70b-versatile"] if p == "groq" else []):
                h_cloud = _fetch()
                self.assertEqual(h_cloud["status"], "healthy")
                self.assertIn("groq", h_cloud["cloud_ready"])

            # 3. Open circuit via real CircuitBreaker -> degraded
            cb = providers.provider_breaker("groq")
            cb.record_failure()
            cb.record_failure()
            cb.record_failure()
            with mock.patch.object(providers, "ready", side_effect=lambda p: p in ("ollama", "groq")), \
                 mock.patch.object(providers, "models", return_value=["m1"]):
                h_deg = _fetch()
                self.assertEqual(h_deg["status"], "degraded")
                self.assertTrue(h_deg["degraded"])
                self.assertFalse(h_deg["ok"])
                self.assertIn("groq", h_deg["open_circuits"])

            providers.reset_circuit_breakers()

            # 4. Zero providers ready -> unavailable
            with mock.patch.object(providers, "ready", return_value=False), \
                 mock.patch.object(providers, "models", return_value=[]):
                h_unavail = _fetch()
                self.assertEqual(h_unavail["status"], "unavailable")
                self.assertTrue(h_unavail["unavailable"])
                self.assertFalse(h_unavail["ok"])
                self.assertEqual(h_unavail["providers_ready"], 0)

            # 5. LIFECYCLE subsystem probe failure surfaces degraded cleanly
            with LIFECYCLE._lock:
                LIFECYCLE._health_probes["test_voice_probe"] = lambda: {"status": "degraded", "detail": "no mic"}
            try:
                with mock.patch.object(providers, "ready", side_effect=lambda p: p == "ollama"), \
                     mock.patch.object(providers, "models", side_effect=lambda p: ["m1"] if p == "ollama" else []):
                    h_lc = _fetch()
                    self.assertEqual(h_lc["status"], "degraded")
                    self.assertEqual(h_lc["subsystems"]["test_voice_probe"]["status"], "degraded")
            finally:
                with LIFECYCLE._lock:
                    LIFECYCLE._health_probes.pop("test_voice_probe", None)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_memory_fts5_corruption_repair_and_hard_corruption_honest_failure(self):
        import sqlite3
        import memory_os

        db = os.path.join(self.tmp.name, "mem_recover.db")
        memory_os.add_memory("AGX recovery canary token alpha-99", scope="global", subject="recovery", db_path=db)
        bak = memory_os.backup_memory(db_path=db)
        self.assertTrue(bak["ok"])

        # 1. Corrupt FTS5 table so integrity-check fails while base `memories` table remains readable
        c = sqlite3.connect(db)
        try:
            c.execute("DROP TABLE memories_fts;")
            c.commit()
        finally:
            c.close()

        bad_chk = memory_os.check_integrity(repair=False, db_path=db)
        self.assertFalse(bad_chk["ok"])
        self.assertFalse(bad_chk["fts_ok"])

        fixed = memory_os.check_integrity(repair=True, db_path=db)
        self.assertTrue(fixed["ok"])
        self.assertTrue(fixed["fts_ok"])
        self.assertTrue(fixed["repaired"])
        hits = memory_os.search_memory("recovery canary alpha-99", db_path=db)
        self.assertTrue(hits)

        # 2. Hard SQLite corruption returns honest ok=False with backup availability, and restore_memory recovers
        with open(db, "r+b") as fh:
            fh.seek(0)
            fh.write(b"NOT A SQLITE DATABASE AT ALL 1234567890" * 4)

        hard_chk = memory_os.check_integrity(repair=True, db_path=db)
        self.assertFalse(hard_chk["ok"])
        self.assertFalse(hard_chk["repaired"])
        self.assertTrue(hard_chk["recoverable_from_backup"])

        rest = memory_os.restore_memory(bak["backup_path"], db_path=db)
        self.assertTrue(rest["ok"])
        self.assertTrue(memory_os.check_integrity(db_path=db)["ok"])
        self.assertTrue(memory_os.search_memory("recovery canary alpha-99", db_path=db))


if __name__ == "__main__":
    unittest.main()
