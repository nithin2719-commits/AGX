"""The web home in a real browser: the clock, one line about the computer, your last chats one tap from carrying
on, then the chat box, and nothing else. Phone chats are named by the latest thing you asked in them (not by their
first "hi"), and a run of chats with one name is one row in the sidebar."""
import json
import os
import struct
import sys
import time
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from webharness import NO_BROWSER, DashboardCase

NOW = int(time.time() * 1000)


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


PNG = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 320, 180, 8, 2, 0, 0, 0)) + \
    _chunk(b"IDAT", zlib.compress((b"\0" + b"\x20\x30\x60" * 320) * 180)) + _chunk(b"IEND", b"")


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class RecentChats(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        chats = os.path.join(state_dir, "chats")
        os.makedirs(chats)
        hyde = os.path.join(os.path.dirname(state_dir), "home", ".cache", "hyde")       # a wallpaper of its own: a server has none
        os.makedirs(hyde)
        with open(os.path.join(hyde, "wall.set"), "wb") as f:
            f.write(PNG)
        for cid, title, source, ago, said in (
                ("20261219-wa01", "hi", "whatsapp", 120, ["hi", "send a hi to sam by email"]),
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
        self.assertIn("send a hi to sam by email", first)          # the phone chat, by its latest question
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
        pg.wait_for_selector("#sidechats .srow:has-text('send a hi to sam')")
        pg.fill("#chatq", "sam")
        pg.wait_for_selector("#sidechats .srow:has-text('send a hi to sam')")
        self.assertEqual(pg.locator("#sidechats .srow:has-text('Munnar')").count(), 0)

    def test_the_home_is_the_clock_a_line_about_the_computer_and_the_chats(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_selector("#gauges:not([hidden]) .st[data-k='cpu'] b")
        self.assertEqual(pg.locator("#greet .dcard, #greet .qacts, #greet .gauge, #greet button:not([data-do=openKeys], #hsong)").count(), 0,
                         "the home grew cards, dials or buttons again")
        self.assertGreaterEqual(pg.locator("#gauges .st").count(), 5)
        self.assertEqual(pg.locator("#chatperm").count(), 0)             # the mode is said once, in the chat box
        self.assertTrue(pg.locator("#view-chat .vb-new").is_hidden())    # a new chat is already open
        pg.click("#gauges")
        pg.wait_for_function("location.hash === '#/computer'")

    def test_the_time_the_picture_and_the_chat_box_share_one_middle_line(self):
        """At every size, with the bar open, folded or away: the middle of the time, of the box and of the wallpaper is the
        middle of the page, the time stands a little over half way up, and nothing overlaps or runs out."""
        at = """() => { const r = s => document.querySelector(s).getBoundingClientRect(), mid = b => b.x + b.width / 2, v = r('#view-chat'), c = r('#hclock'), box = r('.composer'), wall = document.querySelector('#wall');
            const words = [...document.querySelectorAll('.deck-top > *, #gauges, #deckrecent')].filter(e => e.offsetParent && e.getBoundingClientRect().height).map(e => e.getBoundingClientRect());
            const cs = getComputedStyle(wall);
            return {time: mid(c) - mid(v), box: mid(box) - mid(v), picture: (parseFloat(cs.left) + parseFloat(cs.width) / 2) - mid(v), up: (c.y + c.height / 2 - v.y) / v.height, top: words[0].top - v.top,
                    apart: Math.min(...words.slice(1).map((b, i) => b.top - words[i].bottom)), clear: box.top - Math.max(...words.map(b => b.bottom)), below: v.bottom - box.bottom}; }"""
        for width, height, folded, up in ((1516, 794, False, .42), (1516, 794, True, .42), (1920, 1080, True, .42), (2560, 1440, False, .42), (1100, 700, False, .42), (759, 396, False, .42), (753, 391, True, .42),
                                          (372, 391, False, None), (1000, 460, False, None), (390, 844, False, None)):
            pg = self.page(width, height, still=True)
            self.opened(pg)
            pg.wait_for_selector("#gauges .st", state="attached")
            if folded:
                pg.evaluate("document.body.classList.add('side-closed')")
                pg.wait_for_timeout(500)
            got = pg.evaluate(at)
            where = f"{width}x{height}{' folded' if folded else ''}: {got}"
            for what in ("time", "box") + (("picture",) if width >= 700 else ()):
                self.assertLess(abs(got[what]), 4.1 if what == "picture" else 1.1, f"{what} is off the middle, {where}")
            if up:
                self.assertLess(abs(got["up"] - up), .035, where)
            self.assertGreaterEqual(got["top"], 0, where)              # nothing runs out at the top, into the next line or into the chat box
            self.assertGreaterEqual(got["apart"], 0, where)
            self.assertGreaterEqual(got["clear"], 0, where)
            self.assertGreaterEqual(got["below"], 10, where)
            pg.context.close()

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
