"""Offline tests for tgformat.py: Markdown to Telegram HTML, message splitting and plain text."""
import datetime as dt
import os
import re
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import tgformat as T


class TestTgFormat(unittest.TestCase):

    def assert_balanced(self, html_text: str):
        tags = re.findall(r'<(/?[a-zA-Z0-9_-]+)(?:\s+[^>]*)?>', html_text)
        stack = []
        for tag in tags:
            if tag.startswith('/'):
                t = tag[1:].lower()
                self.assertTrue(stack and stack[-1] == t, f"Mismatched tag </{t}> in: {html_text}")
                stack.pop()
            else:
                stack.append(tag.lower())
        self.assertEqual(stack, [], f"Unclosed tags {stack} in: {html_text}")

    def to_html(self, md: str) -> str:
        out = T.to_html(md)
        self.assert_balanced(out)
        return out

    def test_formatting_escaping_and_inline(self):
        res = self.to_html("**bold** __bold2__ *italic* _italic2_ ~~strike~~ `code` & < >")
        self.assertEqual(
            res,
            "<b>bold</b> <b>bold2</b> <i>italic</i> <i>italic2</i> <s>strike</s> <code>code</code> &amp; &lt; &gt;",
        )
        res_code = self.to_html("`x < y && y > z`")
        self.assertEqual(res_code, "<code>x &lt; y &amp;&amp; y &gt; z</code>")
        res_link = self.to_html("[Google](https://google.com?q=1&lang=en)")
        self.assertEqual(res_link, '<a href="https://google.com?q=1&amp;lang=en">Google</a>')

    def test_snake_case_and_math_untouched(self):
        res = self.to_html("snake_case_words and some_identifier with 2*3*4")
        self.assertEqual(res, "snake_case_words and some_identifier with 2*3*4")

    def test_fenced_code(self):
        res1 = self.to_html("```python\ndef foo():\n    return 1 < 2\n```")
        self.assertEqual(res1, '<pre><code class="language-python">def foo():\n    return 1 &lt; 2</code></pre>')
        res2 = self.to_html("```\nplain code\n```")
        self.assertEqual(res2, "<pre><code>plain code</code></pre>")
        res3 = self.to_html("```python\nx = 1\n*not italic*\n[not a link](http://example.com)")
        self.assertEqual(
            res3,
            '<pre><code class="language-python">x = 1\n*not italic*\n[not a link](http://example.com)</code></pre>',
        )

    def test_block_elements(self):
        self.assertEqual(self.to_html("# Heading 1"), "<b>Heading 1</b>")
        self.assertEqual(self.to_html("### Heading 3"), "<b>Heading 3</b>")
        bullets = "- item 1\n  - item 1.1\n    * item 1.1.1\n+ item 2\n1. num"
        exp_bullets = "• item 1\n  • item 1.1\n    • item 1.1.1\n• item 2\n1. num"
        self.assertEqual(self.to_html(bullets), exp_bullets)
        tasks = "- [ ] todo\n  - [x] done\n* [X] cap done"
        self.assertEqual(self.to_html(tasks), "☐ todo\n  ☑ done\n☑ cap done")
        quotes = "> line 1\n> line 2 **bold**\nregular"
        self.assertEqual(self.to_html(quotes), "<blockquote>line 1\nline 2 <b>bold</b></blockquote>\nregular")
        self.assertEqual(self.to_html("---\n***\n___"), "──────────\n──────────\n──────────")
        table = "| A | B |\n|---|---|\n| 1 | 2 |"
        self.assertEqual(self.to_html(table), "<pre>| A | B |\n| 1 | 2 |</pre>")

    def test_javascript_links_ignored(self):
        res = self.to_html("[click](javascript:alert(1))")
        self.assertEqual(res, "[click](javascript:alert(1))")
        self.assertNotIn("<a", res)

    def test_split_short_and_long_paragraph(self):
        self.assertEqual(T.split("<b>hello</b>"), ["<b>hello</b>"])
        long_para = "word " * 2000
        chunks = T.split(long_para, limit=500)
        self.assertTrue(len(chunks) > 1)
        for c in chunks:
            self.assertLessEqual(len(c), 500)
            self.assertTrue(c)

    def test_split_long_pre_block(self):
        code_lines = "\n".join(f"line_{i} = {i} * 2" for i in range(200))
        html_text = self.to_html(f"```python\n{code_lines}\n```")
        chunks = T.split(html_text, limit=400)
        self.assertTrue(len(chunks) > 1)
        for idx, c in enumerate(chunks):
            self.assertLessEqual(len(c), 400)
            self.assert_balanced(c)
            self.assertTrue(
                c.startswith('<pre><code class="language-python">'),
                f"Chunk {idx} does not start with <pre><code...>",
            )
            self.assertTrue(c.endswith("</code></pre>"))

    def test_split_never_splits_entity(self):
        base = "a" * 95 + "&amp;" + "b" * 95
        chunks = T.split(base, limit=100)
        for c in chunks:
            self.assertLessEqual(len(c), 100)
            self.assertNotIn("&am", c.replace("&amp;", ""))
            self.assertNotIn("mp;", c.replace("&amp;", ""))
        self.assertIn("&amp;", "".join(chunks))

    def test_plain(self):
        md = "# Header\n**bold** and _italic_ and `code`\n- [ ] task\n- item\n[Google](https://google.com)\n```\nx = 1\n```"
        res = T.plain(md)
        self.assertNotIn("<", res)
        self.assertNotIn(">", res)
        self.assertNotIn("**", res)
        self.assertNotIn("`", res)
        self.assertIn("Header", res)
        self.assertIn("Google (https://google.com)", res)
        self.assertIn("• item", res)
        self.assertIn("☐ task", res)
        self.assertIn("x = 1", res)


    def test_plain_keeps_comparisons_in_code(self):
        out = T.plain("```python\nif x < 3 and y > 2:\n    pass\n```\nand `a<b>c`")
        self.assertIn("if x < 3 and y > 2:", out)
        self.assertIn("a<b>c", out)

if __name__ == '__main__':
    unittest.main()
