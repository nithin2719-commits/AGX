#!/usr/bin/env python3
"""AGX 2.0 Persistent Contextual Memory System (SQLite FTS5 + scopes + secret redaction)."""
import json
import os
import re
import sqlite3
import threading
import time

import security

BASE = os.path.dirname(os.path.abspath(__file__))
SCOPES = ("preference", "project", "agent", "task", "conversation", "note")

_LOCK_GUARD = threading.Lock()
_DB_LOCKS = {}
_INITIALIZED_DBS = {}  # canonical_path -> (st_dev, st_ino)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    importance REAL NOT NULL DEFAULT 1.0,
    pinned INTEGER NOT NULL DEFAULT 0,
    superseded_by INTEGER DEFAULT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    access_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS task_contexts (
    session_id TEXT PRIMARY KEY,
    project TEXT NOT NULL DEFAULT '',
    run_id TEXT NOT NULL DEFAULT '',
    goal TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    state_json TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    content, subject, tags, content='memories', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS mem_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content, subject, tags)
    VALUES (new.id, new.content, new.subject, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS mem_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content, subject, tags)
    VALUES ('delete', old.id, old.content, old.subject, old.tags);
END;
CREATE TRIGGER IF NOT EXISTS mem_au AFTER UPDATE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content, subject, tags)
    VALUES ('delete', old.id, old.content, old.subject, old.tags);
    INSERT INTO memories_fts(rowid, content, subject, tags)
    VALUES (new.id, new.content, new.subject, new.tags);
END;
"""


def _db_path():
    state = os.environ.get("AGX_STATE_DIR")
    if not state:
        try:
            import providers
            state = providers.STATE
        except Exception:
            state = os.path.join(BASE, "state")
    os.makedirs(state, exist_ok=True)
    return os.path.join(state, "memory_os.db")


def _canonical_db_path(path=None):
    return os.path.abspath(path or _db_path())


def _db_lock(path=None):
    key = _canonical_db_path(path)
    with _LOCK_GUARD:
        lk = _DB_LOCKS.get(key)
        if lk is None:
            lk = threading.RLock()
            _DB_LOCKS[key] = lk
        return lk


def _invalidate_init(path=None):
    key = _canonical_db_path(path)
    with _LOCK_GUARD:
        _INITIALIZED_DBS.pop(key, None)


def _run_write(path, fn):
    """Serialize in-process SQLite writes per DB path and retry transient external busy locks."""
    lock = _db_lock(path)
    deadline = time.monotonic() + 10.0
    delay = 0.01
    while True:
        with lock:
            try:
                return fn()
            except sqlite3.OperationalError as e:
                msg = str(e).lower()
                if ("locked" not in msg and "busy" not in msg) or time.monotonic() >= deadline:
                    raise
        time.sleep(delay)
        delay = min(delay * 1.5, 0.1)


def _ensure_schema(target):
    with _db_lock(target):
        try:
            st = os.stat(target)
            if _INITIALIZED_DBS.get(target) == (st.st_dev, st.st_ino):
                return
        except FileNotFoundError:
            pass
        conn = sqlite3.connect(target, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=15000;")
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.executescript(_SCHEMA_SQL)
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(memories)").fetchall()}
            if "superseded_by" not in cols:
                conn.execute("ALTER TABLE memories ADD COLUMN superseded_by INTEGER DEFAULT NULL")
            conn.commit()
            st = os.stat(target)
            _INITIALIZED_DBS[target] = (st.st_dev, st.st_ino)
        finally:
            conn.close()


def _open(path=None):
    target = _canonical_db_path(path)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    _ensure_schema(target)
    conn = sqlite3.connect(target, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout=15000;")
        conn.execute("PRAGMA foreign_keys=ON;")
    except sqlite3.DatabaseError:
        conn.close()
        raise
    return conn


def _looks_secret(text):
    redacted = security.redact_secrets(text or "")
    return redacted != (text or "")


_KV_RE = re.compile(r"^\s*([A-Za-z0-9_.\- ]{2,40}?)\s*(?:=|:|\bis\b|\buses?\b)\s*(.+)$", re.I)


def _conflict_key(text):
    m = _KV_RE.match(str(text or "").strip())
    if not m:
        return None, ""
    return re.sub(r"\s+", " ", m.group(1).strip().lower()), m.group(2).strip()


def add_memory(content, scope="note", subject="", tags=None, importance=1.0, pinned=False,
               resolve_conflicts=True, db_path=None):
    """Store a memory entry after secret scrubbing, automatically superseding conflicting facts if enabled."""
    raw = re.sub(r"\s+", " ", (content or "").strip())[:2000]
    if not raw:
        return {"ok": False, "error": "empty memory"}
    if _looks_secret(raw):
        security.audit_event("memory_secret_scrubbed", {"scope": scope, "subject": subject}, ok=True, actor="memory_os", risk="medium")
    clean = security.redact_secrets(raw)
    sc = str(scope or "note").strip().lower()
    if sc not in SCOPES:
        sc = "note"
    subj = security.redact_secrets(str(subject or "")[:120]).strip()
    tag_list = [re.sub(r"[^a-zA-Z0-9_.\-]", "", str(t)) for t in (tags or []) if str(t).strip()][:12]
    now = time.time()

    def _write():
        superseded = []
        conn = _open(db_path)
        try:
            dup = conn.execute(
                "SELECT id FROM memories WHERE scope = ? AND subject = ? AND content = ? AND superseded_by IS NULL",
                (sc, subj, clean),
            ).fetchone()
            if dup:
                return {"ok": True, "id": dup["id"], "duplicate": True, "superseded": []}
            cur = conn.execute(
                "INSERT INTO memories (scope, subject, content, tags, importance, pinned, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sc, subj, clean, json.dumps(tag_list), max(0.1, min(float(importance), 5.0)), int(bool(pinned)), now, now),
            )
            mid = cur.lastrowid
            if resolve_conflicts:
                ckey, cval = _conflict_key(clean)
                if ckey:
                    prev_rows = conn.execute(
                        "SELECT id, content FROM memories WHERE id != ? AND scope = ? AND subject = ? AND superseded_by IS NULL",
                        (mid, sc, subj),
                    ).fetchall()
                    for pr in prev_rows:
                        pkey, pval = _conflict_key(pr["content"])
                        if pkey == ckey and pval.lower() != cval.lower():
                            superseded.append(pr["id"])
                            conn.execute(
                                "UPDATE memories SET superseded_by = ?, updated_at = ? WHERE id = ?",
                                (mid, now, pr["id"]),
                            )
            conn.commit()
            return {"ok": True, "id": mid, "scope": sc, "subject": subj, "content": clean, "superseded": superseded}
        finally:
            conn.close()

    res = _run_write(db_path, _write)
    if res.get("superseded"):
        security.audit_event("memory_conflict_resolved", {"scope": sc, "subject": subj, "new_id": res["id"], "superseded": res["superseded"]}, ok=True, actor="memory_os")
    return res


def list_memories(scope=None, subject=None, limit=50, include_superseded=False, db_path=None):
    """List memories filtered by scope and/or subject, pinned & newest first."""
    conn = _open(db_path)
    try:
        clauses, params = [], []
        if not include_superseded:
            clauses.append("superseded_by IS NULL")
        if scope:
            clauses.append("scope = ?")
            params.append(str(scope).lower())
        if subject:
            clauses.append("subject = ?")
            params.append(str(subject))
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = conn.execute(
            f"SELECT id, scope, subject, content, tags, importance, pinned, superseded_by, created_at, updated_at, access_count "
            f"FROM memories {where} ORDER BY pinned DESC, updated_at DESC LIMIT ?",
            (*params, max(1, min(int(limit or 50), 200))),
        ).fetchall()
    finally:
        conn.close()
    return [_row_dict(r) for r in rows]


def _row_dict(r):
    try:
        tags = json.loads(r["tags"] or "[]")
    except ValueError:
        tags = []
    return {
        "id": r["id"],
        "scope": r["scope"],
        "subject": r["subject"],
        "content": r["content"],
        "tags": tags,
        "importance": r["importance"],
        "pinned": bool(r["pinned"]),
        "superseded_by": r["superseded_by"] if "superseded_by" in r.keys() else None,
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
        "access_count": r["access_count"],
    }


def edit_memory(mem_id, content=None, scope=None, subject=None, tags=None, pinned=None, importance=None, db_path=None):
    """Edit an existing memory record cleanly (re-applying secret scrubbing)."""
    def _write():
        conn = _open(db_path)
        try:
            row = conn.execute("SELECT * FROM memories WHERE id = ?", (int(mem_id),)).fetchone()
            if not row:
                return {"ok": False, "error": "memory not found"}
            new_content = security.redact_secrets(re.sub(r"\s+", " ", content.strip())[:2000]) if content is not None else row["content"]
            new_scope = str(scope).lower() if scope in SCOPES else row["scope"]
            new_subj = security.redact_secrets(str(subject)[:120]) if subject is not None else row["subject"]
            new_tags = json.dumps([str(t)[:30] for t in tags[:12]]) if tags is not None else row["tags"]
            new_pin = int(bool(pinned)) if pinned is not None else row["pinned"]
            new_imp = max(0.1, min(float(importance), 5.0)) if importance is not None else row["importance"]
            conn.execute(
                "UPDATE memories SET content=?, scope=?, subject=?, tags=?, pinned=?, importance=?, updated_at=? WHERE id=?",
                (new_content, new_scope, new_subj, new_tags, new_pin, new_imp, time.time(), int(mem_id)),
            )
            conn.commit()
            return {"ok": True, "id": int(mem_id), "content": new_content}
        finally:
            conn.close()

    return _run_write(db_path, _write)


def delete_memory(mem_id, db_path=None):
    """Delete a memory entry by ID."""
    def _write():
        conn = _open(db_path)
        try:
            cur = conn.execute("DELETE FROM memories WHERE id = ?", (int(mem_id),))
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()

    return {"ok": _run_write(db_path, _write), "id": int(mem_id)}

IMPORT_MAX = 50
IMPORT_BYTES = 2_000_000


def import_file(path, scope="note", db_path=None):
    """Read a notes file into memory, one entry per paragraph (or per user message of a .jsonl chat log), at most
    IMPORT_MAX. The file must be inside the home folder; secrets are scrubbed like any other memory."""
    home = os.path.realpath(os.path.expanduser("~"))
    real = os.path.realpath(os.path.expanduser(str(path or "")))
    if not str(path or "").strip() or os.path.commonpath([real, home]) != home:
        return {"ok": False, "error": "choose a file inside your home folder"}
    if not os.path.isfile(real):
        return {"ok": False, "error": "that file does not exist"}
    if os.path.getsize(real) > IMPORT_BYTES:
        return {"ok": False, "error": "that file is larger than 2 MB"}
    try:
        with open(real, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return {"ok": False, "error": "that file is not readable text"}
    pieces = []
    if real.endswith(".jsonl"):
        for line in text.splitlines():
            try:
                o = json.loads(line)
            except ValueError:
                continue
            m = o.get("message") if isinstance(o.get("message"), dict) else o
            c = m.get("content") if isinstance(m, dict) else None
            if isinstance(c, list):
                c = " ".join(str(b.get("text", "")) for b in c if isinstance(b, dict))
            if isinstance(m, dict) and m.get("role") == "user" and isinstance(c, str) and len(c.strip()) >= 20:
                pieces.append(c)
    else:
        pieces = [p for p in re.split(r"\n\s*\n", text) if len(p.strip()) >= 20]
    subject = os.path.basename(real)[:60]
    added = skipped = 0
    for piece in pieces:
        if added >= IMPORT_MAX:
            break
        r = add_memory(piece, scope=scope, subject=subject, resolve_conflicts=False, db_path=db_path)
        if r.get("ok"):
            added += 1
        else:
            skipped += 1
    return {"ok": True, "added": added, "skipped": skipped, "found": len(pieces), "capped": len(pieces) > IMPORT_MAX and added >= IMPORT_MAX}



def search_memory(query, scope=None, subject=None, limit=12, include_superseded=False, db_path=None):
    """Hybrid FTS5 + token overlap search across scoped memories."""
    q = (query or "").strip()
    if not q:
        return list_memories(scope=scope, subject=subject, limit=limit,
                             include_superseded=include_superseded, db_path=db_path)
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_]{2,}", q)][:10]
    if not tokens:
        return list_memories(scope=scope, subject=subject, limit=limit,
                             include_superseded=include_superseded, db_path=db_path)
    fts_q = " OR ".join(f'"{t}"' for t in tokens)
    conn = _open(db_path)
    rows = []
    try:
        clauses, params = [], []
        if not include_superseded:
            clauses.append("m.superseded_by IS NULL")
        if scope:
            clauses.append("m.scope = ?")
            params.append(str(scope).lower())
        if subject:
            clauses.append("m.subject = ?")
            params.append(str(subject))
        extra = (" AND " + " AND ".join(clauses)) if clauses else ""
        try:
            rows = conn.execute(
                f"SELECT m.*, bm25(memories_fts) AS rank FROM memories_fts JOIN memories m ON memories_fts.rowid = m.id "
                f"WHERE memories_fts MATCH ?{extra} ORDER BY m.pinned DESC, rank LIMIT ?",
                (fts_q, *params, max(limit * 3, 24)),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
        if not rows:
            like = f"%{tokens[0]}%"
            sql = "SELECT *, 0.0 AS rank FROM memories WHERE content LIKE ?"
            lparams = [like]
            if not include_superseded:
                sql += " AND superseded_by IS NULL"
            if scope:
                sql += " AND scope = ?"
                lparams.append(str(scope).lower())
            if subject:
                sql += " AND subject = ?"
                lparams.append(str(subject))
            sql += " ORDER BY pinned DESC, updated_at DESC LIMIT ?"
            lparams.append(max(limit * 2, 20))
            rows = conn.execute(sql, lparams).fetchall()
    finally:
        conn.close()
    ids = [r["id"] for r in rows[:limit]]
    if ids:
        def _bump():
            wconn = _open(db_path)
            try:
                wconn.executemany("UPDATE memories SET access_count = access_count + 1 WHERE id = ?", [(i,) for i in ids])
                wconn.commit()
            finally:
                wconn.close()

        _run_write(db_path, _bump)
    now = time.time()
    scored = []
    for r in rows:
        d = _row_dict(r)
        text_low = f"{d['subject']} {d['content']}".lower()
        overlap = sum(1 for t in tokens if t in text_low) / max(len(tokens), 1)
        bm = max(0.0, -float(r["rank"] or 0.0)) if "rank" in r.keys() else 0.0
        recency = 0.2 / (1.0 + max(0.0, (now - d["updated_at"]) / 86400.0))
        d["score"] = round(bm * 0.4 + overlap * 2.0 + recency + (0.5 if d["pinned"] else 0.0) + d["importance"] * 0.1, 4)
        scored.append(d)
    scored.sort(key=lambda x: x["score"], reverse=True)
    return scored[:limit]


def compress_text(text, max_chars=200):
    """Extractive context compressor preserving leading clauses under `max_chars`."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if len(raw) <= max_chars:
        return raw
    if max_chars <= 24:
        return raw[:max(1, max_chars)]
    parts = re.split(r"(?<=[.;!?])\s+", raw)
    out = []
    used = 0
    for s in parts:
        if used + len(s) + (1 if out else 0) <= max_chars - 3:
            out.append(s)
            used += len(s) + (1 if len(out) > 1 else 0)
        else:
            break
    if out:
        return " ".join(out)
    cut = raw[:max_chars - 3].rsplit(" ", 1)[0]
    return (cut or raw[:max_chars - 3]) + "..."


def select_context(query, budget_chars=3200, project=None, agent_role=None, compress=True, db_path=None):
    """Select the most relevant preferences, project, agent, and task memories inside `budget_chars`."""
    picks = []
    seen = set()
    for item in list_memories(scope="preference", limit=8, db_path=db_path):
        if item["id"] not in seen:
            seen.add(item["id"])
            picks.append(item)
    if project:
        for item in search_memory(query, scope="project", subject=project, limit=6, db_path=db_path):
            if item["id"] not in seen:
                seen.add(item["id"])
                picks.append(item)
    if agent_role:
        for item in search_memory(query, scope="agent", subject=agent_role, limit=5, db_path=db_path):
            if item["id"] not in seen:
                seen.add(item["id"])
                picks.append(item)
    for item in search_memory(query, limit=10, db_path=db_path):
        if item["id"] not in seen:
            seen.add(item["id"])
            picks.append(item)
    lines = []
    used = 0
    chosen = []
    compressed_count = 0
    for m in picks:
        prefix = f"[{m['scope']}{':' + m['subject'] if m['subject'] else ''}] "
        tag = f"{prefix}{m['content']}"
        if used + len(tag) + 1 > budget_chars:
            rem = budget_chars - used - len(prefix) - 1
            if compress and rem >= 48:
                short = compress_text(m["content"], rem)
                tag = f"{prefix}{short}"
                compressed_count += 1
            else:
                continue
        lines.append(tag)
        chosen.append(m)
        used += len(tag) + 1
    return {"text": "\n".join(lines), "items": chosen, "chars": used, "compressed_count": compressed_count}


def summarize_memories(scope=None, subject=None, db_path=None):
    """Produce a concise grouped digest of stored memories without external network calls."""
    items = list_memories(scope=scope, subject=subject, limit=100, db_path=db_path)
    grouped = {}
    for m in items:
        grouped.setdefault(m["scope"], []).append(m)
    lines = []
    for sc, rows in grouped.items():
        lines.append(f"## {sc.title()} ({len(rows)})")
        for r in rows[:15]:
            prefix = f"{r['subject']}: " if r["subject"] else ""
            lines.append(f"- {prefix}{r['content'][:180]}")
    return {
        "ok": True,
        "count": len(items),
        "by_scope": {k: len(v) for k, v in grouped.items()},
        "markdown": "\n".join(lines) or "(no memories stored)",
    }


# ------------------------------------------------------------------ project & cross-session task intelligence
def _resolve_project_root(project, root=None):
    if root and os.path.isdir(root):
        return os.path.abspath(root)
    if project and os.path.isdir(project):
        return os.path.abspath(project)
    try:
        import agent as _ag
        rec = _ag.get_project(str(project or "")) if hasattr(_ag, "get_project") else None
        if isinstance(rec, dict) and rec.get("path") and os.path.isdir(rec["path"]):
            return os.path.abspath(rec["path"])
        proj_files = os.path.join(getattr(_ag, "PROJECTS", ""), str(project or "").strip(), "files")
        if proj_files and os.path.isdir(proj_files):
            return os.path.abspath(proj_files)
    except Exception:
        pass
    cand = os.path.join(BASE, str(project or "").strip())
    if os.path.isdir(cand):
        return os.path.abspath(cand)
    return BASE if not project or project in ("agent-team", "agx") else ""


def sync_project_context(project, root=None, max_files=60, db_path=None):
    """Index repository structure and git state into scoped project memories (superseding prior snapshots)."""
    import subprocess
    proj = str(project or "workspace").strip() or "workspace"
    proj_root = _resolve_project_root(proj, root)
    if not proj_root or not os.path.isdir(proj_root):
        return {"ok": False, "error": f"project root not found for '{proj}'"}

    ignore = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build", "state"}
    files = []
    ext_counts = {}
    for cur, dirs, names in os.walk(proj_root):
        dirs[:] = [d for d in sorted(dirs) if d not in ignore and not d.startswith(".")]
        for fn in sorted(names):
            if fn.startswith("."):
                continue
            rel = os.path.relpath(os.path.join(cur, fn), proj_root)
            ext = os.path.splitext(fn)[1].lower() or "(noext)"
            ext_counts[ext] = ext_counts.get(ext, 0) + 1
            if len(files) < max_files:
                files.append(rel)

    top_exts = ", ".join(f"{k}:{v}" for k, v in sorted(ext_counts.items(), key=lambda x: (-x[1], x[0]))[:8])
    stored = []
    r1 = add_memory(
        f"repo_root: {proj_root}; files({len(files)}+): {', '.join(files[:25])}",
        scope="project", subject=proj, tags=["repo", "structure"], importance=2.0, pinned=False, db_path=db_path,
    )
    stored.append(r1)
    if top_exts:
        r2 = add_memory(
            f"languages: {top_exts}",
            scope="project", subject=proj, tags=["repo", "languages"], importance=1.5, db_path=db_path,
        )
        stored.append(r2)

    try:
        br = subprocess.run(["git", "-C", proj_root, "rev-parse", "--abbrev-ref", "HEAD"],
                            capture_output=True, text=True, timeout=4).stdout.strip()
        log = subprocess.run(["git", "-C", proj_root, "log", "-n", "4", "--oneline"],
                             capture_output=True, text=True, timeout=4).stdout.strip()
        if br or log:
            commits = " | ".join(log.splitlines()[:4])
            r3 = add_memory(
                f"git_state: branch {br or 'unknown'}; recent: {commits[:400]}",
                scope="project", subject=proj, tags=["git"], importance=1.8, db_path=db_path,
            )
            stored.append(r3)
    except Exception:
        pass

    return {
        "ok": True,
        "project": proj,
        "root": proj_root,
        "files_indexed": len(files),
        "ext_counts": ext_counts,
        "memories_updated": len(stored),
    }


def save_task_context(session_id, project="", goal="", summary="", next_steps=None,
                      artifacts=None, run_id="", db_path=None):
    """Persist cross-session task checkpoint and store a retrieval memory for later continuation."""
    sid = re.sub(r"[^a-zA-Z0-9_.\-]", "_", str(session_id or f"sess_{int(time.time())}"))[:64]
    clean_goal = security.redact_secrets((goal or "")[:500])
    clean_summary = security.redact_secrets((summary or "")[:1200])
    payload = security.redact_obj({
        "next_steps": list(next_steps or [])[:12],
        "artifacts": list(artifacts or [])[:20],
    })
    now = time.time()

    def _write_ctx():
        conn = _open(db_path)
        try:
            conn.execute(
                "INSERT INTO task_contexts (session_id, project, run_id, goal, summary, state_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(session_id) DO UPDATE SET project=excluded.project, run_id=excluded.run_id, "
                "goal=excluded.goal, summary=excluded.summary, state_json=excluded.state_json, updated_at=excluded.updated_at",
                (sid, str(project or ""), str(run_id or ""), clean_goal, clean_summary, json.dumps(payload), now),
            )
            conn.commit()
        finally:
            conn.close()

    _run_write(db_path, _write_ctx)
    if clean_goal or clean_summary:
        add_memory(
            f"session_{sid}: goal={clean_goal}; summary={clean_summary[:400]}",
            scope="task", subject=str(project or sid), tags=["session", "continuation"],
            importance=2.2, db_path=db_path,
        )
    return {"ok": True, "session_id": sid, "project": str(project or ""), "run_id": str(run_id or "")}


def resume_task_context(session_id=None, project=None, db_path=None):
    """Retrieve exact or latest project task checkpoint plus relevant task memories."""
    conn = _open(db_path)
    try:
        row = None
        if session_id:
            row = conn.execute("SELECT * FROM task_contexts WHERE session_id = ?", (str(session_id),)).fetchone()
        elif project:
            row = conn.execute(
                "SELECT * FROM task_contexts WHERE project = ? ORDER BY updated_at DESC LIMIT 1",
                (str(project),),
            ).fetchone()
        else:
            row = conn.execute("SELECT * FROM task_contexts ORDER BY updated_at DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    ctx = None
    if row:
        try:
            st = json.loads(row["state_json"] or "{}")
        except ValueError:
            st = {}
        ctx = {
            "session_id": row["session_id"],
            "project": row["project"],
            "run_id": row["run_id"],
            "goal": row["goal"],
            "summary": row["summary"],
            "next_steps": st.get("next_steps") or [],
            "artifacts": st.get("artifacts") or [],
            "updated_at": row["updated_at"],
        }
    related = search_memory(
        (ctx or {}).get("goal") or project or "",
        scope="task",
        subject=project or None,
        limit=5,
        db_path=db_path,
    )
    return {"ok": bool(ctx or related), "context": ctx, "related_memories": related}


def list_task_contexts(project=None, limit=20, db_path=None):
    conn = _open(db_path)
    try:
        if project:
            rows = conn.execute(
                "SELECT * FROM task_contexts WHERE project = ? ORDER BY updated_at DESC LIMIT ?",
                (str(project), max(1, min(int(limit or 20), 100))),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM task_contexts ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(int(limit or 20), 100)),),
            ).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        try:
            st = json.loads(r["state_json"] or "{}")
        except ValueError:
            st = {}
        out.append({
            "session_id": r["session_id"],
            "project": r["project"],
            "run_id": r["run_id"],
            "goal": r["goal"],
            "summary": r["summary"],
            "next_steps": st.get("next_steps") or [],
            "updated_at": r["updated_at"],
        })
    return out


def check_integrity(repair=False, db_path=None):
    """Verify SQLite B-tree + FTS5 integrity and optionally rebuild/recreate the FTS5 index cleanly."""
    target = db_path or _db_path()
    latest_backup = ""
    bdir = os.path.join(os.path.dirname(os.path.abspath(target)), "backups")
    if os.path.isdir(bdir):
        baks = sorted(
            (os.path.join(bdir, fn) for fn in os.listdir(bdir) if fn.endswith(".db")),
            key=os.path.getmtime,
            reverse=True,
        )
        if baks:
            latest_backup = baks[0]

    try:
        conn = _open(target)
    except sqlite3.DatabaseError as e:
        return {
            "ok": False,
            "path": target,
            "error": str(e),
            "sqlite_integrity": [],
            "fts_ok": False,
            "repaired": False,
            "recoverable_from_backup": bool(latest_backup),
            "latest_backup": latest_backup,
        }
    try:
        try:
            rows = conn.execute("PRAGMA integrity_check;").fetchall()
            msgs = [r[0] for r in rows]
            ok = len(msgs) == 1 and str(msgs[0]).lower() == "ok"
        except sqlite3.DatabaseError as ie:
            return {
                "ok": False,
                "path": target,
                "error": str(ie),
                "sqlite_integrity": [str(ie)],
                "fts_ok": False,
                "repaired": False,
                "recoverable_from_backup": bool(latest_backup),
                "latest_backup": latest_backup,
            }

        fts_ok = True
        fts_err = ""
        repaired = False
        try:
            conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('integrity-check');")
        except sqlite3.DatabaseError as fe:
            fts_ok = False
            fts_err = str(fe)
            if repair:
                def _rebuild():
                    rconn = _open(target)
                    try:
                        try:
                            rconn.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild');")
                        except sqlite3.DatabaseError:
                            # If FTS5 shadow tables are corrupted while base `memories` table reads cleanly,
                            # recreate the virtual index + triggers from canonical schema and rebuild.
                            rconn.execute("SELECT COUNT(*) FROM memories;").fetchone()
                            rconn.execute("DROP TRIGGER IF EXISTS mem_ai;")
                            rconn.execute("DROP TRIGGER IF EXISTS mem_ad;")
                            rconn.execute("DROP TRIGGER IF EXISTS mem_au;")
                            rconn.execute("DROP TABLE IF EXISTS memories_fts;")
                            rconn.executescript(_SCHEMA_SQL)
                            rconn.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild');")
                        rconn.commit()
                    finally:
                        rconn.close()

                try:
                    _run_write(target, _rebuild)
                    conn.execute("INSERT INTO memories_fts(memories_fts) VALUES('integrity-check');")
                    fts_ok = True
                    repaired = True
                    fts_err = "rebuilt"
                except sqlite3.DatabaseError as rfe:
                    fts_ok = False
                    repaired = False
                    fts_err = f"repair failed: {rfe}"

        return {
            "ok": ok and fts_ok,
            "path": target,
            "sqlite_integrity": msgs,
            "fts_ok": fts_ok,
            "fts_note": fts_err,
            "repaired": repaired,
            "recoverable_from_backup": bool(latest_backup),
            "latest_backup": latest_backup,
        }
    finally:
        conn.close()


def backup_memory(dest_path=None, db_path=None):
    """Create a consistent online SQLite backup copy (safe under active WAL writes)."""
    src_path = db_path or _db_path()
    if not dest_path:
        bdir = os.path.join(os.path.dirname(os.path.abspath(src_path)), "backups")
        os.makedirs(bdir, exist_ok=True)
        dest_path = os.path.join(bdir, time.strftime("memory_os-%Y%m%d-%H%M%S.db"))
    else:
        os.makedirs(os.path.dirname(os.path.abspath(dest_path)), exist_ok=True)
    tmp = dest_path + ".tmp"
    src = _open(src_path)
    try:
        dst = sqlite3.connect(tmp, timeout=30)
        try:
            src.backup(dst)
        finally:
            dst.close()
        os.replace(tmp, dest_path)
    finally:
        src.close()
    return {"ok": True, "backup_path": dest_path, "size": os.path.getsize(dest_path)}


def restore_memory(src_path, db_path=None):
    """Validate an existing backup DB and atomically restore it over the active memory database."""
    if not src_path or not os.path.isfile(src_path):
        return {"ok": False, "error": f"backup not found: {src_path}"}
    target = db_path or _db_path()
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)

    def _restore():
        tmp = target + ".restore.tmp"
        if os.path.exists(tmp):
            os.remove(tmp)
        src = sqlite3.connect(src_path, timeout=30)
        try:
            chk = src.execute("PRAGMA integrity_check;").fetchone()
            if not chk or str(chk[0]).lower() != "ok":
                return {"ok": False, "error": f"backup integrity check failed: {chk}"}
            dst = sqlite3.connect(tmp, timeout=30)
            try:
                dst.execute("PRAGMA busy_timeout=15000;")
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        for sidecar in (target + "-wal", target + "-shm", target + "-journal"):
            if os.path.exists(sidecar):
                try:
                    os.remove(sidecar)
                except OSError:
                    pass
        os.replace(tmp, target)
        _invalidate_init(target)
        return None

    err = _run_write(target, _restore)
    if err is not None:
        return err
    check_integrity(repair=True, db_path=target)
    security.audit_event("memory_restored", {"src": src_path, "target": target}, ok=True, actor="memory_os", risk="medium")
    return {"ok": True, "restored_to": target, "from": src_path}


def export_memories(dest_path=None, scope=None, project=None, db_path=None):
    """Export redacted memory records cleanly to JSON for user inspection or migration."""
    from agx_env.core.config import atomic_write_json

    conn = _open(db_path)
    try:
        clauses, params = [], []
        if scope:
            clauses.append("scope = ?")
            params.append(str(scope))
        if project:
            clauses.append("project = ?")
            params.append(str(project))
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = [dict(r) for r in conn.execute(f"SELECT * FROM memories {where} ORDER BY id ASC", params).fetchall()]
    finally:
        conn.close()
    safe_rows = security.redact_obj(rows)
    if dest_path:
        atomic_write_json(dest_path, {"version": SCHEMA_VERSION if "SCHEMA_VERSION" in globals() else 1, "count": len(safe_rows), "memories": safe_rows}, private=True)
    return {"ok": True, "count": len(safe_rows), "dest_path": dest_path or "", "memories": safe_rows}


def prune_stale_memories(max_age_days=90, include_superseded=True, db_path=None):
    """Delete unpinned stale or superseded memory entries cleanly."""
    cutoff = time.time() - (max(1, int(max_age_days)) * 86400.0)

    def _prune():
        conn = _open(db_path)
        try:
            cur = conn.execute(
                "DELETE FROM memories WHERE pinned = 0 AND (("
                + ("status IN ('superseded','deleted') OR " if include_superseded else "")
                + "updated_at < ?))",
                (cutoff,),
            )
            conn.commit()
            return {"ok": True, "deleted": cur.rowcount}
        finally:
            conn.close()

    return _run_write(db_path or _db_path(), _prune)



