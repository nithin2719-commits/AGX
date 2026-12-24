"""A spoken turn on the server: what needs no model, what the model is told, two models racing when the first is slow, and
speech sent the moment it is ready. No network, no speech engine."""
import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agent
import mcpclient
import providers
import voice
import workspace
from agx_env.interfaces.voice_runtime import match_fast_path


class Instant(unittest.TestCase):
    def is_(self, said, intent):
        got = match_fast_path(said)
        self.assertEqual(got and got["intent"], intent, said)
        return got

    def test_the_plain_ones_in_the_words_people_use(self):
        for said in ("What time is it?", "Hey AGX, what's the time right now?", "Wait, stop. What time is it?"):
            self.assertIn(time.strftime("%p"), self.is_(said, "time")["reply"])
        self.is_("What’s today’s date?", "date")
        for said in ("Stop.", "Stop talking.", "Okay, never mind."):
            self.is_(said, "barge_in")
        self.is_("That's all, thanks.", "end")
        self.assertEqual(self.is_("Set the volume to 40%.", "computer")["args"], {"action": "volume", "value": 40})
        self.assertEqual(self.is_("Turn it up, please.", "computer")["args"], {"action": "volume", "step": 10})
        self.assertEqual(self.is_("Pause the music", "computer")["args"], {"action": "pause"})
        self.assertEqual(self.is_("Turn it up by 20", "computer")["args"], {"action": "volume", "step": 20})
        self.assertEqual(self.is_("Reduce the sound to 0", "computer")["args"], {"action": "volume", "value": 0})
        for said, what in (("What is the battery level?", "battery"), ("How much battery do I have left?", "battery"), ("How much storage is left?", "disk"),
                           ("How hot is my laptop?", "cpu"), ("Am I online?", "wifi"), ("what's my RAM usage", "memory")):
            self.assertEqual(self.is_(said, "facts")["args"], {"what": what})

    def test_anything_more_goes_to_the_model(self):
        for said in ("What time is it in Tokyo?", "Stop the server", "Play some jazz", "why is the volume so low?", "volume 140",
                     "Next, tell me about cats", "how much battery does a phone need", "how much space is there on the moon", "okay", "", "lock the door in my game"):
            self.is_(said, None)

    def test_louder_starts_from_the_present_volume_and_a_refusal_is_no_success(self):
        with mock.patch.object(workspace, "voice_facts", return_value={"volume": {"pct": 95}, "brightness": 50}), \
                mock.patch.object(agent, "computer", return_value={"ok": True}) as did:
            self.assertEqual(workspace._voice_control({"action": "volume", "step": 10}, "auto"), {"n": 100})
            self.assertEqual(did.call_args[0][0], {"action": "volume", "value": 100})
        with mock.patch.object(agent, "computer", return_value={"error": "not allowed"}):
            self.assertIsNone(workspace._voice_control({"action": "lock"}, "ask"))


    def test_a_reading_is_a_sentence_and_a_missing_one_is_left_to_the_model(self):
        said = workspace._facts_answer
        self.assertEqual(said("battery", Told.FACTS), "The battery is at 81 percent, running on battery.")
        self.assertEqual(said("memory", Told.FACTS), "8 of 32 gigabytes of memory are in use.")
        self.assertEqual(said("wifi", Told.FACTS), "Wi-Fi is off or not connected.")
        self.assertIsNone(said("battery", {"battery": None}))
        self.assertIsNone(said("wifi", None))


class Told(unittest.TestCase):
    FACTS = {"battery": {"pct": 81, "status": "Discharging"}, "cpu": 7, "temp": 51, "mem": {"used": 8e9, "total": 32e9},
             "disk": {"free": 300e9}, "wifi": None, "volume": {"pct": 30, "muted": False}, "brightness": 60, "media": None}

    def test_the_page_of_instructions_is_short_and_has_this_computers_readings(self):
        with mock.patch.object(agent, "memory", return_value=[{"text": "likes short answers"}]):
            said = workspace.voice_brief({}, self.FACTS, text="how is my computer doing")
        self.assertLess(len(said), 2600)
        for part in ("battery 81 percent, discharging", "25 percent of 32 GB", "Wi-Fi off", "volume 30 percent", "likes short answers"):
            self.assertIn(part, said)

    def test_a_question_takes_along_only_the_readings_it_is_about(self):
        facts = dict(self.FACTS, wifi={"ssid": "Smiths upstairs", "signal": 71}, media={"title": "Blue Train", "artist": "Coltrane"})
        with tempfile.TemporaryDirectory() as d, mock.patch.object(workspace, "WEATHER_FILE", os.path.join(d, "w.json")):
            with open(workspace.WEATHER_FILE, "w") as f:
                json.dump({"at": time.time(), "place": "Springfield", "desc": "Clear", "temp": 21, "low": 15, "high": 24}, f)
            line = lambda text: workspace._facts_line(facts, text)
            self.assertEqual(line("why is the sky blue"), "")
            self.assertEqual(line("tell me a joke about a drummer"), "")
            self.assertEqual(line("will the battery last for a two hour flight"), "This computer now: battery 81 percent, discharging.")
            self.assertEqual(line("why is my internet slow today"),
                             "This computer now: processor 7 percent at 51 degrees; memory 25 percent of 32 GB used; Wi-Fi connected, signal 71 percent.")
            self.assertIn("Springfield", line("do I need an umbrella"))
            self.assertIn("Blue Train by Coltrane", line("who made this song"))
            whole = line("how is my laptop doing")
            for word in ("Smiths", "Springfield", "Blue Train"):       # where you are and what you hear stay here
                self.assertNotIn(word, whole)

    def test_only_the_tools_a_question_may_need(self):
        few = workspace.voice_tools("why is the sky blue")
        self.assertEqual(few[:5], workspace.VOICE_TOOLS)
        self.assertNotIn("run_command", few)
        self.assertIn("browser", workspace.voice_tools("open youtube for me"))
        self.assertIn("run_command", workspace.voice_tools("run the tests"))
        self.assertNotIn("run_command", workspace.voice_tools("run the tests", agent.PLAN_TOOLS), "plan mode changes nothing")


class Race(unittest.TestCase):
    """_quickest: a second model is asked only when the first stays silent."""
    def run_(self, delays, after=.15):
        asked = []

        def fake(prov, model, messages, tools, **kw):
            asked.append(prov)
            wait, err = delays[prov]
            time.sleep(wait)
            if err:
                raise err
            for w in (prov, "!"):
                yield "delta", w
        with mock.patch.object(agent, "_stream_tools", fake), mock.patch.object(providers, "cool"):
            try:
                out = list(agent._quickest([("a", "1"), ("b", "2")], [], [], after))
            except providers.ProviderError as e:
                out = str(e)
        return out, asked

    def test_a_quick_first_model_is_the_only_one_asked(self):
        self.assertEqual(self.run_({"a": (0, None), "b": (0, None)}), ([("who", ("a", "1")), ("delta", "a"), ("delta", "!")], ["a"]))

    def test_the_second_answers_when_the_first_hangs(self):
        t0 = time.monotonic()
        out, asked = self.run_({"a": (1.5, None), "b": (0, None)})
        self.assertEqual((out[0], asked), (("who", ("b", "2")), ["a", "b"]))
        self.assertLess(time.monotonic() - t0, 1)
        self.assertEqual("".join(v for k, v in out if k == "delta"), "b!", "never two answers mixed")

    def test_one_failing_leaves_the_other_and_both_failing_is_an_error(self):
        out, _ = self.run_({"a": (.3, providers.ProviderError("down")), "b": (.4, None)})
        self.assertEqual(out[0], ("who", ("b", "2")))
        self.assertEqual(self.run_({"a": (0, providers.ProviderError("down")), "b": (0, None)})[0], "down")      # the caller goes on to b
        self.assertEqual(self.run_({"a": (.3, providers.ProviderError("x")), "b": (.4, providers.ProviderError("y"))})[0], "y")


class Servers(unittest.TestCase):
    def test_a_tool_server_that_is_down_costs_one_message_a_wait_not_every_message(self):
        def slow(*a, **k):
            time.sleep(1.2)
            return {}
        with mock.patch.object(mcpclient, "load", return_value={"gone": {"command": "x"}}), mock.patch.object(mcpclient, "schemas", slow), \
                mock.patch.dict(mcpclient._LOADING, {"thread": None, "table": {}, "specs": None, "waited": None}):
            took = []
            for _ in range(3):
                t0 = time.monotonic()
                mcpclient.schemas_soon("hello", wait=.3)
                took.append(time.monotonic() - t0)
        self.assertGreater(took[0], .25)
        self.assertLess(max(took[1:]), .15)


class Stream(unittest.TestCase):
    def turn(self, events, text="look it up", **body):
        def fake(*a, **k):
            self.told = (a, k)
            for e in events:
                if isinstance(e, float):
                    time.sleep(e)
                else:
                    yield e
        said = lambda t, **k: (b"RIFF" + t.encode(), "audio/wav", "wav")                       # noqa: E731
        got, t0 = [], time.monotonic()
        with mock.patch.object(workspace, "_run_with_asks", fake), mock.patch.object(agent, "tool_models", return_value=[("p", "m")]), \
                mock.patch.object(voice, "synthesize", side_effect=said), mock.patch.object(voice, "_voice_offline", return_value=False), \
                mock.patch.object(workspace, "voice_facts", return_value=None):
            for e in workspace.voice_stream({"text": text, **body}):
                got.append((time.monotonic() - t0, e))
        return got

    def test_speech_is_sent_while_a_tool_is_still_working(self):
        got = self.turn([{"model": "p/m"}, {"tool": {"name": "web_search", "args": {}}}, 1.2, {"tool_done": {"name": "web_search"}},
                         {"delta": "It is sunny."}])
        chunks = [(t, e["tts_chunk"]["text"]) for t, e in got if "tts_chunk" in e]
        done = next(t for t, e in got if "tool_done" in e)
        self.assertIn(chunks[0][1], workspace.VOICE_WAIT["web_search"])
        self.assertLess(chunks[0][0], done - .5, "the words that fill the wait must be heard during it")
        self.assertEqual(chunks[-1][1], "It is sunny.")
        self.assertEqual([e["tts_chunk"]["seq"] for _, e in got if "tts_chunk" in e], [0, 1])

    def test_the_first_words_go_out_at_the_first_comma(self):
        got = self.turn([{"model": "p/m"}, {"delta": "Octopuses have three hearts, and two"}, .8, {"delta": " of them feed the gills."}])
        chunks = [(t, e["tts_chunk"]["text"]) for t, e in got if "tts_chunk" in e]
        self.assertEqual(chunks[0][1], "Octopuses have three hearts,")
        self.assertLess(chunks[0][0], .7)
        self.assertEqual(" ".join(c for _, c in chunks), "Octopuses have three hearts, and two of them feed the gills.")

    def test_voice_has_its_own_instructions_and_a_short_past(self):
        self.turn([{"model": "p/m"}, {"delta": "Yes."}], history=[{"role": "user", "content": "x" * 5000}] * 20)
        (convo, tools, *_), kw = self.told
        self.assertIn("read aloud", kw["system"])
        self.assertLessEqual(len(convo), 9)
        self.assertLessEqual(max(len(m["content"]) for m in convo), 700)
        self.assertNotIn("run_command", tools)

    def test_stop_is_not_a_question_and_goodbye_ends_the_call(self):
        got = [e for _, e in self.turn([], text="Stop.")]
        self.assertTrue(got[-1].get("empty"))
        self.assertFalse([e for e in got if "delta" in e or "tts_chunk" in e])
        got = [e for _, e in self.turn([], text="Goodbye")]
        self.assertTrue(any(e.get("end_voice") for e in got))
        self.assertTrue(any("tts_chunk" in e for e in got))


@unittest.skipUnless(importlib.util.find_spec("numpy"), "speech needs numpy")
class Card(unittest.TestCase):
    """Speech on the graphics card: only with its runtime and room for it, and the processor when it fails midway."""
    def session(self, free, offered=("CUDAExecutionProvider", "CPUExecutionProvider"), model="kokoro-v1.0.onnx", fails=False):
        class Ort:
            class SessionOptions:
                pass

            @staticmethod
            def get_available_providers():
                return list(offered)

            @staticmethod
            def InferenceSession(path, sess_options=None, providers=None):                       # noqa: N802
                names = [p if isinstance(p, str) else p[0] for p in providers]
                if fails and names[0].startswith("CUDA"):
                    raise RuntimeError("no kernel image")
                return mock.Mock(get_providers=lambda: names)
        with mock.patch.object(voice, "_onnxruntime", return_value=Ort), \
                mock.patch.object(providers, "gpu_stats", return_value={"vram_free_mb": free, "reserve_mb": 700}), \
                mock.patch.dict(voice._KOKORO_RUN, {"device": "", "cpu_only": False}), mock.patch.dict(os.environ, {"AGX_KOKORO_DEVICE": "auto"}):
            return voice._kokoro_session(model)[1]

    def test_the_card_is_used_only_when_it_can_be(self):
        self.assertEqual(self.session(6000), "cuda")
        self.assertEqual(self.session(1200), "cpu", "no room")
        self.assertEqual(self.session(6000, offered=("CPUExecutionProvider",)), "cpu", "no runtime")
        self.assertEqual(self.session(6000, model="kokoro-v1.0.int8.onnx"), "cpu", "the int8 model is for processors")
        self.assertEqual(self.session(6000, fails=True), "cpu")

    def test_a_card_that_fails_midway_leaves_the_sentence_to_the_processor(self):
        import numpy as np
        bad = mock.Mock(create=mock.Mock(side_effect=RuntimeError("out of memory")))
        good = mock.Mock(create=mock.Mock(return_value=(np.zeros(2400, dtype="float32"), 24000)))
        with mock.patch.dict(voice._KOKORO_RUN, {"device": "cuda", "cpu_only": False}), mock.patch.object(voice, "_get_kokoro", side_effect=[bad, good]), \
                mock.patch.object(voice, "_used"), mock.patch.object(voice, "unload_tts_model"):
            data, mime, _ = voice._tts_kokoro_bytes("hello")
            self.assertTrue(voice._KOKORO_RUN["cpu_only"])
        self.assertEqual((data[:4], mime), (b"RIFF", "audio/wav"))

    def test_a_runtime_that_cannot_load_falls_back_to_the_ordinary_one(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "onnxruntime"))
            with open(os.path.join(d, "onnxruntime", "__init__.py"), "w") as f:
                f.write("raise ImportError('built for another Python')\n")
            plain, before = mock.Mock(), list(sys.path)
            kept = {k: sys.modules.pop(k) for k in [k for k in sys.modules if k.split(".")[0] == "onnxruntime"]}
            real = __import__

            def fake(name, *a, **k):
                if name == "onnxruntime" and d not in sys.path:
                    return plain
                return real(name, *a, **k)
            try:
                with mock.patch.object(voice, "gpu_runtime_dir", return_value=d), mock.patch.object(providers, "gpu_stats", return_value={"vram_free_mb": 1}), \
                        mock.patch.dict(os.environ, {"AGX_KOKORO_DEVICE": "auto"}), mock.patch("builtins.__import__", fake):
                    self.assertIs(voice._onnxruntime(), plain)
            finally:
                sys.modules.update(kept)
            self.assertEqual(sys.path, before)

    def test_the_models_are_put_away_after_a_while_of_silence(self):
        gone = []
        with mock.patch.object(voice, "VOICE_IDLE_S", .2), mock.patch.object(voice, "unload_models", side_effect=lambda: gone.append(time.monotonic())), \
                mock.patch.dict(voice._USED, {"at": 0.0, "watch": None}):
            t0 = time.monotonic()
            voice._used()
            time.sleep(.12)
            voice._used()                        # spoken again: the wait starts over
            while not gone and time.monotonic() - t0 < 3:
                time.sleep(.02)
        self.assertGreater(gone[0] - t0, .3)


class Words(unittest.TestCase):
    def test_signs_are_said_as_words(self):
        for raw, said in (("It's 21 °C, ~5–10 km/h winds, up 50%.", "It's 21 degrees Celsius, about 5 to 10 kilometres an hour winds, up 50 percent."),
                          ("From 1990-2005", "From 1990-2005"), ("384\u202f400 km", "384,400 km"), ("e.g. 3 × 4", "for example, 3 times 4")):
            self.assertEqual(voice.clean_for_speech(raw), said)

    def test_the_old_default_speech_model_moves_on_and_a_choice_stays(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(providers, "STATE", d):
            path = voice._voice_cfg_path()
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"tts_model": "kokoro-v1.0.int8", "voice": "af_bella"}, f)
            cfg = voice.voice_config()
            self.assertEqual((cfg["tts_model"], cfg["voice"]), (voice.DEFAULT_KOKORO_MODEL, "af_bella"))
            voice.set_voice_config({"tts_model": "kokoro-v1.0.int8"})
            self.assertEqual(voice.voice_config()["tts_model"], "kokoro-v1.0.int8")


if __name__ == "__main__":
    unittest.main()
