#!/usr/bin/env python3
"""AGX 3.0 Separate Integration Test Suite.

- TestAGX3IntegrationOffline: deterministic HTTP/SSE/auth/voice/browser/workflow/memory/agent
  integration tests that run safely in CI/offline environments.
- TestAGX3IntegrationLive: opt-in live hardware/network/daemon integration tests
  (enable with `AGX_LIVE_TESTS=1`), verifying real Ollama inference, configured cloud API
  inference, streaming, desktop/Hyprland, Chrome extension/browser, and live API auth/SSE.
"""
import json
import os
import queue
import socketserver
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.join(BASE, "src") not in sys.path:
    sys.path.insert(0, os.path.join(BASE, "src"))

import agentsys    # noqa: E402
import api         # noqa: E402
import browser     # noqa: E402
import crews       # noqa: E402
import dashboard   # noqa: E402
import hud         # noqa: E402
import memory_os   # noqa: E402
import providers   # noqa: E402
import router      # noqa: E402
import security    # noqa: E402
import supervisor  # noqa: E402
import voice       # noqa: E402
import workflows   # noqa: E402
import workspace   # noqa: E402


class TestAGX3IntegrationOffline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agx3_int_")
        self.old_env = os.environ.get("AGX_STATE_DIR")
        self.old_prov_state = providers.STATE
        self.old_settings = providers.SETTINGS
        providers.STATE = os.path.join(self.tmp.name, "state")
        providers.SETTINGS = os.path.join(self.tmp.name, "settings.json")
        os.environ["AGX_STATE_DIR"] = providers.STATE
        os.makedirs(providers.STATE, exist_ok=True)
        providers.reset_circuit_breakers()

    def tearDown(self):
        providers.reset_circuit_breakers()
        providers.STATE = self.old_prov_state
        providers.SETTINGS = self.old_settings
        if self.old_env is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.old_env
        self.tmp.cleanup()

    def test_01_offline_mode_and_fallback_chain(self):
        providers.set_offline(True)
        self.assertTrue(providers.is_offline())
        with mock.patch("providers.ready", side_effect=lambda p: p in ("nvidia", "groq", "ollama")), \
             mock.patch("providers.candidates", side_effect=lambda p, t: ["agx-coder-fast"] if p == "ollama" else ["cloud-m"]), \
             mock.patch("providers.vram_budget_ok", return_value=True):
            p, m = providers.pick("small")
            self.assertEqual(p, "ollama")
            self.assertEqual(m, "agx-coder-fast")

        providers.set_offline(False)
        calls = []

        def flaky_call(prov, model, messages, temp=0.2, timeout=None):
            calls.append(prov)
            if prov == "ollama":
                raise providers.ProviderError("unreachable")
            return f"ok from {prov}/{model}"

        with mock.patch("providers.ORDER", {"small": ["ollama", "groq"], "big": ["ollama", "groq"], "vision": ["ollama"]}), \
             mock.patch("providers.ready", side_effect=lambda p: p in ("ollama", "groq")), \
             mock.patch("providers.candidates", side_effect=lambda p, t: ["m1"]), \
             mock.patch("providers.vram_budget_ok", return_value=True), \
             mock.patch("providers.call", side_effect=flaky_call):
            txt, used = providers.chat([{"role": "user", "content": "ping"}], tier="small")
            self.assertEqual(txt, "ok from groq/m1")
            self.assertEqual(used, "groq/m1")
            self.assertEqual(calls, ["ollama", "ollama", "groq"])

    def test_02_agent_delegation_collaboration_memory_and_workflow_recovery(self):
        # Persistent memory survives across connections and resolves conflicts
        db_path = os.path.join(self.tmp.name, "persist.db")
        memory_os.add_memory("api_mode: v1 legacy", scope="project", subject="agx", db_path=db_path)
        memory_os.add_memory("api_mode: v2 strict", scope="project", subject="agx", db_path=db_path)
        rows = memory_os.list_memories(scope="project", subject="agx", db_path=db_path)
        self.assertEqual(len(rows), 1)
        self.assertIn("v2 strict", rows[0]["content"])

        # Collaborative multi-agent review resolves conflicting worker outputs
        def collab_runner(prompt, **kw):
            role = kw.get("role", "")
            if role == "research":
                return {"text": "Endpoint /v1/health passed latency budget 20ms", "steps": ["http_probe"], "model": "mock/small"}
            if role == "cybersecurity":
                return {"text": "Endpoint /v1/models failed auth header check (vulnerable)", "steps": ["auth_test"], "model": "mock/sec"}
            return {"text": "VERIFIED: /v1/health is public, /v1/models enforces Bearer token.", "steps": ["verify"], "model": "mock/big"}

        cc = crews.run_collaborative_crew("Audit API endpoints", roles=["research", "cybersecurity"], runner=collab_runner)
        self.assertTrue(cc["ok"])
        self.assertTrue(cc["verified"])

        # Workflow pause + crash recovery + resume completes cleanly
        wf = workflows.save_workflow({
            "id": "int_recovery_flow", "name": "Integration Recovery",
            "nodes": [
                {"id": "step1", "title": "First", "agent": "research", "depends_on": []},
                {"id": "step2", "title": "Second", "agent": "coding", "depends_on": ["step1"]},
            ],
        })
        seen = []

        def step_fn(step, prompt, **kw):
            seen.append(step["id"])
            return {"answer": f"done:{step['id']}", "model": "mock/agx", "steps": ["tool_ok"]}

        paused = workflows.run_workflow(wf["id"], runner=step_fn, run_id="int_wf_run", pause_after="step1")
        self.assertEqual(paused["status"], "paused")
        self.assertEqual(seen, ["step1"])

        seen.clear()
        resumed = supervisor.resume_run("int_wf_run", runner=step_fn)
        self.assertTrue(resumed["ok"])
        self.assertEqual(resumed["status"], "completed")
        self.assertEqual(seen, ["step2"])

    def test_03_voice_interruption_browser_bridge_and_desktop_snapshot(self):
        e0 = voice.current_epoch()
        voice.stop_speaking()
        e1 = voice.current_epoch()
        self.assertGreater(e1, e0)
        self.assertFalse(voice.play_audio(b"123", epoch=e0))
        barge = workspace.ACTIONS["ws_voice_barge"]({})
        self.assertTrue(barge["ok"])
        self.assertGreater(barge["epoch"], e1)

        # Browser extension queue roundtrip
        q_item = []
        with mock.patch("browser.ext_connected", return_value=True):
            def responder():
                req = browser.ext_next(wait=1)
                if req and req.get("id"):
                    q_item.append(req)
                    browser.ext_result(req["id"], {"ok": True, "url": "https://agx.local", "title": "AGX"})
            t = threading.Thread(target=responder, daemon=True)
            t.start()
            res = browser.ext_act("tabs", timeout=3)
            t.join(timeout=2)
        self.assertTrue(res.get("ok"))
        self.assertEqual(res.get("url"), "https://agx.local")

        # Desktop & Computer snapshot integrity
        comp = workspace.ACTIONS["ws_computer"]({})
        self.assertIn("os", comp)
        snap = hud.snapshot()
        self.assertIn("voice", snap)

    def test_04_http_api_authentication_and_sse_stream(self):
        class QuietTCP(socketserver.ThreadingTCPServer):
            allow_reuse_address = True
            daemon_threads = True

        srv = QuietTCP(("127.0.0.1", 0), dashboard.H)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            # Missing token on /action must return 403
            req_no_tok = urllib.request.Request(f"http://127.0.0.1:{port}/action", data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_no_tok, timeout=3)
            self.assertEqual(ctx.exception.code, 403)

            # Valid X-AGX-Token succeeds
            req_ok = urllib.request.Request(
                f"http://127.0.0.1:{port}/action",
                data=json.dumps({"action": "ws_os_providers", "op": "health"}).encode(),
                headers={"Content-Type": "application/json", "X-AGX-Token": dashboard.TOKEN},
                method="POST",
            )
            with urllib.request.urlopen(req_ok, timeout=4) as resp:
                data = json.loads(resp.read().decode())
                self.assertTrue(data["ok"])
                self.assertIn("health", data)

            # OpenAI /v1/models requires Bearer token (401 without, 200 with)
            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=3)
            self.assertEqual(ctx2.exception.code, 401)

            with mock.patch("api.models", return_value={"object": "list", "data": [{"id": "agx-coder-fast"}]}):
                req_v1 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/v1/models",
                    headers={"Authorization": f"Bearer {dashboard.TOKEN}"},
                )
                with urllib.request.urlopen(req_v1, timeout=4) as resp:
                    m_data = json.loads(resp.read().decode())
                    self.assertEqual(m_data.get("object"), "list")

            # /api/os/stream delivers real SSE snapshot frame
            security.emit_os_event("integration.ping", {"v": 3}, run_id="sse_test")
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/os/stream", timeout=4) as resp:
                ctype = resp.headers.get("Content-Type", "")
                self.assertIn("text/event-stream", ctype)
                first_chunk = b""
                for _ in range(4):
                    line = resp.readline()
                    first_chunk += line
                    if b"integration.ping" in first_chunk or line == b"\n":
                        break
                txt = first_chunk.decode(errors="replace")
                self.assertIn("event: snapshot", txt)
        finally:
            srv.shutdown()
            srv.server_close()


@unittest.skipUnless(os.environ.get("AGX_LIVE_TESTS") == "1", "Set AGX_LIVE_TESTS=1 to run live provider & daemon integration tests")
class TestAGX3IntegrationLive(unittest.TestCase):
    def test_live_ollama_inference_and_streaming(self):
        self.assertTrue(providers.ollama_up(), "Ollama must be running on 127.0.0.1:11434")
        avail = providers.ollama_models()
        model = "agx-coder-fast" if "agx-coder-fast" in avail else ("llama3.2" if "llama3.2" in avail else next(iter(avail)))
        out = providers.call("ollama", model, [{"role": "user", "content": "Reply with exactly OK."}], timeout=60)
        self.assertTrue(len(out.strip()) > 0)

        chunks = list(providers.call_stream("ollama", model, [{"role": "user", "content": "Count 1 2 3."}], timeout=60))
        self.assertGreaterEqual(len(chunks), 1)
        self.assertTrue(len("".join(chunks).strip()) > 0)

    def test_live_configured_cloud_inference(self):
        if providers.is_offline():
            self.skipTest("Offline mode is active")
        cloud_p = next((p for p in ("nvidia", "groq", "openrouter", "huggingface") if providers.ready(p)), None)
        if not cloud_p:
            self.skipTest("No cloud API key configured")
        m = providers.resolve(cloud_p, "small") or providers.resolve(cloud_p, "big")
        self.assertTrue(m, f"No free model resolved for {cloud_p}")
        out = providers.call(cloud_p, m, [{"role": "user", "content": "Reply with OK."}], timeout=45)
        self.assertTrue(len(out.strip()) > 0)

    def test_live_desktop_browser_and_dashboard_auth(self):
        snap = hud.snapshot()
        self.assertIsInstance(snap, dict)
        self.assertIn("voice", snap)
        st = browser.status()
        self.assertIn("available", st)
        try:
            with urllib.request.urlopen("http://127.0.0.1:8765/api/hud", timeout=2) as r:
                hud_j = json.loads(r.read().decode())
                self.assertIn("voice", hud_j)
        except Exception as e:
            self.fail(f"Live dashboard /api/hud unreachable: {e}")


if __name__ == "__main__":
    unittest.main()
