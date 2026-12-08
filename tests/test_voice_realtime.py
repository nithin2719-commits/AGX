"""AGX 3.1 comprehensive automated tests:
- Real-time voice session state machine (11 states, persistence, restart recovery, timeout)
- Adaptive VAD, DC RMS, 24k/48k->16k WAV resampling, PyAV-free WAV decode
- Incremental partial & final STT, silence/phantom filtering, strict missing-model errors
- Sentence-pipelined TTS chunking, ordered synthesis, speed control, barge-in cancellation
- Streaming /api/voice/stream NDJSON + SSE /api/os/stream HTTP endpoints & auth gating
- Voice security parity (no approval bypass via voice), GPU/VRAM governor fallback/eviction
- Offline local-only enforcement, text <-> voice shared context continuity
- Reliability invariants: SQLite WAL + integrity/backup/restore, workflow failure/approval gates
- Live CUDA Faster-Whisper + Kokoro-82M inference tests (run automatically when installed in .venv)
"""
import base64
import http.server
import io
import json
import math
import os
import shutil
import socketserver
import sqlite3
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent
import dashboard
import knowledge
import memory_os
import providers
import security
import supervisor
import voice
import workflows
import workspace


def _make_wav(samples_float, sr=16000, channels=1):
    pcm = bytearray()
    for s in samples_float:
        v = max(-32768, min(32767, int(round(s * 32767.0))))
        for _ in range(channels):
            pcm.extend(struct.pack("<h", v))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(pcm))
    return buf.getvalue()


def _speech_like_wav(sr=16000, secs=0.6, amp=0.35):
    n = int(sr * secs)
    vals = [amp * math.sin(2 * math.pi * 220.0 * i / sr) for i in range(n)]
    return _make_wav(vals, sr=sr, channels=1)


class _QuietServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class TestAGX31RealtimeVoiceAndReliability(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agx31_")
        self.orig_env_state = os.environ.get("AGX_STATE_DIR")
        os.environ["AGX_STATE_DIR"] = os.path.join(self.tmp, "state")
        self.orig_prov_state = providers.STATE
        self.orig_settings = providers.SETTINGS
        self.orig_config = providers.CONFIG
        providers.STATE = os.path.join(self.tmp, "state")
        providers.SETTINGS = os.path.join(self.tmp, "settings.json")
        providers.CONFIG = os.path.join(self.tmp, "config.env")
        os.makedirs(providers.STATE, exist_ok=True)
        voice.SESSIONS = voice.VoiceSessionManager()

    def tearDown(self):
        voice.stop_speaking()
        try:
            voice.unload_models()
        except Exception:
            pass
        if self.orig_env_state is None:
            os.environ.pop("AGX_STATE_DIR", None)
        else:
            os.environ["AGX_STATE_DIR"] = self.orig_env_state
        providers.STATE = self.orig_prov_state
        providers.SETTINGS = self.orig_settings
        providers.CONFIG = self.orig_config
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ------------------------------------------------------------ Session State Machine
    def test_01_voice_session_11_states_transitions_and_recovery(self):
        mgr = voice.VoiceSessionManager()
        s = mgr.start_session(mode="continuous", device="usb-mic")
        sid = s["session_id"]
        self.assertEqual(s["state"], "IDLE")

        for target in ("CONNECTING", "LISTENING", "SPEECH_DETECTED", "TRANSCRIBING", "THINKING", "SPEAKING"):
            s = mgr.transition(sid, target, detail=f"step:{target}")
            self.assertEqual(s["state"], target)

        with self.assertRaises(voice.VoiceSessionError):
            mgr.transition(sid, "INVALID_STATE_XYZ")

        s = mgr.interrupt(sid, detail="user spoke")
        self.assertEqual(s["state"], "INTERRUPTED")
        self.assertGreaterEqual(s["epoch"], 1)

        # Simulate backend restart: persisted non-IDLE session enters RECOVERING on boot
        restarted = voice.VoiceSessionManager()
        rec = restarted.get_session(sid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["state"], "RECOVERING")
        self.assertEqual(rec["recovered_from"], "INTERRUPTED")

        # Recover cleanly back to LISTENING
        resumed = restarted.recover_session(sid, detail="reconnected")
        self.assertEqual(resumed["state"], "LISTENING")

        # Starting a second active session enforces single-active-session invariant
        s2 = restarted.start_session(mode="wake_word")
        self.assertNotEqual(s2["session_id"], sid)
        old = restarted.get_session(sid)
        self.assertEqual(old["state"], "CLOSED")
        restarted.transition(s2["session_id"], "LISTENING", detail="active")

        # Timeout expiration closes stale active sessions cleanly
        old_ts = time.time() - 600
        with restarted._lock:
            restarted._sessions[s2["session_id"]]["updated_at"] = old_ts
        expired = restarted.expire_stale(timeout_s=60)
        self.assertIn(s2["session_id"], expired)
        self.assertEqual(restarted.get_session(s2["session_id"])["state"], "CLOSED")

    # ------------------------------------------------------------ Audio Resampling, VAD & Clean Speech
    def test_02_wav_resampling_dc_rms_vad_and_clean_for_speech(self):
        # Stereo 48kHz -> 16kHz mono float32 decode
        wav48 = _make_wav([0.25 * math.sin(2 * math.pi * 440.0 * i / 48000) for i in range(4800)], sr=48000, channels=2)
        arr = voice._decode_audio_mono_16k(wav48)
        if arr is not None:
            self.assertTrue(1500 <= len(arr) <= 1700)

        # DC-offset biased silence must still read ~0 RMS and be filtered as silent WAV
        biased = struct.pack("<800h", *([4000] * 800))
        self.assertLess(voice.pcm_rms(biased), 1.0)
        vad_res = voice.detect_vad(biased, rate=16000, threshold=250.0)
        self.assertFalse(vad_res.speaking)
        self.assertLess(vad_res.rms, 1.0)

        # Speech cleaning strips markdown, URLs, OpenAI-style citations & debug markers
        dirty = "See `config.py` and [docs](https://example.com) 【4:1†source】 [tool:read_file] | **OK**!"
        cleaned = voice.clean_for_speech(dirty)
        self.assertNotIn("http", cleaned)
        self.assertNotIn("【", cleaned)
        self.assertNotIn("[tool:", cleaned)
        self.assertIn("config.py", cleaned)
        self.assertIn("OK", cleaned)

        # Sentence splitter with incremental clause limit preserves order without dropping tail
        sents, tail = voice.split_sentences("First sentence. Second clause, and continues here", keep_remainder=True)
        self.assertEqual(sents, ["First sentence."])
        self.assertEqual(tail, "Second clause, and continues here")

    # ------------------------------------------------------------ Incremental STT & Missing Model Strictness
    def test_03_incremental_stt_offline_and_missing_model_error(self):
        wav = _speech_like_wav(sr=16000, secs=0.5, amp=0.35)
        with mock.patch.object(voice, "_has_faster_whisper", return_value=True), \
             mock.patch.object(voice, "local_whisper_path", return_value=""), \
             mock.patch.dict(os.environ, {"AGX_WHISPER_ALLOW_HUB": "0"}):
            # Explicit faster-whisper request for an uninstalled model MUST raise explicitly
            with self.assertRaises(RuntimeError):
                voice.transcribe_incremental(wav, engine="faster-whisper", model="medium.en")

        # Offline mode blocks cloud Groq STT explicitly
        voice.set_voice_config({"offline_mode": True})
        with mock.patch.object(providers, "key_for", return_value="gsk_fake"), \
             mock.patch.object(voice, "_has_faster_whisper", return_value=False):
            with self.assertRaises(RuntimeError):
                voice.transcribe_incremental(wav, engine="groq")

        # Partial vs final flags propagate from Faster-Whisper backend
        seen = []

        def fake_fw(audio_bytes, language="", filename="audio.wav", model=None, prompt="", partial=False):
            seen.append(partial)
            return "partial check" if partial else "final check."

        voice.set_voice_config({"offline_mode": False})
        with mock.patch.object(voice, "_has_faster_whisper", return_value=True), \
             mock.patch.object(voice, "_stt_faster_whisper", side_effect=fake_fw):
            r1 = voice.transcribe_incremental(wav, partial=True)
            r2 = voice.transcribe_incremental(wav, partial=False)
        self.assertEqual(seen, [True, False])
        self.assertFalse(r1["final"])
        self.assertTrue(r2["final"])
        self.assertEqual(r1["text"], "partial check")
        self.assertEqual(r2["text"], "final check.")

    # ------------------------------------------------------------ TTS Stream Ordering & Cross-Engine Voice Map
    def test_04_synthesize_stream_order_voice_mapping_and_offline_block(self):
        self.assertEqual(voice._voice_for_engine("kokoro", "en-US-AriaNeural"), voice.DEFAULT_KOKORO_VOICE)
        self.assertEqual(voice._voice_for_engine("kokoro", "af_bella"), "af_bella")
        self.assertEqual(voice._voice_for_engine("edge", "af_heart"), voice.DEFAULT_EDGE_VOICE)

        voice.set_voice_config({"offline_mode": True})
        with self.assertRaises(RuntimeError):
            voice.synthesize("hello there", engine="edge")

        voice.set_voice_config({"offline_mode": False})
        ep = voice.current_epoch()
        with mock.patch.object(voice, "synthesize", side_effect=lambda t, **kw: (t.encode("utf-8"), "audio/wav", "wav")):
            chunks = list(voice.synthesize_stream(["One.", "Two!", "Three?"], epoch=ep))
        self.assertEqual([c["seq"] for c in chunks], [0, 1, 2])
        self.assertEqual([c["text"] for c in chunks], ["One.", "Two!", "Three?"])

        # Epoch bump (barge-in) cancels remaining chunks cleanly
        def cancel_after_first(t, **kw):
            if "Two" in t:
                voice.stop_speaking()
            return t.encode("utf-8"), "audio/wav", "wav"

        with mock.patch.object(voice, "synthesize", side_effect=cancel_after_first):
            aborted_chunks = list(voice.synthesize_stream(["One.", "Two.", "Three."]))
        self.assertEqual(len(aborted_chunks), 1)

    # ------------------------------------------------------------ Voice Security Parity (Never Bypass Approvals)
    def test_05_voice_security_parity_never_bypasses_approval(self):
        # Plan mode refuses all mutations
        self.assertFalse(voice._voice_approve("run_command", {"command": "git status"}, perm_mode="plan"))
        # Dangerous commands ALWAYS blocked even with ask_fn=True
        self.assertFalse(voice._voice_approve("run_command", {"command": "rm -rf /"}, ask_fn=lambda k, a: True, perm_mode="auto"))
        # Mutating writes/code/MCP/sensitive computer require ask_fn confirmation and block if None/False
        for kind, args in [
            ("write_file", {"path": "/tmp/x", "content": "1"}),
            ("edit_file", {"path": "/tmp/x"}),
            ("make_dir", {"path": "/tmp/d"}),
            ("run_code", {"code": "print(1)"}),
            ("mcp", {"server": "fs", "tool": "write"}),
            ("computer", {"action": "poweroff"}),
        ]:
            self.assertFalse(voice._voice_approve(kind, args, ask_fn=None, perm_mode="auto"), f"{kind} bypassed")
            self.assertFalse(voice._voice_approve(kind, args, ask_fn=lambda k, a: False, perm_mode="auto"))
            self.assertTrue(voice._voice_approve(kind, args, ask_fn=lambda k, a: True, perm_mode="auto"))
        # Safe read command permitted in auto mode
        self.assertTrue(voice._voice_approve("run_command", {"command": "git status"}, perm_mode="auto"))

    # ------------------------------------------------------------ GPU/VRAM Governor Coexistence & Fallback
    def test_06_gpu_governor_eviction_and_cpu_fallback(self):
        providers.release_vram_allocation("test_comp")
        unloaded_flags = []
        providers.register_vram_allocation("voice_stt", "small.en", 650, device="cuda",
                                           unload_cb=lambda: unloaded_flags.append(True))
        allocs = providers.vram_allocations()
        self.assertIn("voice_stt", allocs["components"])

        # Simulate tight VRAM headroom (< need + reserve) with unloadable Ollama model
        with mock.patch.object(providers, "gpu_stats", return_value={
            "name": "RTX 3070 Ti", "vram_total_mb": 8192, "vram_used_mb": 7300, "vram_free_mb": 892, "reserve_mb": 768
        }), mock.patch.object(providers, "ollama_loaded", return_value=[{"name": "qwen2.5:7b", "vram_mb": 4000}]), \
             mock.patch.object(providers, "unload_ollama_model", return_value=True) as mock_unload:
            res = providers.ensure_vram_headroom(650)
        self.assertFalse(res["ok"])
        self.assertEqual(res["device_recommendation"], "cpu")
        self.assertTrue(mock_unload.called)
        providers.release_vram_allocation("voice_stt")

        # Verify _load_whisper_model falls back to CPU under VRAM pressure in 'auto', errors in explicit 'cuda'
        fake_wm = mock.MagicMock()
        with mock.patch.object(voice, "local_whisper_path", return_value=self.tmp), \
             mock.patch.object(providers, "ensure_vram_headroom", return_value={
                 "ok": False, "gpu_present": True, "device_recommendation": "cpu", "free_mb": 200, "reason": "low VRAM"
             }):
            fw_mod = mock.MagicMock()
            fw_mod.WhisperModel.return_value = fake_wm
            with mock.patch.dict(sys.modules, {"faster_whisper": fw_mod}):
                voice.set_voice_config({"device": "auto"})
                _inst, meta = voice._load_whisper_model("small.en")
                self.assertEqual(meta["device"], "cpu")
                self.assertEqual(meta["compute_type"], "int8")
                voice.unload_stt_model()

                voice.set_voice_config({"device": "cuda"})
                with self.assertRaises(RuntimeError):
                    voice._load_whisper_model("small.en")
                voice.set_voice_config({"device": "auto"})

    # ------------------------------------------------------------ Streaming Voice Turn + Barge-In + Continuity
    def test_07_workspace_voice_stream_continuity_and_interruption(self):
        fake_history = [{"role": "user", "content": "Remember code alpha."},
                        {"role": "assistant", "content": "Code alpha noted."}]
        seen_hist = []

        def fake_stream_fast(history, text, **kw):
            seen_hist.extend(history)
            yield "model", "ollama/test-fast"
            yield "delta", "Sentence one confirmed. "
            yield "delta", "Sentence two finished."

        voice.set_voice_config({"offline_mode": False, "speech_rate": 1.0})
        with mock.patch.object(agent, "tool_models", return_value=[]), \
             mock.patch.object(voice, "stream_fast", side_effect=fake_stream_fast), \
             mock.patch.object(voice, "synthesize", side_effect=lambda t, **kw: (b"RIFF" + t.encode(), "audio/wav", "wav")), \
             mock.patch.object(voice, "transcribe_incremental", return_value={
                 "text": "What was my code?", "final": True, "engine": "faster-whisper", "model": "small.en", "device": "cuda", "ms": 22.0
             }):
            events = list(workspace.voice_stream({
                "audio_b64": base64.b64encode(_speech_like_wav()).decode(),
                "mime": "audio/wav",
                "history": fake_history,
                "continuous": True,
                "tools": False,
            }))

        self.assertEqual(len(seen_hist), 2)
        self.assertTrue(any("transcript" in e for e in events))
        self.assertTrue(any("tts_chunk" in e for e in events))
        self.assertTrue(any("metrics" in e for e in events))
        self.assertTrue(any(e.get("done") for e in events))
        tts_seqs = [e["tts_chunk"]["seq"] for e in events if "tts_chunk" in e]
        self.assertEqual(tts_seqs, [0, 1])

        # Mid-stream interruption emits INTERRUPTED and clears state
        def slow_barge(history, text, **kw):
            yield "model", "groq/fast"
            yield "delta", "First sentence. "
            voice.stop_speaking()
            yield "delta", "Should not complete cleanly."

        with mock.patch.object(agent, "tool_models", return_value=[]), \
             mock.patch.object(voice, "stream_fast", side_effect=slow_barge), \
             mock.patch.object(voice, "synthesize", side_effect=lambda t, **kw: (b"RIFF", "audio/wav", "wav")):
            b_events = list(workspace.voice_stream({"text": "Interrupt test", "tools": False}))
        self.assertTrue(any(e.get("interrupted") for e in b_events))

        # Muted session ignores incoming audio cleanly
        s = workspace.voice_session({"op": "start"})["session"]
        workspace.voice_session({"op": "mute", "session_id": s["session_id"], "muted": True})
        m_res = workspace.voice_stt({"session_id": s["session_id"], "audio_b64": base64.b64encode(_speech_like_wav()).decode()})
        self.assertTrue(m_res["ok"])
        self.assertTrue(m_res.get("muted"))
        self.assertEqual(m_res["text"], "")

    # ------------------------------------------------------------ Reliability: SQLite WAL, Backup/Restore, Workflow Gates
    def test_08_memory_wal_integrity_backup_restore_and_workflow_invariants(self):
        # WAL check on memory_os & knowledge DBs
        mem = memory_os.add_memory("RTX 3070 Ti has 8GB VRAM", scope="project", subject="agx")
        self.assertTrue(mem["ok"])
        conn = sqlite3.connect(memory_os._db_path())
        try:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            conn.close()
        self.assertEqual(str(mode).lower(), "wal")

        chk = memory_os.check_integrity(repair=True)
        self.assertTrue(chk["ok"])

        bk = memory_os.backup_memory()
        self.assertTrue(bk["ok"])
        memory_os.delete_memory(mem["id"])
        self.assertEqual(len(memory_os.search_memory("RTX 3070 Ti")), 0)

        rest = memory_os.restore_memory(bk["backup_path"])
        self.assertTrue(rest["ok"])
        self.assertGreaterEqual(len(memory_os.search_memory("RTX 3070 Ti")), 1)

        # Knowledge FTS5 WAL check too
        kdb_file, _ = knowledge._db_path(root=self.tmp)
        kconn = knowledge._open(kdb_file)
        try:
            kmode = kconn.execute("PRAGMA journal_mode").fetchone()[0]
        finally:
            kconn.close()
        self.assertEqual(str(kmode).lower(), "wal")

        # Workflows: required node failure MUST mark workflow failed & block downstream node
        wf = workflows.save_workflow({
            "id": "wf_fail_test",
            "name": "Fail propagation",
            "nodes": [
                {"id": "n1", "type": "transform", "command": "boom", "depends_on": []},
                {"id": "n2", "type": "transform", "template": "after n1", "depends_on": ["n1"]},
            ],
        })

        def fail_runner(step, prompt, **kw):
            if step["id"] == "n1":
                raise RuntimeError("boom required failure")
            return {"answer": "should not run", "error": "", "steps": []}

        r = workflows.run_workflow(wf, runner=fail_runner)
        self.assertFalse(r["ok"])
        self.assertEqual(r["status"], "failed")
        self.assertIn("n1", r["failed_nodes"])
        n2_step = next((s for s in (r.get("steps") or []) if s.get("id") == "n2"), {})
        self.assertNotEqual(n2_step.get("status"), "completed")

        # Workflows: requires_approval gate blocks run until explicitly approved
        gated = workflows.save_workflow({
            "id": "wf_gate_test",
            "name": "Gated WF",
            "requires_approval": True,
            "nodes": [{"id": "g1", "type": "transform", "template": "ok"}],
        })
        blocked = workflows.run_workflow(gated)
        self.assertFalse(blocked["ok"])
        self.assertTrue(blocked.get("awaiting_approval"))
        workflows.approve_workflow(gated["id"])
        unblocked = workflows.run_workflow(gated["id"], runner=lambda step, p, **kw: {"answer": "Workflow step approved and completed.", "error": "", "steps": []})
        self.assertTrue(unblocked["ok"])

        # Supervisor cancellation aborts execution safely without deadlock
        plan = {
            "plan_id": "sup_cancel_check",
            "goal": "Cancel gracefully",
            "steps": [{"id": "s1", "title": "First", "agent": "research", "prompt": "step 1", "depends_on": []}],
        }
        security.request_cancel("sup_cancel_check", "test cancel")
        sres = supervisor.execute_plan(plan, run_id="sup_cancel_check", runner=lambda step, p, **kw: {"answer": "done"})
        self.assertFalse(sres["ok"])
        self.assertEqual(sres["status"], "cancelled")
        security.clear_cancel("sup_cancel_check")

    # ------------------------------------------------------------ Live Dashboard HTTP + /api/voice/* + SSE Endpoint Test
    def test_09_http_voice_routes_and_sse_lifecycle(self):
        srv = _QuietServer(("127.0.0.1", 0), dashboard.H)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        t.start()
        try:
            # Unauthorized POST without X-AGX-Token rejected cleanly
            req_no_tok = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/voice/stream",
                data=b'{"text":"hi"}',
                headers={"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                urllib.request.urlopen(req_no_tok, timeout=5)
            self.assertEqual(ctx_err.exception.code, 403)
            ctx_err.exception.close()

            # GET /api/voice/health and /api/voice/models
            for ep in ("/api/voice/health", "/api/voice/models"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{ep}", timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    data = json.loads(r.read().decode())
                    self.assertTrue(data["ok"])

            # POST /api/voice/stream NDJSON with mocked LLM & TTS
            with mock.patch.object(agent, "tool_models", return_value=[]), \
                 mock.patch.object(voice, "stream_fast", return_value=iter([("model", "mock/m"), ("delta", "Live HTTP OK.")])), \
                 mock.patch.object(voice, "synthesize", return_value=(b"RIFFdemo", "audio/wav", "wav")):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/voice/stream",
                    data=json.dumps({"text": "ping", "tools": False}).encode(),
                    headers={
                        "Content-Type": "application/json",
                        "X-AGX-Token": dashboard.TOKEN,
                        "Host": f"127.0.0.1:{port}",
                        "Origin": f"http://127.0.0.1:{port}",
                    },
                )
                with urllib.request.urlopen(req, timeout=10) as r:
                    lines = [json.loads(ln) for ln in r.read().decode().splitlines() if ln.strip()]
            self.assertTrue(any("tts_chunk" in x for x in lines))
            self.assertTrue(any(x.get("done") for x in lines))

            # SSE /api/os/stream connects cleanly and yields initial snapshot
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/os/stream", timeout=5) as r:
                first_chunk = r.readline().decode() + r.readline().decode()
            self.assertIn("event: snapshot", first_chunk)
        finally:
            dashboard._SHUTDOWN.set()
            srv.shutdown()
            srv.server_close()
            dashboard._SHUTDOWN.clear()
            t.join(timeout=2)

    # ------------------------------------------------------------ Live Real Inference Tests (Kokoro + Faster-Whisper CUDA)
    @unittest.skipUnless(
        voice._has_faster_whisper() and bool(voice.local_whisper_path("small.en")) and voice._kokoro_ready(),
        "Real local speech models live in .venv + ~/.local/share/agx/models",
    )
    def test_10_live_kokoro_speed_and_faster_whisper_cuda_roundtrip(self):
        voice.set_voice_config({"offline_mode": True, "stt_provider": "faster-whisper", "tts_provider": "kokoro"})
        wav_fast, c1, _ = voice.synthesize("AGX CUDA pipeline verification check.", engine="kokoro", voice="af_heart", speed=1.25)
        wav_slow, c2, _ = voice.synthesize("AGX CUDA pipeline verification check.", engine="kokoro", voice="af_heart", speed=0.85)
        self.assertEqual(c1, "audio/wav")
        self.assertEqual(c2, "audio/wav")
        self.assertGreater(len(wav_slow), len(wav_fast))

        partial = voice.transcribe_incremental(wav_slow, partial=True, engine="faster-whisper", model="small.en")
        final = voice.transcribe_incremental(wav_slow, partial=False, engine="faster-whisper", model="small.en")
        self.assertEqual(final["engine"], "faster-whisper")
        self.assertIn(final["device"], ("cuda", "cpu"))
        self.assertIn("agx", final["text"].lower())
        self.assertIn("verification", final["text"].lower())
        self.assertTrue(final["final"])
        self.assertFalse(partial["final"])

        unloaded = voice.unload_models()
        self.assertTrue(unloaded["stt_unloaded"])
        self.assertTrue(unloaded["tts_unloaded"])
        self.assertEqual(providers.vram_allocations()["components"], {})


if __name__ == "__main__":
    unittest.main()
