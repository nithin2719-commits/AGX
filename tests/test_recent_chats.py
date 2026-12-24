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

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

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
        self.put(chat("a", "hi", "whatsapp", said=("hi", "send a hi to sam by email")))
        got = agent.list_chats(5)[0]
        self.assertEqual(got["last"], "send a hi to sam by email")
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
        p = agent._now({}, ("search_chats",))
        self.assertIn("most recent chats", p)
        self.assertIn("Telegram: remind me about the DPCO retest", p)
        self.assertIn("terminal: Plan the Munnar trip", p)
        self.assertLess(p.index("DPCO"), p.index("Munnar"))                 # newest first
        self.assertNotIn("most recent chats", agent._now({}))               # only with a way to look them up


class WelcomeCard(unittest.TestCase):
    """The terminal home lists your chats as the web app's sidebar does, and fills the room it has."""

    def draw(self, recent, width=150, height=None):
        con = Console(width=width, record=True, file=io.StringIO(), color_system=None)
        con.print(agxui.home({"model": "auto", "version": "4.2.0", "recent": recent}, width=width, height=height))
        return con.export_text()

    def test_chats_are_grouped_by_day_and_numbered_as_load_knows_them(self):
        recent = [dict(chat("a", "hi", "whatsapp", 300), last="send a hi to sam", n=1),
                  dict(chat("b", "Plan the Munnar trip", "cli", 3 * 86400), n=3)]
        text = self.draw(recent)
        self.assertIn("Your chats", text)
        self.assertRegex(text, r"1 send a hi to sam\s+WhatsApp\s+5m ago")
        self.assertRegex(text, r"3 Plan the Munnar trip\s+terminal\s+3d ago")
        self.assertIn(agxui._day(recent[0]["at"]), text)
        self.assertIn("This week", text)
        self.assertLess(text.index("send a hi"), text.index("This week"), "newest first, under its day")
        self.assertIn("/resume", text)
        self.assertIn("/load 1", text)

    def test_the_list_fills_the_screen_without_pushing_the_logo_off(self):
        recent = [dict(chat(f"c{i:02}", f"chat number {i}", "web", 9 * 86400 + i * 60), n=i) for i in range(1, 31)]
        for height in (36, 50):
            text = self.draw(recent, width=127, height=height)
            self.assertLessEqual(len(text.rstrip("\n").split("\n")), height, f"the home is taller than {height} rows")
        self.assertGreater(self.draw(recent, 127, 50).count("chat number"), self.draw(recent, 127, 36).count("chat number"))
        short = self.draw(recent, width=110, height=24)
        self.assertLessEqual(len(short.rstrip("\n").split("\n")), 24)
        self.assertNotIn("╗", short)                      # too short for the big logo: the small one, with the welcome beside it
        self.assertRegex(short, r"█▄▄█ .*every free model")

    def test_a_run_of_chats_with_one_name_is_one_line_with_a_count(self):
        recent = [dict(chat(f"r{i}", "Reply in five words: system online.", "web", 9 * 86400 + i), n=i + 1) for i in range(10)]
        text = self.draw(recent + [dict(chat("z", "Salam.", "web", 9 * 86400 + 99), n=11)])
        self.assertEqual(text.count("Reply in five words"), 1)
        self.assertRegex(text, r"1 Reply in five words: system online\.\s+×10")
        self.assertRegex(text, r"11 Salam\.")

    def test_after_a_week_the_date_is_shown_instead_of_days_ago(self):
        at = now_ms() - 40 * 86400 * 1000
        self.assertEqual(agxui._ago(at), time.strftime("%d %b", time.localtime(at / 1000)).lstrip("0"))
        self.assertEqual(agxui._ago(now_ms() - 3 * 3600 * 1000), "3h ago")

    def test_no_chats_says_where_they_will_come_from(self):
        text = self.draw([])
        self.assertIn("Nothing yet", text)
        self.assertNotIn("/resume", text)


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

    def test_history_groups_chats_by_day(self):
        self.agx.handle(None, self.agx.new_chat(), "/history")
        out = self.agx.con.file.getvalue()
        self.assertRegex(out, r"1 Fix the parser\s+terminal")
        self.assertRegex(out, r"2 Plan the Munnar trip\s+terminal")
        self.assertIn(agxui._day(now_ms() - 60000), out)
        self.assertIn("/load <number>", out)

    def test_resume_opens_the_newest_chat_that_is_not_this_one(self):
        s = self.agx.new_chat()
        self.agx.handle(None, s, "/resume")
        self.assertEqual(s["id"], "chat-new")
        self.assertEqual(s["log"][0]["content"], "fix the parser")
        self.agx.handle(None, s, "/resume")                 # from inside it, the one before
        self.assertEqual(s["id"], "chat-old")


if __name__ == "__main__":
    unittest.main()
