"""The web home in a real browser: the clock, one line about the computer, your last chats one tap from carrying
on, then the chat box, and nothing else. Phone chats are named by the latest thing you asked in them (not by their
first "hi"), and a run of chats with one name is one row in the sidebar."""
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from webharness import NO_BROWSER, DashboardCase

NOW = int(time.time() * 1000)


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class RecentChats(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        chats = os.path.join(state_dir, "chats")
        os.makedirs(chats)
        for cid, title, source, ago, said in (
                ("20261219-wa01", "hi", "whatsapp", 120, ["hi", "send a hi to nabin by email"]),
                ("20261218-cli1", "Plan the Munnar trip", "cli", 86400, ["Plan the Munnar trip"]),
                ("20261210-web1", "Draw a batman bike", "web", 9 * 86400, ["Draw a batman bike"]),
                ("20261201-web2", "An older one", "web", 18 * 86400, ["An older one"]),
                ("20261108-rep1", "Reply in five words: system online.", "web", 40 * 86400, ["Reply in five words"]),
                ("20261108-rep2", "Reply in five words: system online.", "web", 40 * 86400 + 60, ["Reply in five words"]),
                ("20261108-rep3", "Reply in five words: system online.", "web", 40 * 86400 + 120, ["Reply in five words"])):
            log = []
            for text in said:
                log += [{"role": "user", "content": text}, {"role": "assistant", "content": "done"}]
            with open(os.path.join(chats, cid + ".json"), "w", encoding="utf-8") as f:
                json.dump({"id": cid, "title": title, "source": source, "at": NOW - ago * 1000, "log": log}, f)

    def test_the_home_shows_the_last_three_chats_and_opens_one(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_selector("#sidechats .srow")
        self.assertTrue(pg.locator("#deckrecent").is_hidden())         # the side panel lists the same chats: said once
        pg.click('#foldbtn')
        pg.wait_for_selector("#deckrecent:not([hidden]) .dr-item")
        items = pg.locator("#deckrecent .dr-item")
        self.assertEqual(items.count(), 3)
        first = items.nth(0).inner_text()
        self.assertIn("send a hi to nabin by email", first)          # the phone chat, by its latest question
        self.assertIn("WhatsApp", first)
        self.assertIn("Terminal", items.nth(1).inner_text())
        self.assertNotIn("d ago", items.nth(2).inner_text())          # over a week: a date, not "9 d ago"
        items.nth(1).click()
        pg.wait_for_function("location.hash === '#/c/20261218-cli1'")
        pg.wait_for_selector("#wslog :text('Plan the Munnar trip')")
        self.assertTrue(pg.locator("#deckrecent").is_hidden())         # inside a chat the row is gone

    def test_the_sidebar_names_phone_chats_by_their_latest_question_and_search_finds_it(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_selector("#sidechats .srow:has-text('send a hi to nabin')")
        pg.fill("#chatq", "nabin")
        pg.wait_for_selector("#sidechats .srow:has-text('send a hi to nabin')")
        self.assertEqual(pg.locator("#sidechats .srow:has-text('Munnar')").count(), 0)

    def test_the_home_is_the_clock_a_line_about_the_computer_and_the_chats(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_selector("#gauges:not([hidden]) .st[data-k='cpu'] b")
        self.assertEqual(pg.locator("#greet .dcard, #greet .qacts, #greet .gauge, #greet button").count(), 0,
                         "the home grew cards, dials or buttons again")
        self.assertGreaterEqual(pg.locator("#gauges .st").count(), 5)
        self.assertEqual(pg.locator("#chatperm").count(), 0)             # the mode is said once, in the chat box
        self.assertTrue(pg.locator("#view-chat .vb-new").is_hidden())    # a new chat is already open
        pg.click("#gauges")
        pg.wait_for_function("location.hash === '#/computer'")

    def test_a_run_of_chats_with_one_name_is_one_row_and_search_lists_each(self):
        pg = self.page(still=True)
        self.opened(pg)
        row = pg.locator("#sidechats .srow:has-text('Reply in five words')")
        row.first.wait_for()
        self.assertEqual(row.count(), 1)
        self.assertEqual(row.locator(".nm-n").inner_text(), "3")
        self.assertIn("20261108-rep1", row.get_attribute("href"))       # it opens the newest of them
        pg.fill("#chatq", "five words")
        pg.wait_for_function("document.querySelectorAll('#sidechats .srow').length === 3")
        self.assertEqual(pg.locator("#sidechats .nm-n").count(), 0)

    def test_on_a_phone_the_row_is_one_column(self):
        pg = self.page(390, 844, still=True)
        self.opened(pg)
        pg.wait_for_selector("#deckrecent:not([hidden]) .dr-item")
        boxes = [pg.locator("#deckrecent .dr-item").nth(i).bounding_box() for i in range(2)]
        self.assertGreater(boxes[1]["y"], boxes[0]["y"])               # stacked, not squeezed side by side
        self.assertLessEqual(boxes[0]["x"] + boxes[0]["width"], 390)


if __name__ == "__main__":
    unittest.main()
