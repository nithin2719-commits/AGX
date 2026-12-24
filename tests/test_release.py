"""The release automation: notes come from CHANGELOG.md, and the version in
agx.py always has a changelog section (CI checks the same)."""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(HERE, "scripts"), os.path.join(HERE, "src")]

import release_notes


class Notes(unittest.TestCase):
    TEXT = "# Changelog\n\n## [1.1.0] - 2026-10-18\n\n### Added\n- B\n\n## [1.0.0] - 2026-10-01\n\n- A\n"

    def test_one_section(self):
        self.assertEqual(release_notes.notes("1.1.0", self.TEXT), "### Added\n- B")
        self.assertEqual(release_notes.notes("1.0.0", self.TEXT), "- A")
        self.assertIsNone(release_notes.notes("2.0.0", self.TEXT))
        self.assertIsNone(release_notes.notes("1.1", self.TEXT))

    def test_current_version_is_in_the_changelog(self):
        with open(os.path.join(HERE, "src", "agx.py"), encoding="utf-8") as f:
            version = re.search(r'^VERSION = "([^"]+)"', f.read(), re.M).group(1)
        with open(os.path.join(HERE, "CHANGELOG.md"), encoding="utf-8") as f:
            self.assertTrue(release_notes.notes(version, f.read()), f"CHANGELOG.md needs a [{version}] section")


class Docs(unittest.TestCase):
    """What the guides say about the providers is what the code does."""

    def test_the_provider_order_and_count(self):
        import json
        import providers
        own = [p for p, c in providers.PROVIDERS.items() if not c.get("custom")]
        text = {}
        for name in ("README.md", "docs/ARCHITECTURE.md", "docs/MODELS.md"):
            with open(os.path.join(HERE, name), encoding="utf-8") as fh:
                text[name] = fh.read()
        self.assertIn(f"It knows {len(own)} places", text["README.md"])
        self.assertIn(f"defines {len(own)} provider", text["docs/ARCHITECTURE.md"])
        shown = re.sub(r"\s+", " ", text["docs/MODELS.md"])
        for tier, order in providers.ORDER.items():
            self.assertIn(f'`ORDER["{tier}"]`: `{json.dumps(order)}`', text["docs/ARCHITECTURE.md"])
            self.assertIn(f'"{tier}": [ ' + ", ".join(json.dumps(p) for p in order) + ", ]", shown)


if __name__ == "__main__":
    unittest.main()
