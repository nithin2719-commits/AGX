"""A microphone that hears only silence (a synthetic silent file on Chromium's fake device): nothing is sent as a message
and nothing is made up. Same requirements as test_web_voice.py, which it borrows from."""
import os
import unittest
import wave

from test_web_voice import HAVE_MODEL, MODELS, NO_BROWSER, PY, DashboardCase


@unittest.skipIf(NO_BROWSER or not PY or not HAVE_MODEL, "needs Playwright, Chromium, faster-whisper and the Whisper model")
class WebVoiceSilence(DashboardCase):
    DASHBOARD_PYTHON = PY
    DASHBOARD_ENV = {"AGX_MODELS_DIR": MODELS}

    @classmethod
    def prepare(cls, state_dir):
        wav = os.path.abspath(os.path.join(state_dir, "..", "silence.wav"))
        with wave.open(wav, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
            w.writeframes(b"\0\0" * 16000 * 6)
        cls.BROWSER_ARGS = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                            f"--use-file-for-fake-audio-capture={wav}"]

    def test_silence_puts_nothing_in_the_composer_and_sends_nothing(self):
        pg = self.page(still=True, permissions=["microphone"])
        self.opened(pg)
        pg.wait_for_selector("#cmic:not([hidden])")
        pg.click("#cmic")
        pg.wait_for_function("!!VOICE.captureStop", timeout=8000)
        pg.wait_for_timeout(3000)
        pg.click("#cmic")
        pg.wait_for_function("!VOICE.captureStop && document.querySelector('#cmic').getAttribute('aria-pressed') === 'false'", timeout=15000)
        pg.wait_for_timeout(1500)
        self.assertEqual(pg.input_value("#wsq"), "", "silence was turned into words")
        self.assertEqual(pg.evaluate("WS.log.length"), 0, "a message was sent from silence")
        self.assertFalse(pg.evaluate("!!(VOICE.stream && VOICE.stream.active)"), "the mic is still open")


if __name__ == "__main__":
    unittest.main()
