"""Voice in a real browser, with SYNTHETIC audio only: Chromium's fake microphone plays a WAV file
(tests/fixtures/voice_weather.wav, speech made by Kokoro, "What is the weather like today?") with a
short room-noise lead-in and a silent tail. This checks the mic flow end to end (permission, capture,
speech detection, upload, speech to text, the text landing in the composer) and its recovery from a
refused or missing mic. It is NOT a test with a real microphone, and says nothing about real rooms,
accents or hardware.

Needs Playwright, Chromium, and an interpreter with faster-whisper for the dashboard (the production
virtualenv is used read-only if it has one) plus the installed Whisper model; otherwise skipped."""
import json
import os
import random
import struct
import subprocess
import sys
import time
import unittest
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from webharness import NO_BROWSER, DashboardCase

FIXTURE = os.path.join(HERE, "fixtures", "voice_weather.wav")
MODELS = os.environ.get("AGX_MODELS_DIR") or os.path.expanduser("~/.local/share/agx/models")


def _python_with_whisper():
    for py in (sys.executable, os.path.expanduser("~/agent-team/.venv/bin/python")):
        if os.path.exists(py) and subprocess.run([py, "-c", "import faster_whisper"], capture_output=True).returncode == 0:
            return py
    return None


PY = _python_with_whisper()
HAVE_MODEL = os.path.isdir(os.path.join(MODELS, "whisper"))


def padded(src, dst, lead=0.8, tail=2.0):
    """The phrase with room noise before it and silence after it (what a mic hears around speech)."""
    with wave.open(src) as w:
        rate, frames = w.getframerate(), w.readframes(w.getnframes())
    rnd = random.Random(7)
    noise = b"".join(struct.pack("<h", rnd.randint(-60, 60)) for _ in range(int(rate * lead)))
    with wave.open(dst, "wb") as o:
        o.setnchannels(1), o.setsampwidth(2), o.setframerate(rate)
        o.writeframes(noise + frames + b"\0\0" * int(rate * tail))
    return rate, len(frames) // 2 / rate, lead


@unittest.skipIf(NO_BROWSER or not PY or not HAVE_MODEL or not os.path.exists(FIXTURE),
                 "needs Playwright, Chromium, faster-whisper and the installed Whisper model")
class WebVoice(DashboardCase):
    DASHBOARD_PYTHON = PY
    DASHBOARD_ENV = {"AGX_MODELS_DIR": MODELS}

    @classmethod
    def prepare(cls, state_dir):
        wav = os.path.join(state_dir, "..", "mic.wav")
        cls.rate, cls.speech_s, cls.lead_s = padded(FIXTURE, wav)
        cls.BROWSER_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                            f"--use-file-for-fake-audio-capture={os.path.abspath(wav)}%noloop"]

    def mic_page(self):
        pg = self.page(still=True, permissions=["microphone"])
        self.opened(pg)
        pg.wait_for_selector("#cmic:not([hidden])")
        return pg

    @staticmethod
    def said(text):
        return " ".join("".join(c for c in text.lower() if c.isalnum() or c == " ").split())

    def test_a_spoken_phrase_from_the_fake_mic_arrives_as_text_in_the_composer(self):
        pg = self.mic_page()
        t0 = time.time()
        pg.click("#cmic")
        pg.wait_for_function("document.querySelector('#cmic').getAttribute('aria-pressed') === 'true'", timeout=5000)   # it shows it is listening
        pg.wait_for_function("document.querySelector('#wsq').value.trim().length > 0", timeout=30000)
        took = time.time() - t0
        self.assertEqual(self.said(pg.input_value("#wsq")), "what is the weather like today")
        self.assertEqual(pg.get_attribute("#cmic", "aria-pressed"), "false", "listening ends by itself after the speech")
        self.assertFalse(pg.evaluate("!!VOICE.captureStop"), "no capture is left running")
        speech_end = self.lead_s + self.speech_s
        print(f"\n  [synthetic mic] click to text in composer: {took:.2f} s; the phrase ended {speech_end:.2f} s in, "
              f"so about {took - speech_end:.2f} s after it ended (includes the end-of-speech wait)")

    def test_a_refused_mic_says_so_and_a_second_try_works(self):
        pg = self.page(still=True, permissions=["microphone"])
        pg.add_init_script("""window.__realGUM = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
          navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));""")
        self.opened(pg)
        pg.wait_for_selector("#cmic:not([hidden])")
        pg.click("#cmic")
        pg.wait_for_function("document.querySelector('#toast').textContent.includes('Could not start the mic')")
        self.assertEqual(pg.get_attribute("#cmic", "aria-pressed"), "false", "the button is not stuck on")
        self.assertFalse(pg.evaluate("!!VOICE.captureStop"))
        pg.evaluate("() => { navigator.mediaDevices.getUserMedia = window.__realGUM; }")        # the user allows it
        pg.click("#cmic")
        pg.wait_for_function("document.querySelector('#wsq').value.trim().length > 0", timeout=30000)
        self.assertEqual(self.said(pg.input_value("#wsq")), "what is the weather like today")

    def test_no_microphone_at_all_says_so(self):
        pg = self.page(still=True, permissions=["microphone"])
        pg.add_init_script("""navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('Requested device not found', 'NotFoundError'));""")
        self.opened(pg)
        pg.click("#cmic")
        pg.wait_for_function("document.querySelector('#toast').textContent.includes('Could not start the mic')")
        self.assertEqual(pg.get_attribute("#cmic", "aria-pressed"), "false")

    def test_clicking_the_mic_again_ends_the_capture(self):
        pg = self.mic_page()
        pg.click("#cmic")
        pg.wait_for_function("!!VOICE.captureStop")
        pg.click("#cmic")                                     # end now, do not wait for silence
        pg.wait_for_function("!VOICE.captureStop && document.querySelector('#cmic').getAttribute('aria-pressed') === 'false'", timeout=15000)
        self.assertFalse(pg.evaluate("!!(VOICE.stream && VOICE.stream.active)"), "the mic is released, not kept open")

    def test_several_turns_in_a_row_each_release_the_mic(self):
        pg = self.mic_page()
        for turn in range(5):
            pg.evaluate("document.querySelector('#wsq').value = ''")
            pg.click("#cmic")
            pg.wait_for_function("!!VOICE.captureStop", timeout=8000)
            pg.click("#cmic")
            pg.wait_for_function("!VOICE.captureStop && document.querySelector('#cmic').getAttribute('aria-pressed') === 'false'", timeout=15000)
            self.assertFalse(pg.evaluate("!!(VOICE.stream && VOICE.stream.active)"), f"turn {turn + 1} left the mic open")


if __name__ == "__main__":
    unittest.main()
