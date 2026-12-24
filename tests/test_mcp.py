"""Tests for mcpclient.py, outside tool servers: the config, a real stdio
server (a small fake one written below) answering initialize, tools/list
(two pages) and tools/call, approvals, and how the tools reach the assistant
(all of them normally, read-only ones in plan mode, none where a fixed tool
list leaves them out)."""
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import mcpclient as M
from test_coding_agent import FakeModel

SERVER = textwrap.dedent('''
    import json, sys
    TOOLS = [
        {"name": "echo", "description": "Say it back", "inputSchema": {"type": "object",
         "properties": {"text": {"type": "string"}}, "required": ["text"]}, "annotations": {"readOnlyHint": True}},
        {"name": "write note", "description": "Save a note", "inputSchema": {"type": "object",
         "properties": {"note": {"type": "string"}}}},
        {"name": "fail", "description": "Always fails"},
    ]
    print("a log line that is not JSON", flush=True)
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        m, p = msg["method"], msg.get("params") or {}
        if m == "initialize":
            res = {"protocolVersion": p["protocolVersion"], "capabilities": {"tools": {}},
                   "serverInfo": {"name": "fake", "version": "1"}}
        elif m == "tools/list":
            res = {"tools": TOOLS[:2], "nextCursor": "p2"} if not p.get("cursor") else {"tools": TOOLS[2:]}
        elif m == "tools/call":
            a = p.get("arguments") or {}
            if p["name"] == "echo":
                res = {"content": [{"type": "text", "text": "echo: " + a.get("text", "")}]}
            elif p["name"] == "write note":
                res = {"content": [{"type": "text", "text": "saved " + a.get("note", "")}]}
            else:
                res = {"content": [{"type": "text", "text": "it broke"}], "isError": True}
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "no"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": res}), flush=True)
''')


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.script = os.path.join(self.tmp, "server.py")
        with open(self.script, "w") as f:
            f.write(SERVER)
        mock.patch.object(M, "CONFIG", os.path.join(self.tmp, "mcp.json")).start()
        M.add("fake", sys.executable, [self.script])

    def tearDown(self):
        M.close()
        mock.patch.stopall()
        shutil.rmtree(self.tmp, ignore_errors=True)


class Config(Base):
    def test_add_list_remove(self):
        self.assertEqual(list(M.load()), ["fake"])
        self.assertEqual(oct(os.stat(M.CONFIG).st_mode & 0o777), "0o600")
        self.assertTrue(M.remove("fake"))
        self.assertFalse(M.remove("fake"))
        self.assertEqual(M.load(), {})

    def test_bad_names_and_json(self):
        with self.assertRaises(M.MCPError):
            M.add("Bad Name", "x")
        with open(M.CONFIG, "w") as f:
            f.write("{nope")
        with self.assertRaises(M.MCPError):
            M.load()

    def test_disabled_servers_are_skipped(self):
        with open(M.CONFIG) as f:
            d = json.load(f)
        d["mcpServers"]["fake"]["disabled"] = True
        with open(M.CONFIG, "w") as f:
            json.dump(d, f)
        self.assertEqual(M.load(), {})


class Protocol(Base):
    def test_tools_over_two_pages(self):
        self.assertEqual([t["name"] for t in M.server("fake").tools], ["echo", "write note", "fail"])

    def test_call_and_errors(self):
        s = M.server("fake")
        self.assertEqual(s.call("echo", {"text": "hi"})["text"], "echo: hi")
        self.assertEqual(s.call("fail", {})["error"], "it broke")

    def test_unknown_server_and_a_server_that_will_not_start(self):
        with self.assertRaises(M.MCPError):
            M.server("nope")
        M.add("broken", os.path.join(self.tmp, "does-not-exist"))
        with self.assertRaises(M.MCPError):
            M.server("broken")

    def test_one_running_server_is_reused(self):
        self.assertIs(M.server("fake"), M.server("fake"))


class AsTools(Base):
    def test_names_schemas_and_read_only(self):
        table = M.schemas()
        self.assertEqual(sorted(table), ["mcp__fake__echo", "mcp__fake__fail", "mcp__fake__write_note"])
        schema, server, tool, read_only = table["mcp__fake__write_note"]
        self.assertEqual((server, tool, read_only), ("fake", "write note", False))
        self.assertEqual(schema["function"]["parameters"]["type"], "object")
        self.assertTrue(table["mcp__fake__echo"][3])
        self.assertTrue(table["mcp__fake__fail"][0]["function"]["parameters"]["properties"] == {})

    def test_read_only_runs_without_asking(self):
        asked = []
        r = M.run("mcp__fake__echo", {"text": "x"}, approve=lambda k, a: asked.append(1) or False)
        self.assertEqual(r["text"], "echo: x")
        self.assertEqual(asked, [])

    def test_changes_are_asked_about(self):
        asked = []
        r = M.run("mcp__fake__write_note", {"note": "milk"}, approve=lambda k, a: asked.append((k, a)) or True)
        self.assertEqual(r["text"], "saved milk")
        self.assertEqual(asked[0][0], "mcp")
        self.assertEqual((asked[0][1]["server"], asked[0][1]["tool"]), ("fake", "write note"))
        self.assertIn("milk", asked[0][1]["arguments"])
        self.assertIn("did not approve", M.run("mcp__fake__write_note", {}, approve=lambda k, a: False)["error"])
        self.assertIn("nobody here", M.run("mcp__fake__write_note", {})["error"])

    def test_trusted_servers_are_not_asked(self):
        with open(M.CONFIG) as f:
            d = json.load(f)
        d["mcpServers"]["fake"]["trust"] = True
        with open(M.CONFIG, "w") as f:
            json.dump(d, f)
        self.assertEqual(M.run("mcp__fake__write_note", {"note": "a"})["text"], "saved a")

    def test_summary(self):
        self.assertEqual(agent.summary("mcp__fake__echo", {}, {"text": "abc"}), "used fake's echo · 3 characters")


class InTheLoop(Base):
    def setUp(self):
        super().setUp()
        mock.patch.object(agent, "tool_models", return_value=[("fake", "m")]).start()
        mock.patch.object(agent.providers, "note_latency").start()

    def offered(self, **kw):
        fake = FakeModel("ok")
        with mock.patch.object(agent, "_stream_tools", fake):
            list(agent.run([{"role": "user", "content": "go"}], cwd=self.tmp, **kw))
        return fake.sent[0]["tools"], fake.sent[0]["messages"][0]["content"]

    def test_offered_by_default(self):
        names, system = self.offered(approve=lambda k, a: True)
        self.assertIn("mcp__fake__write_note", names)
        self.assertIn("MCP servers", system)

    def test_plan_mode_only_read_only(self):
        names, _ = self.offered(mode="plan", approve=lambda k, a: True)
        self.assertIn("mcp__fake__echo", names)
        self.assertNotIn("mcp__fake__write_note", names)

    def test_fixed_tool_lists_leave_them_out_unless_asked(self):
        names, _ = self.offered(tools=("web_search",))
        self.assertFalse([n for n in names if n.startswith("mcp__")])
        names, _ = self.offered(tools=("web_search", "mcp"))
        self.assertIn("mcp__fake__echo", names)
        self.assertNotIn("mcp", names)

    def test_a_call_goes_through(self):
        fake = FakeModel([("mcp__fake__echo", {"text": "ping"})], "pong")
        with mock.patch.object(agent, "_stream_tools", fake):
            events = list(agent.run([{"role": "user", "content": "go"}], cwd=self.tmp))
        done = [v for k, v in events if k == "tool_done"]
        self.assertEqual(done[0]["result"]["text"], "echo: ping")


if __name__ == "__main__":
    unittest.main()
