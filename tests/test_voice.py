"""Tests for AGX voice assistant (voice.py, workspace voice actions, and new model patterns)."""
import base64
import io
import json
import os
import re
import struct
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import providers
import voice
import workspace


class _FakeResp:
    def __init__(self, data: bytes):
        self._data = data

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class VoiceUnitTests(unittest.TestCase):
    def test_clean_for_speech(self):
        raw = "# Heading\nCheck [this link](https://example.com) and `code`.\n```python\nprint(1)\n```\n**Done!**"
        cleaned = voice.clean_for_speech(raw)
        self.assertNotIn("```", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertIn("this link", cleaned)
        self.assertIn("code", cleaned)
        self.assertIn("I put the code on screen.", cleaned)
        self.assertIn("Done!", cleaned)

    def test_pcm_rms(self):
        silence = struct.pack("<4h", 0, 0, 0, 0)
        loud = struct.pack("<4h", 1000, -1000, 1000, -1000)
        self.assertEqual(voice.pcm_rms(b""), 0.0)
        self.assertEqual(voice.pcm_rms(silence), 0.0)
        self.assertAlmostEqual(voice.pcm_rms(loud), 1000.0)

    def test_status_shape(self):
        st = voice.status()
        for k in ("recorder", "player", "stt", "groq_ready", "tts", "edge_voice"):
            self.assertIn(k, st)

    def test_transcribe_multipart(self):
        captured = {}

        def fake_urlopen(req, timeout=30):
            captured["url"] = req.full_url
            captured["auth"] = req.get_header("Authorization")
            captured["body"] = req.data
            return _FakeResp(json.dumps({"text": "hello agx"}).encode())

        with patch.object(providers, "key_for", return_value="gsk_test_123"), \
             patch.object(voice, "_has_faster_whisper", return_value=False), \
             patch("urllib.request.urlopen", side_effect=fake_urlopen):
            out = voice.transcribe(b"RIFFdemo", filename="clip.wav", content_type="audio/wav")

        self.assertEqual(out, "hello agx")
        self.assertEqual(captured["url"], voice.GROQ_STT_URL)
        self.assertEqual(captured["auth"], "Bearer gsk_test_123")
        self.assertIn(b"whisper-large-v3", captured["body"])
        self.assertIn(b"RIFFdemo", captured["body"])

    def test_synthesize_fallback_chain(self):
        with patch.object(voice, "_kokoro_ready", return_value=False), \
             patch.object(voice, "_piper_ready", return_value=False), \
             patch.object(voice, "_tts_edge_bytes", side_effect=RuntimeError("no edge")), \
             patch.object(voice, "_tts_groq_bytes", side_effect=RuntimeError("terms")), \
             patch.object(voice, "_tts_espeak_bytes", return_value=(b"WAV", "audio/wav", "wav")):
            data, mime, ext = voice.synthesize("hello world")
        self.assertEqual((data, mime, ext), (b"WAV", "audio/wav", "wav"))

    def test_workspace_voice_actions(self):
        with patch.object(voice, "transcribe", return_value="test speech"):
            res = workspace.voice_stt({"audio_b64": base64.b64encode(b"abc").decode(), "mime": "audio/webm"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "test speech")

        with patch.object(voice, "synthesize", return_value=(b"MP3", "audio/mpeg", "mp3")):
            res = workspace.voice_tts({"text": "hi there"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["mime"], "audio/mpeg")
        self.assertEqual(base64.b64decode(res["audio_b64"]), b"MP3")

    def test_new_fast_model_patterns(self):
        nv_big = providers.PROVIDERS["nvidia"]["tiers"]["big"]
        nv_small = providers.PROVIDERS["nvidia"]["tiers"]["small"]
        or_big = providers.PROVIDERS["openrouter"]["tiers"]["big"]
        hf_big = providers.PROVIDERS["huggingface"]["tiers"]["big"]

        self.assertTrue(any(re.search(p, "mistralai/mistral-large-4-1t-a52b", re.I) for p in nv_big))
        self.assertTrue(any(re.search(p, "nvidia/nemotron-3.5-bolt-e4b", re.I) for p in nv_small))
        self.assertTrue(any(re.search(p, "nvidia/nemotron-3.5-super-vl:free", re.I) for p in or_big))
        self.assertTrue(any(re.search(p, "Qwen/Qwen4-35B-A3B", re.I) for p in hf_big))

    def test_silence_wav_and_stt_hallucination_filter(self):
        import wave
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            wf.writeframes(b"\x00\x00" * 4000)
        self.assertEqual(voice.transcribe(buf.getvalue(), filename="s.wav", content_type="audio/wav"), "")
        self.assertEqual(voice._clean_stt_text("..."), "")
        self.assertEqual(voice._clean_stt_text("Thanks for watching."), "")
        self.assertEqual(voice._clean_stt_text("Check GPU status."), "Check GPU status.")

    def test_whisper_large_v3_primary_and_turbo_fallback(self):
        calls = []

        def fake_stt(url, key, mod, audio_bytes, filename, ctype, lang="", prompt=""):
            calls.append((mod, lang, bool(prompt)))
            if mod == "whisper-large-v3":
                raise RuntimeError("STT HTTP 503: busy")
            return "fallback recognized text"

        with patch.object(providers, "key_for", side_effect=lambda p: "gsk_test" if p == "groq" else ""), \
             patch.object(voice, "_has_faster_whisper", return_value=False), \
             patch.object(voice, "_multipart_audio_stt", side_effect=fake_stt):
            out = voice.transcribe(b"RIFFdemo", filename="clip.wav", content_type="audio/wav")
        self.assertEqual(out, "fallback recognized text")
        self.assertEqual(calls[0][0], "whisper-large-v3")
        self.assertEqual(calls[1][0], "whisper-large-v3-turbo")
        self.assertEqual(calls[0][1], "en")
        self.assertTrue(calls[0][2])


class PlainWords(unittest.TestCase):
    """What somebody hears or reads when they talk to AGX: one answer, and errors in plain words."""

    def test_the_words_before_a_tool_are_not_said_twice(self):
        for events, want in (
                ([("model", "groq/m"), ("delta", "I'll set that up."), ("tool", {"name": "remind"}), ("tool_done", {}),
                  ("delta", "I'll remind you "), ("delta", "at seven.")], "I'll remind you at seven."),
                ([("model", "groq/m"), ("delta", "Setting it to 40."), ("tool", {"name": "computer"}), ("tool_done", {})], "Setting it to 40.")):
            with patch.object(voice, "stream_fast", lambda *a, _e=events, **kw: iter(_e)):
                self.assertEqual(voice.ask_fast([], "x")[0], want)

    def test_a_refused_recording_is_explained(self):
        import urllib.error
        for code, said in ((400, "could not be read"), (401, "Models & keys"), (429, "used up for the moment"), (503, "HTTP 503")):
            err = urllib.error.HTTPError("https://x", code, "no", {}, io.BytesIO(b'{"error":{"message":"could not process file"}}'))
            with patch("urllib.request.urlopen", side_effect=err), self.assertRaises(RuntimeError) as e:
                voice._multipart_audio_stt("https://x", "k", "whisper", b"RIFF", "a.wav", "audio/wav")
            self.assertIn(said, str(e.exception))
            self.assertNotIn("{", str(e.exception).split("HTTP 503")[0])


if __name__ == "__main__":
    unittest.main()


