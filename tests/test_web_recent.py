"""The web home in a real browser: your last chats under the quick actions, one tap from carrying on, and phone
chats named by the latest thing you asked in them (not by their first "hi")."""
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
                ("20261201-web2", "An older one", "web", 18 * 86400, ["An older one"])):
            log = []
            for text in said:
                log += [{"role": "user", "content": text}, {"role": "assistant", "content": "done"}]
            with open(os.path.join(chats, cid + ".json"), "w", encoding="utf-8") as f:
                json.dump({"id": cid, "title": title, "source": source, "at": NOW - ago * 1000, "log": log}, f)

    def test_the_home_shows_the_last_three_chats_and_opens_one(self):
        pg = self.page(still=True)
        self.opened(pg)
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

    def test_on_a_phone_the_row_is_one_column(self):
        pg = self.page(390, 844, still=True)
        self.opened(pg)
        pg.wait_for_selector("#deckrecent:not([hidden]) .dr-item")
        boxes = [pg.locator("#deckrecent .dr-item").nth(i).bounding_box() for i in range(2)]
        self.assertGreater(boxes[1]["y"], boxes[0]["y"])               # stacked, not squeezed side by side
        self.assertLessEqual(boxes[0]["x"] + boxes[0]["width"], 390)


if __name__ == "__main__":
    unittest.main()
