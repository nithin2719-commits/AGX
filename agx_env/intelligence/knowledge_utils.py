"""Knowledge indexing helpers: markdown chunking, 5-gram dedupe, RRF fusion, and L0/L1/L2 tiers."""

from __future__ import annotations

import re
from typing import Any


def chunk_markdown(text: str, *, max_chars: int = 1200, overlap: int = 120) -> list[dict[str, str]]:
    """Split markdown cleanly by headings first, then bounded overlapping spans."""
    raw = str(text or "").strip()
    if not raw:
        return []
    heading_re = re.compile(r"^(#{1,6}\s+.+)$", re.MULTILINE)
    parts = heading_re.split(raw)
    sections: list[tuple[str, str]] = []
    cur_heading = ""
    buf: list[str] = []
    for part in parts:
        if heading_re.match(part.strip()):
            if buf:
                sections.append((cur_heading, "\n".join(buf).strip()))
                buf = []
            cur_heading = part.strip().lstrip("#").strip()
        else:
            if part.strip():
                buf.append(part.strip())
    if buf or cur_heading:
        sections.append((cur_heading, "\n".join(buf).strip()))

    chunks: list[dict[str, str]] = []
    for heading, body in sections:
        if not body:
            continue
        if len(body) <= max_chars:
            chunks.append({"heading": heading, "content": body})
            continue
        start = 0
        while start < len(body):
            end = min(len(body), start + max_chars)
            chunks.append({"heading": heading, "content": body[start:end].strip()})
            if end >= len(body):
                break
            start = max(start + 1, end - overlap)
    return chunks


def _five_grams(text: str) -> set[tuple[str, ...]]:
    toks = re.findall(r"[a-z0-9_]+", (text or "").lower())
    if len(toks) < 5:
        return {tuple(toks)} if toks else set()
    return {tuple(toks[i:i + 5]) for i in range(len(toks) - 4)}


def dedupe_near_duplicates(hits: list[dict[str, Any]], *, jaccard_threshold: float = 0.72) -> list[dict[str, Any]]:
    """Collapse near-duplicate search snippets via 5-gram Jaccard overlap."""
    kept: list[dict[str, Any]] = []
    kept_grams: list[set[tuple[str, ...]]] = []
    for h in hits or []:
        text = str(h.get("snippet") or h.get("content") or "")
        grams = _five_grams(text)
        dup = False
        if grams:
            for prev in kept_grams:
                union = len(grams | prev)
                if union > 0 and (len(grams & prev) / union) >= jaccard_threshold:
                    dup = True
                    break
        if not dup:
            kept.append(h)
            kept_grams.append(grams)
    return kept


def rrf_fuse(ranked_lists: list[list[dict[str, Any]]], *, k: int = 60, top_k: int = 8) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion (1 / (k + rank)) across FTS, TF-IDF, and vector retrieval lists."""
    scores: dict[tuple[str, int], float] = {}
    items: dict[tuple[str, int], dict[str, Any]] = {}
    for lst in ranked_lists or []:
        for rank_idx, row in enumerate(lst or [], start=1):
            key = (str(row.get("path") or ""), int(row.get("chunk", 0)))
            scores[key] = scores.get(key, 0.0) + (1.0 / (k + rank_idx))
            if key not in items:
                items[key] = dict(row)
            else:
                items[key]["score"] = max(float(items[key].get("score") or 0.0), float(row.get("score") or 0.0))

    fused = []
    for key, rrf_score in sorted(scores.items(), key=lambda kv: kv[1], reverse=True):
        entry = dict(items[key])
        entry["rrf_score"] = round(rrf_score, 6)
        fused.append(entry)
    return dedupe_near_duplicates(fused)[:top_k]


def progressive_tiers(text: str) -> dict[str, str]:
    """Generate L0 abstract (~120 chars), L1 overview (~600 chars), and L2 full body."""
    clean = str(text or "").strip()
    lines = [ln.strip() for ln in clean.splitlines() if ln.strip()]
    l0 = (lines[0] if lines else clean)[:120]
    l1 = clean[:600]
    return {"L0": l0, "L1": l1, "L2": clean}
