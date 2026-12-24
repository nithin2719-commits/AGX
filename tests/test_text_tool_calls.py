"""A local model that writes its tool call as plain JSON (some Ollama models do): the loop treats the reply as a call
only when the whole of it is that JSON, for a tool it was given, from a local provider. Everything else (prose around
it, unknown tools, cloud models, ordinary answers) behaves as before. The model is scripted: no network."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent

NAMES = {"write_file", "list_files"}
CALL = '{"name": "list_files", "arguments": {}}'


class Thinking(unittest.TestCase):
    def test_what_a_model_thought_is_left_out(self):
        import providers
        for said, want in (("<think>a</think>\n\nYes", "Yes"), ("A <think>x</think> B<think>y\n</think>  C", "A BC"), ("<think>never closed", "<think>never closed"),
                           ("</think> stray", "</think> stray"), ("", ""), (None, ""), ([{"text": "<think>q</think>ok"}], "ok"), ("<think><think>a</think>b", "b")):
            self.assertEqual(providers._text(said), want)

    def test_many_openings_without_an_end_cost_no_time(self):
        import time

        import providers
        t = time.process_time()
        providers._text("<think>" * 40000)                       # took minutes as a regular expression
        self.assertLess(time.process_time() - t, 1)


class Parse(unittest.TestCase):
    def test_the_shapes_models_write(self):
        want = [("write_file", {"path": "a.txt", "content": "hi"})]
        for text in ('{"name": "write_file", "arguments": {"path": "a.txt", "content": "hi"}}',
                     '```json\n{"name": "write_file", "arguments": {"path": "a.txt", "content": "hi"}}\n```',
                     '```\n{"name": "write_file", "parameters": {"path": "a.txt", "content": "hi"}}\n```',
                     '{"name": "write_file", "arguments": "{\\"path\\": \\"a.txt\\", \\"content\\": \\"hi\\"}"}',
                     '{"function": {"name": "write_file", "arguments": {"path": "a.txt", "content": "hi"}}}',
                     '[{"name": "write_file", "arguments": {"path": "a.txt", "content": "hi"}}]',
                     '<tool_call>{"name": "write_file", "arguments": {"path": "a.txt", "content": "hi"}}</tool_call>'):
            with self.subTest(text[:40]):
                self.assertEqual(agent.text_tool_calls(text, NAMES), want)

    def test_a_short_list_and_a_cap(self):
        self.assertEqual([n for n, _ in agent.text_tool_calls(
            '[{"name": "list_files", "arguments": {}}, {"name": "write_file", "arguments": {"path": "x", "content": "y"}}]', NAMES)],
            ["list_files", "write_file"])
        self.assertEqual(len(agent.text_tool_calls(json.dumps([{"name": "list_files", "arguments": {}}] * 9), NAMES)), 4)

    def test_what_is_not_a_call(self):
        for text in ('Sure! ' + CALL, CALL + ' and then I rest', '{"name": "delete_everything", "arguments": {}}',
                     '{"name": "run_command", "arguments": {"command": "ls"}}', '{"answer": 42}', '{"name": 7}', '[1, 2]',
                     '{', '', 'plain words', '```python\nprint(1)\n```'):
            with self.subTest(text[:40]):
                self.assertEqual(agent.text_tool_calls(text, NAMES), [])


class Hold(unittest.TestCase):
    def test_only_a_reply_that_starts_as_json_is_held_and_only_when_asked(self):
        self.assertEqual(agent.shown_upto('{"name": "x"', bare_json=True), (0, True))
        self.assertEqual(agent.shown_upto('  ```json\n{', bare_json=True), (2, True))
        self.assertEqual(agent.shown_upto('{"name": "x"', bare_json=False), (12, False))
        self.assertEqual(agent.shown_upto('Hello {not a call}', bare_json=True), (18, False))
        self.assertEqual(agent.shown_upto('Hello <tool_call>{}', bare_json=True), (6, True))      # the old rule is unchanged


class Loop(unittest.TestCase):
    """agent.run against a scripted model."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ran = []

    def run_loop(self, prov, turns, tools=("list_files",), max_steps=5):
        script = iter(turns)

        def fake_stream(p, model, messages, schemas, **kw):
            for piece in next(script):
                yield "delta", piece

        def fake_run_tool(name, args, *a, **k):
            self.ran.append((name, args))
            return {"files": ["a.py"]}
        with mock.patch.object(agent, "_stream_tools", fake_stream), mock.patch.object(agent, "run_tool", fake_run_tool), \
             mock.patch.object(agent.providers, "_is_local_provider", lambda p, cfg=None: p == "ollama"), \
             mock.patch.object(agent.providers, "note_latency", lambda *a: None):
            return list(agent.run([{"role": "user", "content": "go"}], tools=tools, cwd=self.tmp.name, max_steps=max_steps,
                                  approve=lambda *a: True, models=[(prov, "m")]))

    def text(self, events):
        return "".join(v for k, v in events if k == "delta")

    def test_a_local_models_written_call_is_run_and_not_shown(self):
        ev = self.run_loop("ollama", [[CALL[:20], CALL[20:]], ["All done."]])
        self.assertEqual(self.ran, [("list_files", {})])
        self.assertEqual(self.text(ev), "All done.")                      # the JSON never appeared as an answer
        self.assertIn("tool", [k for k, _ in ev])

    def test_a_fenced_call_is_run_too(self):
        ev = self.run_loop("ollama", [["```json\n", CALL, "\n```"], ["Listed."]])
        self.assertEqual(self.ran, [("list_files", {})])
        self.assertEqual(self.text(ev), "Listed.")

    def test_an_ordinary_answer_streams_as_it_comes(self):
        ev = self.run_loop("ollama", [["Hello", " there"]])
        self.assertEqual([v for k, v in ev if k == "delta"], ["Hello", " there"])
        self.assertEqual(self.ran, [])

    def test_json_that_is_not_a_call_is_shown_in_the_end(self):
        ev = self.run_loop("ollama", [['{"colour": ', '"red"}']])
        self.assertEqual(self.text(ev), '{"colour": "red"}')
        self.assertEqual(self.ran, [])

    def test_a_call_for_a_tool_it_was_not_given_is_only_text(self):
        evil = '{"name": "run_command", "arguments": {"command": "rm -rf ~"}}'
        ev = self.run_loop("ollama", [[evil]], tools=("list_files",))
        self.assertEqual(self.text(ev), evil)
        self.assertEqual(self.ran, [])                                   # never run

    def test_a_cloud_provider_is_not_second_guessed(self):
        ev = self.run_loop("groq", [[CALL]])
        self.assertEqual(self.text(ev), CALL)
        self.assertEqual(self.ran, [])

    def test_the_last_step_does_not_hold_back_the_answer(self):
        ev = self.run_loop("ollama", [[CALL]], max_steps=1)
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
