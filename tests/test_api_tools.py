"""Other programs bring their own tools to /v1/chat/completions: a model that can use them is asked, its calls go back to
the caller, and AGX runs none of them."""
import http.server
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent
import api
import providers

WEATHER = {"type": "function", "function": {"name": "get_weather", "description": "Weather now", "parameters": {
    "type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}
ASK = [{"role": "user", "content": "How is the weather in Chennai?"}]


def call_in_pieces(name="get_weather", args='{"city": "Chennai"}', cid="abc"):
    """The way providers stream a call: its name first, then the arguments bit by bit."""
    first = {"index": 0, "id": cid, "type": "function", "function": {"name": name, "arguments": ""}}
    return [{"tool_calls": [first]}] + [{"tool_calls": [{"index": 0, "function": {"arguments": args[i:i + 6]}}]}
                                        for i in range(0, len(args), 6)]


class Provider:
    """Two models on one local address: what each says is scripted, and what it was asked is kept."""

    def __init__(self, **script):
        self.asked, me = [], self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                me.asked.append(body)
                says = script[body["model"]]
                if isinstance(says, int):
                    self.send_response(says)
                    self.end_headers()
                    self.wfile.write(b'{"error": "busy"}')
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for delta in says:
                    self.wfile.write(f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta}]})}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class OwnTools(unittest.TestCase):
    def use(self, **script):
        p = Provider(**script)
        self.addCleanup(p.server.server_close)
        self.addCleanup(p.server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        table = {"fake": dict(providers.PROVIDERS["groq"], url=p.url, label="Fake")}
        for x in (mock.patch.object(providers, "STATE", tmp.name), mock.patch.dict(providers.PROVIDERS, table),
                  mock.patch.object(providers, "key_for", lambda prov: "k"), mock.patch.object(providers, "ready", lambda prov: prov == "fake"),
                  mock.patch.object(providers, "is_offline", lambda: False), mock.patch.object(agent, "local_tool_models", lambda *a: []),
                  mock.patch.object(agent, "tool_models", lambda quick=False: [("fake", m) for m in script])):
            x.start()
            self.addCleanup(x.stop)
        providers.reset_circuit_breakers()
        return p

    def test_a_call_comes_back_to_the_caller(self):
        p = self.use(one=[{"content": "Let me look."}] + call_in_pieces())
        got = api.completion({"messages": ASK, "tools": [WEATHER], "temperature": 0})
        choice = got["choices"][0]
        self.assertEqual(choice["finish_reason"], "tool_calls")
        self.assertEqual(choice["message"]["content"], "Let me look.")
        call, = choice["message"]["tool_calls"]
        self.assertEqual((call["id"], call["function"]["name"], json.loads(call["function"]["arguments"])),
                         ("abc", "get_weather", {"city": "Chennai"}))
        sent, = p.asked
        self.assertEqual(([t["function"]["name"] for t in sent["tools"]], sent["tool_choice"], sent["temperature"]),
                         (["get_weather"], "auto", 0))

    def test_streamed_the_way_clients_read_it(self):
        self.use(one=call_in_pieces(cid=""))
        events = [json.loads(e[6:]) for e in api.stream({"messages": ASK, "tools": [WEATHER], "stream_options": {"include_usage": True}})
                  if not e.startswith("data: [DONE]")]
        deltas = [e["choices"][0] for e in events if e["choices"]]
        self.assertEqual(deltas[0]["delta"]["role"], "assistant")
        call, = deltas[1]["delta"]["tool_calls"]
        self.assertEqual((call["index"], call["function"]["name"]), (0, "get_weather"))
        self.assertTrue(call["id"].startswith("call_"))              # the provider sent none, and a client needs one
        self.assertEqual(deltas[-1]["finish_reason"], "tool_calls")
        self.assertGreater(events[-1]["usage"]["total_tokens"], 0)

    def test_the_result_goes_to_the_model_and_its_answer_comes_back(self):
        p = self.use(one=[{"content": "31 degrees "}, {"content": "and clear."}])
        call = {"id": "abc", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Chennai"}'}}
        got = api.completion({"tools": [WEATHER], "messages": ASK + [
            {"role": "assistant", "content": None, "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "abc", "content": [{"type": "text", "text": "31 C, clear"}]}]})
        self.assertEqual(got["choices"][0]["message"], {"role": "assistant", "content": "31 degrees and clear."})
        self.assertEqual(got["choices"][0]["finish_reason"], "stop")
        self.assertEqual(p.asked[0]["messages"][-2:], [{"role": "assistant", "content": None, "tool_calls": [call]},
                                                       {"role": "tool", "tool_call_id": "abc", "content": "31 C, clear"}])

    def test_a_busy_model_is_followed_by_the_next(self):
        self.use(one=503, two=call_in_pieces())
        got = api.completion({"messages": ASK, "tools": [WEATHER]})
        self.assertEqual((got["model"], got["choices"][0]["finish_reason"]), ("fake/two", "tool_calls"))

    def test_when_none_answers_it_says_so(self):
        self.use(one=503)
        with self.assertRaises(api.ApiError) as e:
            api.completion({"messages": ASK, "tools": [WEATHER]})
        self.assertEqual(e.exception.code, 503)
        self.assertIn("no model that can use tools", str(e.exception))

    def test_a_call_written_as_text_is_a_call(self):
        self.use(one=[{"content": 'On it. <tool_call>{"name": "get_weather", '}, {"content": '"arguments": {"city": "Chennai"}}</tool_call>'}])
        choice = api.completion({"messages": ASK, "tools": [WEATHER]})["choices"][0]
        self.assertEqual(choice["message"]["content"], "On it.")
        self.assertEqual(json.loads(choice["message"]["tool_calls"][0]["function"]["arguments"]), {"city": "Chennai"})

    def test_one_function_can_be_asked_for(self):
        p = self.use(one=call_in_pieces())
        want = {"type": "function", "function": {"name": "get_weather"}}
        api.completion({"messages": ASK, "tools": [WEATHER], "tool_choice": want})
        api.completion({"messages": ASK, "tools": [WEATHER], "tool_choice": "required"})
        self.assertEqual([a["tool_choice"] for a in p.asked], [want, "required"])

    def test_what_cannot_work_is_refused_before_a_model_is_asked(self):
        for bad in ({"tools": [{"type": "function"}]}, {"tools": "all"}, {"tools": [WEATHER] * 129}, {"tools": [WEATHER], "tool_choice": "maybe"},
                    {"tools": [WEATHER], "tool_choice": {"type": "function", "function": {"name": "other"}}}):
            with self.assertRaises(api.ApiError) as e:
                api.completion({"messages": ASK, **bad})
            self.assertEqual(e.exception.code, 400, bad)

    def test_without_tools_the_calls_are_told_in_words(self):
        call = {"id": "abc", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Chennai"}'}}
        msgs, _ = api.clean(ASK + [{"role": "assistant", "content": "", "tool_calls": [call]},
                                   {"role": "tool", "tool_call_id": "abc", "content": "31 C"},
                                   {"role": "tool", "tool_call_id": "of a call that was cut off", "content": "x"}])
        self.assertEqual([(m["role"], m["content"]) for m in msgs[1:]], [
            ("user", "How is the weather in Chennai?"), ("assistant", '(I called get_weather with {"city": "Chennai"})'),
            ("user", "(What get_weather returned)\n31 C")])

    def test_a_long_task_keeps_calls_and_results_together(self):
        chat = list(ASK)
        for i in range(300):
            chat += [{"role": "assistant", "tool_calls": [{"id": f"c{i}", "function": {"name": "get_weather", "arguments": "{}"}}]},
                     {"role": "tool", "tool_call_id": f"c{i}", "content": "ok"}]
        chat.append({"role": "user", "content": "and now?"})
        msgs, _ = api.clean(chat, tools=True)
        made = {c["id"] for m in msgs for c in m.get("tool_calls") or []}
        self.assertTrue(all(m["tool_call_id"] in made for m in msgs if m["role"] == "tool"))
        self.assertGreater(len(msgs), 300)


if __name__ == "__main__":
    unittest.main()
