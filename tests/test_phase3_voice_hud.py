"""Offline tests for Phase 3 integrations: Pipecat-style duplex voice pipeline,
StreamingSpeaker with barge-in, wake-word + DC-blocked VAD, agent-backed ask_fast,
Hyprland UNIX socket IPC, CircuitBreaker, and JARVIS HUD telemetry.
"""
import base64
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import hud
import voice
import workspace


class TestHudCircuitAndState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.orig_file = hud.STATE_FILE
        self.orig_json = hud.STATE_JSON_FILE
        hud.STATE_FILE = os.path.join(self.tmp, "agx_state")
        hud.STATE_JSON_FILE = hud.STATE_FILE + ".json"

    def tearDown(self):
        hud.STATE_FILE = self.orig_file
        hud.STATE_JSON_FILE = self.orig_json
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_circuit_breaker_lifecycle(self):
        now = [100.0]
        cb = hud.CircuitBreaker("ollama", failure_threshold=2, recovery_timeout=30.0, clock=lambda: now[0])
        self.assertEqual(cb.state, hud.CircuitState.CLOSED)
        cb.record_failure()
        self.assertEqual(cb.state, hud.CircuitState.CLOSED)
        cb.record_failure()
        self.assertEqual(cb.state, hud.CircuitState.OPEN)
        with self.assertRaises(hud.CircuitOpenError):
            cb.allow()
        now[0] = 135.0
        self.assertEqual(cb.state, hud.CircuitState.HALF_OPEN)
        cb.allow()
        cb.record_success()
        self.assertEqual(cb.state, hud.CircuitState.CLOSED)

    def test_voice_state_and_snapshot(self):
        hud.set_voice_state("listening", detail="mic active", level=0.75)
        st = hud.get_voice_state()
        self.assertEqual(st["state"], "listening")
        self.assertEqual(st["level"], 0.75)
        self.assertTrue(os.path.isfile(hud.STATE_FILE))
        hud.record_trace("voice_turn", ok=True, ms=42.5, detail="groq/llama")
        snap = workspace.ACTIONS["ws_hud_state"]({})
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["voice"]["state"], "listening")
        self.assertTrue(snap["traces"])

    def test_hypr_unix_socket_ipc_and_aliases(self):
        sock_dir = os.path.join(self.tmp, "hypr", "sig123")
        os.makedirs(sock_dir, exist_ok=True)
        sock_path = os.path.join(sock_dir, ".socket.sock")
        seen = []

        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(sock_path)
        srv.listen(4)

        def accept_loop():
            for _ in range(2):
                conn, _ = srv.accept()
                cmd = conn.recv(1024).decode()
                seen.append(cmd)
                if cmd == "j/clients":
                    conn.sendall(json.dumps([
                        {"address": "0xabc1", "class": "google-chrome", "title": "Gmail", "focusHistoryID": 1},
                        {"address": "0xabc2", "class": "kitty", "title": "zsh", "focusHistoryID": 0},
                    ]).encode())
                else:
                    conn.sendall(b"ok")
                conn.close()

        t = threading.Thread(target=accept_loop, daemon=True)
        t.start()
        try:
            with mock.patch.dict(os.environ, {"HYPRLAND_INSTANCE_SIGNATURE": "sig123", "XDG_RUNTIME_DIR": self.tmp}):
                clients = hud.hypr_query("clients")
                win = hud.find_window("my browser window", windows=clients)
                ok = hud.hypr_dispatch("focuswindow", f"address:{win['address']}")
        finally:
            srv.close()
        t.join(timeout=2)
        self.assertEqual(win["address"], "0xabc1")
        self.assertTrue(ok)
        self.assertEqual(seen, ["j/clients", "dispatch focuswindow address:0xabc1"])


class TestPipecatVoicePipeline(unittest.TestCase):
    def test_dc_offset_removed_from_pcm_rms_and_vad(self):
        dc_noise = struct.pack("<8h", *([6400] * 8))
        self.assertEqual(voice.pcm_rms(dc_noise), 0.0)
        self.assertFalse(voice.detect_vad(dc_noise).speaking)

        speech = struct.pack("<8h", *([6400 + 900, 6400 - 900] * 4))
        self.assertAlmostEqual(voice.pcm_rms(speech), 900.0)
        self.assertTrue(voice.detect_vad(speech).speaking)

    def test_wake_word_matching(self):
        self.assertEqual(voice.match_wake_word("Hey AGX, open chrome"), ("hey agx", "open chrome"))
        self.assertEqual(voice.match_wake_word("Computer check status"), ("computer", "check status"))
        self.assertEqual(voice.match_wake_word("plain regular question"), ("", "plain regular question"))

    def test_streaming_speaker_fifo_and_barge_in(self):
        spoken = []
        played = []

        def fake_synth(text):
            spoken.append(text)
            return text.encode(), "audio/wav", "wav"

        def fake_play(data, ext="wav", epoch=None):
            played.append(data.decode())
            return True

        sp = voice.StreamingSpeaker(synth_fn=fake_synth, play_fn=fake_play)
        sp.feed("First sentence. Second ")
        sp.feed("sentence! Third")
        ok = sp.finish()
        self.assertTrue(ok)
        self.assertEqual(spoken, ["First sentence.", "Second sentence!", "Third"])
        self.assertEqual(played, spoken)

        # Barge-in epoch cancellation drops future playback
        ep = voice.current_epoch()
        res = workspace.ACTIONS["ws_voice_barge"]({})
        self.assertTrue(res["ok"])
        self.assertGreater(voice.current_epoch(), ep)
        self.assertFalse(voice.play_audio(b"abc", epoch=ep))

    def test_voice_pipeline_frames(self):
        pipe = voice.VoicePipeline([
            lambda f: voice.VADFrame(speaking=True, rms=800.0) if isinstance(f, voice.AudioFrame) else f,
            lambda f: voice.TranscriptionFrame(text="hello", engine="mock") if getattr(f, "speaking", False) else None,
        ])
        out = pipe.push(voice.AudioFrame(pcm=b"\x01\x02"))
        self.assertEqual(len(out), 1)
        self.assertIsInstance(out[0], voice.TranscriptionFrame)
        self.assertEqual(out[0].text, "hello")

    def test_ask_fast_uses_agent_run_and_workspace_voice_turn(self):
        def fake_run(messages, tools=None, approve=None, max_steps=8, quick=None, **kw):
            self.assertIn("computer", tools)
            self.assertFalse(approve("run_command", {"command": "rm -rf /"}))
            self.assertTrue(approve("run_command", {"command": "git status"}))
            yield "model", "groq/llama-3.3-70b-versatile"
            yield "delta", "Battery is at 88 percent."
            yield "done", ""

        # stream_fast only uses agent.run when a tool-capable model is ready, and otherwise falls through to
        # whichever real provider is up: pin that check, or this test depends on what is running on the machine
        with mock.patch.object(agent, "run", side_effect=fake_run), \
             mock.patch.object(agent, "tool_models", return_value=[("fake", "tool-model")]), \
             mock.patch.object(voice, "synthesize", return_value=(b"WAV", "audio/wav", "wav")):
            res = workspace.ACTIONS["ws_voice_turn"]({"text": "will the battery last until tonight", "speak": True})

        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "Battery is at 88 percent.")
        self.assertEqual(res["provider"], "groq")
        self.assertEqual(base64.b64decode(res["audio_b64"]), b"WAV")

    def test_wyoming_tcp_loopback_stt_and_tts(self):
        import io
        import wave

        seen = []

        def serve(srv_sock):
            while True:
                try:
                    conn, _ = srv_sock.accept()
                except OSError:
                    break
                with conn:
                    rx = bytearray()
                    mode = None
                    while True:
                        ev = voice._wyoming_recv(conn, rx)
                        if not ev:
                            break
                        et = ev.get("type")
                        seen.append(et)
                        if et == "transcribe":
                            mode = "stt"
                        elif et == "synthesize":
                            mode = "tts"
                            # Send audio-start, audio-chunk, and audio-stop back-to-back to test framing
                            pcm = struct.pack("<4h", 100, -100, 200, -200)
                            p1 = (json.dumps({"type": "audio-start", "data": {"rate": 16000, "width": 2, "channels": 1}}) + "\n").encode()
                            p2 = (json.dumps({"type": "audio-chunk", "payload_length": len(pcm)}) + "\n").encode() + pcm
                            p3 = (json.dumps({"type": "audio-stop"}) + "\n").encode()
                            conn.sendall(p1 + p2 + p3)
                            break
                        elif et == "audio-stop" and mode == "stt":
                            conn.sendall((json.dumps({"type": "transcript", "data": {"text": "open terminal"}}) + "\n").encode())
                            break

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(4)
        port = srv.getsockname()[1]
        th = threading.Thread(target=serve, args=(srv,), daemon=True)
        th.start()
        try:
            wbuf = io.BytesIO()
            with wave.open(wbuf, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(struct.pack("<8h", *([500] * 8)))
            with mock.patch.dict(os.environ, {
                "AGX_WYOMING_STT": f"127.0.0.1:{port}",
                "AGX_WYOMING_TTS": f"tcp://127.0.0.1:{port}",
            }):
                text = voice.transcribe(wbuf.getvalue(), engine="wyoming")
                self.assertEqual(text, "open terminal")
                audio, mime, ext = voice.synthesize("hello world", engine="wyoming")
                self.assertTrue(audio.startswith(b"RIFF"))
                self.assertEqual(mime, "audio/wav")
                self.assertEqual(ext, "wav")
        finally:
            srv.close()
        self.assertIn("transcribe", seen)
        self.assertIn("synthesize", seen)

    def test_silero_openwakeword_and_hud_api(self):
        import http.server
        import urllib.request
        import dashboard

        pcm = struct.pack("<1024h", *([0] * 1024))
        with mock.patch.object(voice, "_silero_vad_prob", return_value=0.91):
            v = voice.detect_vad(pcm)
            self.assertTrue(v.speaking)
            self.assertGreater(v.prob, 0.9)
        with mock.patch.object(voice, "_silero_vad_prob", return_value=None):
            v2 = voice.detect_vad(pcm)
            self.assertFalse(v2.speaking)

        det = voice.OpenWakeWordDetector(threshold=0.5)
        with mock.patch.object(det, "available", return_value=False):
            self.assertEqual(det.predict(pcm), ("", 0.0))

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), dashboard.H)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/hud", timeout=3) as r:
                self.assertEqual(r.status, 200)
                data = json.loads(r.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertIn("voice", data)
            self.assertIn("hyprland", data)
            self.assertIn("runtimes", data)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()

