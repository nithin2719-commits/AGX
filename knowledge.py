#!/usr/bin/env python3
"""Local project & document knowledge base (hybrid FTS5 + chunking + optional embeddings).

Inspired by AnythingLLM's collector/vector store architecture, built cleanly over
SQLite FTS5 and `fileanalyze.py` so every file format (Markdown, source code, PDF,
DOCX, CSV, HTML) inside an AGX project or workspace folder is indexed locally with
zero cloud dependency.
"""
import importlib.util
import json
import math
import os
import re
import sqlite3
import time

import fileanalyze
import providers

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", "target",
    ".next", ".turbo",
}
SKIP_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".woff", ".woff2",
    ".ttf", ".eot", ".mp3", ".mp4", ".wav", ".ogg", ".webm", ".pyc", ".pyo",
    ".so", ".dll", ".exe", ".bin", ".o", ".a",
}
MAX_FILE_BYTES = 4_000_000


def _db_path(project=None, root=None):
    if project:
        import agent
        rec = agent.get_project(project)
        if rec:
            return os.path.join(rec["dir"], ".agx-knowledge.db"), rec["files"]
    base = os.path.realpath(root or os.getcwd())
    safe = re.sub(r"[^a-z0-9._-]+", "_", base.lower()).strip("_")[-48:] or "cwd"
    idx_dir = os.path.join(providers.STATE, "knowledge")
    os.makedirs(idx_dir, exist_ok=True)
    return os.path.join(idx_dir, f"{safe}.db"), base


def _open(db_file):
    os.makedirs(os.path.dirname(db_file), exist_ok=True)
    conn = sqlite3.connect(db_file, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS docs ("
        "path TEXT PRIMARY KEY, mtime REAL, size INTEGER, kind TEXT, chunks INTEGER, indexed_at REAL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS chunks ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT, chunk_idx INTEGER, "
        "heading TEXT, content TEXT, tokens TEXT)"
    )
    try:
        conn.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5("
            "path, heading, content, content='chunks', content_rowid='id')"
        )
        conn.execute("CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN "
                     "INSERT INTO chunks_fts(rowid, path, heading, content) "
                     "VALUES (new.id, new.path, new.heading, new.content); END")
        conn.execute("CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN "
                     "INSERT INTO chunks_fts(chunks_fts, rowid, path, heading, content) "
                     "VALUES ('delete', old.id, old.path, old.heading, old.content); END")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    return conn


def _tokenize(text):
    return re.findall(r"[a-z0-9_]{2,}", (text or "").lower())


def chunk_text(text, max_chars=900, overlap=140):
    """Split text into overlapping heading-aware chunks."""
    text = (text or "").strip()
    if not text:
        return []
    blocks = re.split(r"\n(?=#{1,4}\s)|\n\s*\n+", text)
    heading = ""
    out = []
    cur = ""
    for blk in blocks:
        b = blk.strip()
        if not b:
            continue
        hm = re.match(r"^(#{1,4}\s+.+?)(?:\n|$)", b)
        if hm:
            heading = hm.group(1).lstrip("# ").strip()[:120]
        if len(cur) + len(b) + 2 <= max_chars:
            cur = (cur + "\n\n" + b).strip() if cur else b
            continue
        if cur:
            out.append((heading, cur))
            tail = cur[-overlap:].strip() if overlap and len(cur) > overlap else ""
            cur = (tail + "\n\n" + b).strip() if tail and len(tail) + len(b) + 2 <= max_chars else ""
        if not cur:
            step = max(200, max_chars - overlap)
            for i in range(0, len(b), step):
                part = b[i:i + max_chars].strip()
                if part:
                    out.append((heading, part))
                if i + max_chars >= len(b):
                    break
            cur = ""
    if cur:
        out.append((heading, cur))
    return out


def _cosine_tf(q_tokens, doc_tokens):
    if not q_tokens or not doc_tokens:
        return 0.0
    qf, df = {}, {}
    for t in q_tokens:
        qf[t] = qf.get(t, 0) + 1
    for t in doc_tokens:
        df[t] = df.get(t, 0) + 1
    dot = sum(qf[k] * df.get(k, 0) for k in qf)
    if not dot:
        return 0.0
    norm = math.sqrt(sum(v * v for v in qf.values())) * math.sqrt(sum(v * v for v in df.values()))
    return dot / norm if norm else 0.0


def index_files(project=None, root=None, force=False, max_files=400):
    """Index text/code/doc files under a project or root folder into local SQLite FTS5."""
    db_file, base = _db_path(project=project, root=root)
    if not os.path.isdir(base):
        return {"ok": False, "msg": "folder does not exist", "indexed": 0}
    conn = _open(db_file)
    seen = set()
    added = skipped = errors = total_chunks = 0
    try:
        files = []
        for cur_root, dirs, fnames in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".agx"))
            for fname in sorted(fnames):
                if fname.startswith("."):
                    continue
                ext = os.path.splitext(fname)[1].lower()
                if ext in SKIP_EXTS:
                    continue
                full = os.path.join(cur_root, fname)
                rel = os.path.relpath(full, base)
                files.append((rel, full))
                if len(files) >= max_files:
                    break
            if len(files) >= max_files:
                break

        existing = {row["path"]: (row["mtime"], row["size"]) for row in conn.execute("SELECT path, mtime, size FROM docs")}
        for rel, full in files:
            seen.add(rel)
            try:
                st = os.stat(full)
            except OSError:
                continue
            if st.st_size == 0 or st.st_size > MAX_FILE_BYTES:
                skipped += 1
                continue
            prev = existing.get(rel)
            if not force and prev and abs(prev[0] - st.st_mtime) < 1e-3 and prev[1] == st.st_size:
                skipped += 1
                continue
            try:
                text, kind = fileanalyze.analyze_file(full)
            except Exception:
                errors += 1
                continue
            if kind == "binary" or not (text or "").strip():
                skipped += 1
                continue
            parts = chunk_text(text)
            if not parts:
                skipped += 1
                continue
            conn.execute("DELETE FROM chunks WHERE path = ?", (rel,))
            for idx, (hd, content) in enumerate(parts):
                toks = json.dumps(_tokenize(f"{rel} {hd} {content}")[:120])
                conn.execute(
                    "INSERT INTO chunks (path, chunk_idx, heading, content, tokens) VALUES (?, ?, ?, ?, ?)",
                    (rel, idx, hd, content, toks),
                )
            conn.execute(
                "INSERT OR REPLACE INTO docs (path, mtime, size, kind, chunks, indexed_at) VALUES (?, ?, ?, ?, ?, ?)",
                (rel, st.st_mtime, st.st_size, kind, len(parts), time.time()),
            )
            added += 1
            total_chunks += len(parts)

        for stale in list(existing):
            if stale not in seen:
                conn.execute("DELETE FROM chunks WHERE path = ?", (stale,))
                conn.execute("DELETE FROM docs WHERE path = ?", (stale,))
        conn.commit()
        doc_count = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    finally:
        conn.close()
    return {
        "ok": True,
        "indexed": added,
        "skipped": skipped,
        "errors": errors,
        "chunks_added": total_chunks,
        "docs": doc_count,
        "chunks": chunk_count,
        "db": db_file,
    }


def status(project=None, root=None):
    db_file, base = _db_path(project=project, root=root)
    if not os.path.isfile(db_file):
        return {"ok": True, "docs": 0, "chunks": 0, "indexed": False, "root": base}
    conn = _open(db_file)
    try:
        docs = conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        last = conn.execute("SELECT MAX(indexed_at) FROM docs").fetchone()[0] or 0
    finally:
        conn.close()
    return {"ok": True, "docs": docs, "chunks": chunks, "indexed": docs > 0, "last_indexed": last, "root": base}


def search(query, project=None, root=None, top_k=6, auto_index=True):
    """Hybrid FTS5 + cosine keyword search across indexed project/folder chunks."""
    query = (query or "").strip()
    if not query:
        return {"ok": False, "error": "empty query", "hits": []}
    db_file, base = _db_path(project=project, root=root)
    if auto_index and (not os.path.isfile(db_file) or status(project=project, root=root)["docs"] == 0):
        index_files(project=project, root=base)
    if not os.path.isfile(db_file):
        return {"ok": True, "hits": [], "docs": 0}
    q_tokens = _tokenize(query)
    if not q_tokens:
        return {"ok": True, "hits": []}
    conn = _open(db_file)
    rows = []
    try:
        fts_query = " OR ".join(f'"{t}"' for t in q_tokens[:12])
        try:
            rows = conn.execute(
                "SELECT c.id, c.path, c.chunk_idx, c.heading, c.content, c.tokens, "
                "bm25(chunks_fts) AS rank "
                "FROM chunks_fts JOIN chunks c ON chunks_fts.rowid = c.id "
                "WHERE chunks_fts MATCH ? ORDER BY rank LIMIT ?",
                (fts_query, max(top_k * 4, 24)),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
        if not rows:
            like = f"%{q_tokens[0]}%"
            rows = conn.execute(
                "SELECT id, path, chunk_idx, heading, content, tokens, 0.0 AS rank "
                "FROM chunks WHERE content LIKE ? OR path LIKE ? LIMIT 60",
                (like, like),
            ).fetchall()
    finally:
        conn.close()

    scored = []
    for r in rows:
        try:
            dtoks = json.loads(r["tokens"] or "[]")
        except ValueError:
            dtoks = _tokenize(r["content"])
        cos = _cosine_tf(q_tokens, dtoks)
        bm = max(0.0, -float(r["rank"] or 0.0))
        path_hit = 0.25 if any(t in r["path"].lower() for t in q_tokens) else 0.0
        score = round(bm * 0.4 + cos * 2.0 + path_hit, 4)
        scored.append({
            "path": r["path"],
            "heading": r["heading"] or "",
            "chunk": r["chunk_idx"],
            "score": score,
            "snippet": r["content"][:900],
        })
    scored.sort(key=lambda x: x["score"], reverse=True)
    chroma_hits = _chroma_query(query, db_file, top_k=top_k)
    if chroma_hits:
        by_key = {(h["path"], h["chunk"]): h for h in scored}
        for ch in chroma_hits:
            k = (ch["path"], ch["chunk"])
            if k in by_key:
                by_key[k]["score"] = round(by_key[k]["score"] + ch["score"], 4)
            else:
                scored.append(ch)
        scored.sort(key=lambda x: x["score"], reverse=True)
    return {"ok": True, "query": query, "hits": scored[:top_k]}


def _chroma_dir(db_file):
    return os.path.join(os.path.dirname(db_file), "chroma")


def _chroma_client(db_file):
    if importlib.util.find_spec("chromadb") is None:
        return None
    import chromadb
    os.makedirs(_chroma_dir(db_file), exist_ok=True)
    return chromadb.PersistentClient(path=_chroma_dir(db_file))


def _chroma_query(query, db_file, top_k=6, embed_fn=None):
    """Best-effort semantic boost via ChromaDB using LocalAI embeddings (zero external downloads offline)."""
    if importlib.util.find_spec("chromadb") is None:
        return []
    if embed_fn is None:
        try:
            import providers
            if not providers.localai_up():
                return []
            embed_fn = providers.localai_embeddings
        except Exception:
            return []
    try:
        vecs = embed_fn([query])
        if not vecs or not vecs[0]:
            return []
        client = _chroma_client(db_file)
        if client is None:
            return []
        col = client.get_or_create_collection("agx_kb")
        if col.count() <= 0:
            return []
        res = col.query(query_embeddings=[vecs[0]], n_results=max(1, min(top_k, col.count())))
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        out = []
        for idx, doc in enumerate(docs):
            meta = metas[idx] if idx < len(metas) and isinstance(metas[idx], dict) else {}
            dist = float(dists[idx]) if idx < len(dists) and dists[idx] is not None else 1.0
            sim = round(max(0.05, 1.5 / (1.0 + max(0.0, dist))), 4)
            out.append({
                "path": meta.get("path", ""),
                "heading": meta.get("heading", ""),
                "chunk": int(meta.get("chunk", 0)),
                "score": sim,
                "snippet": (doc or "")[:900],
            })
        return [h for h in out if h["path"]]
    except Exception:
        return []


def chroma_sync(project=None, root=None, embed_fn=None, limit=256):
    """Sync indexed SQLite chunks into ChromaDB using LocalAI (or custom) embeddings."""
    if importlib.util.find_spec("chromadb") is None:
        return {"ok": False, "error": "chromadb not installed", "synced": 0}
    if embed_fn is None:
        import providers
        if not providers.localai_up():
            return {"ok": False, "error": "LocalAI offline", "synced": 0}
        embed_fn = providers.localai_embeddings
    db_file, _ = _db_path(project=project, root=root)
    if not os.path.isfile(db_file):
        return {"ok": False, "error": "knowledge index empty", "synced": 0}
    conn = _open(db_file)
    try:
        rows = conn.execute(
            "SELECT path, chunk_idx, heading, content FROM chunks LIMIT ?", (max(1, int(limit)),)
        ).fetchall()
    finally:
        conn.close()
    if not rows:
        return {"ok": True, "synced": 0}
    texts = [f"{r['path']}\n{r['heading'] or ''}\n{r['content']}"[:3500] for r in rows]
    vecs = embed_fn(texts)
    if not vecs or len(vecs) != len(rows):
        return {"ok": False, "error": "embedding mismatch", "synced": 0}
    client = _chroma_client(db_file)
    col = client.get_or_create_collection("agx_kb")
    col.upsert(
        ids=[f"{r['path']}::{r['chunk_idx']}" for r in rows],
        embeddings=vecs,
        documents=[r["content"][:2000] for r in rows],
        metadatas=[{"path": r["path"], "heading": r["heading"] or "", "chunk": int(r["chunk_idx"])} for r in rows],
    )
    return {"ok": True, "synced": len(rows), "chroma_dir": _chroma_dir(db_file)}

