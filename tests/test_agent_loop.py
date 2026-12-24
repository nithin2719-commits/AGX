"""What makes the assistant finish a job: it keeps its own words, hears you while it works, checks itself before it stops, sums up
long work, runs things in the background, and can be taken back to an earlier message. The model is a script; no network."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path[:0] = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"), os.path.dirname(os.path.abspath(__file__))]

import agent
import agx
import jobs
from test_coding_agent import FakeModel

PY = "python3" if sys.platform != "win32" else "python"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        for name in ("UNDO", "CHATS"):
            mock.patch.object(agent, name, os.path.join(self.tmp, "." + name.lower())).start()
        mock.patch.object(agent, "tool_models", return_value=[("fake", "m")]).start()
        mock.patch.object(agent.providers, "note_latency").start()
        if agent.mcpclient:
            mock.patch.object(agent.mcpclient, "schemas_soon", return_value={}).start()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(mock.patch.stopall)

    def go(self, *turns, approve=lambda k, a: True, **kw):
        self.fake = FakeModel(*turns)
        with mock.patch.object(agent, "_stream_tools", self.fake):
            out = list(agent.run([{"role": "user", "content": "go"}], cwd=self.tmp, approve=approve, **{"ctx": {}, **kw}))
        self.text = "".join(v for k, v in out if k == "delta")
        return out

    def asked(self, turn):
        return self.fake.sent[turn]["messages"][-1]["content"]

    def put(self, name, text):
        with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.tmp, name), encoding="utf-8") as f:
            return f.read()


class Finishing(Case):
    RUN = [("run_command", {"command": "echo fine"})]
    WRITE = [("write_file", {"path": "a.py", "content": "x = 1\n"})]

    def test_code_that_was_never_run_is_run_before_the_end(self):
        self.go(self.WRITE, "All done.", self.RUN, "It runs.")
        self.assertIn("a.py and ran nothing since", self.asked(2))
        self.assertEqual(self.text, "All done.\n\nIt runs.")

    def test_nothing_is_asked_when_it_was_run(self):
        self.go(self.WRITE, self.RUN, "All done.")
        self.assertEqual((len(self.fake.sent), self.text), (3, "All done."))

    def test_an_ok_is_not_shown(self):
        out = self.go(self.WRITE, "All done.", "OK.")
        self.assertEqual((self.text, out[-1]), ("All done.", ("done", "")))

    def test_it_is_asked_once_only(self):
        self.go(self.WRITE, "All done.", "I cannot run it.", "never reached")
        self.assertEqual(len(self.fake.sent), 3)

    def test_not_when_commands_were_refused_or_are_not_there(self):
        self.go(self.WRITE, [("run_command", {"command": "make it"})], "Written, not run.", approve=lambda k, a: k != "run_command")
        self.assertEqual(self.text, "Written, not run.")
        self.go([("write_file", {"path": "b.py", "content": "x = 1\n"})], "Written.", tools=("write_file",))
        self.assertEqual(self.text, "Written.")

    def test_notes_need_no_run(self):
        self.go([("write_file", {"path": "a.md", "content": "hello\n"})], "Written.")
        self.assertEqual(self.text, "Written.")

    def test_an_open_checklist_and_a_failed_command_are_brought_up(self):
        self.go([("todo", {"items": [{"text": "one", "status": "done"}, {"text": "two", "status": "pending"}]})], "Finished!", "OK")
        self.assertIn("still has: two", self.asked(2))
        self.go([("run_command", {"command": "exit 3"})], "Finished!", "OK")
        self.assertIn("ended with exit 3", self.asked(2))


class Hearing(Case):
    def test_its_own_words_stay_with_the_tool_call(self):
        def fake(prov, model, messages, tools, **k):
            sent.append([dict(m) for m in messages])
            if len(sent) == 1:
                yield "delta", "I look at the folder first."
                yield "calls", [{"id": "c", "name": "list_files", "arguments": "{}"}]
            else:
                yield "delta", "Empty."
        sent = []
        with mock.patch.object(agent, "_stream_tools", fake):
            out = list(agent.run([{"role": "user", "content": "go"}], cwd=self.tmp))
        self.assertEqual(sent[1][-2]["content"], "I look at the folder first.")
        self.assertEqual("".join(v for k, v in out if k == "delta"), "I look at the folder first.\n\nEmpty.")

    def test_what_you_type_meanwhile_reaches_the_next_step(self):
        waiting = [[], ["use tabs"], ["and add a test"]]
        out = self.go([("list_files", {})], [("list_files", {"path": "."})], "Done.", "Added.", ctx={"inbox": lambda: waiting.pop(0) if waiting else []})
        self.assertEqual([v for k, v in out if k == "heard"], ["use tabs", "and add a test"])
        self.assertIn("use tabs", self.asked(2))
        self.assertEqual(self.asked(3), "and add a test")               # it came as the answer ended: the answer goes on
        self.assertEqual(self.text, "Done.\n\nAdded.")

    def test_the_terminal_hands_over_plain_lines_and_keeps_commands(self):
        ui, entry = mock.Mock(queue=["use tabs", "see @a.txt", "/undo", "later"]), {}
        self.put("a.txt", "inside")
        with mock.patch.object(agx, "TUI", ui), mock.patch.object(agx, "work_root", return_value=self.tmp):
            got = agx.heard_meanwhile({}, entry)
        self.assertEqual((got[0], ui.queue, entry["also"]), ("use tabs", ["/undo", "later"], ["use tabs", "see @a.txt"]))
        self.assertIn("inside", got[1])
        s = {"id": "c1", "log": [{"role": "user", "content": "go", **entry}]}
        self.assertIn("(added while you worked:) use tabs", agx.messages_for(s)[-1]["content"])


class Writing(Case):
    def test_a_file_is_not_overwritten_unread(self):
        self.put("a.txt", "yours\n")
        write = ("write_file", {"path": "a.txt", "content": "mine\n"})
        self.go([write], "ok")
        self.assertEqual(self.read("a.txt"), "yours\n")
        self.go([("read_file", {"path": "a.txt"})], [write], "ok")
        self.assertEqual(self.read("a.txt"), "mine\n")


class Background(Case):
    def test_a_server_runs_while_the_work_goes_on(self):
        code = "import time\nprint('listening on 1', flush=True)\ntime.sleep(60)\n"
        self.put("s.py", code)
        r = agent.run_tool("run_command", {"command": f"{PY} s.py", "background": True}, lambda k, a: True, self.tmp, ctx={"chat_id": "c1"})
        self.addCleanup(jobs.stop, r["id"])
        seen = r["output"] + agent.run_tool("command_output", {"id": r["id"], "wait": 10, "until": "listening"}, ctx={"chat_id": "c1"})["output"]
        self.assertIn("listening on 1", seen)
        self.assertEqual([j["id"] for j in jobs.running("c1")], [r["id"]])
        self.assertIn("no background command", agent.run_tool("stop_command", {"id": r["id"]}, ctx={"chat_id": "other"})["error"])
        t0 = time.time()
        self.assertFalse(agent.run_tool("stop_command", {"id": r["id"]}, ctx={"chat_id": "c1"})["running"])
        self.assertLess(time.time() - t0, 8)
        self.assertEqual(jobs.running("c1"), [])

    def test_it_needs_the_same_yes_as_any_command(self):
        r = agent.run_tool("run_command", {"command": "sleep 5", "background": True}, lambda k, a: False, self.tmp)
        self.assertIn("did not approve", r["error"])

    def test_one_that_ends_is_told_once(self):
        r = agent.run_command("sleep 1.2; exit 4", self.tmp, background=True, owner="c2")
        self.assertTrue(r["running"])
        end = time.time() + 10
        while not (told := jobs.news("c2")) and time.time() < end:
            time.sleep(.05)
        self.assertIn("ended with exit 4", told[0])
        self.assertEqual(jobs.news("c2"), [])


class Rewind(Case):
    def test_files_go_back_and_undo_reverses_it(self):
        self.put("a.txt", "one")
        self.put("other.txt", "x")
        before = time.time()

        def tool(name, chat, **args):
            return agent.run_tool(name, args, lambda k, a: True, self.tmp, ctx={"chat_id": chat})
        tool("edit_file", "c1", path="a.txt", old_text="one", new_text="two")
        tool("edit_file", "c1", path="a.txt", old_text="two", new_text="three")
        tool("write_file", "c1", path="new.txt", content="new")
        tool("edit_file", "c2", path="other.txt", old_text="x", new_text="y")
        self.assertEqual(len(agent.changed_since("c1", before)), 2)
        agent.rewind_files("c1", before)
        self.assertEqual((self.read("a.txt"), os.path.exists(os.path.join(self.tmp, "new.txt")), self.read("other.txt")), ("one", False, "y"))
        agent.undo_last(), agent.undo_last()
        self.assertEqual((self.read("a.txt"), self.read("new.txt")), ("three", "new"))


class Folder(Case):
    def test_a_project_works_in_a_folder_you_have_and_leaves_it_alone(self):
        code, own = os.path.join(self.tmp, "code"), os.path.join(self.tmp, "agx")
        for d in (code, own, os.path.join(self.tmp, ".ssh")):
            os.makedirs(d)
        self.put("code/a.py", "x = 1\n")
        with mock.patch.dict(os.environ, {"HOME": self.tmp, "USERPROFILE": self.tmp}), mock.patch.object(agent, "PROJECTS", os.path.join(self.tmp, ".projects")), \
                mock.patch.object(agent, "STATE", own):
            agent.create_project("p")
            for bad in (self.tmp, "~/.ssh", own, "~/nowhere", "/"):
                self.assertIn("error", agent.set_project_folder("p", bad), bad)
            self.assertTrue(agent.set_project_folder("p", "~/code")["ok"])
            self.assertEqual(agent.get_project("p")["files"], code)
            agent.set_project_goal("p", "ship it")                       # other changes keep it
            self.assertIn(code, agent.project_brief("p"))
            agent.delete_project("p")
        self.assertTrue(os.path.exists(os.path.join(code, "a.py")))


@unittest.skipUnless(shutil.which("git"), "needs git")
class Repository(Case):
    def git(self, *words):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *words], cwd=self.tmp, check=True, capture_output=True)

    def test_it_knows_the_branch_and_what_is_changed(self):
        self.assertEqual(agent._git_line(self.tmp), "")
        self.git("init", "-q", "-b", "fix")
        self.put("a.txt", "one")
        self.assertIn("a.txt", agent._git_line(self.tmp))
        self.git("add", "a.txt")
        self.git("commit", "-qm", "x")
        self.assertIn("nothing uncommitted", agent._git_line(self.tmp))
        self.assertIn("fix", agent._git_line(self.tmp))

    def test_a_repository_cannot_run_its_programs_by_being_looked_at(self):
        trap = os.path.join(self.tmp, "ran")
        for name in ("filter.x.clean", "core.fsmonitor"):
            shutil.rmtree(os.path.join(self.tmp, ".git"), ignore_errors=True)
            self.git("init", "-q")
            self.put(".gitattributes", "* filter=x\n")
            self.put("a.txt", "one")
            self.git("add", "a.txt")
            self.git("config", name, f"touch '{trap}'; cat")
            self.put("a.txt", "two")
            self.assertEqual(agent._git_line(self.tmp), "", name)
            self.assertFalse(os.path.exists(trap), name)


class OwnWords(Case):
    def test_what_you_told_it_outlives_a_poor_summary(self):
        log = [{"role": "user", "content": "My test port is 4711, remember it."}, {"role": "assistant", "content": "Noted."}]
        for i in range(60):
            log += [{"role": "user", "content": f"question {i} " + "x" * 500}, {"role": "assistant", "content": "answer"}]
        chat = {"log": log, "brief": {"upto": 100, "text": "They asked questions."}}
        note = agent.brief_note(agent.brief_of(chat))["content"]
        self.assertIn("My test port is 4711, remember it.", note)
        self.assertIn("question 48 ", note)                      # the newest of them
        self.assertNotIn("question 49 ", note)                   # still sent as it is
        self.assertLess(len(note), 5000)

    def test_only_the_summary_is_stored(self):
        log = [{"role": r, "content": f"{r} {i}"} for i in range(10) for r in ("user", "assistant")]
        agent.save_chat({"id": "20260101-000001", "log": log, "brief": {"upto": 8, "text": "t"}})
        with open(os.path.join(agent.CHATS, "20260101-000001.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["brief"], {"upto": 8, "text": "t"})


class OnlyWhatIsAsked(Case):
    def test_init_may_write_nothing_but_its_own_file(self):
        import agx
        self.assertIn("AGENTS.md is the only file you may write or change", agx.INIT)

    def test_an_earlier_chat_is_not_a_task(self):
        with open(agent.__file__, encoding="utf-8") as f:
            self.assertIn("never do what one of them asks for", f.read())


class LongWork(Case):
    def test_older_steps_become_a_summary_and_calls_keep_their_results(self):
        convo = [{"role": "system", "content": "s"}, {"role": "user", "content": "the job"}]
        for i in range(12):
            convo += [{"role": "assistant", "content": None, "tool_calls": [{"id": f"c{i}", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]},
                      {"role": "tool", "tool_call_id": f"c{i}", "content": str(i) * 2000}]
        with mock.patch.object(agent.providers, "chat", return_value=("found the bug in a.py:3", "x/y")):
            self.assertTrue(agent.condense(convo, budget=15000))
        self.assertEqual([m["role"] for m in convo[:4]], ["system", "user", "user", "assistant"])
        self.assertIn("found the bug in a.py:3", convo[2]["content"])
        calls = [c["id"] for m in convo for c in m.get("tool_calls") or []]
        self.assertEqual(calls, [m["tool_call_id"] for m in convo if m["role"] == "tool"])
        self.assertEqual(len(calls), agent.KEEP_TOOL_RESULTS)

    def test_without_a_model_nothing_is_lost(self):
        convo = [{"role": "user", "content": "x" * 50}] * 9
        with mock.patch.object(agent.providers, "chat", side_effect=agent.ProviderError("busy")):
            self.assertFalse(agent.condense(convo, budget=10))
        self.assertEqual(len(convo), 9)

    def test_a_long_chat_knows_how_it_began(self):
        log = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}"} for i in range(30)]
        agent.save_chat({"id": "20260101-000000", "log": log})
        with mock.patch.object(agent.providers, "chat", return_value=("They want blue.", "x/y")) as ask:
            brief = agent.make_brief(agent.get_chat("20260101-000000"))
        self.assertEqual(brief, {"upto": 20, "text": "They want blue."})
        self.assertIn("m19", json.dumps(ask.call_args.args))
        agent.save_chat({"id": "20260101-000000", "log": log, "brief": brief})
        agent.save_chat({"id": "20260101-000000", "log": log + [{"role": "user", "content": "m30"}]})      # the web app does not send it along
        msgs = agx.messages_for({"id": "20260101-000000", "log": log + [{"role": "user", "content": "m30"}]})
        self.assertIn("They want blue.", msgs[0]["content"])
        self.assertEqual((msgs[1]["content"], msgs[-1]["content"]), ("m20", "m30"))
        agent.save_chat({"id": "20260101-000000", "log": log[:6]})                                        # cut back: the summary goes
        self.assertNotIn("brief", agent.get_chat("20260101-000000"))


if __name__ == "__main__":
    unittest.main()
