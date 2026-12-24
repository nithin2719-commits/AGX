"""Tests for Milestone 7: voice runtime intelligence, orbital HUD, CLI diagnose, and web offline guard."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

import agxui
import voice
from agx_env.interfaces.desktop_hud import DesktopHudInstanceGuard, orb_frame_geometry, safe_overlay_position
from agx_env.interfaces.voice_runtime import (
    VOICE_MAP,
    evaluate_turn_endpoint,
    is_echo_or_noise,
    is_question_query,
    match_fast_path,
    resolve_voice_for_language,
)


class TestInterfacesAndVoice(unittest.TestCase):
    def test_bilingual_voice_map_and_endpointing(self):
        self.assertIn("hi", VOICE_MAP)
        self.assertEqual(resolve_voice_for_language("hi-IN", "kokoro"), "hf_alpha")
        self.assertEqual(resolve_voice_for_language("es", "kokoro"), "ef_dora")
        self.assertEqual(resolve_voice_for_language("unknown", "kokoro"), "af_heart")

        done_eos = evaluate_turn_endpoint("Open dashboard now.", silence_ms=520.0)
        self.assertTrue(done_eos["end_of_turn"])
        mid_thought = evaluate_turn_endpoint("Check the server logs and", silence_ms=800.0)
        self.assertFalse(mid_thought["end_of_turn"])

    def test_echo_barge_in_guard_and_fast_path(self):
        self.assertTrue(is_echo_or_noise("yes", "Did you say yes?"))
        self.assertTrue(is_echo_or_noise("checking server status now", "Now checking server status now."))
        self.assertFalse(is_echo_or_noise("stop and cancel the build", "Here is the summary of yesterday."))

        self.assertTrue(is_question_query("is wifi enabled?"))
        fp_time = match_fast_path("what time is it")
        self.assertTrue(fp_time and fp_time["bypass_llm"])
        self.assertIsNone(match_fast_path("why is cpu high?"))

    def test_desktop_hud_orb_and_headless_cli(self):
        geom = orb_frame_geometry("speaking", tick=1.0)
        self.assertEqual(geom["state"], "speaking")
        self.assertEqual(geom["color"], "#34d399")
        cx, cy = safe_overlay_position(99999, 99999, 340, 170)
        self.assertLessEqual(cx, 1920)
        self.assertLessEqual(cy, 1080)

        guard = DesktopHudInstanceGuard(name="AGXTestHudLock")
        self.assertTrue(guard.acquire())
        guard.release()

        env = dict(os.environ, AGX_STATE_DIR=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "state"))
        p = subprocess.run(
            [sys.executable, "scripts/agx_hud_win.py", "--once"],
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        payload = json.loads(p.stdout)
        self.assertTrue(payload["ok"])
        self.assertIn("orb", payload)

    def test_voice_speak_system_fallback_on_tts_miss(self):
        with mock.patch.object(voice, "synthesize", side_effect=RuntimeError("no local tts")), \
             mock.patch("agx_env.platforms.audio.speak_system_fallback", return_value=(True, "espeak")) as spk:
            voice.speak("hello world", engine="auto")
            spk.assert_called_once_with("hello world")

    def test_cli_version_and_diagnose(self):
        repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        env = dict(os.environ, AGX_STATE_DIR=os.path.join(repo, "state"))
        pv = subprocess.run([sys.executable, "src/agx.py", "--version"], cwd=repo, capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(pv.returncode, 0)
        import agx_env
        self.assertIn(agx_env.VERSION, pv.stdout)

        pd = subprocess.run([sys.executable, "src/agx.py", "diagnose"], cwd=repo, capture_output=True, text=True, env=env, timeout=15)
        self.assertEqual(pd.returncode, 0, pd.stderr)
        diag = json.loads(pd.stdout)
        self.assertEqual(diag["version"], agx_env.VERSION)
        self.assertIn("platform", diag)
        self.assertIn("sandbox", diag)

    def test_voice_stream_fast_path_wiring(self):
        evs_time = list(voice.stream_fast([], "what time is it", use_tools=False))
        self.assertEqual(evs_time[0], ("model", "local/fast_path"))
        self.assertEqual(evs_time[1][0], "delta")

        with mock.patch.object(voice, "stop_speaking") as stp:
            evs_stop = list(voice.stream_fast([], "stop speaking", use_tools=False))
            self.assertEqual(evs_stop[0], ("model", "local/fast_path"))
            self.assertGreaterEqual(stp.call_count, 1)


if __name__ == "__main__":
    unittest.main()
