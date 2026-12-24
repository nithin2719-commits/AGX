"""trends.py: what is searched for a topic, whole-word matching, and a ranking that is fair to every source. Offline."""
import json
import os
import sys
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import trends as T

RSS = """<rss version="2.0"><channel>%s</channel></rss>"""


def rss(*titles):
    return (RSS % "".join(f"<item><title>{t}</title><link>https://x.example/{i}</link></item>" for i, t in enumerate(titles))).encode()


class Trends(unittest.TestCase):
    def watch(self, web, **kw):
        """web: {part of an address: what it returns, or an error}"""
        self.asked = []

        def fetch(url, timeout=15):
            self.asked.append(urllib.parse.unquote_plus(url))
            for part, got in web.items():
                if part in self.asked[-1]:
                    if isinstance(got, Exception):
                        raise got
                    return got if isinstance(got, bytes) else json.dumps(got).encode()
            raise AssertionError(f"nobody should ask {url}")
        with mock.patch.object(T, "_fetch_bytes", fetch):
            return T.watch(**kw)

    def titles(self, r):
        return [i["title"] for i in r["items"]]

    def test_a_word_is_a_whole_word(self):
        for word, text, want in (("ai", "he said so", False), ("ai", "ai is here", True), ("llm", "small llms compared", True),
                                 ("cve", "cve-2026-1234 fixed", True), ("linux kernel", "the linux-kernel list", True),
                                 ("linux kernel", "linux has a kernel", False), ("c++", "modern c++ tips", True), ("go", "google", False)):
            self.assertEqual(T._has(word, text), want, (word, text))

    def test_each_topic_is_searched_for_and_not_only_the_front_page(self):
        r = self.watch({"query=linux&": {"hits": [{"title": "Linux 7.4 is out", "points": 90, "objectID": "1"},
                                                  {"title": "Lunix, a typo", "points": 500, "objectID": "2"}]},
                        "query=rust&": {"hits": [{"title": "Rust in the Linux kernel", "points": 5, "url": "https://r.example", "objectID": "3"}]}},
                       keywords="linux, rust")
        self.assertEqual(self.titles(r), ["Rust in the Linux kernel", "Linux 7.4 is out"])
        self.assertEqual(r["items"][1]["url"], "https://news.ycombinator.com/item?id=1")
        self.assertTrue(r["markdown"].startswith("## linux, rust (2 items)"))

    def test_without_a_topic_it_is_the_front_page_in_one_request(self):
        r = self.watch({"tags=front_page": {"hits": [{"title": "One", "points": 1, "objectID": "1"}, {"title": "Two", "points": 9, "objectID": "2"}]}})
        self.assertEqual((self.titles(r), len(self.asked)), (["Two", "One"], 1))

    def test_github_looks_for_any_of_the_topics_among_new_ones_then_busy_ones(self):
        repo = lambda n, stars: {"full_name": n, "stargazers_count": stars, "description": "a voice tool", "html_url": "https://g.example/" + n}
        r = self.watch({"created:>": {"items": [repo("new/one", 50)]}, "pushed:>": {"items": [repo("old/two", 9000)]}},
                       keywords=["voice", "linux kernel"], sources=["github"])
        self.assertIn('voice OR "linux kernel" created:>', self.asked[0])
        self.assertEqual(sorted(self.titles(r)), ["new/one", "old/two"])

    def test_no_source_crowds_out_the_others(self):
        hn = {"hits": [{"title": f"Agent story {i}", "points": 900 - i, "objectID": str(i)} for i in range(20)]}
        r = self.watch({"hn.algolia": hn, "arxiv": rss("An agent paper", "Another agent paper")}, keywords="agent", sources="hn, arxiv-ai", limit=6)
        self.assertEqual([i["source"] for i in r["items"]], ["Hacker News", "arXiv cs.AI"] * 2 + ["Hacker News"] * 2)

    def test_the_whole_feed_is_looked_through_for_a_topic(self):
        r = self.watch({"f.example": rss(*["Weather"] * 60, "Zebra crossing")}, keywords="zebra", feeds="https://f.example/rss")
        self.assertEqual(self.titles(r), ["Zebra crossing"])

    def test_exclusions_dead_sources_and_nothing_found_are_said(self):
        web = {"hn.algolia": {"hits": [{"title": "Linux on Windows", "points": 9, "objectID": "1"}]}, "arxiv": OSError("down")}
        r = self.watch(web, keywords="linux", exclude="windows", sources=["hn", "arxiv-ai", "nope"])
        self.assertEqual((r["count"], r["markdown"]), (0, "Nothing new about linux."))
        self.assertEqual(len(r["errors"]), 2)
        self.assertIn("arxiv-ai: down", r["errors"][0])
        self.assertIn("there is no source called that", r["errors"][1])


if __name__ == "__main__":
    unittest.main()
