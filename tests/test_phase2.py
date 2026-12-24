"""Offline tests for Phase 2 integrations: LocalAI, MCP catalog, Docling/Markdown file analysis,
Agent-Reach URL extractors, AnythingLLM-style project RAG, TrendRadar, and CrewAI/AutoGPT workflows.
"""
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import agent
import crews
import fileanalyze
import knowledge
import mcpclient
import providers
import routines
import trends
import workspace


class TestLocalAIProvider(unittest.TestCase):
    def test_localai_registered_with_all_tiers(self):
        cfg = providers.PROVIDERS["localai"]
        self.assertTrue(cfg["local"])
        self.assertTrue(cfg["openai_local"])
        self.assertEqual(set(cfg["tiers"]), set(providers.TIERS))
        self.assertIn("localai", providers.ORDER["big"])
        self.assertIn("localai", providers.RECOMMEND["cyber"]["order"])

    def test_localai_models_filters_audio_and_embeddings(self):
        fake = {"data": [
            {"id": "qwen2.5-coder-7b"},
            {"id": "whisper-1"},
            {"id": "piper-en"},
            {"id": "nomic-embed-text"},
            {"id": "llava-vision"},
        ]}
        with mock.patch.object(providers, "_http", return_value=fake):
            chat_only = providers.localai_models(include_audio=False)
            all_ids = providers.localai_models(include_audio=True)
        self.assertEqual(chat_only, ["qwen2.5-coder-7b", "llava-vision"])
        self.assertIn("whisper-1", all_ids)
        self.assertIn("nomic-embed-text", all_ids)

    def test_localai_call_routes_openai_completions_not_ollama(self):
        seen = {}
        def fake_stream(url, body, key, idle):
            seen.update(url=url, model=body["model"], idle=idle)
            return "hello from localai"
        with mock.patch.object(providers, "_stream", side_effect=fake_stream), \
             mock.patch.object(providers, "record_usage"):
            out = providers.call("localai", "llama-3.2", [{"role": "user", "content": "hi"}])
        self.assertEqual(out, "hello from localai")
        self.assertTrue(seen["url"].endswith("/v1/chat/completions"))
        self.assertGreaterEqual(seen["idle"], 900)


class TestMCPCatalog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.orig_cfg = mcpclient.CONFIG
        mcpclient.CONFIG = os.path.join(self.tmp, "mcp.json")

    def tearDown(self):
        mcpclient.close()
        mcpclient.CONFIG = self.orig_cfg
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_catalog_install_and_remove(self):
        res = mcpclient.install_preset("filesystem", cwd=self.tmp)
        self.assertEqual(res["command"], "npx")
        self.assertIn(os.path.realpath(self.tmp), res["args"][-1])
        cat = mcpclient.catalog(cwd=self.tmp)
        fs = next(c for c in cat if c["id"] == "filesystem")
        self.assertTrue(fs["installed"])
        ws_cat = workspace.ACTIONS["ws_mcp_catalog"]({"cwd": self.tmp})
        self.assertTrue(ws_cat["ok"])
        rm = workspace.ACTIONS["ws_mcp_remove"]({"id": "filesystem"})
        self.assertTrue(rm["ok"])


class TestFileAnalyzeDocling(unittest.TestCase):
    def test_csv_and_html_markdown(self):
        csv_text, k = fileanalyze.analyze_bytes(b"name,score\nalice,99\nbob,85\n", "grades.csv")
        self.assertEqual(k, "csv")
        self.assertIn("| name | score |", csv_text)
        self.assertIn("| alice | 99 |", csv_text)

        html_text, hk = fileanalyze.analyze_bytes(b"<html><body><h1>Title</h1><ul><li>Item</li></ul></body></html>", "p.html")
        self.assertEqual(hk, "html")
        self.assertIn("# Title", html_text)
        self.assertIn("- Item", html_text)

    def test_docling_hook_used_when_available(self):
        with mock.patch.object(fileanalyze, "_docling_markdown", return_value="# Parsed by Docling"):
            txt, kind = fileanalyze.analyze_bytes(b"%PDF-1.4 fake", "doc.pdf")
        self.assertEqual(kind, "pdf")
        self.assertEqual(txt, "# Parsed by Docling")


class TestAgentReachExtractors(unittest.TestCase):
    def test_github_reddit_arxiv_and_rss_extractors(self):
        def fake_fetch(url):
            if url == "https://api.github.com/repos/foo/bar":
                return json.dumps({"full_name": "foo/bar", "description": "desc", "stargazers_count": 42, "language": "Python"}).encode()
            if url == "https://api.github.com/repos/foo/bar/readme":
                return json.dumps({"content": base64.b64encode(b"# README\nWorks cleanly.").decode()}).encode()
            if "reddit.com/r/python/comments/123.json" in url:
                return json.dumps([
                    {"data": {"children": [{"data": {"title": "Python post", "subreddit": "python", "author": "op", "score": 10, "selftext": "Hello body"}}]}},
                    {"data": {"children": [{"data": {"author": "c1", "score": 5, "body": "Great comment"}}]}},
                ]).encode()
            if "export.arxiv.org" in url:
                return b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Paper X</title><summary>Abstract Y</summary><author><name>Alice</name></author></entry></feed>'
            if url == "https://example.com/feed.xml":
                return b'<rss><channel><title>Feed Z</title><item><title>News 1</title><link>https://example.com/1</link><description>Brief</description></item></channel></rss>'
            if url == "https://example.com/cf":
                return b"<html><title>Just a moment...</title><script src='/cdn-cgi/challenge-platform/'></script></html>"
            raise AssertionError("unexpected url " + url)

        with mock.patch("api._fetch", side_effect=fake_fetch):
            gh = agent.read_url("https://github.com/foo/bar")
            self.assertEqual(gh["source"], "github")
            self.assertIn("Works cleanly", gh["text"])
            rd = agent.read_url("https://www.reddit.com/r/python/comments/123")
            self.assertEqual(rd["source"], "reddit")
            self.assertIn("Great comment", rd["text"])
            ax = agent.read_url("https://arxiv.org/abs/2501.00001")
            self.assertEqual(ax["source"], "arxiv")
            self.assertIn("Abstract Y", ax["text"])
            rss = agent.read_url("https://example.com/feed.xml")
            self.assertTrue(rss["feed"])
            self.assertIn("News 1", rss["text"])
            cf = agent.read_url("https://example.com/cf")
            self.assertIn("anti-bot", cf["error"])


class TestKnowledgeAndTrendsAndCrews(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.orig_proj = agent.PROJECTS
        self.orig_state = providers.STATE
        providers.STATE = self.tmp
        agent.PROJECTS = os.path.join(self.tmp, "projects")

    def tearDown(self):
        agent.PROJECTS = self.orig_proj
        providers.STATE = self.orig_state
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_knowledge_index_and_search(self):
        proj = agent.create_project("demo-rag", "build search")
        with open(os.path.join(proj["files"], "arch.md"), "w", encoding="utf-8") as f:
            f.write("# Vector Store\nAGX uses SQLite FTS5 hybrid BM25 + cosine scoring for fast offline search.\n")
        with open(os.path.join(proj["files"], "server.py"), "w", encoding="utf-8") as f:
            f.write("def start_hyprland_hud():\n    return 'ready'\n")
        idx = workspace.ACTIONS["ws_project_index"]({"slug": "demo-rag"})
        self.assertTrue(idx["ok"])
        self.assertEqual(idx["docs"], 2)
        res = workspace.ACTIONS["ws_project_search"]({"slug": "demo-rag", "query": "hybrid BM25 SQLite"})
        self.assertTrue(res["hits"])
        self.assertEqual(res["hits"][0]["path"], "arch.md")
        # Incremental skip on second run without changes
        idx2 = knowledge.index_files(project="demo-rag")
        self.assertEqual(idx2["indexed"], 0)
        self.assertEqual(idx2["skipped"], 2)

    def test_trends_watch_and_routine_templates(self):
        rss = '<rss><channel><title>Tech</title><item><title>LocalAI v3 Release</title><link>https://x/1</link><description>Voice &amp; MCP updates</description></item><item><title>Ad Spam</title><link>https://x/2</link><description>buy now</description></item></channel></rss>'
        with mock.patch("trends._fetch_bytes", return_value=rss.encode()):
            res = workspace.ACTIONS["ws_trends"]({"keywords": ["localai", "mcp"], "exclude": ["spam"], "feeds": ["https://example.com/rss.xml"]})
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 1)
        self.assertIn("LocalAI v3 Release", res["markdown"])
        tpl = workspace.ACTIONS["ws_routine_templates"]({})
        self.assertTrue(tpl["templates"])

    def test_crew_handoff_and_goal_loop(self):
        calls = []
        def fake_runner(prompt, **kwargs):
            calls.append(kwargs.get("role") or f"phase-{kwargs.get('phase')}")
            return {"text": f"done by {calls[-1]}" + (" [GOAL_COMPLETE]" if kwargs.get("phase") == 2 else ""),
                    "steps": ["read_file"], "model": "mock/test"}

        cr = crews.run_crew("audit login flow", preset="code_audit", runner=fake_runner)
        self.assertTrue(cr["ok"])
        self.assertEqual(len(cr["stages"]), 3)
        self.assertEqual(calls, ["Code Mapper", "Security & Quality Auditor", "Remediation Lead"])

        calls.clear()
        gl = crews.run_goal("finish check", max_phases=4, runner=fake_runner)
        self.assertTrue(gl["completed"])
        self.assertEqual(len(gl["phases"]), 2)
        self.assertEqual(calls, ["phase-1", "phase-2"])

    def test_crews_debate_and_langgraph_checkpoint_resume(self):
        enum_presets = agent.TOOLS["crew_run"]["function"]["parameters"]["properties"]["preset"]["enum"]
        self.assertIn("debate", enum_presets)
        roles_seen = []

        def debate_runner(prompt, **kwargs):
            roles_seen.append(kwargs.get("role"))
            return {"text": f"{kwargs.get('role')} view", "steps": [], "model": "mock/test"}

        db = crews.run_crew("compare caching", preset="debate", runner=debate_runner)
        self.assertTrue(db["ok"])
        self.assertEqual(roles_seen, ["Proposer", "Critic", "Judge"])

        visited = []
        fail_b = [True]

        def graph_runner(prompt, **kwargs):
            node_tag = prompt.splitlines()[0]
            visited.append(node_tag)
            if "BNode" in node_tag and fail_b[0]:
                fail_b[0] = False
                return {"answer": "", "error": "transient boom", "steps": []}
            return {"answer": f"out:{node_tag}", "error": "", "steps": []}

        nodes = [
            {"id": "a", "role": "ANode", "task": "step A for {goal}"},
            {"id": "b", "role": "BNode", "task": "step B for {goal}"},
            {"id": "c", "role": "CNode", "task": "step C for {goal}"},
        ]
        r1 = crews.run_graph("deploy service", nodes, graph_id="g_resume_test", runner=graph_runner)
        self.assertFalse(r1["ok"])
        self.assertEqual(r1["done_nodes"], ["a"])
        self.assertTrue(os.path.isfile(r1["state_file"]))

        visited.clear()
        r2 = crews.run_graph("deploy service", nodes, graph_id="g_resume_test", runner=graph_runner)
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["done_nodes"], ["a", "b", "c"])
        self.assertEqual(visited, ["Node: BNode", "Node: CNode"])

    def test_run_command_bwrap_and_chroma_boost(self):
        proc = subprocess.Popen([sys.executable, "-c", "print('sandboxed-ok')"], stdout=subprocess.PIPE)
        with mock.patch("agent.shutil.which", return_value="/usr/bin/bwrap"), \
             mock.patch("agent.subprocess.Popen", return_value=proc) as popen:
            res = agent.run_command("echo hi", root=self.tmp, sandbox=True)
        self.assertEqual((res["exit"], res["stdout"].strip()), (0, "sandboxed-ok"))
        self.assertTrue(res.get("sandboxed"))
        argv = popen.call_args[0][0]
        self.assertEqual(argv[0], "bwrap")
        self.assertIn("--unshare-net", argv)

        proj = agent.create_project("demo-chroma", "chroma search")
        with open(os.path.join(proj["files"], "notes.md"), "w", encoding="utf-8") as f:
            f.write("# Telemetry\nArc reactor telemetry loop.\n")
        knowledge.index_files(project="demo-chroma")
        with mock.patch("knowledge._chroma_query", return_value=[
            {"path": "notes.md", "heading": "Telemetry", "chunk": 0, "score": 1.25, "snippet": "Arc reactor telemetry loop."}
        ]):
            res = knowledge.search("telemetry loop", project="demo-chroma", auto_index=False)
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["hits"][0]["score"], 1.25)


if __name__ == "__main__":
    unittest.main()

