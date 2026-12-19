"""The usage list on the Command Center's System tab, in a real browser: one row per model from what was
really recorded, the honest note about estimated tokens, and the empty state."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from webharness import NO_BROWSER, DashboardCase


class UsageWithCalls(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        with open(os.path.join(state_dir, "usage.json"), "w") as fh:
            json.dump({"totals": {"requests": 5, "errors": 1, "prompt_tokens": 12000, "completion_tokens": 900, "cost_usd": 0.0},
                       "by_model": {
                           "nvidia/big-model": {"requests": 3, "errors": 1, "prompt_tokens": 9000, "completion_tokens": 600,
                                                "cost_usd": 0.0, "last_at": 1766000000.0, "last_latency_s": 2.4, "counted_tokens": 4000},
                           "ollama/small": {"requests": 2, "errors": 0, "prompt_tokens": 3000, "completion_tokens": 300,
                                            "cost_usd": 0.0, "last_at": 1766000500.0, "last_latency_s": 0.9}}}, fh)

    def system(self, width=1440):
        pg = self.page(width=width, height=900, still=True)
        self.opened(pg, "#/os")
        pg.wait_for_selector("#view-os:not([hidden])")
        pg.click('#ostabs [data-tab="sys"]')
        pg.wait_for_selector('[aria-label="Usage by model"]')
        return pg

    @unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
    def test_one_row_per_model_with_its_counts_and_an_honest_note(self):
        pg = self.system()
        rows = pg.locator('[aria-label="Usage by model"] .os-ev')
        self.assertEqual(rows.count(), 2)
        first = rows.nth(0).inner_text()                       # most recently used first
        self.assertIn("ollama/small", first)
        self.assertIn("2 calls", first)
        self.assertIn("3.0k in / 300 out", first)
        second = rows.nth(1).inner_text()
        self.assertIn("nvidia/big-model", second)
        self.assertIn("(1 failed)", second)
        note = pg.inner_text('[aria-label="Usage by model"] .hint')
        self.assertIn("counted 4.0k of 13k tokens", note)
        self.assertIn("estimates", note)

    @unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
    def test_it_fits_a_phone(self):
        pg = self.system(width=390)
        self.assertLessEqual(pg.evaluate("document.documentElement.scrollWidth - innerWidth"), 0)


class UsageEmpty(DashboardCase):
    @unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
    def test_with_nothing_recorded_it_says_so(self):
        pg = self.page(still=True)
        self.opened(pg, "#/os")
        pg.wait_for_selector("#view-os:not([hidden])")
        pg.click('#ostabs [data-tab="sys"]')
        pg.wait_for_selector("text=No model calls recorded yet.")
        self.assertEqual(pg.locator('[aria-label="Usage by model"]').count(), 0)


if __name__ == "__main__":
    unittest.main()
