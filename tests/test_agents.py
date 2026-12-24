"""Offline tests for the personal-agent features: searching past chats,
skills the assistant writes itself, helper agents, and the Telegram gateway
(pairing, who gets answered, commands). Telegram's API is faked."""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import tgbot


class PastChats(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        mock.patch.object(agent, "CHATS", self.tmp).start()
        for cid, title, words in (("20261001-090000", "Thesis plan", "we picked Zotero for the references"),
                                  ("20261002-090000", "F1 chat", "Verstappen won the race in Monza"),
                                  ("20261003-090000", "More thesis", "Zotero export to BibTeX works")):
            agent.save_chat({"id": cid, "title": title, "at": 1, "log": [{"role": "user", "content": words}]})

    def tearDown(self):
        mock.patch.stopall()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_finds_chats_with_the_words(self):
        got = agent.search_chats("zotero")
        self.assertEqual(got["count"], 2)
        self.assertTrue(all("Zotero" in r["snippet"] for r in got["results"]))

    def test_every_word_must_be_there(self):
        self.assertEqual(agent.search_chats("zotero monza")["count"], 0)
        self.assertEqual(agent.search_chats("verstappen monza")["results"][0]["title"], "F1 chat")

    def test_skips_the_chat_it_is_asked_from(self):
        self.assertEqual(agent.search_chats("zotero", skip="20261001-090000")["count"], 1)

    def test_empty_query(self):
        self.assertIn("error", agent.search_chats("  "))


class OwnSkills(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        mock.patch.object(agent, "USER_SKILLS", os.path.join(self.tmp, "user")).start()
        mock.patch.object(agent, "SKILL_DIRS", [os.path.join(self.tmp, "builtin"), os.path.join(self.tmp, "user")]).start()
        os.makedirs(os.path.join(self.tmp, "builtin", "plan"))

    def tearDown(self):
        mock.patch.stopall()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_saves_a_skill_it_can_load_again(self):
        r = agent.make_skill("Lab Record", "Write a lab record page", "1. Aim\n2. Algorithm\n3. Code\n4. Output")
        self.assertTrue(r["created"])
        self.assertEqual(r["name"], "lab-record")
        sk = agent.skills()["lab-record"]
        self.assertEqual(sk["description"], "Write a lab record page")
        self.assertIn("2. Algorithm", sk["body"])

    def test_updates_its_own_skill(self):
        agent.make_skill("notes", "v1", "one")
        r = agent.make_skill("notes", "v2", "two")
        self.assertTrue(r["updated"])
        self.assertEqual(agent.skills()["notes"]["body"], "two")

    def test_never_overwrites_a_built_in_skill(self):
        self.assertIn("built-in", agent.make_skill("plan", "x", "y")["error"])

    def test_needs_all_three_parts(self):
        self.assertIn("error", agent.make_skill("x", "", "steps"))
        self.assertIn("error", agent.make_skill("", "d", "steps"))


class Helpers(unittest.TestCase):
    def test_runs_tasks_in_parallel_with_read_only_tools(self):
        seen, started = [], []

        def fake_run(messages, tools=None, cwd=None, max_steps=8, **kw):
            started.append(time.time())
            seen.append((messages[0]["content"], tuple(tools), max_steps))
            time.sleep(0.2)
            yield "tool_done", {"summary": "searched the web"}
            yield "delta", "answer to " + messages[0]["content"]
        with mock.patch.object(agent, "run", fake_run):
            got = agent.delegate(["a", "b", "c", "d"])
        self.assertEqual([r["answer"] for r in got["results"]], ["answer to a", "answer to b", "answer to c"])
        self.assertEqual(got["results"][0]["steps"], ["searched the web"])
        self.assertLess(max(started) - min(started), 0.15)            # they ran side by side
        for _, tools, steps in seen:
            self.assertEqual(tools, agent.HELPER_TOOLS)
            self.assertNotIn("delegate", tools)
            self.assertNotIn("write_file", tools)
            self.assertEqual(steps, agent.HELPER_STEPS)

    def test_needs_a_task(self):
        self.assertIn("error", agent.delegate([]))
        self.assertIn("error", agent.delegate(["  "]))


class FakeTelegram:
    """Records Bot API calls instead of making them."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, payload=None, timeout=40, tok=None):
        self.calls.append((method, payload or {}))
        return {"username": "agx_test_bot"} if method == "getMe" else True

    def texts(self, chat_id=None):
        return [p["text"] for m, p in self.calls if m == "sendMessage" and (chat_id is None or p["chat_id"] == chat_id)]


class Gateway(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        mock.patch.object(tgbot, "STATE", self.tmp).start()
        self.tg = FakeTelegram()
        mock.patch.object(tgbot, "call", self.tg).start()
        mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:abc"}).start()
        tgbot.CHATS.clear()
        tgbot.NUDGED.clear()

    def tearDown(self):
        mock.patch.stopall()
        tgbot.CHATS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def message(self, chat_id, text):
        return {"update_id": 1, "message": {"chat": {"id": chat_id}, "from": {"username": "nithin"}, "text": text}}

    def test_a_stranger_is_told_once_and_nothing_runs(self):
        with mock.patch.object(tgbot, "Chat") as chat:
            tgbot.dispatch(self.message(7, "hello"))
            tgbot.dispatch(self.message(7, "hello again"))
        chat.assert_not_called()
        self.assertEqual(len(self.tg.texts(7)), 1)
        self.assertIn("private", self.tg.texts(7)[0])

    def test_the_pairing_code_pairs_once(self):
        code = tgbot.new_code()
        tgbot.dispatch(self.message(7, f"code {code}"))
        self.assertTrue(tgbot.allowed(7))
        self.assertIn("Paired", self.tg.texts(7)[0])
        self.assertNotIn("code", tgbot.load())                       # used up
        tgbot.dispatch(self.message(8, code))
        self.assertFalse(tgbot.allowed(8))

    def test_an_old_or_wrong_code_does_not_pair(self):
        code = tgbot.new_code()
        self.assertFalse(tgbot.try_pair(7, "000000" if code != "000000" else "111111", "x"))
        d = tgbot.load()
        d["until"] = time.time() - 1
        tgbot.save(d)
        self.assertFalse(tgbot.try_pair(7, code, "x"))

    def test_unpair(self):
        tgbot.try_pair(7, tgbot.new_code(), "x")
        self.assertEqual(tgbot.unpair(), ["7"])
        self.assertFalse(tgbot.allowed(7))

    def test_a_paired_chat_reaches_the_assistant_with_phone_tools(self):
        tgbot.try_pair(7, tgbot.new_code(), "x")
        seen, done = {}, threading.Event()

        def fake_run(messages, tools=None, ctx=None, max_steps=8, **kw):
            seen.update(tools=tools, text=messages[-1]["content"], steps=max_steps)
            yield "delta", "**hi** there"
        chats = tempfile.mkdtemp()
        try:
            with mock.patch.object(agent, "run", fake_run), mock.patch.object(agent, "CHATS", chats), \
                    mock.patch.object(tgbot, "send_text", side_effect=lambda c, t: done.set()) as sent:
                tgbot.dispatch(self.message(7, "what's new?"))
                self.assertTrue(done.wait(5))
                for _ in range(100):                                    # it saves the chat after replying
                    if not tgbot.CHATS[7].busy:
                        break
                    time.sleep(0.05)
            self.assertEqual(seen["text"], "what's new?")
            self.assertEqual(seen["tools"], tgbot.PHONE_TOOLS)
            for t in ("write_file", "edit_file", "run_command", "run_code"):
                self.assertNotIn(t, seen["tools"])
            self.assertEqual(sent.call_args[0], (7, "**hi** there"))
            saved = []
            for f in os.listdir(chats):
                with open(os.path.join(chats, f), encoding="utf-8") as fh:
                    saved.append(json.load(fh))
            self.assertEqual(saved[0]["source"], "telegram")
        finally:
            shutil.rmtree(chats, ignore_errors=True)

    def test_commands(self):
        chat = tgbot.Chat.__new__(tgbot.Chat)
        chat.chat_id = 7
        with mock.patch.object(tgbot, "send_text") as sent, mock.patch.object(tgbot, "routines_text", return_value="R"):
            chat.handle({"text": "/help"})
            chat.handle({"text": "/routines"})
            chat.handle({"text": "/img"})
            chat.handle({"text": "/frobnicate"})
        said = [c[0][1] for c in sent.call_args_list]
        self.assertIn("/img", said[0])
        self.assertEqual(said[1], "R")
        self.assertIn("Say what to draw", said[2])
        self.assertIn("don't know /frobnicate", said[3])

    def test_send_text_falls_back_to_plain_when_the_markup_is_refused(self):
        sent = []

        def picky(method, payload=None, **kw):
            if payload.get("parse_mode"):
                raise tgbot.TelegramError("400 Bad Request: can't parse entities")
            sent.append(payload["text"])
        with mock.patch.object(tgbot, "call", picky):
            tgbot.send_text(7, "**bold** and `code`")
        self.assertEqual(len(sent), 1)
        self.assertNotIn("<", sent[0])

    def test_only_one_gateway_runs(self):
        import fcntl
        with open(os.path.join(self.tmp, ".gateway.lock"), "w", encoding="utf-8") as first:
            fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn("already running", tgbot.serve())


if __name__ == "__main__":
    unittest.main()
