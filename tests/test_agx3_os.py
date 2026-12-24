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
if os.path.join(BASE, "src") not in sys.path:
    sys.path.insert(0, os.path.join(BASE, "src"))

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


import agentsys   # noqa: E402
import crews      # noqa: E402
import supervisor # noqa: E402


class TestAGX3PhaseCAgentsAndSupervisor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agx3_p3_")
        self.old_env = os.environ.get("AGX_STATE_DIR")
        self.old_state = providers.STATE
        os.environ["AGX_STATE_DIR"] = os.path.join(self.tmp.name, "state")
        providers.STATE = os.environ["AGX_STATE_DIR"]
        os.makedirs(providers.STATE, exist_ok=True)

    def tearDown(self):
        providers.STATE = self.old_state
        if self.old_env is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.old_env
        self.tmp.cleanup()

    def test_workload_specialist_selection_history_and_collaboration(self):
        # Busy debugging agent should yield when excluded or heavily loaded vs alternative
        agentsys.set_agent_state("debugging", state="running", task="busy bug", run_id="r_busy")
        aid, _sp, _why = agentsys.select_specialist("fix bug and review regression", exclude=("debugging",))
        self.assertIn(aid, ("code_review", "coding"))
        agentsys.record_agent_perf("coding", ok=True, duration_ms=123.4, task="build module", run_id="r1", model="ollama/agx-coder-fast")
        hist = agentsys.agent_history("coding")
        self.assertEqual(len(hist), 1)
        self.assertEqual(hist[0]["model"], "ollama/agx-coder-fast")

        # Opposing agent findings should trigger conflict detection + collaborative reconciliation
        findings = [
            {"agent": "coding", "topic": "auth_check", "verdict": "pass", "claim": "Token validation passed all 5 unit tests", "evidence": ["pytest ok"]},
            {"agent": "cybersecurity", "topic": "auth_check", "verdict": "fail", "claim": "Token validation failed algorithm none check (vulnerable)", "evidence": ["alg=none accepted"]},
        ]
        def fake_reviewer(prompt, **kw):
            return {"answer": "VERIFIED conflict root cause: reject alg=none header before decode.", "model": "nvidia/nemotron"}

        res = agentsys.collaborate("auth_check", findings, reviewer_role="code_review", run_id="c1", runner=fake_reviewer)
        self.assertEqual(len(res["conflicts"]), 1)
        self.assertEqual(res["verdict"], "verified")
        self.assertTrue(len(res["discussion"]) >= 2)

        def crew_runner(prompt, **kw):
            role = kw.get("role", "worker")
            return {"text": f"VERIFIED {role} observation on api latency 42ms", "model": "mock/m"}

        cc = crews.run_collaborative_crew("Check API latency", roles=["research", "data_analysis"], runner=crew_runner)
        self.assertTrue(cc["ok"])
        self.assertTrue(cc["verified"])

    def test_supervisor_gaps_adaptive_replan_approval_cancel_and_recovery(self):
        gaps = supervisor.identify_gaps("Check the log and call the endpoint in this repo")
        kinds = {g["kind"] for g in gaps}
        self.assertIn("missing_project", kinds)
        self.assertIn("missing_artifact", kinds)
        self.assertIn("missing_url", kinds)

        # Adaptive replan when research step discovers [NEEDS_DEBUG]
        plan = {
            "plan_id": "adapt_plan",
            "goal": "Audit and fix server module",
            "steps": [
                supervisor._make_step("map", "Map repo", "research", [], "g1"),
                supervisor._make_step("verify", "Verify fix", "code_review", ["map"], "g2", requires_approval=True),
            ],
        }
        seen = []

        def adapt_runner(step, prompt, **kw):
            seen.append(step["id"])
            if step["id"] == "map":
                return {"answer": "[NEEDS_DEBUG] Found failing test traceback in server.py", "model": "mock/small", "steps": ["read_file"]}
            return {"answer": f"Completed {step['id']} cleanly", "model": "mock/big", "steps": ["run_tests"]}

        r1 = supervisor.execute_plan(plan, runner=adapt_runner, run_id="run_adapt_1")
        self.assertEqual(r1["status"], "awaiting_approval")
        self.assertEqual(r1["pending_approval"], "verify")
        self.assertIn("adapt_dbg_map", seen)
        self.assertTrue(any(a["added"] == "adapt_dbg_map" for a in r1["adaptations"]))
        self.assertTrue(len(r1["timeline"]) >= 2)

        ap = supervisor.approve_step("run_adapt_1", "verify")
        self.assertTrue(ap["ok"])
        r2 = supervisor.resume_run("run_adapt_1", runner=adapt_runner)
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["status"], "completed")
        self.assertIn("verify", r2["done_ids"])

        # Crash recovery marks stale 'running' checkpoint as 'interrupted'
        supervisor._save_checkpoint("crashed_run", {
            "run_id": "crashed_run", "goal": "Interrupted task", "status": "running",
            "done_ids": ["s1"], "steps": [supervisor._make_step("s1", "One", "research")],
            "updated_at": time.time() - 120.0,
        })
        rec = supervisor.recover_interrupted_runs(stale_after_s=10.0)
        self.assertEqual(len(rec), 1)
        self.assertEqual(supervisor.load_checkpoint("crashed_run")["status"], "interrupted")

        # Cancellation propagation stops remaining steps cleanly
        cplan = {
            "plan_id": "cancel_plan",
            "goal": "Cancel mid-flight",
            "steps": [
                supervisor._make_step("s1", "First", "research", [], "g1"),
                supervisor._make_step("s2", "Second", "coding", ["s1"], "g2"),
            ],
        }
        def cancel_runner(step, prompt, **kw):
            supervisor.cancel_run("run_cancel_1", reason="abort requested")
            return {"answer": "finished s1", "model": "mock/m"}

        cr = supervisor.execute_plan(cplan, runner=cancel_runner, run_id="run_cancel_1")
        self.assertEqual(cr["status"], "cancelled")
        self.assertNotIn("s2", cr["done_ids"])


import workflows  # noqa: E402
import workspace  # noqa: E402


class TestAGX3PhaseDWorkflowsAndHandlers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agx3_p4_")
        self.old_env = os.environ.get("AGX_STATE_DIR")
        self.old_state = providers.STATE
        os.environ["AGX_STATE_DIR"] = os.path.join(self.tmp.name, "state")
        providers.STATE = os.environ["AGX_STATE_DIR"]
        os.makedirs(providers.STATE, exist_ok=True)

    def tearDown(self):
        providers.STATE = self.old_state
        if self.old_env is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.old_env
        self.tmp.cleanup()

    def test_workflow_versioning_revert_conditional_approval_and_history(self):
        wf1 = workflows.save_workflow({
            "id": "deploy_gate", "name": "Deploy Gate Flow",
            "nodes": [
                {"id": "check", "title": "Checks", "agent": "research", "depends_on": []},
                {"id": "deploy", "title": "Deploy", "agent": "coding", "depends_on": ["check"], "condition": "if_contains:ALL_GREEN"},
                {"id": "rollback", "title": "Rollback", "agent": "debugging", "depends_on": ["check"], "condition": "if_contains:CRITICAL_FAIL"},
            ],
        })
        self.assertEqual(wf1["version"], 1)
        wf2 = workflows.save_workflow({
            "id": "deploy_gate", "name": "Deploy Gate Flow",
            "nodes": wf1["nodes"][:2],
        })
        self.assertEqual(wf2["version"], 2)
        self.assertEqual(len(wf2["versions"]), 1)

        rev = workflows.revert_workflow("deploy_gate", 1)
        self.assertTrue(rev["ok"])
        self.assertEqual(len(rev["workflow"]["nodes"]), 3)

        # Require approval gate blocks unapproved execution until approved
        blocked = workflows.run_workflow("deploy_gate", goal="ship v2", require_approval=True)
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked["awaiting_approval"])

        ap = workflows.approve_workflow("deploy_gate")
        self.assertTrue(ap["ok"])

        seen = []
        def wf_runner(step, prompt, **kw):
            seen.append(step["id"])
            if step["id"] == "check":
                return {"answer": "Tests ALL_GREEN ready", "model": "mock/m"}
            return {"answer": f"executed {step['id']}", "model": "mock/m"}

        res = workflows.run_workflow("deploy_gate", goal="ship v2", runner=wf_runner, require_approval=True)
        self.assertTrue(res["ok"])
        self.assertIn("deploy", seen)
        self.assertNotIn("rollback", seen)
        self.assertIn("rollback", res["skipped_nodes"])

        hist = workflows.workflow_history("deploy_gate")
        self.assertEqual(len(hist), 1)
        self.assertTrue(hist[0]["ok"])

        sch = workflows.schedule_workflow("deploy_gate", schedule_text="every day at 9am", register_routine=False)
        self.assertTrue(sch["ok"])
        self.assertEqual(sch["workflow"]["trigger"], "schedule")
        self.assertGreater(sch["next_run"], time.time())

    def test_workspace_command_center_actions(self):
        ov = workspace.ACTIONS["ws_os_overview"]({})
        self.assertTrue(ov["ok"])
        self.assertIn("events", ov)
        self.assertIn("provider_health", ov)

        wf_insp = workspace.ACTIONS["ws_os_workflows"]({"op": "inspect", "id": "dev_feature_test"})
        self.assertTrue(wf_insp["ok"])

        ph = workspace.ACTIONS["ws_os_providers"]({"op": "health"})
        self.assertTrue(ph["ok"])
        self.assertIn("ollama", ph["health"])


if __name__ == "__main__":
    unittest.main()



