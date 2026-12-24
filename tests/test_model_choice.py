"""Which model answers, and what happens when it does not: how long a failure keeps a model out, asking a second one when
the first is silent, and what the assistant does when every model that can use tools is busy."""
import http.server
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import providers

Err, Limited = providers.ProviderError, providers.RateLimited


class Case(unittest.TestCase):
    """Its own state folder, and nothing remembered from the test before."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(providers, "STATE", tmp.name), mock.patch.dict(providers._STRIKES, clear=True),
                  mock.patch.dict(providers._LOST, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        providers.reset_circuit_breakers()
        self.addCleanup(providers.reset_circuit_breakers)

    def rested(self, prov, model):
        return round(providers.resting(prov, model) / 60)


class Refusals(Case):
    """Three reasons for "too many requests", and who has to wait for each."""

    def said(self, body, **headers):
        return providers._http_error(urllib.error.HTTPError("https://x", 429, "Too Many Requests", headers, io.BytesIO(body.encode())))

    def test_a_model_whose_own_host_is_full_rests_alone(self):
        e = self.said('{"error":{"message":"Provider returned error","code":429,"metadata":{"raw":"x:free is temporarily rate-limited '
                      'upstream"}}}', **{"Retry-After": "1"})
        self.assertNotIsInstance(e, Limited)
        self.assertEqual(providers.failed("kilo", "x:free", e), providers.BUSY_REST)
        self.assertEqual(providers.cooling("kilo"), 0)

    def test_an_hour_that_is_used_up_rests_the_provider(self):
        e = self.said('{"error":{"code":"PROMOTION_MODEL_LIMIT_REACHED"},"error_type":"rate_limit_exceeded"}')
        self.assertEqual((e.daily, providers.failed("kilo", "x:free", e)), (True, 1800))
        self.assertGreater(providers.cooling("kilo"), 1700)
        self.assertEqual(providers.short_error(e), "this hour's free requests are used up")

    def test_too_many_in_a_minute_rests_it_for_as_long_as_it_says(self):
        self.assertEqual(providers.failed("groq", "m", self.said('{"error":"slow down"}', **{"Retry-After": "42"})), 42)


class Rests(Case):
    def test_one_hiccup_costs_a_minute_and_only_repeated_failure_half_an_hour(self):
        got = [providers.rest_after("nvidia", "m", Err("HTTP 503: content safety screening is temporarily unavailable"))
               for _ in range(5)]
        self.assertEqual(got, [60, 240, 960, 1800, 1800])
        providers.note_latency("nvidia", "m", 1.0)                     # it answers again
        self.assertEqual(providers.rest_after("nvidia", "m", Err("timed out")), 60)

    def test_a_model_that_is_gone_rests_a_day_but_one_that_just_answered_an_hour_first(self):
        self.assertEqual(providers.rest_after("nvidia", "never-seen", Err("HTTP 404: no such function")), providers.DEAD_REST)
        providers.note_latency("nvidia", "good", 1.0)
        self.assertEqual(providers.rest_after("nvidia", "good", Err("HTTP 404: no such function")), 3600)
        self.assertEqual(providers.rest_after("nvidia", "good", Err("HTTP 404: no such function")), providers.DEAD_REST)

    def test_a_model_that_has_never_answered_is_asked_once_a_day(self):
        for _ in range(8):
            providers.record_usage("nvidia", "dud", ok=False)
            providers.record_usage("nvidia", "lost-races", ok=False, stopped=True)
        self.assertEqual(providers.rest_after("nvidia", "dud", Err("timed out")), providers.DEAD_REST)
        self.assertEqual(providers.rest_after("nvidia", "lost-races", Err("timed out")), 60)

    def test_what_a_failure_says_about_the_provider_the_model_or_only_the_request(self):
        providers.failed("groq", "m", Limited("rate limited: slow down", 5))
        self.assertGreater(providers.cooling("groq"), 25)
        self.assertEqual(providers.resting("groq", "m"), 0)
        providers.failed("openrouter", "m", Err("HTTP 401: bad key"))
        self.assertGreater(providers.cooling("openrouter"), 3500)
        self.assertEqual(providers.failed("nvidia", "m", Err("HTTP 413: Request too large")), 0)
        self.assertEqual((providers.cooling("nvidia"), providers.resting("nvidia", "m")), (0, 0))
        providers.failed("nvidia", "m", Err("unreachable: connection reset"))
        self.assertGreater(providers.resting("nvidia", "m"), 50)

    def http(self, body, code=429, **headers):
        return providers._http_error(urllib.error.HTTPError("http://x", code, "", headers, io.BytesIO(body.encode())))

    def test_a_daily_limit_lasts_until_it_is_lifted_and_a_short_one_a_minute(self):
        e = self.http("slow down")
        self.assertEqual((e.retry_after, e.daily), (60, False))
        self.assertEqual(self.http("slow down", **{"Retry-After": "7.5"}).retry_after, 7)
        self.assertEqual(self.http("slow down", **{"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}).retry_after, 60)
        reset = int((time.time() + 5 * 3600) * 1000)
        e = self.http(json.dumps({"error": {"message": "Rate limit exceeded: free-models-per-day. " + "x" * 400, "metadata": {
            "headers": {"X-RateLimit-Limit": "50", "X-RateLimit-Reset": str(reset)}}}}))
        self.assertTrue(e.daily)
        self.assertAlmostEqual(e.retry_after, 5 * 3600, delta=5)
        providers.failed("openrouter", "m:free", e)
        self.assertGreater(providers.cooling("openrouter"), 4 * 3600)
        self.assertEqual(providers.short_error(e), "today's free requests are used up")

    def test_a_call_agx_hung_up_on_is_not_an_error_of_the_models(self):
        with mock.patch.object(agent, "_stream_tools_raw", lambda *a, **k: iter([("delta", "a"), ("delta", "b")])):
            g = agent._stream_tools("nvidia", "m", [{"role": "user", "content": "hi"}], [])
            next(g)
            g.close()
        rec = providers.usage_summary()["by_model"]["nvidia/m"]
        self.assertEqual((rec["requests"], rec["errors"], rec["stopped"]), (1, 0, 1))


class PlainChat(Case):
    """providers.chat_stream: no tools."""

    def ask(self, models, prefer=None, patience=.15):
        """models: {provider: (seconds of silence, words or an error)}; they are picked in this order."""
        self.asked = []

        def call(prov, model, messages, temperature=.2, timeout=None):
            self.asked.append(prov)
            wait, what = models[prov]
            time.sleep(wait)
            if isinstance(what, Exception):
                raise what
            yield from what

        def pick(tier, exclude=(), fast=False):
            return next(((p, "m-" + p) for p in models if p not in exclude), (None, None))
        with mock.patch.object(providers, "call_stream", call), mock.patch.object(providers, "pick", pick), \
                mock.patch.object(providers, "patience", lambda *a: patience), mock.patch.object(providers, "ready", lambda p: True), \
                mock.patch.object(providers, "first_steps", lambda: ""):
            t0 = time.monotonic()
            out = list(providers.chat_stream([{"role": "user", "content": "hi"}], prefer=prefer))
            self.took = time.monotonic() - t0
        return out

    def text(self, out):
        return "".join(v for k, v in out if k == "delta")

    def test_a_quick_model_is_the_only_one_asked(self):
        out = self.ask({"nvidia": (0, ["he", "llo"]), "groq": (0, ["no"])})
        self.assertEqual(out, [("model", "nvidia/m-nvidia"), ("delta", "he"), ("delta", "llo"), ("done", "")])
        self.assertEqual(self.asked, ["nvidia"])

    def test_a_silent_model_gets_company_and_the_first_to_speak_answers_alone(self):
        out = self.ask({"nvidia": (1.2, ["late"]), "groq": (.05, ["he", "llo"])})
        self.assertEqual((out[0], self.text(out)), (("model", "groq/m-groq"), "hello"))
        self.assertLess(self.took, 1)

    def test_a_failure_goes_straight_to_the_next_one(self):
        out = self.ask({"nvidia": (0, Err("HTTP 503: x")), "groq": (0, ["ok"])}, patience=30)
        self.assertEqual(self.text(out), "ok")
        self.assertLess(self.took, 1)

    def test_nobody_answers(self):
        out = self.ask({"nvidia": (0, Err("HTTP 503: x")), "groq": (0, Limited("rate limited", 60)), "ovh": (0, [])})
        self.assertEqual([k for k, _ in out], ["error"])
        self.assertIn("ovh/m-ovh: empty", out[0][1])
        self.assertGreater(providers.cooling("groq"), 0)
        self.assertGreater(providers.resting("ovh", "m-ovh"), 0)

    def test_the_model_you_picked_is_waited_for_and_a_stand_in_says_so(self):
        out = self.ask({"nvidia": (.5, ["mine"]), "groq": (0, ["other"])}, prefer=("nvidia", "big"))
        self.assertEqual((self.text(out), self.asked), ("mine", ["nvidia"]))
        out = self.ask({"nvidia": (0, Limited("rate limited", 60)), "groq": (0, ["other"])}, prefer=("nvidia", "big"))
        self.assertEqual([k for k, _ in out], ["model", "note", "delta", "done"])
        self.assertEqual(dict(out)["note"], "big could not answer (rate limited right now), so another model did.")

    def test_a_model_that_keeps_losing_rests(self):
        for n, rests in ((1, False), (2, True)):
            self.ask({"nvidia": (.5, ["late"]), "groq": (0, ["ok"])})
            self.assertEqual(bool(providers.resting("nvidia", "m-nvidia")), rests, n)


class KindOfWork(Case):
    """The model follows the work, not one model for everything."""
    HAVE = [("groq", "openai/gpt-oss-120b"), ("nvidia", "nvidia/nemotron-3-ultra-550b-a55b"), ("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
            ("groq", "qwen/qwen3.8-27b"), ("ovh", "gpt-oss-120b")]

    def kind(self, *said, **kw):
        return agent.kind_of_work([{"role": "user", "content": t} for t in said], **kw)

    def test_what_a_question_is_about(self):
        for t, k in (("hi", "quick"), ("what is the capital of France", "quick"), ("lock the screen", "quick"), ("explain how TLS works", "write"),
                     ("write an email to my teacher", "write"), ("prove that sqrt 2 is irrational", "reason"), ("fix the login bug", "code"),
                     ("write a python function that sorts", "code"), ("see i need an interactive simaulation of a pendulum", "code"),
                     ("solve this ctf challenge", "cyber"), ("summarise this pdf", "work"), ("search the news for AI", "work")):
            self.assertEqual(self.kind(t), k, t)

    def test_go_on_is_about_what_came_before(self):
        self.assertEqual(self.kind("fix the bug in app.py", "go on"), "code")
        self.assertEqual(self.kind("fix the bug in app.py", "yes do it", "continue"), "code")
        self.assertEqual(self.kind("fix the bug in app.py", "what time is it"), "quick")
        self.assertEqual(self.kind("hello", mode="plan"), "work")

    def first(self, kind, tokens=0):
        return "/".join(agent.for_work(kind, self.HAVE, tokens)[0])

    def test_each_kind_has_a_model_of_its_own_in_front(self):
        self.assertEqual(self.first("quick"), "groq/qwen/qwen3.8-27b")
        self.assertEqual(self.first("reason"), "groq/openai/gpt-oss-120b")
        for kind in ("code", "cyber", "work"):
            self.assertEqual(self.first(kind), "nvidia/nvidia/nemotron-3.5-super-vl-120b-a12b", kind)
        self.assertEqual(sorted(agent.for_work("code", self.HAVE)), sorted(self.HAVE), "nobody is left out")

    def test_a_long_request_and_a_slow_model_go_to_the_back(self):
        self.assertTrue(self.first("quick", 9000).startswith("nvidia/"), "Groq's free tier refuses it")
        providers.note_latency("nvidia", self.HAVE[2][1], 40)
        self.assertEqual(self.first("code"), "nvidia/nvidia/nemotron-3-ultra-550b-a55b")

    def test_no_empty_list_of_tools_is_sent(self):
        """NVIDIA answers one with HTTP 400, which cost every answer on the last step its model."""
        for tools, there in (([], False), ([agent.TOOLS["todo"]], True)):
            with mock.patch.object(providers, "_request", side_effect=Err("stop")) as req, mock.patch.object(providers, "is_offline", lambda: False):
                with self.assertRaises(Err):
                    list(agent._stream_tools_raw("nvidia", "m", [], tools))
            self.assertEqual(("tools" in req.call_args[0][1], "tool_choice" in req.call_args[0][1]), (there, there))


class Assistant(Case):
    """agent.run: with tools."""

    def go(self, turns, models=(("nvidia", "a"), ("groq", "b")), text="Explain how this works", patience=.15, **kw):
        """turns: {model: [(seconds, what), ...]}, what being words, tool calls, an error or "think" first."""
        self.asked, left = [], {m: list(t) for m, t in turns.items()}

        def stream(prov, model, messages, tools, idle=60, **k):
            self.asked.append(model)
            self.sent = [dict(m) for m in messages]
            wait, what = left[model].pop(0) if left.get(model) else (0, Err("nothing more to say"))
            if isinstance(what, tuple):
                yield "think", ""
                what = what[1]
            time.sleep(wait)
            if isinstance(what, Exception):
                raise what
            if isinstance(what, list):
                yield "calls", [{"id": f"c{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(what)]
            elif what:
                yield "delta", what
        self.free = list(models)
        with mock.patch.object(agent, "_stream_tools", stream), mock.patch.object(agent, "mcpclient", None), \
                mock.patch.object(agent, "tool_models", lambda quick=False: [m for m in self.free
                                                                              if not providers.cooling(m[0]) and not providers.resting(*m)]), \
                mock.patch.object(providers, "patience", lambda *a: patience), mock.patch.object(agent, "HEDGE_AFTER", patience):
            return list(agent.run([{"role": "user", "content": text}], tools=("todo",), **kw))

    def text(self, out):
        return "".join(v for k, v in out if k == "delta")

    def busy(self, back=None, local=(), fits=True, plain=("a plain answer",)):
        """Every cloud model is out: next_free, the local models and the plain chat are what is left."""
        backs = list(back) if isinstance(back, (list, tuple)) else None
        self.slept, self.plain = [], []

        def chat(msgs, tier="small", **k):
            self.plain.append(msgs)
            yield "model", "ovh/plain"
            for w in plain:
                yield "delta", w
            yield "done", ""
        for p in (mock.patch.object(agent, "next_free", lambda: backs.pop(0) if backs else None if backs is not None else back),
                  mock.patch.object(agent, "local_tool_models", lambda limit_mb=None: list(local)),
                  mock.patch.object(providers, "vram_budget_ok", lambda m, **k: fits),
                  mock.patch.object(providers, "chat_stream", chat), mock.patch.object(providers, "first_steps", lambda: ""),
                  mock.patch.object(agent.time, "sleep", self.nap)):
            p.start()
            self.addCleanup(p.stop)

    real_sleep = staticmethod(time.sleep)

    def nap(self, s):
        if s >= 1:                        # a wait for a busy model, not the pretend model's silence
            self.slept.append(s)
        else:
            self.real_sleep(s)

    def test_an_ordinary_question_moves_on_from_a_silent_model_and_stays_there(self):
        t0 = time.monotonic()
        out = self.go({"a": [(1.5, "late")], "b": [(0, [("todo", {"items": ["x"]})]), (0, "done")]})
        self.assertEqual(self.text(out), "done")
        self.assertEqual([v for k, v in out if k == "model"], ["groq/b"])
        self.assertEqual(self.asked, ["a", "b", "b"], "the next step starts with the one that answered")
        self.assertLess(time.monotonic() - t0, 1.2)

    def test_a_strong_model_that_is_thinking_keeps_the_question(self):
        out = self.go({"a": [(.6, ("think", "worth the wait"))], "b": [(0, "quick and shallow")]})
        self.assertEqual((self.text(out), self.asked), ("worth the wait", ["a"]))
        out = self.go({"a": [(.6, ("think", "slow"))], "b": [(0, "quick")]}, text="hi", quick=True)
        self.assertEqual(self.text(out), "quick", "a quick question goes to the first word")

    def test_a_model_that_fails_or_says_nothing_is_passed_over(self):
        for bad in (Err("HTTP 503: x"), Limited("rate limited", 60), "", ("think", "")):
            providers._save("model-rest.json", {}), providers._save("provider-rest.json", {})
            out = self.go({"a": [(0, bad)], "b": [(0, "ok")]}, patience=30)
            self.assertEqual((self.text(out), out[-1]), ("ok", ("done", "")), bad)

    def test_a_reply_that_breaks_off_is_finished_by_the_next_model(self):
        sent = []

        def stream(prov, model, messages, tools, **k):
            sent.append([dict(m) for m in messages])
            yield "delta", "half an ans" if model == "a" else "wer"
            if model == "a":
                raise Limited("rate limited", 60)
        with mock.patch.object(agent, "_stream_tools", stream), mock.patch.object(agent, "mcpclient", None), \
                mock.patch.object(agent, "tool_models", return_value=[("nvidia", "a"), ("groq", "b")]):
            out = list(agent.run([{"role": "user", "content": "hi"}], tools=()))
        self.assertEqual((self.text(out), out[-1]), ("half an answer", ("done", "")))
        self.assertEqual(sent[1][-2], {"role": "assistant", "content": "half an ans"})
        self.assertIn("exactly where the text stopped", sent[1][-1]["content"])

    def test_a_reply_that_keeps_breaking_off_ends_with_the_reason(self):
        def stream(prov, model, messages, tools, **k):
            yield "delta", "half an ans"
            raise Limited("rate limited", 60)
        with mock.patch.object(agent, "_stream_tools", stream), mock.patch.object(agent, "mcpclient", None), \
                mock.patch.object(agent, "tool_models", return_value=[("nvidia", c) for c in "abcd"]):
            out = list(agent.run([{"role": "user", "content": "hi"}], tools=()))
        self.assertEqual((out[-1][0], sum(k == "delta" for k, _ in out)), ("error", 3))

    def test_a_model_that_is_back_soon_is_waited_for(self):
        self.busy(back=[5, None])
        real, tries = agent.time.sleep, []
        with mock.patch.object(agent.time, "sleep", lambda s: (tries.append(s), self.free.append(("groq", "b"))) if s >= 1 else real(s)):
            out = self.go({"b": [(0, "hello")]}, models=())
        self.assertEqual(out[0], ("status", "Every model is busy, trying again in 5 s"))
        self.assertEqual((self.text(out), tries), ("hello", [6]))

    def test_a_long_wait_goes_to_the_model_on_this_computer(self):
        self.busy(back=300, local=[("ollama", "coder")])
        out = self.go({"coder": [(0, "from here")]}, models=())
        self.assertEqual([k for k, _ in out], ["status", "note", "model", "delta", "done"])
        self.assertIn("a model on this computer answered", dict(out)["note"])
        self.assertEqual(self.slept, [])

    def test_then_any_model_without_tools_and_it_is_told_so(self):
        self.busy(back=300, local=[("ollama", "coder")], fits=False)
        out = self.go({"a": [(0, [("todo", {"items": ["x"]})]), (0, Err("HTTP 503: x"))]}, models=[("nvidia", "a")], plain=True)
        self.assertEqual(self.text(out), "a plain answer")
        self.assertIn("Answered without tools", dict(out)["note"])
        told = self.plain[0]
        self.assertIn("You have no tools for this reply", told[0]["content"])
        self.assertEqual({m["role"] for m in told}, {"system", "user", "assistant"})
        self.assertIn("(I used todo.)", told[2]["content"])
        self.assertIn("What the tool returned", told[3]["content"])

    def test_what_runs_unattended_gets_an_error_and_not_a_guess(self):
        self.busy(back=300)
        out = self.go({}, models=())
        self.assertEqual(out, [("error", "every model that can use tools is busy; the first is back in about 5 min")])

    def test_a_caller_that_names_its_models_gets_no_others(self):
        self.busy(back=5, local=[("ollama", "coder")])
        with mock.patch.object(agent, "_stream_tools", side_effect=Err("HTTP 503: x")):
            out = list(agent.run([{"role": "user", "content": "x"}], tools=(), models=[("nvidia", "w")], plain=True))
        self.assertEqual([k for k, _ in out], ["error"])
        self.assertEqual(self.plain, [])


class Catalogue(unittest.TestCase):
    def test_what_costs_money_makes_music_or_collects_is_not_offered(self):
        def model(name, price="0", out=("text",)):
            return {"id": name, "pricing": {"prompt": price, "completion": price}, "architecture": {"output_modalities": list(out)}}
        told = {"data": [model("a/free-one:free"), model("a/paid", "0.000001"), model("a/song", out=("text", "audio")),
                         model("a/painter", out=("text", "image")), model("a/beam-contributor"), {"id": "a/plain", "pricing": {"prompt": 0, "completion": 0}},
                         {"id": "a/no-price"}]}
        with mock.patch.object(providers, "_http", lambda *a, **k: told):
            self.assertEqual(providers._fetch_models("kilo", providers.PROVIDERS["kilo"]), ["a/free-one:free", "a/plain"])


class Lists(Case):
    """The lists of models are fetched now and then, and nobody waits for that while an older one is there."""

    def setUp(self):
        super().setUp()
        for p in (mock.patch.dict(providers._LISTS, clear=True), mock.patch.object(providers, "_fetch_models", self.fetch)):
            p.start()
            self.addCleanup(p.stop)
        self.fetches, self.answer, self.go_on = 0, ["new"], threading.Event()
        self.go_on.set()
        before = set(threading.enumerate())

        def finish():                                    # a fetch that still runs would write into the folder while it is deleted
            self.go_on.set()
            for t in set(threading.enumerate()) - before:
                t.join(5)
        self.addCleanup(finish)

    def fetch(self, prov, cfg):
        self.fetches += 1
        self.go_on.wait(5)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def old_list(self, hours):
        providers._save("models-ovh.json", {"t": time.time() - hours * 3600, "ids": ["old"]})

    def settle(self, want):
        for _ in range(100):
            if providers.models("ovh") == want:
                return True
            time.sleep(.02)

    def test_an_old_list_serves_while_the_new_one_is_fetched_once(self):
        self.old_list(1)
        self.assertEqual((providers.models("ovh"), self.fetches), (["old"], 0))
        self.old_list(7)
        self.go_on.clear()
        t0 = time.monotonic()
        self.assertEqual([providers.models("ovh") for _ in range(5)], [["old"]] * 5)
        self.assertLess(time.monotonic() - t0, .5)
        self.go_on.set()
        self.assertTrue(self.settle(["new"]))
        self.assertEqual(self.fetches, 1)

    def test_a_provider_that_is_down_is_not_asked_on_every_call(self):
        self.old_list(7)
        self.answer = Err("unreachable")
        for _ in range(5):
            self.assertEqual(providers.models("ovh"), ["old"])
            time.sleep(.02)
        self.assertEqual(self.fetches, 1)

    def test_without_a_list_everyone_waits_for_the_same_fetch_and_a_status_check_for_none(self):
        self.go_on.clear()
        with providers.dont_wait():
            self.assertEqual(providers.models("ovh"), [])
        got = []
        ts = [threading.Thread(target=lambda: got.append(providers.models("ovh"))) for _ in range(4)]
        for t in ts:
            t.start()
        time.sleep(.1)
        self.go_on.set()
        for t in ts:
            t.join(5)
        self.assertEqual(got, [["new"]] * 4)
        self.assertLessEqual(self.fetches, 2)

    def test_a_list_from_last_month_is_not_used(self):
        self.old_list(24 * 30)
        self.assertEqual(providers.models("ovh"), ["new"])

    def test_the_health_check_does_not_wait_for_any_list(self):
        import dashboard
        self.go_on.clear()
        with mock.patch.object(providers, "opencode_bin", lambda: "/bin/false"), \
                mock.patch.object(providers, "opencode_config", lambda: __file__):
            t0 = time.monotonic()
            self.assertCountEqual(dashboard._dashboard_health()["ready_providers"], ["opencode", "ovh", "kilo"])
        self.assertLess(time.monotonic() - t0, 1.5)


class Queue(Case):
    """The real HTTP reading, against a server that behaves like a busy provider."""

    def serve(self, lines):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()
                try:
                    for wait, line in lines:
                        time.sleep(wait)
                        self.wfile.write((line + "\n\n").encode())
                        self.wfile.flush()
                except OSError:
                    pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        p = mock.patch.dict(providers.PROVIDERS, {"nvidia": dict(providers.PROVIDERS["nvidia"], url=f"http://127.0.0.1:{srv.server_port}")})
        p.start()
        self.addCleanup(p.stop)

    def data(self, **delta):
        return "data: " + json.dumps({"choices": [{"delta": delta}]})

    def test_keep_alives_do_not_hold_a_place_in_the_queue_for_ever(self):
        self.serve([(.1, ": PROCESSING")] * 30)
        t0 = time.monotonic()
        with mock.patch.object(providers, "FIRST_WORD", .5), self.assertRaisesRegex(Err, "timed out"):
            list(agent._stream_tools_raw("nvidia", "m", [], [], first_token_timeout=.5))
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_thinking_is_told_once_and_counts_as_a_sign_of_life(self):
        self.serve([(0, self.data(role="assistant")), (0, self.data(reasoning_content="hm")), (.6, self.data(reasoning_content="ah")),
                    (0, self.data(content="42")), (0, "data: [DONE]")])
        with mock.patch.object(providers, "FIRST_WORD", .3):
            got = list(agent._stream_tools_raw("nvidia", "m", [], [], first_token_timeout=.3))
        self.assertEqual(got, [("think", ""), ("delta", "42")])


if __name__ == "__main__":
    unittest.main()
