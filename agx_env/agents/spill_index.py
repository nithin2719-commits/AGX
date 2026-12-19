"""Search inside tool output that was too long for the conversation and was saved to state/spills.

The model asks a question and gets the few matching passages, instead of reading the whole file slice by slice.
SQLite full-text search (FTS5), built here from scratch: each spill file is cut into passages and indexed the
first time it is searched, again if it changes."""
from __future__ import annotations

import os
import re
import sqlite3
from typing import Any

from agx_env.core.paths import state_dir

PASSAGE = 1200            # characters a passage is cut to
OVERLAP = 150
MAX_RESULTS = 8


def _dir() -> str:
    return os.path.join(state_dir(), "spills")


def _db() -> sqlite3.Connection:
    conn = sqlite3.connect(os.path.join(state_dir(), "spill-index.db"), timeout=10)
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(body, path UNINDEXED, start UNINDEXED)")
    conn.execute("CREATE TABLE IF NOT EXISTS seen (path TEXT PRIMARY KEY, mtime REAL, size INTEGER)")
    return conn


def _cut(text: str) -> list[tuple[int, str]]:
    out, i = [], 0
    while i < len(text):
        j = min(len(text), i + PASSAGE)
        if j < len(text):                                  # end on a line break when one is close
            k = text.rfind("\n", i + PASSAGE // 2, j)
            j = k + 1 if k > 0 else j
        out.append((i, text[i:j]))
        if j >= len(text):
            break
        i = max(j - OVERLAP, i + 1)
    return out


def refresh(conn: sqlite3.Connection) -> None:
    root = _dir()
    on_disk: dict[str, os.stat_result] = {}
    if os.path.isdir(root):
        for name in os.listdir(root):
            p = os.path.join(root, name)
            if name.endswith(".txt") and os.path.isfile(p):
                on_disk[p] = os.stat(p)
    known = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT path, mtime, size FROM seen")}
    for gone in set(known) - set(on_disk):
        conn.execute("DELETE FROM passages WHERE path = ?", (gone,))
        conn.execute("DELETE FROM seen WHERE path = ?", (gone,))
    for p, st in on_disk.items():
        if known.get(p) == (st.st_mtime, st.st_size):
            continue
        conn.execute("DELETE FROM passages WHERE path = ?", (p,))
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue
        conn.executemany("INSERT INTO passages(body, path, start) VALUES (?, ?, ?)",
                         [(body, p, start) for start, body in _cut(text)])
        conn.execute("INSERT OR REPLACE INTO seen VALUES (?, ?, ?)", (p, st.st_mtime, st.st_size))
    conn.commit()


def _match_query(query: str) -> str:
    words = re.findall(r"\w{2,}", query.lower())[:12]
    return " OR ".join(f'"{w}"' for w in words)


def search(query: str, path: str = "", limit: int = MAX_RESULTS) -> dict[str, Any]:
    """The best passages for a question, each with its file and where it starts (read_spill_slice reads on from there)."""
    q = _match_query(str(query or ""))
    if not q:
        return {"ok": False, "error": "say what to look for"}
    limit = max(1, min(int(limit or MAX_RESULTS), 20))
    conn = _db()
    try:
        refresh(conn)
        args: list[Any] = [q]
        where = ""
        if path:
            where = " AND path = ?"
            args.append(os.path.realpath(path))
        rows = conn.execute(f"SELECT path, start, body FROM passages WHERE passages MATCH ?{where} ORDER BY rank LIMIT {limit}", args).fetchall()
    except sqlite3.OperationalError as e:
        return {"ok": False, "error": f"search failed: {e}"}
    finally:
        conn.close()
    return {"ok": True, "query": query, "matches": [{"path": p, "offset": s, "text": b} for p, s, b in rows],
            "hint": "read_spill_slice(path, offset, limit) reads on from a match" if rows else "nothing matched; try other words"}
