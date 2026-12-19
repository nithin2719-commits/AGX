"""The preset picker on the Command Center's System tab, in a real browser."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from webharness import NO_BROWSER, DashboardCase


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class PresetPicker(DashboardCase):
    def test_a_local_preset_is_added_and_leaves_the_list(self):
        pg = self.page(still=True)
        self.opened(pg, "#/os")
        pg.wait_for_selector("#view-os:not([hidden])")
        pg.click('#ostabs [data-tab="sys"]')
        pg.wait_for_selector("#os-cp-preset")
        labels = pg.locator("#os-cp-preset option").all_inner_texts()
        self.assertIn("LM Studio (this computer)", labels)
        pg.select_option("#os-cp-preset", "lmstudio")
        pg.click('[data-os="cpPreset"]')
        pg.wait_for_selector("#toast:has-text('Endpoint added')")
        pg.wait_for_function("!document.querySelector('#os-cp-preset').innerText.includes('LM Studio')")
        with open(os.path.join(self.tmp, "state", "custom-providers.json")) as fh:
            self.assertIn("lmstudio", fh.read())

    def test_the_key_box_hides_what_is_typed(self):
        pg = self.page(still=True)
        self.opened(pg, "#/os")
        pg.wait_for_selector("#view-os:not([hidden])")
        pg.click('#ostabs [data-tab="sys"]')
        self.assertEqual(pg.get_attribute("#os-cp-key", "type"), "password")


if __name__ == "__main__":
    unittest.main()
