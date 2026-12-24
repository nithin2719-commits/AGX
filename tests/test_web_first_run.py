"""The page as a new user sees it: one line says what is missing, its button leads to a key field, and asking anyway gets
an answer that helps."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from webharness import NO_BROWSER, DashboardCase


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class FirstRun(DashboardCase):
    DASHBOARD_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_fake_new.py")

    def test_the_button_leads_to_a_key_field(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_selector("#firstrun:not([hidden])", timeout=15000)
        self.assertLess(pg.evaluate("$('#firstrun span').getClientRects().length"), 2)            # on one line
        pg.click("#firstrun button")
        pg.wait_for_selector("#keyspanel:not([hidden])")
        pg.wait_for_function("document.activeElement.matches('#provs details[open] input[type=password]')")
        box = pg.evaluate("(b=>[b.top,b.bottom,innerHeight])(document.activeElement.getBoundingClientRect())")
        self.assertTrue(0 <= box[0] and box[1] <= box[2], box)

    def test_asking_anyway_gets_an_answer_that_helps(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.fill("#wsq", "hello")
        pg.keyboard.press("Enter")
        pg.wait_for_selector(".wmsg.ai.err:has-text('Add a free key')", timeout=30000)
        label = pg.evaluate("getComputedStyle($('.wmsg.ai.err .by'),'::before').content")
        self.assertIn("error", label)


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class Guest(DashboardCase):
    DASHBOARD_SCRIPT = FirstRun.DASHBOARD_SCRIPT
    DASHBOARD_ENV = {"AGX_TEST_SHARED": "1"}

    def test_it_says_that_it_works_and_what_the_shared_models_may_do(self):
        pg = self.page(still=True)
        self.opened(pg)
        pg.wait_for_selector("#firstrun:not([hidden])", timeout=15000)
        said = pg.inner_text("#firstrun")
        self.assertIn("no key needed", said)
        self.assertIn("may keep what you type", said)
        self.assertLess(pg.evaluate("$('#firstrun span').getClientRects().length"), 2)
        pg.click("#firstrun button")
        pg.wait_for_function("document.activeElement.matches('#provs details[open] input[type=password]')")


if __name__ == "__main__":
    unittest.main()
