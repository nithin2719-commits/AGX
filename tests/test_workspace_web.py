"""Offline tests for workspace.py: projects, routines, and chat_stream with projects."""
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import routines as R
import workspace


class TestWorkspaceWeb(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.old = R.ROUTINES, agent.PROJECTS, agent.CHATS
        R.ROUTINES = os.path.join(self.tmp, "routines")
        agent.PROJECTS = os.path.join(self.tmp, "projects")
        agent.CHATS = os.path.join(self.tmp, "chats")
        self.notify = mock.patch.object(R, "_notify").start()
        self.mock_models = mock.patch.object(agent, "tool_models", return_value=[("provider", "test-model")]).start()

    def tearDown(self):
        mock.patch.stopall()
        R.ROUTINES, agent.PROJECTS, agent.CHATS = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def fake_run(self, messages, tools=None, project=None, **kwargs):
        self.seen = {"messages": messages, "tools": tools, "project": project, "kwargs": kwargs}
        yield "delta", "hello"
        yield "done", ""

    def test_projects_list(self):
        self.assertEqual(workspace.projects_list({})["projects"], [])
        rec = agent.create_project("Site", "build website")
        agent.add_project_note("site", "initial note")
        with open(os.path.join(rec["files"], "index.html"), "w", encoding="utf-8") as f:
            f.write("<h1>hello</h1>")
        agent.save_chat({"id": "chat-001", "log": [{"role": "user", "content": "hi"}], "project": "site"})
        agent.save_chat({"id": "chat-002", "log": [{"role": "user", "content": "hi"}]})
        res = workspace.projects_list({})
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["projects"]), 1)
        p = res["projects"][0]
        self.assertEqual((p["slug"], p["name"], p["goal"]), ("site", "Site", "build website"))
        self.assertEqual((p["notes"], p["files"], p["chats"]), (1, 1, 1))

    def test_project_get(self):
        self.assertFalse(workspace.project_get({"slug": "unknown"})["ok"])
        rec = agent.create_project("Site", "build website")
        agent.add_project_note("site", "decided on python")
        with open(os.path.join(rec["files"], "app.py"), "w", encoding="utf-8") as f:
            f.write("print(1)")
        agent.save_chat({"id": "chat-100", "log": [{"role": "user", "content": "hello"}], "project": "site"})
        R.add("site-check", "manual", "check health", project="site")

        res = workspace.project_get({"slug": "site"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["project"]["slug"], "site")
        self.assertEqual(res["folder"], rec["files"])
        self.assertEqual(len(res["notes"]), 1)
        self.assertEqual(res["notes"][0]["text"], "decided on python")
        self.assertEqual(res["files"], [{"path": "app.py", "size": 8}])
        self.assertEqual(len(res["chats"]), 1)
        self.assertEqual(len(res["routines"]), 1)
        self.assertEqual(res["routines"][0]["slug"], "site-check")

    def test_project_save(self):
        res = workspace.project_save({"name": "Docs", "goal": "Write documentation"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["slug"], "docs")
        self.assertEqual(agent.get_project("docs")["goal"], "Write documentation")

        res = workspace.project_save({"slug": "docs", "goal": "Publish online"})
        self.assertTrue(res["ok"])
        self.assertEqual(agent.get_project("docs")["goal"], "Publish online")

        res = workspace.project_save({"name": "???"})
        self.assertFalse(res["ok"])
        self.assertIn("letters or digits", res["msg"])

        # a goal for a project that is not there is refused, not a new project
        res = workspace.project_save({"slug": "gone", "name": "Gone", "goal": "x"})
        self.assertEqual(res, {"ok": False, "msg": "no such project"})
        self.assertIsNone(agent.get_project("gone"))

    def test_project_note(self):
        agent.create_project("site")
        res = workspace.project_note({"slug": "site", "note": "Use PostgreSQL"})
        self.assertTrue(res["ok"])
        self.assertIn("Use PostgreSQL", agent.project_notes("site")[0])

        self.assertFalse(workspace.project_note({"slug": "unknown", "note": "t"})["ok"])
        self.assertEqual(workspace.project_note({"slug": "unknown", "note": "t"})["msg"], "no project is open")
        self.assertFalse(workspace.project_note({"slug": "site", "note": " "})["ok"])
        self.assertEqual(workspace.project_note({"slug": "site", "note": " "})["msg"], "empty note")

    def test_project_delete(self):
        agent.create_project("temp")
        self.assertTrue(workspace.project_delete({"slug": "temp"})["ok"])
        self.assertIsNone(agent.get_project("temp"))
        self.assertEqual(workspace.project_delete({"slug": "unknown"}), {"ok": False, "msg": "no such project"})

    def test_project_file(self):
        rec = agent.create_project("site")
        with open(os.path.join(rec["files"], "main.py"), "w", encoding="utf-8") as f:
            f.write("print('hello')")

        res = workspace.project_file({"slug": "site", "path": "main.py"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "print('hello')")

        self.assertFalse(workspace.project_file({"slug": "unknown", "path": "main.py"})["ok"])
        for bad in ("../../config.env", "/etc/passwd"):
            res = workspace.project_file({"slug": "site", "path": bad})
            self.assertFalse(res["ok"])
            self.assertIn("working folder", res["msg"])

    def test_routines_list(self):
        self.assertEqual(workspace.routines_list({})["routines"], [])
        agent.create_project("site")
        R.add("Audit", "manual", "audit code", project="site")
        res = workspace.routines_list({})
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["routines"]), 1)
        self.assertEqual(res["routines"][0]["slug"], "audit")
        self.assertEqual(res["routines"][0]["project"], "site")
        self.assertEqual(res["projects"], [{"slug": "site", "name": "site"}])

    def test_routine_parse(self):
        res = workspace.routine_parse({"schedule": "every day at 8am"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["schedule"], "every day at 08:00")
        self.assertIsNotNone(res["next_run"])

        res = workspace.routine_parse({"schedule": "every 5 minutes"})
        self.assertFalse(res["ok"])
        self.assertIn("every 15 minutes", res["msg"])

        res = workspace.routine_parse({"schedule": "whenever"})
        self.assertFalse(res["ok"])
        self.assertTrue(res["msg"])

    def test_routine_save(self):
        res = workspace.routine_save({"name": "Morning Brief", "schedule": "daily at 8am", "prompt": "news"})
        self.assertTrue(res["ok"])
        self.assertEqual(res["slug"], "morning-brief")
        self.assertTrue(R.get("morning-brief")["enabled"])

        res = workspace.routine_save({"name": "Night Check", "schedule": "manual", "prompt": "check", "enabled": False})
        self.assertTrue(res["ok"])
        self.assertFalse(R.get("night-check")["enabled"])

        res = workspace.routine_save({"name": "Bad", "schedule": "every 5 minutes", "prompt": "news"})
        self.assertFalse(res["ok"])
        self.assertIn("15 minutes", res["msg"])

        res = workspace.routine_save({"name": "Bad Project", "schedule": "manual", "prompt": "news", "project": "nope"})
        self.assertFalse(res["ok"])
        self.assertIn("no project", res["msg"])

    def test_routine_toggle_and_delete(self):
        R.add("task", "daily at 8am", "check")
        self.assertTrue(workspace.routine_toggle({"slug": "task", "on": False})["ok"])
        self.assertFalse(R.get("task")["enabled"])
        self.assertTrue(workspace.routine_toggle({"slug": "task", "on": True})["ok"])
        self.assertTrue(R.get("task")["enabled"])
        self.assertFalse(workspace.routine_toggle({"slug": "unknown", "on": True})["ok"])

        self.assertTrue(workspace.routine_delete({"slug": "task"})["ok"])
        self.assertIsNone(R.get("task"))
        self.assertEqual(workspace.routine_delete({"slug": "unknown"}), {"ok": False, "msg": "no such routine"})

    def test_routine_run(self):
        R.add("backup", "manual", "backup database")
        started = threading.Event()
        with mock.patch.object(R, "run_now", side_effect=lambda s: started.set()):
            res = workspace.routine_run({"slug": "backup"})
            self.assertTrue(res["ok"])
            self.assertIn("started", res["msg"])
            self.assertTrue(started.wait(timeout=2.0))

        self.assertFalse(workspace.routine_run({"slug": "unknown"})["ok"])

        rec = R.get("backup")
        with open(os.path.join(rec["dir"], "running"), "w") as f:
            f.write("123")
        res = workspace.routine_run({"slug": "backup"})
        self.assertFalse(res["ok"])
        self.assertIn("already running", res["msg"])

    def test_routine_reports(self):
        self.assertFalse(workspace.routine_reports({"slug": "unknown"})["ok"])
        rec = R.add("task", "manual", "check")
        self.assertEqual(workspace.routine_reports({"slug": "task"})["reports"], [])

        report_name = "2026-10-15-120000.md"
        report_file = os.path.join(rec["dir"], "runs", report_name)
        with open(report_file, "w", encoding="utf-8") as f:
            f.write("# task\n\nThursday 15 Oct · manual · model · 2 s · 1 tool · ok\n\n## Result\nDone\n")

        res = workspace.routine_reports({"slug": "task"})
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["reports"]), 1)
        self.assertEqual(res["reports"][0]["file"], report_name)
        self.assertEqual(res["reports"][0]["status"], "ok")

        res = workspace.routine_reports({"slug": "task", "file": report_name})
        self.assertTrue(res["ok"])
        self.assertEqual(res["file"], report_name)
        self.assertIn("## Result", res["text"])

        for bad in ("../../config.env", "nonexistent.md"):
            res = workspace.routine_reports({"slug": "task", "file": bad})
            self.assertFalse(res["ok"])
            self.assertEqual(res["msg"], "no such report")

    def test_chat_stream_with_project(self):
        agent.create_project("my-project")
        body = {"messages": [{"role": "user", "content": "hello"}], "project": "my-project", "tools": True}
        with mock.patch.object(agent, "run", self.fake_run):
            events = list(workspace.chat_stream(body))
        self.assertEqual(events, [{"delta": "hello"}, {"done": True}])
        self.assertEqual(self.seen["project"], "my-project")
        for tool in workspace.PROJECT_TOOLS:
            self.assertIn(tool, self.seen["tools"])
        for tool in workspace.WEB_TOOLS:
            self.assertIn(tool, self.seen["tools"])

    def test_chat_stream_without_project(self):
        body = {"messages": [{"role": "user", "content": "hello"}], "tools": True}
        with mock.patch.object(agent, "run", self.fake_run):
            events = list(workspace.chat_stream(body))
        self.assertEqual(events, [{"delta": "hello"}, {"done": True}])
        self.assertIsNone(self.seen["project"])
        self.assertEqual(self.seen["tools"], workspace.WEB_TOOLS)
        for tool in workspace.PROJECT_TOOLS:
            self.assertNotIn(tool, self.seen["tools"])

    def test_chat_stream_modes_auto_ask_plan(self):
        asked_approver = []

        def cap_run(messages, tools=None, project=None, approve=None, **kwargs):
            mode = kwargs.get("mode")
            checks = {}
            if approve:
                checks["cmd_git_status"] = approve("run_command", {"command": "git status"})
                checks["cmd_rm_rf"] = approve("run_command", {"command": "rm -rf /"})
                if mode != "plan":
                    checks["browser_click"] = approve("browser", {"action": "click", "site": "x.com"})
                    checks["cmd_pytest"] = approve("run_command", {"command": "pytest -q"})
                    checks["cmd_touch"] = approve("run_command", {"command": "touch /tmp/agx-test"})
            asked_approver.append({"tools": tools, "checks": checks, "kwargs": kwargs})
            yield "delta", "ok"
            yield "done", ""

        def drive(body):
            prompts = []
            for ev in workspace.chat_stream(body):
                if "ask" in ev:
                    prompts.append(ev["ask"])
                    workspace.answer({"aid": ev["ask"]["aid"], "answer": "n"})
            return prompts

        with mock.patch.object(agent, "run", cap_run):
            auto_prompts = drive({"messages": [{"role": "user", "content": "hi"}], "tools": True})
            plan_prompts = drive({"messages": [{"role": "user", "content": "hi"}], "tools": True, "mode": "plan"})
            ask_prompts = drive({"messages": [{"role": "user", "content": "hi"}], "tools": True, "mode": "ask"})

        self.assertEqual(auto_prompts, [])
        self.assertEqual(asked_approver[0]["tools"], workspace.WEB_TOOLS)
        self.assertTrue(asked_approver[0]["checks"]["browser_click"])
        self.assertTrue(asked_approver[0]["checks"]["cmd_pytest"])
        self.assertTrue(asked_approver[0]["checks"]["cmd_touch"])
        self.assertFalse(asked_approver[0]["checks"]["cmd_rm_rf"])
        self.assertEqual(plan_prompts, [])
        self.assertEqual(asked_approver[1]["tools"], agent.PLAN_TOOLS)
        self.assertEqual(asked_approver[1]["kwargs"].get("mode"), "plan")
        self.assertEqual(asked_approver[2]["tools"], workspace.WEB_TOOLS)
        self.assertTrue(asked_approver[2]["checks"]["cmd_git_status"])
        self.assertTrue(asked_approver[2]["checks"]["cmd_pytest"])
        self.assertFalse(asked_approver[2]["checks"]["cmd_touch"])
        self.assertFalse(asked_approver[2]["checks"]["browser_click"])
        self.assertEqual([p["question"] for p in ask_prompts], ["May AGX click the page on x.com?", "Run this command?"])
        self.assertEqual(ask_prompts[1]["said"], "touch /tmp/agx-test")

    def test_in_a_project_it_works_on_the_files(self):
        def run(messages, tools=None, approve=None, **kw):
            got.update(tools=tools, edit=approve("edit_file", {"path": "a.py", "diff": "+x"}), ctx=kw["ctx"])
            yield "done", ""
        agent.create_project("my-project")
        for mode, answer, want in (("auto", "", True), ("ask", "y", True), ("ask", "n", False), ("plan", "", False)):
            got, asked = {}, []
            with mock.patch.object(agent, "run", run):
                for ev in workspace.chat_stream({"messages": [{"role": "user", "content": "go"}], "project": "my-project", "tools": True, "mode": mode}):
                    if "ask" in ev:
                        asked.append((ev["ask"]["question"], ev["ask"]["said"]))
                        workspace.answer({"aid": ev["ask"]["aid"], "answer": answer})
            self.assertEqual((got["edit"], "edit_file" in got["tools"]), (want, mode != "plan"), mode)
            self.assertEqual(asked, [("Change a.py?", "+x")] if mode == "ask" else [])

    def test_what_is_typed_meanwhile_reaches_the_reply_being_made(self):
        def run(messages, ctx=None, **kw):
            self.assertTrue(workspace.steer({"run": "r1", "text": "use tabs"})["ok"])
            for t in ctx["inbox"]():
                yield "heard", t
            self.assertEqual(ctx["inbox"](), [])
            yield "done", ""
        with mock.patch.object(agent, "run", run):
            events = list(workspace.chat_stream({"messages": [{"role": "user", "content": "go"}], "tools": True, "run": "r1", "chat": "c1"}))
        self.assertIn("at", events[0])
        self.assertEqual(events[1:], [{"heard": "use tabs"}, {"done": True}])
        self.assertFalse(workspace.steer({"run": "r1", "text": "too late"})["ok"])

    def test_a_saved_chat_brings_its_checklist_its_steps_and_how_it_began(self):
        log = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"m{i}", **({"tools": [{"name": "read_file", "label": f"read f{i}"}]} if i % 2 else {})} for i in range(14)]
        chat = {"log": log, "todo": [{"text": "one", "status": "doing"}], "brief": {"upto": 4, "text": "They want blue."}}
        seen = {}

        def run(messages, ctx=None, **kw):
            seen.update(first=messages[0], ctx=ctx)
            yield "done", ""
        with mock.patch.object(agent, "run", run), mock.patch.object(agent, "get_chat", lambda cid: chat if cid == "c9" else None):
            list(workspace.chat_stream({"messages": [{"role": "user", "content": "go"}], "tools": True, "chat": "c9"}))
        self.assertEqual((seen["ctx"]["todo"], seen["ctx"]["trace"][-1], seen["ctx"]["chat_id"]), (chat["todo"], "read f13", "c9"))
        self.assertIn("They want blue.", seen["first"]["content"])

    def test_actions_dispatch(self):
        for act in ("ws_projects", "ws_project", "ws_project_save", "ws_project_note", "ws_project_delete",
                    "ws_project_file", "ws_routines", "ws_routine_parse", "ws_routine_save", "ws_routine_toggle",
                    "ws_routine_delete", "ws_routine_run", "ws_routine_reports"):
            self.assertIn(act, workspace.ACTIONS)
        self.assertTrue(workspace.ACTIONS["ws_projects"]({})["ok"])


class TestPhonePage(unittest.TestCase):
    def test_state_hides_the_number_and_sends_the_qr(self):
        import tgbot
        import wabot
        st = {"deps": True, "linked": False, "me": "918122958575@s.whatsapp.net", "state": "pairing",
              "qr": ["101", "010", "101"], "paired": [{"jid": "x"}], "commands": False, "autorun": False}
        with mock.patch.object(wabot, "status", return_value=st), mock.patch.object(tgbot, "token", return_value=""):
            j = workspace.ACTIONS["ws_phone"]({})
        self.assertEqual(j["whatsapp"]["me"], "+91 ••••• 575")
        self.assertNotIn("8122958", json.dumps(j))
        self.assertEqual(j["whatsapp"]["qr"], ["101", "010", "101"])
        self.assertEqual(j["whatsapp"]["paired"], 1)
        self.assertFalse(j["telegram"]["token"])

    def test_unknown_op_and_no_autorun_switch(self):
        self.assertFalse(workspace.ACTIONS["ws_phone_do"]({"op": "wa_autorun", "on": True})["ok"])


if __name__ == "__main__":
    unittest.main()
