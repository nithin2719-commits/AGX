"""The bundle card in a real browser: export downloads a file, an import is previewed first and only applied on Apply."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from webharness import NO_BROWSER, DashboardCase

BUNDLE = {"format": "agx-bundle/1",
          "skills": [{"name": "from-elsewhere", "text": "---\nname: from-elsewhere\ndescription: Came in a bundle.\n---\nSteps.\n"}],
          "mcp_servers": {"notes": {"command": "echo", "args": ["hello"], "env": {"NOTES_TOKEN": ""}}}}


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class BundleCard(DashboardCase):
    def system(self):
        pg = self.page(still=True)
        self.opened(pg, "#/os")
        pg.wait_for_selector("#view-os:not([hidden])")
        pg.click('#ostabs [data-tab="sys"]')
        pg.wait_for_selector("#os-bundle")
        return pg

    def test_import_shows_a_preview_changes_nothing_until_apply_then_export_has_it(self):
        home = os.path.join(self.tmp, "home")
        f = os.path.join(home, "in.json")
        with open(f, "w") as fh:
            json.dump(BUNDLE, fh)
        skill = os.path.join(home, ".agx", "skills", "from-elsewhere", "SKILL.md")
        pg = self.system()
        pg.set_input_files("#os-bundle-file", f)
        pg.wait_for_selector('[aria-label="What the import would do"]')
        text = pg.inner_text('[aria-label="What the import would do"]')
        self.assertIn("add skill from-elsewhere", text)
        self.assertIn("add tool server notes", text)
        self.assertIn("echo hello", text)
        self.assertIn("needs NOTES_TOKEN", text)
        self.assertFalse(os.path.exists(skill))                         # shown, not done
        pg.click('[data-os="bundleCancel"]')
        pg.wait_for_selector('[aria-label="What the import would do"]', state="detached")
        self.assertFalse(os.path.exists(skill))
        pg.set_input_files("#os-bundle-file", f)
        pg.wait_for_selector('[data-os="bundleApply"]')
        pg.click('[data-os="bundleApply"]')
        pg.wait_for_selector("#toast:has-text('Applied 2')")
        self.assertTrue(os.path.isfile(skill))
        with open(os.path.join(home, ".agx", "mcp.json")) as fh:
            self.assertFalse(json.load(fh)["mcpServers"]["notes"]["trust"])
        with pg.expect_download() as dl:
            pg.click('[data-os="bundleExport"]')
        with open(dl.value.path()) as fh:
            exported = json.load(fh)
        self.assertIn("from-elsewhere", [s["name"] for s in exported["skills"]])
        self.assertEqual(exported["mcp_servers"]["notes"]["env"], {"NOTES_TOKEN": ""})

    def test_a_file_that_is_not_a_bundle_is_refused_in_the_page(self):
        f = os.path.join(self.tmp, "home", "no.json")
        with open(f, "w") as fh:
            fh.write('{"hello": 1}')
        pg = self.system()
        pg.set_input_files("#os-bundle-file", f)
        pg.wait_for_selector("#toast:has-text('not an AGX bundle')")
        self.assertEqual(pg.locator('[aria-label="What the import would do"]').count(), 0)


if __name__ == "__main__":
    unittest.main()
