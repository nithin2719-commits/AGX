"""Unified event bus, TraceSpan observability, and cross-process cancellation."""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from agx_env.core.config import atomic_write_json, read_json
from agx_env.core.paths import safe_path, state_dir


_OS_SUBS: list[queue.Queue] = []
_SUBS_LOCK = threading.Lock()
_CANCEL_LOCK = threading.Lock()
_CANCELLED_MEM: dict[str, str] = {}
_EVENT_SEQ = 0


def _events_file() -> str:
    return os.path.join(state_dir(), "os_events.jsonl")


def _cancel_dir() -> str:
    path = os.path.join(state_dir(), "cancellations")
    os.makedirs(path, exist_ok=True)
    return path


def _cancel_file(run_id: str) -> str | None:
    clean = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in str(run_id or "")).strip("._")
    if not clean:
        return None
    root = _cancel_dir()
    return safe_path(os.path.join(root, f"{clean}.json"), root)


def _redact_payload(obj: Any) -> Any:
    """Lazy-imported object redaction to avoid import cycles."""
    from agx_env.core.security import redact_obj

    return redact_obj(obj)


def emit_os_event(
    kind: str,
    data: dict[str, Any] | None = None,
    run_id: str = "",
    agent: str = "",
    level: str = "info",
) -> dict[str, Any]:
    """Emit a structured OS event to os_events.jsonl and notify live SSE subscribers."""
    global _EVENT_SEQ
    with _SUBS_LOCK:
        _EVENT_SEQ += 1
        seq = _EVENT_SEQ
        subs = list(_OS_SUBS)

    evt = {
        "seq": seq,
        "ts": time.time(),
        "kind": str(kind or "event"),
        "type": str(kind or "event"),
        "level": str(level or "info"),
        "run_id": str(run_id or ""),
        "agent": str(agent or ""),
        "data": _redact_payload(data if data is not None else {}),
    }
    line = json.dumps(evt, ensure_ascii=False)
    path = _events_file()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass

    dead: list[queue.Queue] = []
    for q in subs:
        try:
            q.put_nowait(evt)
        except queue.Full:
            try:
                q.get_nowait()
                q.put_nowait(evt)
            except Exception:
                pass
        except Exception:
            dead.append(q)
    if dead:
        with _SUBS_LOCK:
            for q in dead:
                if q in _OS_SUBS:
                    _OS_SUBS.remove(q)
    return evt


def subscribe_os_events(q: queue.Queue | None = None, add: bool = True) -> queue.Queue:
    """Register or unregister a Queue subscriber; returns a new Queue when q is None."""
    target = q if q is not None else queue.Queue(maxsize=256)
    with _SUBS_LOCK:
        if add:
            if target not in _OS_SUBS:
                _OS_SUBS.append(target)
        elif target in _OS_SUBS:
            _OS_SUBS.remove(target)
    return target


def unsubscribe_os_events(q: queue.Queue) -> None:
    """Unregister a previously subscribed event queue."""
    with _SUBS_LOCK:
        if q in _OS_SUBS:
            _OS_SUBS.remove(q)


def recent_os_events(limit: int = 80, run_id: str = "") -> list[dict[str, Any]]:
    """Return up to the last `limit` recorded OS events, optionally filtered by run_id."""
    path = _events_file()
    if not os.path.isfile(path):
        return []
    out: list[dict[str, Any]] = []
    rid_filter = str(run_id or "").strip()
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
        for ln in reversed(lines):
            ln = ln.strip()
            if not ln:
                continue
            try:
                item = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if rid_filter and item.get("run_id") != rid_filter:
                continue
            out.append(item)
            if len(out) >= max(1, int(limit)):
                break
    except OSError:
        return []
    out.reverse()
    return out


def request_cancel(run_id: str, reason: str = "cancelled by user") -> dict[str, Any]:
    """Persistently request cancellation so separate worker/API processes observe it."""
    rid = str(run_id or "").strip()
    if not rid:
        return {"ok": False, "error": "run_id required"}
    clean_reason = str(reason or "cancelled by user")[:160]
    with _CANCEL_LOCK:
        _CANCELLED_MEM[rid] = clean_reason
    cpath = _cancel_file(rid)
    if cpath:
        atomic_write_json(
            cpath,
            {"run_id": rid, "reason": clean_reason, "ts": time.time(), "pid": os.getpid()},
            private=True,
        )
    emit_os_event("run.cancel_requested", {"reason": clean_reason}, run_id=rid, level="warn")
    return {"ok": True, "run_id": rid, "reason": clean_reason}


def is_cancelled(run_id: str) -> bool:
    """Check both fast in-memory cancellation map and cross-process cancellation file."""
    rid = str(run_id or "").strip()
    if not rid:
        return False
    with _CANCEL_LOCK:
        if rid in _CANCELLED_MEM:
            return True
    cpath = _cancel_file(rid)
    if cpath and os.path.isfile(cpath):
        data = read_json(cpath, default={})
        reason = str(data.get("reason") or "cancelled") if isinstance(data, dict) else "cancelled"
        with _CANCEL_LOCK:
            _CANCELLED_MEM[rid] = reason
        return True
    return False


def cancel_reason(run_id: str) -> str:
    rid = str(run_id or "").strip()
    if not rid:
        return ""
    with _CANCEL_LOCK:
        if rid in _CANCELLED_MEM:
            return _CANCELLED_MEM[rid]
    cpath = _cancel_file(rid)
    if cpath and os.path.isfile(cpath):
        data = read_json(cpath, default={})
        if isinstance(data, dict):
            return str(data.get("reason") or "")
    return ""


def clear_cancel(run_id: str) -> None:
    rid = str(run_id or "").strip()
    if not rid:
        return
    with _CANCEL_LOCK:
        _CANCELLED_MEM.pop(rid, None)
    cpath = _cancel_file(rid)
    if cpath and os.path.isfile(cpath):
        try:
            os.remove(cpath)
        except OSError:
            pass


def list_cancellations() -> list[dict[str, Any]]:
    root = _cancel_dir()
    out: list[dict[str, Any]] = []
    for name in sorted(os.listdir(root)):
        if name.endswith(".json"):
            data = read_json(os.path.join(root, name), default=None)
            if isinstance(data, dict):
                out.append(data)
    return out


@dataclass
class TraceSpan:
    """Hierarchical trace span (Langfuse-inspired local observability tree)."""

    name: str
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    span_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    parent_span_id: str = ""
    start_ts: float = field(default_factory=time.time)
    end_ts: float | None = None
    status: str = "running"
    attrs: dict[str, Any] = field(default_factory=dict)

    def finish(self, status: str = "ok", **extra: Any) -> "TraceSpan":
        self.end_ts = time.time()
        self.status = status
        if extra:
            self.attrs.update(_redact_payload(extra))
        emit_os_event(
            "trace.span",
            self.to_dict(),
            run_id=self.trace_id,
            level="error" if status == "error" else "info",
        )
        return self

    def child(self, name: str, **attrs: Any) -> "TraceSpan":
        return TraceSpan(
            name=name,
            trace_id=self.trace_id,
            parent_span_id=self.span_id,
            attrs=_redact_payload(attrs),
        )

    def to_dict(self) -> dict[str, Any]:
        duration_ms = None if self.end_ts is None else round((self.end_ts - self.start_ts) * 1000.0, 2)
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "name": self.name,
            "start_ts": self.start_ts,
            "end_ts": self.end_ts,
            "duration_ms": duration_ms,
            "status": self.status,
            "attrs": _redact_payload(self.attrs),
        }


def order_observations(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Format spans into a parent-before-child deterministic timeline tree."""
    by_parent: dict[str, list[dict[str, Any]]] = {}
    known_ids = {str(s.get("span_id") or "") for s in spans}
    for sp in spans:
        pid = str(sp.get("parent_span_id") or "")
        if pid not in known_ids:
            pid = ""
        by_parent.setdefault(pid, []).append(sp)
    for children in by_parent.values():
        children.sort(key=lambda s: (float(s.get("start_ts") or 0.0), str(s.get("span_id") or "")))

    ordered: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(parent_id: str, depth: int) -> None:
        for item in by_parent.get(parent_id, []):
            sid = str(item.get("span_id") or "")
            if sid and sid in seen:
                continue
            if sid:
                seen.add(sid)
            node = dict(item)
            node["depth"] = depth
            ordered.append(node)
            if sid:
                walk(sid, depth + 1)

    walk("", 0)
    return ordered
