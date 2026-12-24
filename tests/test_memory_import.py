"""Importing a notes file into memory: paragraphs become memories, chat logs give their user messages, secrets are
scrubbed, the count is capped, and only files inside the home folder are read."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import memory_os


class Import(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.path.expanduser("~"), prefix=".agx-memtest-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "mem.db")

    def write(self, name, text):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def texts(self):
        return [m["content"] for m in memory_os.list_memories(db_path=self.db, limit=500)]

    def test_each_paragraph_becomes_a_memory_with_the_file_as_subject(self):
        p = self.write("notes.md", "The deploy key lives in the vault, not in git.\n\nshort\n\nStaging resets every night at two.\n")
        r = memory_os.import_file(p, db_path=self.db)
        self.assertEqual((r["ok"], r["added"], r["found"]), (True, 2, 2))      # "short" is too short to be a memory
        self.assertEqual(sorted(m["subject"] for m in memory_os.list_memories(db_path=self.db)), ["notes.md"] * 2)

    def test_a_chat_log_gives_only_what_the_user_said(self):
        lines = [{"message": {"role": "user", "content": "please keep the clock on 24 hour time"}},
                 {"message": {"role": "assistant", "content": "Okay, 24 hour time it is, noted."}},
                 {"role": "user", "content": [{"type": "text", "text": "and never touch production without asking"}]}]
        r = memory_os.import_file(self.write("s.jsonl", "\n".join(json.dumps(x) for x in lines) + "\nnot json\n"), db_path=self.db)
        self.assertEqual(r["added"], 2)
        self.assertFalse(any("noted" in t for t in self.texts()))

    def test_secrets_are_scrubbed(self):
        memory_os.import_file(self.write("k.txt", "my nvidia key is nvapi-abcdefghijklmnopqrstuvwxyz0123456789ABCDEF ok\n"), db_path=self.db)
        self.assertNotIn("abcdefghijklmnopqrstuvwxyz0123456789", " ".join(self.texts()))

    def test_it_stops_at_the_limit_and_says_so(self):
        p = self.write("big.txt", "\n\n".join(f"fact number {i} about the project layout" for i in range(80)))
        r = memory_os.import_file(p, db_path=self.db)
        self.assertEqual((r["added"], r["capped"]), (memory_os.IMPORT_MAX, True))

    def test_files_outside_home_or_missing_or_binary_are_refused(self):
        self.assertFalse(memory_os.import_file("/etc/passwd", db_path=self.db)["ok"])
        self.assertFalse(memory_os.import_file("", db_path=self.db)["ok"])
        self.assertFalse(memory_os.import_file(os.path.join(self.tmp.name, "nope.txt"), db_path=self.db)["ok"])
        b = os.path.join(self.tmp.name, "b.bin")
        with open(b, "wb") as fh:
            fh.write(b"\xff\xfe\x00\x80" * 50)
        self.assertFalse(memory_os.import_file(b, db_path=self.db)["ok"])


if __name__ == "__main__":
    unittest.main()
