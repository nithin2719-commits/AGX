"""search_spill: the model finds the passage it needs in output too long to read."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agent
from agx_env.agents import spill_index
from agx_env.agents.coding import spill_large_output


class SpillSearch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old = os.environ.get("AGX_STATE_DIR")
        os.environ["AGX_STATE_DIR"] = self.tmp.name
        self.addCleanup(lambda: os.environ.pop("AGX_STATE_DIR") if old is None else os.environ.__setitem__("AGX_STATE_DIR", old))

    def spill(self, text, label="t"):
        return spill_large_output(text, threshold=100, label=label)["spill_path"]

    def test_finds_the_passage_with_the_answer_and_not_the_filler(self):
        filler = "".join(f"line {i}: nothing to see here, all fine\n" for i in range(3000))
        path = self.spill(filler + "ERROR: database connection refused on port 5432\n" + filler)
        r = spill_index.search("database connection refused")
        self.assertTrue(r["ok"])
        self.assertIn("port 5432", r["matches"][0]["text"])
        self.assertEqual(r["matches"][0]["path"], path)
        self.assertLessEqual(len(r["matches"]), spill_index.MAX_RESULTS)

    def test_the_offset_leads_to_the_text_read_spill_slice_returns(self):
        from agx_env.agents.coding import read_spill_slice
        path = self.spill("a" * 3000 + "\nthe needle is here\n" + "b" * 3000)
        m = spill_index.search("needle")["matches"][0]
        got = read_spill_slice(path, m["offset"], spill_index.PASSAGE + 100)
        self.assertIn("needle", str(got))

    def test_can_be_limited_to_one_file_and_notices_new_and_removed_files(self):
        a = self.spill("alpha secret word " * 50, "a")
        b = self.spill("beta secret word " * 50, "b")
        self.assertEqual({m["path"] for m in spill_index.search("secret")["matches"]}, {a, b})
        self.assertEqual({m["path"] for m in spill_index.search("secret", path=b)["matches"]}, {b})
        os.remove(a)
        self.assertEqual({m["path"] for m in spill_index.search("secret")["matches"]}, {b})

    def test_punctuation_and_empty_queries_do_not_break_it(self):
        self.spill("some text with words " * 20)
        self.assertTrue(spill_index.search('words" OR (*) NEAR')["ok"])
        self.assertFalse(spill_index.search("   ")["ok"])
        self.assertEqual(spill_index.search("zzzzqqq")["matches"], [])

    def test_the_tool_is_offered_and_wired_into_the_agent(self):
        self.assertIn("search_spill", agent.TOOLS)
        self.assertIn("search_spill", agent.PLAN_TOOLS)
        self.spill("the quick brown fox jumps " * 20)
        r = agent.run_tool("search_spill", {"query": "brown fox"})
        self.assertTrue(r["matches"], r)


if __name__ == "__main__":
    unittest.main()
