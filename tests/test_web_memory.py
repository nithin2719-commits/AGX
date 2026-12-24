"""The Memory tab in a real browser: edit a memory in place, delete needs a second press, import a file."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from webharness import NO_BROWSER, DashboardCase


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class MemoryTab(DashboardCase):
    def tab(self):
        pg = self.page(still=True)
        self.opened(pg, "#/os")
        pg.wait_for_selector("#view-os:not([hidden])")
        pg.click('#ostabs [data-tab="mem"]')
        pg.wait_for_selector("#os-mem-q")
        return pg

    def add(self, pg, text):
        pg.fill("#os-mem-q", text)
        pg.click('[data-os="memAdd"]')
        pg.wait_for_selector(f".os-item:has-text('{text}')")

    def test_edit_in_place_then_cancel_and_save(self):
        pg = self.tab()
        self.add(pg, "the staging server resets nightly")
        pg.click('.os-item:has-text("staging server") [data-os="memEdit"]')
        self.assertEqual(pg.input_value("#os-mem-edit"), "the staging server resets nightly")
        pg.click('[data-os="memCancel"]')
        self.assertEqual(pg.locator("#os-mem-edit").count(), 0)
        pg.click('.os-item:has-text("staging server") [data-os="memEdit"]')
        pg.fill("#os-mem-edit", "the staging server resets at two")
        pg.click('[data-os="memSave"]')
        pg.wait_for_selector(".os-item:has-text('resets at two')")
        self.assertEqual(pg.locator(".os-item:has-text('resets nightly')").count(), 0)

    def test_delete_asks_a_second_time(self):
        pg = self.tab()
        self.add(pg, "a memory to delete later")
        btn = pg.locator('.os-item:has-text("to delete later") [data-os="memDel"]')
        btn.click()
        self.assertEqual(btn.inner_text(), "Sure?")
        self.assertEqual(pg.locator(".os-item:has-text('to delete later')").count(), 1)     # still there after one press
        btn.click()
        pg.wait_for_function("!document.body.innerText.includes('to delete later')")

    def test_import_reports_what_it_added_and_what_went_wrong(self):
        pg = self.tab()
        pg.click('[data-os="memImport"]')
        pg.wait_for_selector("#toast:has-text('Type the path')")
        pg.fill("#os-mem-file", "/etc/passwd")
        pg.click('[data-os="memImport"]')
        pg.wait_for_selector("#toast:has-text('inside your home folder')")
        notes = os.path.join(self.tmp, "home", "notes.md")
        with open(notes, "w") as fh:
            fh.write("Backups run at three in the morning every day.\n\nThe office wifi password rotates monthly.\n")
        pg.fill("#os-mem-file", notes)
        pg.click('[data-os="memImport"]')
        pg.wait_for_selector("#toast:has-text('Added 2 memories')")
        pg.wait_for_selector(".os-item:has-text('Backups run at three')")


if __name__ == "__main__":
    unittest.main()
