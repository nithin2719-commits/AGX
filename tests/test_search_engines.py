"""Web search: the order of the engines, a stopped SearXNG that is started again without holding anything up, and
DuckDuckGo's page read right. Nothing touches the network."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import agent
import localsearch

PAGE = '''<div class="result results_links results_links_deep result--ad "><h2><a rel="nofollow" class="result__a" href="https://ads.example/x">Buy</a></h2></div>
<div class="result results_links results_links_deep web-result "><h2 class="result__title">
<a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.python.org%2Fdownloads%2F&amp;rut=1">Download <b>Python</b> &amp; more</a></h2>
<a class="result__snippet" href="//x">The <b>latest</b> release</a></div>
<div class="result results_links web-result "><a rel="nofollow" class="result__a" href="https://docs.python.org/3/">Docs</a></div>'''


class Reply:
    def __init__(self, body):
        self.body = body.encode()

    def read(self, n=-1):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Engines(unittest.TestCase):
    def setUp(self):
        mock.patch.dict(os.environ, {"SEARXNG_URL": localsearch.URL}).start()
        for k in ("TAVILY_API_KEY", "BRAVE_API_KEY", "AGX_OFFLINE"):
            os.environ.pop(k, None)
        mock.patch.object(agent.providers, "is_offline", return_value=False).start()
        mock.patch.dict(agent._DDG, {"at": 0.0}).start()
        self.addCleanup(mock.patch.stopall)

    def test_duckduckgo_results_are_read_without_ads_or_redirects(self):
        with mock.patch.object(agent.urllib.request, "urlopen", return_value=Reply(PAGE)):
            got = agent._search_duckduckgo("python")
        self.assertEqual([r["url"] for r in got], ["https://www.python.org/downloads/", "https://docs.python.org/3/"])
        self.assertEqual(got[0]["title"], "Download Python & more")
        self.assertEqual(got[0]["snippet"], "The latest release")

    def test_a_stopped_searxng_is_woken_and_the_next_engine_answers_now(self):
        found = [{"title": "t", "url": "https://x", "snippet": ""}]
        with mock.patch.object(agent, "_search_searxng", side_effect=OSError("refused")), \
                mock.patch.object(agent, "_search_duckduckgo", return_value=found), \
                mock.patch.object(localsearch, "wake") as wake:
            self.assertEqual(agent.web_search("x"), {"engine": "DuckDuckGo", "results": found})
        wake.assert_called_once()

    def test_wake_only_touches_the_engine_set_up_here_and_not_every_time(self):
        with mock.patch.dict(localsearch._WAKE, {"at": 0.0, "thread": None}), \
                mock.patch.object(localsearch, "answers", return_value=False), \
                mock.patch.object(localsearch, "setup") as setup:
            with mock.patch.dict(os.environ, {"SEARXNG_URL": "https://search.example.org"}):
                self.assertFalse(localsearch.wake())              # someone else's server
            self.assertTrue(localsearch.wake())
            localsearch._WAKE["thread"].join(3)
            self.assertFalse(localsearch.wake())
        setup.assert_called_once()

    def test_podman_is_used_when_docker_is_off(self):
        def fake(cmd, **k):
            return mock.Mock(returncode=0 if cmd[0] == "podman" else 1, stderr="failed to connect", stdout="")
        with mock.patch.dict(localsearch._ENGINE, {"name": "", "at": 0.0}), \
                mock.patch.object(localsearch.shutil, "which", return_value="/usr/bin/x"), \
                mock.patch.object(localsearch.subprocess, "run", fake):
            self.assertEqual(localsearch.engine(), "podman")


if __name__ == "__main__":
    unittest.main()
