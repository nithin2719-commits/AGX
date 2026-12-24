"""Multi-agent contracts, daily call caps, handoff sanitization, and file lock ownership."""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from agx_env.core.config import atomic_write_json, read_json
from agx_env.core.paths import state_dir
from agx_env.core.security import redact_obj


MAX_HANDOFF_HOPS = 4


@dataclass
class AgentContract:
    """Formal capability, boundary, and resource contract for an AGX specialist agent."""

    role: str
    responsibilities: str
    allowed_tools: tuple[str, ...] = ()
    allow_write: bool = False
    allow_exec: bool = False
    max_tokens: int = 8192
    timeout_s: float = 120.0
    max_handoffs: int = MAX_HANDOFF_HOPS
    input_schema: dict[str, str] = field(default_factory=lambda: {"goal": "str"})
    output_schema: dict[str, str] = field(default_factory=lambda: {"answer": "str", "evidence": "list"})

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "responsibilities": self.responsibilities,
            "allowed_tools": list(self.allowed_tools),
            "allow_write": self.allow_write,
            "allow_exec": self.allow_exec,
            "max_tokens": self.max_tokens,
            "timeout_s": self.timeout_s,
            "max_handoffs": self.max_handoffs,
            "input_schema": dict(self.input_schema),
            "output_schema": dict(self.output_schema),
        }


class AgentCallLedger:
    """Bounded daily call budget and team concurrency governor across specialists."""

    def __init__(self, max_daily_calls: int = 200, max_concurrent: int = 4, path: str | None = None) -> None:
        self.max_daily_calls = max(1, int(max_daily_calls))
        self.max_concurrent = max(1, int(max_concurrent))
        self._path = path
        self._lock = threading.Lock()
        self._sem = threading.Semaphore(self.max_concurrent)

    def _file_path(self) -> str:
        return self._path or os.path.join(state_dir(), "agent_call_ledger.json")

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d", time.gmtime())

    def _today_counts(self) -> dict[str, Any]:
        data = read_json(self._file_path(), default={}) or {}
        if not isinstance(data, dict) or data.get("day") != self._today():
            data = {"day": self._today(), "counts": {}}
        data.setdefault("counts", {})
        return data

    def _wait_for_place(self, wait: float, cancelled: Callable[[], bool] | None) -> str:
        end = time.monotonic() + max(0.0, float(wait))
        while True:
            left = end - time.monotonic()
            if self._sem.acquire(timeout=min(0.25, max(0.0, left))):
                return ""
            if cancelled is not None and cancelled():
                return "cancelled while waiting for a place"
            if left <= 0:
                return "team concurrency ceiling busy"

    def acquire_turn(
        self, role: str, *, hops: int = 0, wait: float = 2.0, place: bool = True,
        cancelled: Callable[[], bool] | None = None,
    ) -> tuple[bool, str]:
        """Count one turn for `role` against today's cap and, with `place`, take one of the seats for working at the same time.

        A full team is normal (a turn takes as long as its model), so the caller says how long it can wait. Nothing is
        locked meanwhile: the others can still start, finish and be counted.
        """
        if int(hops) > MAX_HANDOFF_HOPS:
            return False, f"handoff hop ceiling exceeded ({hops} > {MAX_HANDOFF_HOPS})"

        def capped(data: dict[str, Any]) -> str:
            cur = int(data["counts"].get(role, 0))
            return f"daily call cap reached for '{role}' ({cur}/{self.max_daily_calls})" if cur >= self.max_daily_calls else ""

        with self._lock:
            why = capped(self._today_counts())
        if not why and place:
            why = self._wait_for_place(wait, cancelled)
            if why:
                return False, why
        if why:
            return False, why
        with self._lock:
            data = self._today_counts()
            why = capped(data)                       # someone else may have used the last one while we waited
            if not why:
                data["counts"][role] = int(data["counts"].get(role, 0)) + 1
                atomic_write_json(self._file_path(), data, private=True)
        if why and place:
            self.release_turn()
        return (False, why) if why else (True, "ok")

    def release_turn(self) -> None:
        try:
            self._sem.release()
        except ValueError:
            pass

    def usage_today(self) -> dict[str, int]:
        data = read_json(self._file_path(), default={}) or {}
        if isinstance(data, dict) and data.get("day") == self._today():
            return {str(k): int(v) for k, v in (data.get("counts") or {}).items()}
        return {}


def sanitize_handoff_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strip orphaned assistant tool_calls lacking tool replies and scrub secrets before handoff."""
    cleaned: list[dict[str, Any]] = []
    tool_reply_ids: set[str] = {
        str(m.get("tool_call_id") or "")
        for m in (messages or [])
        if isinstance(m, dict) and m.get("role") == "tool" and m.get("tool_call_id")
    }
    valid_call_ids: set[str] = set()

    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "assistant" and isinstance(m.get("tool_calls"), list):
            kept_tcs = [
                tc for tc in m["tool_calls"]
                if isinstance(tc, dict) and str(tc.get("id") or "") in tool_reply_ids
            ]
            for tc in kept_tcs:
                valid_call_ids.add(str(tc["id"]))
            item = dict(m)
            if kept_tcs:
                item["tool_calls"] = kept_tcs
            else:
                item.pop("tool_calls", None)
                if not item.get("content"):
                    continue
            cleaned.append(redact_obj(item))
        elif role == "tool":
            tcid = str(m.get("tool_call_id") or "")
            if tcid and tcid not in valid_call_ids:
                continue
            cleaned.append(redact_obj(m))
        else:
            cleaned.append(redact_obj(m))
    return cleaned


class WorkspaceLockRegistry:
    """Thread-safe shared file ownership tracker so concurrent agents never overwrite each other."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._claims: dict[str, dict[str, str]] = {}  # abspath -> {owner, task_id}

    @staticmethod
    def _norm(path: str) -> str:
        return os.path.normcase(os.path.realpath(os.path.abspath(path)))

    def claim(self, owner: str, paths: list[str], *, task_id: str = "") -> tuple[bool, list[str]]:
        norm_paths = [self._norm(p) for p in (paths or []) if str(p).strip()]
        conflicts: list[str] = []
        with self._lock:
            for p in norm_paths:
                existing = self._claims.get(p)
                if existing and existing.get("owner") != owner:
                    conflicts.append(f"{p} (held by {existing['owner']})")
            if conflicts:
                return False, conflicts
            for p in norm_paths:
                self._claims[p] = {"owner": owner, "task_id": task_id}
            return True, []

    def release(self, owner: str, paths: list[str] | None = None) -> int:
        released = 0
        with self._lock:
            if paths is None:
                drop = [k for k, v in self._claims.items() if v.get("owner") == owner]
            else:
                targets = {self._norm(p) for p in paths}
                drop = [k for k in targets if self._claims.get(k, {}).get("owner") == owner]
            for k in drop:
                self._claims.pop(k, None)
                released += 1
        return released

    def owner_of(self, path: str) -> dict[str, str] | None:
        with self._lock:
            info = self._claims.get(self._norm(path))
            return dict(info) if info else None


DEFAULT_LEDGER = AgentCallLedger()
WORKSPACE_LOCKS = WorkspaceLockRegistry()
