"""A whole call in a real browser, with a synthetic voice in Chromium's fake microphone and a stand-in for the models: it still
hears after a long silence, sends the words once, lights the answer up word by word, and stops when talked over."""
import base64
import io
import json
import math
import os
import random
import struct
import sys
import unittest
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from webharness import NO_BROWSER, DashboardCase

HERE = os.path.dirname(os.path.abspath(__file__))
SPEECH = os.path.join(HERE, "fixtures", "voice_weather.wav")
FIRST, SECOND = 13.6, 19.0                         # when the two phrases begin, seconds after the microphone opens


def tone(secs, rate=16000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i * .17))) for i in range(int(secs * rate))))
    return base64.b64encode(out.getvalue()).decode()


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class LiveCall(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        with wave.open(SPEECH) as w:
            rate, words = w.getframerate(), w.readframes(w.getnframes())
        rnd = random.Random(3)
        pcm = bytearray(b"".join(struct.pack("<h", rnd.randint(-70, 70)) for _ in range(rate * 32)))
        for at in (FIRST, SECOND):
            i = int(at * rate) * 2
            pcm[i:i + len(words)] = words
        mic = os.path.abspath(os.path.join(state_dir, "..", "call.wav"))
        with wave.open(mic, "wb") as o:
            o.setnchannels(1), o.setsampwidth(2), o.setframerate(rate)
            o.writeframes(bytes(pcm))
        cls.BROWSER_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "--autoplay-policy=no-user-gesture-required",
                            f"--use-file-for-fake-audio-capture={mic}%noloop"]

    def test_a_call_from_a_long_silence_to_being_talked_over(self):
        pg = self.page(permissions=["microphone"])
        heard, turns = [], []
        answer = "Sunny and warm today, with a light breeze from the sea in the evening."

        def action(route):
            body = json.loads(route.request.post_data or "{}")
            if body.get("action") != "ws_voice_stt":
                return route.continue_()
            if not body.get("partial"):
                heard.append(len(body["audio_b64"]))
            route.fulfill(json={"ok": True, "text": "What is the weather like today?"})

        def stream(route):
            turns.append(json.loads(route.request.post_data))
            route.fulfill(content_type="application/x-ndjson", body="\n".join(json.dumps(x) for x in (
                {"run_id": "r1"}, {"state": "THINKING"}, {"model": "test/one"}, {"delta": answer},
                {"tts_chunk": {"seq": 0, "text": answer, "audio_b64": tone(9), "mime": "audio/wav"}}, {"state": "LISTENING", "done": True})) + "\n")

        pg.route("**/action", action)
        pg.route("**/api/voice/stream", stream)
        self.opened(pg)
        pg.click("#clive")
        pg.wait_for_function("VOICE.state === 'LISTENING'", timeout=8000)
        pg.wait_for_timeout(12500)                       # longer than the old limit, after which it used to be deaf
        self.assertEqual((pg.evaluate("VOICE.state"), turns), ("LISTENING", []), "a quiet room sends nothing")

        pg.wait_for_function("VOICE.state === 'SPEAKING'", timeout=9000)
        self.assertEqual(turns[0]["text"], "What is the weather like today?")
        self.assertNotIn("audio_b64", turns[0], "written out during the pause, so not sent and recognised again")
        self.assertIn("What is the weather", pg.text_content("#lv-user"))
        pg.wait_for_function("/answered in \\d+\\.\\d s/.test($('#lv-meta').textContent)", timeout=4000)    # when the sound starts
        lit = "document.querySelectorAll('#lv-caption .on').length"
        pg.wait_for_function(f"{lit} >= 2", timeout=4000)
        self.assertLess(pg.evaluate(lit), len(answer.split()), "the words light up one after another")

        pg.wait_for_function("VOICE.state === 'SPEECH_DETECTED'", timeout=9000)      # the second phrase, over the answer
        self.assertFalse(pg.evaluate("!!VOICE.audio"), "it stops talking")
        pg.wait_for_function("WS.log.length === 4", timeout=8000)
        self.assertEqual(len(turns), 2)
        self.assertGreater(heard[-1] * .75 / 32000, 1.5, "the beginning of the interruption is kept")
        pg.click('#livevoice [data-do="liveVoice"]')
        pg.wait_for_selector("#livevoice", state="hidden")
        self.assertFalse(pg.evaluate("!!(VOICE.stream && VOICE.stream.active)"), "the microphone is closed")

    def test_how_long_a_pause_ends_the_turn(self):
        pg = self.page(still=True)
        self.opened(pg)
        wait = pg.evaluate("['What time is it?', 'I want to go to the.', 'First, open the file,', 'tell me more', '', 'So I was thinking...'].map(_turnWait)")
        self.assertEqual(wait, [520, 1400, 1400, 800, 900, 1400])

    def test_voices_have_names(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.route("**/action", lambda r: r.fulfill(json={"ok": True, "kokoro_ready": True, "offline": False, "voice_config": {}, "voices": {
            "kokoro": ["af_heart", "bf_emma"], "edge-tts": ["en-IN-NeerjaNeural"]}}))
        pg.evaluate("_lvPopulateControls()")
        pg.wait_for_function("document.querySelectorAll('#lv-voice option').length > 2")
        names = pg.evaluate("[...document.querySelectorAll('#lv-voice option')].map(o => o.textContent)")
        self.assertFalse([n for n in names if "_" in n or "Neural" in n], names)


if __name__ == "__main__":
    unittest.main()
