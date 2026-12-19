"""Your last chats, where you look first: numbered on the terminal's welcome card (as /load knows them),
picked up again with /resume, labelled by what they are about, and known to the assistant itself."""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from rich.console import Console

import agent
import agxui

def now_ms():
    """Read when it is used: a module-level "now" is minutes old by the time a long test run gets here."""
    return int(time.time() * 1000)


def chat(cid, title, source="cli", ago_s=60, said=("hello there",)):
    log = []
    for text in said:
        log += [{"role": "user", "content": text}, {"role": "assistant", "content": "ok"}]
    return {"id": cid, "title": title, "at": now_ms() - ago_s * 1000, "source": source, "log": log}


class ChatStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agx-recent-")
        self.old = agent.CHATS
        agent.CHATS = self.tmp
        self.addCleanup(self.restore)

    def restore(self):
        agent.CHATS = self.old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put(self, c):
        with open(os.path.join(self.tmp, c["id"] + ".json"), "w", encoding="utf-8") as f:
            json.dump(c, f)


class ListAndLabel(ChatStore):
    def test_the_list_carries_the_latest_thing_asked(self):
        self.put(chat("a", "hi", "whatsapp", said=("hi", "send a hi to nabin by email")))
        got = agent.list_chats(5)[0]
        self.assertEqual(got["last"], "send a hi to nabin by email")
        self.assertEqual(got["messages"], 2)

    def test_a_phone_chat_or_a_tiny_title_shows_the_latest_question_instead(self):
        self.assertEqual(agent.chat_label({"title": "hi", "source": "telegram", "last": "what is on today"}), "what is on today")
        self.assertEqual(agent.chat_label({"title": "Yes", "source": "cli", "last": "book the train"}), "book the train")
        self.assertEqual(agent.chat_label({"title": "Plan the Munnar trip", "source": "cli", "last": "and the weather?"}),
                         "Plan the Munnar trip")
        self.assertEqual(agxui._chat_label({"title": "hi", "source": "whatsapp", "last": "lunch at one"}), "lunch at one")

    def test_the_assistant_is_told_about_the_latest_chats(self):
        self.put(chat("a", "Plan the Munnar trip", "cli", ago_s=120))
        self.put(chat("b", "hi", "telegram", ago_s=30, said=("hi", "remind me about the DPCO retest")))
        p = agent.system_prompt(tools=("search_chats",))
        self.assertIn("most recent chats", p)
        self.assertIn("Telegram: remind me about the DPCO retest", p)
        self.assertIn("terminal: Plan the Munnar trip", p)
        self.assertLess(p.index("DPCO"), p.index("Munnar"))                 # newest first
        self.assertNotIn("most recent chats", agent.system_prompt(tools=()))  # only with a way to look them up


class WelcomeCard(unittest.TestCase):
    def draw(self, recent, width=150):
        con = Console(width=width, record=True, file=io.StringIO(), color_system=None)
        con.print(agxui.home({"model": "auto", "version": "4.2.0", "recent": recent}, width=width))
        return con.export_text()

    def test_recent_chats_are_numbered_as_load_knows_them_with_where_and_when(self):
        recent = [dict(chat("a", "hi", "whatsapp", 300), last="send a hi to nabin", n=1),
                  dict(chat("b", "Plan the Munnar trip", "cli", 3 * 86400), n=3)]
        text = self.draw(recent)
        self.assertIn("Pick up where you left off", text)
        self.assertRegex(text, r"1 send a hi to nabin\s+WhatsApp · 5m ago")
        self.assertRegex(text, r"3 Plan the Munnar trip\s+terminal · 3d ago")
        self.assertIn("/resume", text)
        self.assertIn("/load 1", text)

    def test_after_a_week_the_date_is_shown_instead_of_days_ago(self):
        at = now_ms() - 40 * 86400 * 1000
        self.assertEqual(agxui._ago(at), time.strftime("%d %b", time.localtime(at / 1000)).lstrip("0"))
        self.assertEqual(agxui._ago(now_ms() - 3 * 3600 * 1000), "3h ago")

    def test_no_chats_no_section(self):
        self.assertNotIn("Pick up where you left off", self.draw([]))


class ResumeCommand(ChatStore):
    def setUp(self):
        super().setUp()
        import agx
        self.agx = agx
        self.put(chat("chat-old", "Plan the Munnar trip", "cli", ago_s=900, said=("plan munnar",)))
        self.put(chat("chat-new", "Fix the parser", "cli", ago_s=60, said=("fix the parser",)))
        self.addCleanup(lambda: setattr(agx, "TUI", self.tui))
        self.tui, agx.TUI = agx.TUI, None
        self.addCleanup(lambda: setattr(agx, "con", self.con))
        self.con = agx.con
        agx.con = Console(file=io.StringIO())

    def test_recent_chats_skip_the_open_one_and_keep_their_load_numbers(self):
        got = self.agx.recent_chats({"id": "chat-new"})
        self.assertEqual([(c["id"], c["n"]) for c in got], [("chat-old", 2)])

    def test_resume_opens_the_newest_chat_that_is_not_this_one(self):
        s = self.agx.new_chat()
        self.agx.handle(None, s, "/resume")
        self.assertEqual(s["id"], "chat-new")
        self.assertEqual(s["log"][0]["content"], "fix the parser")
        self.agx.handle(None, s, "/resume")                 # from inside it, the one before
        self.assertEqual(s["id"], "chat-old")


if __name__ == "__main__":
    unittest.main()
