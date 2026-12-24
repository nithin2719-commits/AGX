"""Installing skills from a folder of Markdown skills, with the licence kept and nothing overwritten."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agent
from agx_env.agents import skillpack

REAL = os.path.expanduser("~/agx-4.2-refs/wshobson--agents")


def read(path):
    with open(path) as fh:
        return fh.read()


def skill(root, plugin, name, desc="Does a thing. Use when asked.", body="# Title\n\nDo it well.\n", extra=""):
    d = os.path.join(root, "plugins", plugin, "skills", name)
    os.makedirs(os.path.join(d, "references"), exist_ok=True)
    with open(os.path.join(d, "SKILL.md"), "w") as fh:
        fh.write(f"---\nname: {name}\ndescription: {desc}\n{extra}---\n\n{body}")
    with open(os.path.join(d, "references", "more.md"), "w") as fh:
        fh.write("not copied")


class Pack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src, self.dest = os.path.join(self.tmp.name, "src"), os.path.join(self.tmp.name, "dest")
        os.makedirs(self.src)
        with open(os.path.join(self.src, "LICENSE"), "w") as fh:
            fh.write("MIT License\n\nCopyright (c) 2024 Someone Real\n")
        skill(self.src, "web", "api-design", extra="allowed-tools: Read\n")
        skill(self.src, "web", "css-layout")
        skill(self.src, "ops", "BadName!")
        skill(self.src, "ops", "no-desc", desc="")

    def test_scan_lists_skills_and_flags_the_ones_it_would_refuse(self):
        rows = {r["name"]: r for r in skillpack.scan(self.src)}
        self.assertTrue(rows["api-design"]["ok"] and rows["css-layout"]["ok"])
        self.assertFalse(rows["badname!"]["ok"])
        self.assertFalse(rows["no-desc"]["ok"])
        self.assertEqual(rows["api-design"]["plugin"], "web")

    def test_install_copies_only_skill_md_with_its_source_and_keeps_the_licence(self):
        r = skillpack.install(self.src, ["api-design"], dest=self.dest, origin="example/skills")
        self.assertEqual(r["installed"], ["api-design"])
        text = read(os.path.join(self.dest, "api-design", "SKILL.md"))
        self.assertIn("source: example/skills (web)", text)
        self.assertIn("Do it well.", text)
        self.assertNotIn("allowed-tools", text)
        self.assertFalse(os.path.exists(os.path.join(self.dest, "api-design", "references")))
        self.assertIn("Copyright (c) 2024 Someone Real", read(os.path.join(self.dest, "THIRD_PARTY_NOTICES.md")))

    def test_the_licence_is_written_once_per_source_and_existing_skills_are_kept(self):
        skillpack.install(self.src, ["api-design"], dest=self.dest, origin="example/skills")
        with open(os.path.join(self.dest, "api-design", "SKILL.md"), "a") as fh:
            fh.write("my own edit\n")
        r = skillpack.install(self.src, ["api-design", "css-layout"], dest=self.dest, origin="example/skills")
        self.assertEqual((r["installed"], r["kept"]), (["css-layout"], ["api-design"]))
        self.assertIn("my own edit", read(os.path.join(self.dest, "api-design", "SKILL.md")))
        self.assertEqual(read(os.path.join(self.dest, "THIRD_PARTY_NOTICES.md")).count("Someone Real"), 1)
        self.assertEqual(skillpack.install(self.src, ["api-design"], dest=self.dest, origin="example/skills", force=True)["installed"], ["api-design"])

    def test_refuses_bad_names_unknown_names_and_a_source_without_a_licence(self):
        r = skillpack.install(self.src, ["badname!", "no-desc", "ghost", "../../etc"], dest=self.dest)
        self.assertEqual(r["installed"], [])
        self.assertEqual(len(r["refused"]), 4)
        os.remove(os.path.join(self.src, "LICENSE"))
        self.assertFalse(skillpack.install(self.src, ["api-design"], dest=self.dest)["ok"])

    def test_a_linked_skill_file_is_ignored(self):
        secret = os.path.join(self.tmp.name, "secret.md")
        with open(secret, "w") as fh:
            fh.write("---\nname: sneaky\ndescription: x\n---\npassword hunter2")
        d = os.path.join(self.src, "plugins", "web", "skills", "sneaky")
        os.makedirs(d)
        os.symlink(secret, os.path.join(d, "SKILL.md"))
        self.assertNotIn("sneaky", [r["name"] for r in skillpack.scan(self.src)])

    def test_agx_can_use_an_installed_skill(self):
        skillpack.install(self.src, ["api-design"], dest=self.dest)
        old = agent.SKILL_DIRS
        agent.SKILL_DIRS = [self.dest]
        try:
            self.assertIn("Do it well.", agent.use_skill("api-design")["instructions"])
            self.assertEqual(agent.skills()["api-design"]["description"], "Does a thing. Use when asked.")
        finally:
            agent.SKILL_DIRS = old

    @unittest.skipUnless(os.path.isfile(os.path.join(REAL, "LICENSE")), "the wshobson/agents clone is not here")
    def test_the_real_wshobson_skills_scan_and_install(self):
        rows = skillpack.scan(REAL)
        ok = [r for r in rows if r["ok"]]
        self.assertGreater(len(rows), 150)
        self.assertGreater(len(ok), 100, f"only {len(ok)} of {len(rows)} would install")
        r = skillpack.install(REAL, [ok[0]["name"], ok[1]["name"]], dest=self.dest, origin="wshobson/agents")
        self.assertEqual(len(r["installed"]), 2)
        self.assertIn("Seth Hobson", read(os.path.join(self.dest, "THIRD_PARTY_NOTICES.md")))
        old = agent.SKILL_DIRS
        agent.SKILL_DIRS = [self.dest]
        try:
            self.assertTrue(agent.use_skill(ok[0]["name"])["instructions"].strip())
        finally:
            agent.SKILL_DIRS = old


if __name__ == "__main__":
    unittest.main()
