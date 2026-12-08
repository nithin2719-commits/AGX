#!/usr/bin/env python3
"""Topic & trend monitoring inspired by TrendRadar.

Fetches RSS/Atom/JSON feeds plus public Hacker News, GitHub, and arXiv endpoints,
matches keyword / phrase / exclusion rules cleanly without external dependencies,
and produces ranked Markdown digests for AGX chats and scheduled routines.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

_UA = "AGX/1.0 (+https://github.com/nithin2719-commits/AGX)"

DEFAULT_SOURCES = {
    "hn": {"label": "Hacker News Top", "kind": "hn"},
    "github-ai": {"label": "GitHub AI / Agents", "kind": "github", "query": "topic:ai-agents"},
    "arxiv-ai": {"label": "arXiv cs.AI", "kind": "rss", "url": "https://rss.arxiv.org/rss/cs.AI"},
}


def _fetch_bytes(url, timeout=15):
    import api
    return api._fetch(url)


def _fetch_json(url, timeout=15):
    return json.loads(_fetch_bytes(url, timeout=timeout).decode("utf-8", "replace"))


def parse_rss_items(text, source_name="feed", limit=25):
    """Parse RSS 2.0, Atom, or JSON Feed text into normalized item dicts."""
    stripped = (text or "").lstrip()
    items = []
    if stripped.startswith("{"):
        try:
            jf = json.loads(stripped)
            for it in (jf.get("items") or [])[:limit]:
                items.append({
                    "title": (it.get("title") or "").strip(),
                    "url": (it.get("url") or "").strip(),
                    "source": source_name,
                    "published": (it.get("date_published") or "")[:16],
                    "summary": re.sub(r"<[^>]+>", "", it.get("summary") or it.get("content_text") or "")[:300].strip(),
                })
            return [i for i in items if i["title"] or i["url"]]
        except ValueError:
            return []
    try:
        root = ET.fromstring(stripped)
    except ET.ParseError:
        return []
    tag = root.tag.rsplit("}", 1)[-1].lower()
    if tag == "rss":
        ch = root.find("channel")
        if ch is not None:
            for item in ch.findall("item")[:limit]:
                items.append({
                    "title": (item.findtext("title") or "").strip(),
                    "url": (item.findtext("link") or "").strip(),
                    "source": source_name,
                    "published": (item.findtext("pubDate") or "").strip()[:16],
                    "summary": re.sub(r"<[^>]+>", "", item.findtext("description") or "")[:300].strip(),
                })
    elif tag == "feed":
        ns = {"a": root.tag[1:root.tag.index("}")]} if root.tag.startswith("{") else {}
        p = "a:" if ns else ""
        for entry in root.findall(f"{p}entry", namespaces=ns)[:limit]:
            link_el = entry.find(f"{p}link", namespaces=ns)
            href = link_el.attrib.get("href", "") if link_el is not None else ""
            pub = (entry.findtext(f"{p}updated", namespaces=ns)
                   or entry.findtext(f"{p}published", namespaces=ns) or "").strip()[:16]
            summ = (entry.findtext(f"{p}summary", namespaces=ns)
                    or entry.findtext(f"{p}content", namespaces=ns) or "")
            items.append({
                "title": (entry.findtext(f"{p}title", namespaces=ns) or "").strip(),
                "url": href,
                "source": source_name,
                "published": pub,
                "summary": re.sub(r"<[^>]+>", "", summ)[:300].strip(),
            })
    return [i for i in items if i["title"] or i["url"]]


def _fetch_hn(limit=15):
    ids = _fetch_json("https://hacker-news.firebaseio.com/v0/topstories.json")
    out = []
    for sid in (ids or [])[:limit]:
        try:
            it = _fetch_json(f"https://hacker-news.firebaseio.com/v0/item/{int(sid)}.json")
            if isinstance(it, dict) and it.get("title"):
                out.append({
                    "title": it["title"].strip(),
                    "url": it.get("url") or f"https://news.ycombinator.com/item?id={sid}",
                    "source": "Hacker News",
                    "score": int(it.get("score") or 0),
                    "comments": int(it.get("descendants") or 0),
                    "summary": "",
                })
        except Exception:
            continue
    return out


def _fetch_github_trending(query="topic:ai-agents", limit=12):
    q = urllib.parse.urlencode({"q": query, "sort": "stars", "order": "desc", "per_page": min(limit, 25)})
    data = _fetch_json(f"https://api.github.com/search/repositories?{q}")
    out = []
    for repo in (data.get("items") or [])[:limit]:
        out.append({
            "title": repo.get("full_name") or "",
            "url": repo.get("html_url") or "",
            "source": "GitHub",
            "score": int(repo.get("stargazers_count") or 0),
            "summary": (repo.get("description") or "")[:300],
        })
    return out


def filter_and_rank(items, keywords=(), exclude=()):
    """TrendRadar-style keyword matching + exclusion filter + ranking score."""
    kws = [k.strip().lower() for k in (keywords or ()) if k and k.strip()]
    ex = [e.strip().lower() for e in (exclude or ()) if e and e.strip()]
    ranked = []
    for idx, item in enumerate(items):
        hay = f"{item.get('title', '')} {item.get('summary', '')}".lower()
        if any(e in hay for e in ex):
            continue
        matched = [k for k in kws if k in hay]
        if kws and not matched:
            continue
        base_score = len(matched) * 100.0 + float(item.get("score") or 0) * 0.05 - idx * 0.25
        ranked.append({**item, "matched": matched, "rank_score": round(base_score, 2)})
    ranked.sort(key=lambda r: r["rank_score"], reverse=True)
    return ranked


def watch(keywords=(), sources=None, feeds=(), exclude=(), limit=15):
    """Fetch selected trend/RSS sources, filter by keywords, and format a Markdown digest."""
    if isinstance(keywords, str):
        keywords = [k.strip() for k in re.split(r"[,;]+", keywords) if k.strip()]
    if isinstance(exclude, str):
        exclude = [e.strip() for e in re.split(r"[,;]+", exclude) if e.strip()]
    if isinstance(feeds, str):
        feeds = [f.strip() for f in re.split(r"[,\s]+", feeds) if f.strip()]
    src_list = sources if sources is not None else (["hn"] if not feeds else [])
    if isinstance(src_list, str):
        src_list = [s.strip() for s in re.split(r"[,;\s]+", src_list) if s.strip()]

    collected, errors = [], []
    per_limit = max(6, min(int(limit or 15), 30))
    for s in src_list:
        try:
            if s == "hn":
                collected += _fetch_hn(limit=per_limit)
            elif s in ("github", "github-ai"):
                q = (" ".join(keywords[:3]) + " stars:>50").strip() if keywords else "topic:ai-agents"
                collected += _fetch_github_trending(query=q, limit=per_limit)
            elif s in DEFAULT_SOURCES and DEFAULT_SOURCES[s]["kind"] == "rss":
                txt = _fetch_bytes(DEFAULT_SOURCES[s]["url"]).decode("utf-8", "replace")
                collected += parse_rss_items(txt, source_name=DEFAULT_SOURCES[s]["label"], limit=per_limit)
            elif s.startswith(("http://", "https://")):
                txt = _fetch_bytes(s).decode("utf-8", "replace")
                collected += parse_rss_items(txt, source_name=urllib.parse.urlsplit(s).hostname or "RSS", limit=per_limit)
        except Exception as e:
            errors.append(f"{s}: {str(e)[:80]}")
    for u in feeds or ():
        if not u.startswith(("http://", "https://")):
            continue
        try:
            txt = _fetch_bytes(u).decode("utf-8", "replace")
            collected += parse_rss_items(txt, source_name=urllib.parse.urlsplit(u).hostname or "RSS", limit=per_limit)
        except Exception as e:
            errors.append(f"{u}: {str(e)[:80]}")

    seen_urls = set()
    deduped = []
    for it in collected:
        key = (it.get("url") or it.get("title") or "").strip()
        if not key or key in seen_urls:
            continue
        seen_urls.add(key)
        deduped.append(it)

    ranked = filter_and_rank(deduped, keywords=keywords, exclude=exclude)[:limit]
    lines = [f"## TrendRadar Digest ({len(ranked)} item{'s' if len(ranked) != 1 else ''})", ""]
    for i, it in enumerate(ranked, 1):
        meta = [it.get("source") or ""]
        if it.get("score"):
            meta.append(f"score {it['score']}")
        if it.get("matched"):
            meta.append("matched: " + ", ".join(it["matched"]))
        badge = " · ".join(m for m in meta if m)
        lines.append(f"{i}. [{it.get('title') or it.get('url')}]({it.get('url')})" + (f" ({badge})" if badge else ""))
        if it.get("summary"):
            lines.append(f"   {it['summary'][:200]}")
    return {
        "ok": True,
        "count": len(ranked),
        "items": ranked,
        "markdown": "\n".join(lines).strip(),
        **({"errors": errors} if errors else {}),
    }
