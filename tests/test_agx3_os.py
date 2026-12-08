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


import memory_os  # noqa: E402


class TestAGX3PhaseBMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agx3_p2_")
        self.db = os.path.join(self.tmp.name, "mem.db")
        self.old_env = os.environ.get("AGX_STATE_DIR")
        os.environ["AGX_STATE_DIR"] = self.tmp.name

    def tearDown(self):
        if self.old_env is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.old_env
        self.tmp.cleanup()

    def test_conflict_resolution_and_active_search(self):
        r1 = memory_os.add_memory("db_port: 5432 for analytics service", scope="project", subject="demo", db_path=self.db)
        r2 = memory_os.add_memory("db_port: 5433 for analytics service", scope="project", subject="demo", db_path=self.db)
        self.assertIn(r1["id"], r2["superseded"])
        active = memory_os.list_memories(scope="project", subject="demo", db_path=self.db)
        self.assertEqual(len(active), 1)
        self.assertEqual(active[0]["id"], r2["id"])
        all_rows = memory_os.list_memories(scope="project", subject="demo", include_superseded=True, db_path=self.db)
        self.assertEqual(len(all_rows), 2)

    def test_context_compression_under_tight_budget(self):
        memory_os.add_memory(
            "Authentication middleware uses RS256 JWKS verification. Keys rotate every 24 hours. Fallback issuer cache is stored in SQLite.",
            scope="project", subject="auth", importance=2.5, db_path=self.db,
        )
        ctx = memory_os.select_context("authentication keys", budget_chars=90, project="auth", compress=True, db_path=self.db)
        self.assertEqual(len(ctx["items"]), 1)
        self.assertGreaterEqual(ctx["compressed_count"], 1)
        self.assertLessEqual(ctx["chars"], 91)

    def test_sync_project_context_and_task_continuation(self):
        proj = os.path.join(self.tmp.name, "myrepo")
        os.makedirs(proj, exist_ok=True)
        with open(os.path.join(proj, "app.py"), "w", encoding="utf-8") as f:
            f.write("print('ok')\n")
        res = memory_os.sync_project_context("myrepo", root=proj, db_path=self.db)
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["files_indexed"], 1)
        # Re-syncing supersedes old snapshot instead of duplicating rows
        res2 = memory_os.sync_project_context("myrepo", root=proj, db_path=self.db)
        self.assertTrue(res2["ok"])

        memory_os.save_task_context(
            "sess_abc", project="myrepo", goal="Upgrade API auth",
            summary="Added JWT validation", next_steps=["Run integration tests"],
            run_id="run_42", db_path=self.db,
        )
        resumed = memory_os.resume_task_context(project="myrepo", db_path=self.db)
        self.assertTrue(resumed["ok"])
        self.assertEqual(resumed["context"]["session_id"], "sess_abc")
        self.assertEqual(resumed["context"]["next_steps"], ["Run integration tests"])


if __name__ == "__main__":
    unittest.main()

