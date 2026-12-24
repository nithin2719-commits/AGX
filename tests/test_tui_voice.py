"""Voice in the terminal (agxtui.VoiceMode) with stand-in hardware: no microphone is opened and nothing is played.
It listens, transcribes, sends the words through the chat, speaks the reply, and the sphere's level comes from the
real sound (the microphone's loudness, the playing clip's envelope)."""
import array
import io
import math
import os
import sys
import threading
import time
import unittest
import wave

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agxui
import agxtui
from agxtui import VoiceMode


def wav(loud_then_quiet=True, secs=.6, rate=16000):
    n = int(rate * secs)
    pcm = array.array("h", (int((12000 if (i < n // 2) == loud_then_quiet else 600) * math.sin(i / 8)) for i in range(n)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate), w.writeframes(pcm.tobytes())
    return buf.getvalue()


class FakeUI:
    def __init__(self, reply="It is ten o'clock."):
        self.reply, self.sent, self.busy, self.left = reply, [], False, 0
        self.stop_ev = threading.Event()
        self.voice = None

    def voice_turn(self, text):
        self.sent.append(text)
        self.voice.heard(self.reply)

    def voice_left(self):
        self.left += 1


class Hardware:
    """Says one thing, then stays quiet until told to stop; speaks by 'playing' a WAV and noting the levels."""
    def __init__(self, words=("what time is it",), recorder="pw-record", clip=None):
        self.words, self.recorder, self.clip = list(words), recorder, clip if clip is not None else wav(secs=.3)
        self.levels, self.played, self.stopped, self.fed = [], [], 0, []
        self.voice = None

    def io(self):
        return {"status": lambda: {"recorder": self.recorder}, "record": self.record, "transcribe": lambda p: open(p).read(),
                "speaker": self.speaker, "play": self.play, "stop": self.stop}

    def record(self, path, on_level=None, stop=None):
        on_level(1500)                                           # someone talking
        if self.words:
            with open(path, "w") as fh:
                fh.write(self.words.pop(0))
            return path
        while not stop():
            on_level(40)
            time.sleep(.02)
        return ""

    def speaker(self, play):
        hw = self

        class Speaker:
            def feed(self, text):
                hw.fed.append(text)

            def finish(self):
                play(hw.clip, ext="wav")
                return True

            def abort(self):
                hw.fed.append("<aborted>")
        return Speaker()

    def play(self, data, ext="wav", epoch=None):
        self.played.append(ext)
        for _ in range(12):                                     # while it plays, read what the sphere is shown
            self.levels.append((self.voice.state, self.voice.level()))
            time.sleep(.025)
        return True

    def stop(self):
        self.stopped += 1


def run_voice(hw, ui=None, until=lambda v: False, secs=4):
    ui = ui or FakeUI()
    v = VoiceMode(ui, hw.io())
    ui.voice, hw.voice = v, v
    v.start()
    end = time.time() + secs
    while time.time() < end and not until(v):
        time.sleep(.02)
    return v, ui


class Loop(unittest.TestCase):
    def test_listens_sends_what_was_said_and_speaks_the_reply(self):
        hw = Hardware()
        v, ui = run_voice(hw, until=lambda v: hw.played and v.state == "listening")
        v.leave()
        v.thread.join(3)
        self.assertEqual(ui.sent, ["what time is it"])
        self.assertEqual(hw.fed, ["It is ten o'clock."])
        self.assertEqual(hw.played, ["wav"])
        self.assertEqual(v.you, "what time is it")
        self.assertIn("ten o'clock", v.said)
        self.assertEqual(ui.left, 1)
        self.assertFalse(v.active)

    def test_while_speaking_the_level_follows_the_clip_loud_then_quiet(self):
        hw = Hardware()
        v, _ = run_voice(hw, until=lambda v: len(hw.levels) >= 12)
        v.leave()
        speaking = [lv for st, lv in hw.levels if st == "speaking"]
        self.assertEqual(len(speaking), 12)
        self.assertGreater(max(speaking[:4]), .8)                  # the loud half
        self.assertLess(min(speaking[-3:]), .2)                    # the quiet half

    def test_while_listening_the_level_is_the_microphone(self):
        hw = Hardware(words=())
        v, _ = run_voice(hw, until=lambda v: v.state == "listening" and v.mic < .05)
        self.assertEqual(v.level(), v.mic)
        self.assertLess(v.level(), .05)
        v._on_mic(1500)
        self.assertGreater(v.level(), .6)
        v.leave()

    def test_a_clip_that_is_not_wav_pulses_instead_of_making_up_a_level(self):
        hw = Hardware()
        v = VoiceMode(FakeUI(), hw.io())
        hw.voice = v
        v.io["play"] = lambda data, ext, epoch=None: (hw.levels.append((v.state, v.pulse, v.env)), True)[1]
        v._play(b"ID3....", ext="mp3")
        self.assertEqual(hw.levels, [("speaking", True, None)])
        self.assertIsNone(VoiceMode.envelope(b"ID3...", "mp3"))

    def test_saying_goodbye_ends_voice(self):
        hw = Hardware(words=("goodbye",))
        v, ui = run_voice(hw, until=lambda v: not v.active and ui_left(v))
        self.assertEqual(ui.sent, [])
        self.assertEqual(ui.left, 1)

    def test_muting_stops_the_recording_and_unmuting_listens_again(self):
        hw = Hardware(words=())
        v, _ = run_voice(hw, until=lambda v: v.state == "listening")
        v.toggle_mute()
        end = time.time() + 2
        while v.state != "muted" and time.time() < end:
            time.sleep(.02)
        self.assertEqual(v.state, "muted")
        self.assertEqual(v.level(), 0.0)
        v.toggle_mute()
        while v.state != "listening" and time.time() < end + 2:
            time.sleep(.02)
        self.assertEqual(v.state, "listening")
        v.leave()

    def test_no_recorder_is_a_clear_error_not_a_hang(self):
        hw = Hardware(recorder=None)
        v, ui = run_voice(hw, until=lambda v: v.state == "error")
        self.assertEqual(v.state, "error")
        self.assertIn("pw-record", v.note)

    def test_space_stops_the_voice_and_the_reply(self):
        hw = Hardware()
        ui = FakeUI()
        v = VoiceMode(ui, hw.io())
        v.speaker = hw.speaker(lambda *a, **k: None)
        ui.busy = True
        v.interrupt()
        self.assertEqual(hw.stopped, 1)
        self.assertIn("<aborted>", hw.fed)
        self.assertTrue(ui.stop_ev.is_set())

    def test_a_turn_that_was_not_understood_says_so(self):
        hw = Hardware(words=("",))
        v, ui = run_voice(hw, until=lambda v: "catch" in v.note)
        v.leave()
        self.assertEqual(ui.sent, [])
        self.assertIn("didn't catch", v.note)


def ui_left(v):
    return v.ui.left > 0


class Envelope(unittest.TestCase):
    def test_loud_then_quiet(self):
        env = VoiceMode.envelope(wav(True), "wav")
        self.assertEqual(max(env), 1.0)
        half = len(env) // 2
        self.assertGreater(min(env[1:half - 1]), .8)
        self.assertLess(max(env[half + 1:]), .1)

    def test_bad_audio_gives_none(self):
        self.assertIsNone(VoiceMode.envelope(b"not a wav", "wav"))
        self.assertIsNone(VoiceMode.envelope(b"", "wav"))


class Screen(unittest.TestCase):
    """What the voice screen draws (prompt_toolkit fragments), with the size the test gives it."""

    def tui(self, state="listening", **kw):
        t = agxtui.TUI.__new__(agxtui.TUI)
        t.big_sphere, t.voice_lvl = agxui.DustSphere(points=1500, dust=110), 0.0
        v = VoiceMode(FakeUI(), Hardware().io())
        v.state, v.active = state, True
        for k, val in kw.items():
            setattr(v, k, val)
        t.voice = v
        return t

    def text(self, frags):
        return "".join(x for _, x in frags)

    def test_a_round_sphere_in_the_middle_then_the_words_and_keys(self):
        out = self.text(self.tui().voice_fragments())
        lines = out.split("\n")
        dots = [i for i, ln in enumerate(lines) if any("\u2801" <= ch <= "\u28ff" for ch in ln)]
        self.assertGreater(len(dots), 10)
        self.assertIn("Listening", out)
        self.assertIn("esc", out)
        self.assertIn("leave voice", out)
        self.assertLess(dots[-1], [i for i, ln in enumerate(lines) if "Listening" in ln][0])   # the sphere above the words
        mid = [ln.index(next(ch for ch in ln if "\u2801" <= ch <= "\u28ff")) for ln in lines if any("\u2801" <= ch <= "\u28ff" for ch in ln)]
        self.assertTrue(20 < sum(mid) / len(mid) < 60, "centred in a 100-column window")

    def test_while_speaking_it_shows_what_you_said_and_the_reply(self):
        out = self.text(self.tui("speaking", you="what time is it", said="It is ten o'clock.").voice_fragments())
        self.assertIn("You: what time is it", out)
        self.assertIn("It is ten o'clock.", out)
        self.assertIn("Speaking", out)

    def test_an_error_says_what_to_do(self):
        out = self.text(self.tui("error", note="No microphone recorder found: install pipewire (pw-record).").voice_fragments())
        self.assertIn("install pipewire", out)
        self.assertIn("close", out)

    def test_muted_says_the_mic_is_off_and_how_to_turn_it_on(self):
        out = self.text(self.tui("muted", muted=True).voice_fragments())
        self.assertIn("Microphone off", out)
        self.assertIn("unmute", out)


if __name__ == "__main__":
    unittest.main()
