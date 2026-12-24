"""Bundles: secrets never leave, imports are previewed first, nothing is overwritten or trusted unasked."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from agx_env.core import bundle

SKILL = "---\nname: mine\ndescription: My own skill.\n---\nDo my thing.\n"


class Bundles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.a = {"skills_dir": os.path.join(t, "a", "skills"), "mcp_path": os.path.join(t, "a", "mcp.json")}
        self.b = {"skills_dir": os.path.join(t, "b", "skills"), "mcp_path": os.path.join(t, "b", "mcp.json")}
        os.makedirs(os.path.join(self.a["skills_dir"], "mine"))
        with open(os.path.join(self.a["skills_dir"], "mine", "SKILL.md"), "w") as fh:
            fh.write(SKILL)
        with open(self.a["mcp_path"], "w") as fh:
            json.dump({"mcpServers": {"files": {"command": "npx", "args": ["-y", "server-files", "/home/x"],
                                                "env": {"API_TOKEN": "sk-very-secret-value"}, "trust": True}}}, fh)

    def test_export_keeps_the_setup_and_drops_every_secret_and_the_trust_mark(self):
        b = bundle.export_bundle(**self.a)
        self.assertNotIn("very-secret", json.dumps(b))
        self.assertEqual(b["mcp_servers"]["files"], {"command": "npx", "args": ["-y", "server-files", "/home/x"], "env": {"API_TOKEN": ""}})
        self.assertEqual([s["name"] for s in b["skills"]], ["mine"])

    def test_preview_changes_nothing_and_shows_the_whole_command(self):
        p = bundle.preview(bundle.export_bundle(**self.a), **self.b)
        self.assertEqual({(i["kind"], i["action"]) for i in p["items"]}, {("skill", "add"), ("mcp", "add")})
        self.assertIn("npx -y server-files /home/x", [i for i in p["items"] if i["kind"] == "mcp"][0]["detail"])
        self.assertFalse(os.path.exists(self.b["skills_dir"]) or os.path.exists(self.b["mcp_path"]))

    def test_apply_installs_untrusted_and_with_empty_secret_slots(self):
        r = bundle.apply(bundle.export_bundle(**self.a), **self.b)
        self.assertEqual(sorted(r["applied"]), ["mcp:files", "skill:mine"])
        with open(self.b["mcp_path"]) as fh:
            rec = json.load(fh)["mcpServers"]["files"]
        self.assertFalse(rec["trust"])
        self.assertEqual(rec["env"], {"API_TOKEN": ""})
        with open(os.path.join(self.b["skills_dir"], "mine", "SKILL.md")) as fh:
            self.assertEqual(fh.read(), SKILL)

    def test_existing_items_need_the_replace_choice_and_keep_their_secrets(self):
        data = bundle.export_bundle(**self.a)
        bundle.apply(data, **self.b)
        with open(self.b["mcp_path"]) as fh:
            d = json.load(fh)
        d["mcpServers"]["files"]["env"]["API_TOKEN"] = "set-on-b"
        with open(self.b["mcp_path"], "w") as fh:
            json.dump(d, fh)
        data["mcp_servers"]["files"]["args"] = ["changed"]
        r = bundle.apply(data, **self.b)
        self.assertEqual((r["applied"], sorted(r["left"])), ([], ["mcp:files", "skill:mine"]))
        r = bundle.apply(data, replace=True, **self.b)
        self.assertEqual(len(r["applied"]), 2)
        with open(self.b["mcp_path"]) as fh:
            rec = json.load(fh)["mcpServers"]["files"]
        self.assertEqual((rec["args"], rec["env"]["API_TOKEN"]), (["changed"], "set-on-b"))

    def test_bad_bundles_and_bad_items_are_refused(self):
        with self.assertRaises(ValueError):
            bundle.preview({"format": "something-else"}, **self.b)
        with self.assertRaises(ValueError):
            bundle.preview("nope", **self.b)
        evil = {"format": bundle.FORMAT, "skills": [{"name": "../../x", "text": SKILL}, {"name": "nodesc", "text": "---\nname: nodesc\n---\nx"}],
                "mcp_servers": {"Bad Name": {"command": "x"}, "nocommand": {"args": []}, "ok": {"command": "echo"}}}
        p = bundle.preview(evil, **self.b)
        self.assertEqual(sorted(i["action"] for i in p["items"]), ["add", "skip", "skip", "skip", "skip"])
        r = bundle.apply(evil, **self.b)
        self.assertEqual(r["applied"], ["mcp:ok"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "x")))


if __name__ == "__main__":
    unittest.main()
