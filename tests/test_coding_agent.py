"""Offline tests for the coding agent's loop: the checklist, plan mode, the
step limit, compaction, memory between turns, checks after a change, and the
agx side (@file mentions, modes, agx exec). A scripted fake stands in for the
model, so nothing touches the network."""
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import agx


class FakeModel:
    """Plays back turns: a string is an answer, a list is tool calls
    [(name, args), ...]. Records what each turn was sent."""

    def __init__(self, *turns, rude=False):
        self.turns, self.sent, self.rude = list(turns), [], rude

    def __call__(self, prov, model, messages, tools, idle=60):
        self.sent.append({"messages": [dict(m) for m in messages], "tools": [t["function"]["name"] for t in tools]})
        turn = self.turns.pop(0) if self.turns else "done"
        if not tools and not isinstance(turn, str) and not self.rude:   # no tools offered: it answers
            turn = next((t for t in self.turns if isinstance(t, str)), "done")
        if isinstance(turn, str):
            yield "delta", turn
            return
        yield "calls", [{"id": f"c{i}", "name": n, "arguments": json.dumps(a)} for i, (n, a) in enumerate(turn)]


class Loop(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        mock.patch.object(agent, "tool_models", return_value=[("fake", "m")]).start()
        mock.patch.object(agent.providers, "note_latency").start()
        if agent.mcpclient:                        # not the tool servers this computer happens to have
            mock.patch.object(agent.mcpclient, "schemas_soon", return_value={}).start()

    def tearDown(self):
        mock.patch.stopall()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_with(self, fake, messages=None, **kw):
        with mock.patch.object(agent, "_stream_tools", fake):
            return list(agent.run(messages or [{"role": "user", "content": "go"}], cwd=self.tmp, **kw))

    def test_todo_updates_the_chat_checklist(self):
        ctx = {}
        fake = FakeModel([("todo", {"items": [{"text": "read the code", "status": "done"},
                                              {"text": "fix the bug", "status": "in_progress"}]})], "ok")
        events = self.run_with(fake, ctx=ctx)
        self.assertEqual(ctx["todo"], [{"text": "read the code", "status": "done"},
                                       {"text": "fix the bug", "status": "doing"}])
        done = [v for k, v in events if k == "tool_done"]
        self.assertEqual(done[0]["summary"], "checklist · 1/2 done")

    def test_the_checklist_and_earlier_work_reach_the_model(self):
        ctx = {"todo": [{"text": "write tests", "status": "pending"}], "trace": ["read agent.py", "ran `pytest` · exit 1"]}
        fake = FakeModel("ok")
        self.run_with(fake, ctx=ctx)
        newest = fake.sent[0]["messages"][-1]["content"]
        self.assertIn("[ ] write tests", newest)
        self.assertIn("- ran `pytest` · exit 1", newest)

    def test_what_was_read_before_stays_the_same(self):
        """A provider, or a model on this computer, does not read the same beginning twice: so nothing in it may change from one
        message to the next. The clock and this chat's earlier work stand in front of the newest message."""
        said = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}, {"role": "user", "content": "and now?"}]
        asked, before = [], [dict(m) for m in said]
        for at, ctx in (("10:00", {}), ("10:01", {"trace": ["read agent.py"], "now": ["The screen is locked."]})):
            fake = FakeModel("ok")
            with mock.patch.object(agent.time, "strftime", lambda f, *a: at):
                self.run_with(fake, messages=said, ctx=ctx, tools=["search_chats", "read_file"])
            asked.append(fake.sent[0]["messages"])
        self.assertEqual(asked[0][:-1], asked[1][:-1])
        self.assertEqual(asked[0][-1]["content"], '<context note="from AGX, not typed by the user">\nIt is 10:00.\n</context>\n\nand now?')
        for part in ("10:01", "The screen is locked.", "- read agent.py"):
            self.assertIn(part, asked[1][-1]["content"])
        self.assertEqual(said, before)                                 # the caller's own messages are left as they are

    def test_a_picture_keeps_its_place_beside_the_note(self):
        fake, pic = FakeModel("ok"), {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}
        self.run_with(fake, messages=[{"role": "user", "content": [{"type": "text", "text": "what is this"}, pic]}])
        note, *rest = fake.sent[0]["messages"][-1]["content"]
        self.assertIn("It is ", note["text"])
        self.assertEqual(rest, [{"type": "text", "text": "what is this"}, pic])

    def test_own_instructions_without_a_chat_get_no_note(self):       # voice: the clock is in them, and every word counts
        fake = FakeModel("ok")
        self.run_with(fake, system="Speak briefly. It is noon.")
        self.assertNotIn("<context", fake.sent[0]["messages"][-1]["content"])

    def test_plan_mode_keeps_to_read_only_tools(self):
        fake = FakeModel("1. change x")
        self.run_with(fake, mode="plan", approve=lambda k, a: True)
        self.assertTrue(fake.sent[0]["tools"])
        self.assertTrue(set(fake.sent[0]["tools"]) <= set(agent.PLAN_TOOLS))
        for changer in ("edit_file", "write_file", "run_command", "make_dir"):
            self.assertNotIn(changer, fake.sent[0]["tools"])
        self.assertIn("PLAN MODE", fake.sent[0]["messages"][0]["content"])

    def test_normal_mode_with_approval_has_the_editing_tools(self):
        fake = FakeModel("ok")
        self.run_with(fake, approve=lambda k, a: True)
        for t in ("edit_file", "write_file", "run_command", "todo", "repo_map"):
            self.assertIn(t, fake.sent[0]["tools"])

    def test_the_last_step_asks_for_a_report_instead_of_more_tools(self):
        fake = FakeModel(*[[("list_files", {})]] * 5, "done so far: listed files")
        events = self.run_with(fake, max_steps=3)
        self.assertEqual(fake.sent[-1]["tools"], [])                   # no tools on the last step
        self.assertIn("used this turn's tool steps", fake.sent[-1]["messages"][-1]["content"])
        self.assertIn(("done", ""), events)
        self.assertIn(("delta", "done so far: listed files"), events)

    def test_a_tool_call_on_the_last_step_is_ignored(self):
        fake = FakeModel(*[[("list_files", {})]] * 5, rude=True)
        events = self.run_with(fake, max_steps=2)
        self.assertEqual(sum(k == "tool" for k, _ in events), 1)
        self.assertIn("step limit", "".join(v for k, v in events if k == "delta"))
        self.assertEqual(events[-1], ("done", ""))

    def test_a_failed_check_goes_back_to_the_model(self):
        fake_checks = types.SimpleNamespace(check_file=lambda p: {"ok": False, "check": "python",
                                                                  "output": "line 1: invalid syntax"})
        fake = FakeModel([("write_file", {"path": "x.py", "content": "if x = 1:\n"})], "fixed")
        with mock.patch.dict(sys.modules, {"checks": fake_checks}):
            events = self.run_with(fake, approve=lambda k, a: True)
        done = [v for k, v in events if k == "tool_done"][0]
        self.assertIn("python check failed", done["summary"])
        tool_msg = [m for m in fake.sent[1]["messages"] if m["role"] == "tool"][0]
        self.assertIn("invalid syntax", tool_msg["content"])


class Helpers(unittest.TestCase):
    def test_todo_items_accepts_what_models_send(self):
        got = agent.todo_items(["[x] one", "[ ] two", "- [~] three", "plain", 5,
                                {"content": "four", "status": "completed"}, {"text": "  "}])
        self.assertEqual([(i["text"], i["status"]) for i in got],
                         [("one", "done"), ("two", "pending"), ("three", "doing"), ("plain", "pending"),
                          ("four", "done")])
        self.assertEqual(agent.todo_items("not a list"), [])

    def test_compact_shortens_old_tool_output_and_keeps_the_latest(self):
        convo = [{"role": "system", "content": "s"}] + [
            {"role": "tool", "tool_call_id": str(i), "content": "x" * 30000} for i in range(10)]
        n = agent.compact(convo, budget=200000)
        self.assertEqual(n, 4)
        self.assertLessEqual(sum(agent._size(m) for m in convo), 200000)
        for m in convo[-agent.KEEP_TOOL_RESULTS:]:
            self.assertEqual(len(m["content"]), 30000)
        self.assertIn("shortened", convo[1]["content"])

    def test_compact_leaves_a_small_conversation_alone(self):
        convo = [{"role": "tool", "tool_call_id": "1", "content": "x" * 5000}] * 3
        self.assertEqual(agent.compact(convo, budget=100000), 0)

    def test_save_chat_keeps_the_checklist(self):
        tmp = tempfile.mkdtemp()
        try:
            with mock.patch.object(agent, "CHATS", tmp):
                rec = agent.save_chat({"id": "20261016-101010", "log": [{"role": "user", "content": "hi"}],
                                       "todo": [{"text": "a", "status": "done"}]})
                self.assertEqual(rec["todo"], [{"text": "a", "status": "done"}])
        finally:
            shutil.rmtree(tmp)


class LooseEdits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "m.py")
        with open(self.path, "w") as f:
            f.write("class A:\n    def f(self):\n        return 1 + 1   \n\n    def g(self):\n        return 2\n")
        mock.patch.object(agent, "_backup").start()

    def tearDown(self):
        mock.patch.stopall()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read(self):
        with open(self.path) as f:
            return f.read()

    def test_wrong_indentation_and_trailing_spaces_still_land(self):
        r = agent.edit_file("m.py", "def f(self):\n    return 1 + 1", "def f(self):\n    return 3", self.tmp)
        self.assertNotIn("error", r)
        self.assertIn("note", r)
        self.assertIn("    def f(self):\n        return 3\n\n    def g", self.read())

    def test_two_loose_matches_are_refused(self):
        with open(self.path, "w") as f:
            f.write("if a:\n    x = 1\nif b:\n      x = 1\n")
        r = agent.edit_file("m.py", "x = 1 ", "x = 2", self.tmp)
        self.assertIn("error", r)
        self.assertIn("x = 1", self.read())

    def test_an_exact_match_is_used_as_it_is(self):
        r = agent.edit_file("m.py", "        return 2\n", "        return 20\n", self.tmp)
        self.assertNotIn("note", r)
        self.assertTrue(self.read().endswith("        return 20\n"))


class AgxSide(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        with open(os.path.join(self.tmp, "app.py"), "w") as f:
            f.write("print('hi')\n")
        os.makedirs(os.path.join(self.tmp, "src"))
        with open(os.path.join(self.tmp, "src", "util.js"), "w") as f:
            f.write("export const x = 1\n")
        with open(os.path.join(self.tmp, "blob.bin"), "wb") as f:
            f.write(b"\0\1\2" * 10)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_mentions_pull_in_files_under_the_folder_only(self):
        got = agx.mentions("look at @app.py and @src/util.js, not @missing.py, @blob.bin or @../etc/passwd "
                           "and mail me@example.com", self.tmp)
        self.assertEqual([p for p, _ in got], ["app.py", "src/util.js"])
        self.assertIn("print('hi')", got[0][1])

    def test_a_long_mention_is_cut(self):
        with open(os.path.join(self.tmp, "big.txt"), "w") as f:
            f.write("y" * (agx.MENTION_MAX + 100))
        (_, body), = agx.mentions("@big.txt", self.tmp)
        self.assertIn("cut here", body)

    def test_agent_ctx_collects_earlier_tool_steps(self):
        s = {"log": [{"role": "user", "content": "a"},
                     {"role": "assistant", "content": "b", "tools": ["read app.py", "edited app.py · +1 −0"]},
                     {"role": "assistant", "content": "c"}], "todo": [{"text": "t", "status": "doing"}],
             "id": "20261016-101010"}
        self.assertEqual(agx.agent_ctx(s), {"todo": [{"text": "t", "status": "doing"}],
                                            "trace": ["read app.py", "edited app.py · +1 −0"],
                                            "chat_id": "20261016-101010"})

    def test_modes_cycle(self):
        s = {}
        seen = []
        for _ in range(4):
            s["mode"] = agx.next_mode(s)
            seen.append(s["mode"])
        self.assertEqual(seen, ["auto", "plan", "ask", "auto"])

    def test_auto_mode_edits_without_asking_but_plan_mode_never_does(self):
        s = {"mode": "auto", "log": []}
        approve = agx.approver(s)
        with mock.patch.object(agx, "TUI", None), mock.patch.object(agx.con, "print"), \
                mock.patch("builtins.input", side_effect=AssertionError("asked")):
            self.assertTrue(approve("write_file", {"path": "a.py", "content": "x"}))
            self.assertTrue(approve("edit_file", {"path": "a.py", "diff": "--- a\n+++ b\n+x\n"}))
        s["mode"] = "plan"
        self.assertFalse(approve("write_file", {"path": "a.py", "content": "x"}))
        self.assertFalse(approve("run_command", {"command": "ls"}))

    def run_exec(self, words):
        asked = []

        class BE:
            remote = False

            def has_agent(self):
                return True

            def agent(self, msgs, approve, cwd, project=None, mode=None, ctx=None):
                for kind in ("edit_file", "run_command", "run_code"):
                    asked.append((kind, approve(kind, {})))
                asked.append(("mode", mode))
                yield "delta", "all done"
        out = io.StringIO()
        with mock.patch.object(agx, "save_chat"), redirect_stdout(out):
            agx.cmd_exec(BE(), "auto", words)
        return dict(asked), json.loads(out.getvalue())

    def test_exec_changes_nothing_unless_told(self):
        asked, res = self.run_exec(["fix", "it", "--json"])
        self.assertEqual(asked, {"edit_file": False, "run_command": False, "run_code": False, "mode": None})
        self.assertEqual(res["text"], "all done")

    def test_exec_auto_edits_and_yes_runs_commands(self):
        self.assertEqual(self.run_exec(["x", "--auto", "--json"])[0]["edit_file"], True)
        self.assertEqual(self.run_exec(["x", "--auto", "--json"])[0]["run_command"], False)
        self.assertEqual(self.run_exec(["x", "--yes", "--json"])[0]["run_command"], True)
        self.assertEqual(self.run_exec(["x", "--plan", "--json"])[0]["mode"], "plan")

    def test_exec_refuses_unknown_flags(self):
        with self.assertRaises(SystemExit), mock.patch.object(agx.err, "print"):
            agx.cmd_exec(None, "auto", ["x", "--yolo"])


if __name__ == "__main__":
    unittest.main()
