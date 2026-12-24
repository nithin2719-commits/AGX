"""The CTF page in a real browser: paste and attach, get the flag, say it is wrong and get another, stop a run.
The model is scripted; the solver, sandbox and flag check are the real ones."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from webharness import NO_BROWSER, DashboardCase

import ctfengine

SANDBOX = ctfengine.sandbox_capabilities().get("os_namespace_sandbox")


@unittest.skipIf(NO_BROWSER or not SANDBOX, "needs Playwright, Chromium and bubblewrap")
class CtfPage(DashboardCase):
    DASHBOARD_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard_fake_ctf.py")

    def ctf(self, **kw):
        pg = self.page(still=True, **kw)
        self.opened(pg, "#/ctf")
        pg.wait_for_selector("#view-ctf:not([hidden])")
        return pg

    def test_1_address_and_format_are_read_from_the_pasted_text(self):
        pg = self.ctf()
        pg.fill("#ctfnote", "Baby pwn\nnc chall.example.org 1337\nflag format: CSK{...}")
        self.assertEqual(pg.input_value("#ctftarget"), "chall.example.org:1337")
        self.assertEqual(pg.input_value("#ctfflagrx"), "CSK{}")
        pg.fill("#ctfnote", "")
        self.assertEqual(pg.input_value("#ctftarget"), "")
        pg.click("#ctfgo")
        pg.wait_for_selector("#toast:has-text('Paste the challenge')")

    def test_2_solve_copy_then_wrong_flag_keeps_going(self):
        path = os.path.join(self.tmp, "data.txt")
        with open(path, "w") as fh:
            fh.write("a flag{first_answer} b flag{second_answer}")
        pg = self.ctf(permissions=["clipboard-read", "clipboard-write"])
        pg.fill("#ctfnote", "Warmup: two answers in a file")
        pg.set_input_files("#ctffiles", path)
        pg.wait_for_selector("#ctffilelist:has-text('data.txt')")
        pg.click("#ctfgo")
        pg.wait_for_selector("#ctfflag code:has-text('flag{first_answer}')", timeout=30000)
        pg.wait_for_selector("#ctfstate:has-text('Flag found')")
        pg.click('#ctfflag [data-do="ctfCopyFlag"]')
        pg.wait_for_selector("#toast:has-text('Flag copied')")
        self.assertEqual(pg.evaluate("navigator.clipboard.readText()"), "flag{first_answer}")
        pg.wait_for_selector("#ctfrep:not([hidden])")
        pg.click('#ctfflag [data-wrong]')
        pg.wait_for_selector("#ctfflag code:has-text('flag{second_answer}')", timeout=30000)

    def test_3_stop_then_the_run_is_listed_and_fits_a_phone(self):
        pg = self.ctf()
        pg.fill("#ctfnote", "SLOW one that never gives up")
        pg.click("#ctfgo")
        pg.wait_for_selector("#ctfstate:has-text('Working on it')", timeout=30000)
        pg.click("#ctfstop")
        pg.wait_for_selector("#ctfstate:has-text('Stopped')", timeout=30000)
        pg.wait_for_selector("#ctfcont:not([hidden])")
        phone = self.ctf(width=390, height=844)
        phone.wait_for_selector(".ctf-rep:has-text('SLOW one')")
        self.assertLessEqual(phone.evaluate("document.documentElement.scrollWidth"), 390)


if __name__ == "__main__":
    unittest.main()
