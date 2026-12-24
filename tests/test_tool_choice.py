"""Outside tools (MCP) in a chat: only the ones a message is about are offered, find_tools gets the rest, and a slow or
broken server never holds a chat up."""
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agent
import mcpclient


def table(n=40):
    def one(srv, tool, desc):
        k = f"mcp__{srv}__{tool}"
        return k, ({"type": "function", "function": {"name": k, "description": f"[{srv}] {desc}", "parameters": {"type": "object"}}},
                   srv, tool, False)
    rows = [one("kit", f"widget_{i}", "Polishes one widget") for i in range(n)]
    rows += [one("kit", "nmap_scan", "Scan the ports of a host"), one("mail", "send_letter", "Post a letter by pigeon")]
    return dict(rows)


class Pick(unittest.TestCase):
    def test_small_talk_gets_none_and_a_named_job_gets_its_tool_first(self):
        t = table()
        self.assertEqual(mcpclient.pick(t, "hi, how are you?"), {})
        self.assertEqual(mcpclient.pick(t, "please fix the bug in my code"), {})
        self.assertEqual(list(mcpclient.pick(t, "scan it with nmap"))[0], "mcp__kit__nmap_scan")
        self.assertLessEqual(len(mcpclient.pick(t, "polish a widget")), 12)


class Loop(unittest.TestCase):
    def turns(self, *turns, question="hello there", tools=None):
        sent, left = [], list(turns)

        def fake(prov, model, messages, schemas, idle=60):
            sent.append([s["function"]["name"] for s in schemas])
            turn = left.pop(0) if left else "done"
            if isinstance(turn, str):
                yield "delta", turn
            else:
                yield "calls", [{"id": "c", "name": turn[0], "arguments": json.dumps(turn[1])}]
        with mock.patch.object(agent, "tool_models", return_value=[("fake", "m")]), \
                mock.patch.object(agent, "_stream_tools", fake), \
                mock.patch.object(agent.providers, "note_latency"), \
                mock.patch.object(mcpclient, "schemas_soon", return_value=table() if tools is None else tools):
            events = list(agent.run([{"role": "user", "content": question}], approve=lambda k, a: False))
        return sent, events

    def test_hundreds_of_tools_do_not_ride_along(self):
        sent, _ = self.turns("hi")
        self.assertFalse([n for n in sent[0] if n.startswith("mcp__")])
        self.assertIn("find_tools", sent[0])

    def test_find_tools_makes_a_tool_callable_on_the_next_step(self):
        sent, events = self.turns(("find_tools", {"query": "letter pigeon"}), "ok")
        self.assertNotIn("mcp__mail__send_letter", sent[0])
        self.assertIn("mcp__mail__send_letter", sent[1])
        self.assertIn("1 found", [v for k, v in events if k == "tool_done"][0]["summary"])

    def test_a_few_tools_are_simply_all_there(self):
        sent, _ = self.turns("hi", tools=dict(list(table().items())[-3:]))
        self.assertIn("mcp__mail__send_letter", sent[0])
        self.assertNotIn("find_tools", sent[0])


class Slow(unittest.TestCase):
    def test_a_slow_server_does_not_hold_up_a_chat_and_a_broken_one_is_not_retried_each_time(self):
        spec = {"slowpoke": {"command": "x"}}
        with mock.patch.object(mcpclient, "load", return_value=spec), \
                mock.patch.dict(mcpclient._LOADING, {"thread": None, "table": {}, "specs": None}):
            def slow():
                time.sleep(0.6)
                return table(0)
            with mock.patch.object(mcpclient, "schemas", slow):
                t0 = time.time()
                self.assertEqual(mcpclient.schemas_soon("hello", wait=0.1), {})
                self.assertLess(time.time() - t0, 0.5)
                self.assertTrue(mcpclient.schemas_soon("ask slowpoke to do it", wait=0.1))      # named: worth the wait
        starts = []

        def broken(name):
            starts.append(name)
            mcpclient._FAILED[name] = (spec[name], time.time(), "no such program")
            raise mcpclient.MCPError("no such program")
        with mock.patch.object(mcpclient, "load", return_value=spec), mock.patch.object(mcpclient, "server", broken), \
                mock.patch.dict(mcpclient._FAILED, {}, clear=True):
            for _ in range(3):
                errs = []
                self.assertEqual(mcpclient.schemas(errs), {})
                self.assertEqual(errs, ["no such program"])
        self.assertEqual(starts, ["slowpoke"])


if __name__ == "__main__":
    unittest.main()
