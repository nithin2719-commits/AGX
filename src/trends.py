#!/usr/bin/env python3
"""Topic & trend monitoring inspired by TrendRadar.

Searches Hacker News, GitHub and arXiv (public addresses, no key) and any RSS, Atom or JSON feed for
your topics, matches whole words and phrases, and makes a ranked Markdown digest for AGX chats and
scheduled routines.
"""
import datetime as dt
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

_UA = "AGX/1.0 (+https://github.com/nithin2719-commits/AGX)"

DAYS = 7                    # how far back a topic is searched on Hacker News
NEW_DAYS = 45               # a repository younger than this is a new one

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


def _hn_items(data):
    return [{
        "title": (h.get("title") or "").strip(),
        "url": h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
        "source": "Hacker News",
        "score": int(h.get("points") or 0),
        "comments": int(h.get("num_comments") or 0),
        "published": str(h.get("created_at") or "")[:16],
        "summary": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h.get("story_text") or ""))).strip()[:300],
    } for h in (data.get("hits") or []) if h.get("title")]


def _fetch_hn(limit=15, keywords=()):
    """The front page, or the week's stories about each topic (one search a topic: words in one search must all match)."""
    base = "https://hn.algolia.com/api/v1/search?"
    if not keywords:
        return _hn_items(_fetch_json(base + urllib.parse.urlencode({"tags": "front_page", "hitsPerPage": max(limit, 30)})))
    since = f"created_at_i>{int(time.time()) - DAYS * 86400},points>1"
    with ThreadPoolExecutor(4) as pool:
        found = pool.map(lambda k: _hn_items(_fetch_json(base + urllib.parse.urlencode(
            {"tags": "story", "query": k, "hitsPerPage": 40, "numericFilters": since}))), list(keywords)[:8])
        return [it for part in found for it in part]


def _fetch_github_trending(query="", limit=12, keywords=()):
    """New repositories people are starring; with topics, those about any of them. Too few new ones: popular ones that
    are being worked on as well."""
    about = query or " OR ".join(f'"{k}"' if " " in k else k for k in list(keywords)[:5]) or "topic:ai-agents"
    day = lambda n: (dt.date.today() - dt.timedelta(days=n)).isoformat()
    out = []
    for when in (f"created:>{day(NEW_DAYS)}", f"pushed:>{day(7)} stars:>500"):
        q = urllib.parse.urlencode({"q": f"{about} {when}", "sort": "stars", "order": "desc", "per_page": min(max(limit, 10), 30)})
        out += [{
            "title": repo.get("full_name") or "",
            "url": repo.get("html_url") or "",
            "source": "GitHub",
            "score": int(repo.get("stargazers_count") or 0),
            "published": str(repo.get("created_at") or "")[:10],
            "summary": (repo.get("description") or "")[:300],
            "topics": " ".join(repo.get("topics") or []),
        } for repo in (_fetch_json(f"https://api.github.com/search/repositories?{q}").get("items") or [])]
        if len(out) >= 5:
            break
    return out


def _has(word, text):
    """word in text as a whole word or phrase, its plural too: "ai" is not in "said", "llm" is in "LLMs"."""
    words = re.sub(r"(?:\\ |[ ])+", r"[\\s-]+", re.escape(word))       # not inside the f-string: Python 3.10 and 3.11 refuse a backslash there
    return re.search(rf"(?<!\w){words}(?:e?s)?(?!\w)", text) is not None


def filter_and_rank(items, keywords=(), exclude=()):
    """The items about any of the keywords and none of the excluded ones, best first: how many topics an item is about,
    then how high it stands in its own source (points on Hacker News, stars on GitHub, the order of a feed)."""
    kws = [k.strip().lower() for k in (keywords or ()) if k and k.strip()]
    ex = [e.strip().lower() for e in (exclude or ()) if e and e.strip()]
    ranked = []
    for item in items:
        title, hay = str(item.get("title") or "").lower(), f"{item.get('title', '')} {item.get('summary', '')} {item.get('topics', '')}".lower()
        if any(_has(e, hay) for e in ex):
            continue
        matched = [k for k in kws if _has(k, hay)]
        if kws and not matched:
            continue
        ranked.append({**{k: v for k, v in item.items() if k != "topics"}, "matched": matched,
                       "rank_score": len(matched) * 100.0 + sum(20 for k in matched if _has(k, title))})
    for source in {r.get("source") for r in ranked}:
        own = sorted((r for r in ranked if r.get("source") == source), key=lambda r: -float(r.get("score") or 0))
        for i, r in enumerate(own):
            r["rank_score"] = round(r["rank_score"] + 90 * (1 - i / len(own)), 2)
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

    limit = max(1, min(int(limit or 15), 50))
    keywords = [str(k).strip() for k in keywords if str(k).strip()]
    per_feed = 400 if keywords else max(6, min(limit, 30))          # with topics, look through the whole feed for them

    def fetch(s):
        if s == "hn":
            return _fetch_hn(limit=limit, keywords=keywords)
        if s in ("github", "github-ai"):
            return _fetch_github_trending(limit=limit, keywords=keywords)
        if s in DEFAULT_SOURCES and DEFAULT_SOURCES[s]["kind"] == "rss":
            return parse_rss_items(_fetch_bytes(DEFAULT_SOURCES[s]["url"]).decode("utf-8", "replace"),
                                   source_name=DEFAULT_SOURCES[s]["label"], limit=per_feed)
        if s.startswith(("http://", "https://")):
            return parse_rss_items(_fetch_bytes(s).decode("utf-8", "replace"),
                                   source_name=urllib.parse.urlsplit(s).hostname or "RSS", limit=per_feed)
        raise ValueError(f"there is no source called that (try {', '.join(DEFAULT_SOURCES)} or the address of a feed)")

    collected, errors = [], []
    wanted = list(src_list) + [u for u in feeds or () if u.startswith(("http://", "https://"))]
    with ThreadPoolExecutor(max(1, min(6, len(wanted)))) as pool:
        for s, job in [(s, pool.submit(fetch, s)) for s in wanted]:
            try:
                collected += job.result()
            except Exception as e:
                errors.append(f"{s}: {str(e)[:120]}")

    seen_urls = set()
    deduped = []
    for it in collected:
        key = (it.get("url") or it.get("title") or "").strip()
        if not key or key in seen_urls:
            continue
        seen_urls.add(key)
        deduped.append(it)

    lanes = {}
    for it in filter_and_rank(deduped, keywords=keywords, exclude=exclude):
        lanes.setdefault(it.get("source"), []).append(it)
    ranked = [it for row in zip_longest(*lanes.values()) for it in row if it][:limit]      # the best of each source in turn
    about = ", ".join(keywords)
    lines = [f"## {about or 'Trending now'} ({len(ranked)} item{'s' if len(ranked) != 1 else ''})", ""] if ranked else \
        [f"Nothing new about {about}." if about else "Nothing found."]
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
