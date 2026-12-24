"""Cross-platform background job runner, idempotency receipts, and promise honesty guard."""

from __future__ import annotations

import os
import re
import time
from typing import Any, Callable

from agx_env.core.config import atomic_write_json, read_json
from agx_env.core.locks import PidLockFile
from agx_env.core.paths import state_dir


_PROMISE_RE = re.compile(
    r"(?i)\b(?:i(?:'| wi)?ll\s+(?:check back|follow up|monitor|watch|remind you|notify you|run this later)|"
    r"checking\s+in\s+the\s+background|running\s+periodically)\b"
)


def detect_unbacked_promise(text: str, active_job_ids: list[str] | None = None) -> dict[str, Any]:
    """Flag assistant text claiming scheduled/background work when no real job ID is registered."""
    clean = str(text or "").strip()
    matched = _PROMISE_RE.search(clean)
    jobs = [str(j) for j in (active_job_ids or []) if str(j).strip()]
    if matched and not jobs:
        return {
            "unbacked_promise": True,
            "phrase": matched.group(0),
            "note": "Response promised future background monitoring without registering a tracked job ID.",
        }
    return {"unbacked_promise": False, "phrase": "", "note": ""}


class IdempotentJobRunner:
    """Executes scheduled routines/watchers under PID lock + durable idempotency receipts."""

    def __init__(self, receipts_path: str | None = None) -> None:
        self._path = receipts_path

    def _receipts_file(self) -> str:
        return self._path or os.path.join(state_dir(), "job_receipts.json")

    def already_completed(self, idempotency_key: str) -> bool:
        data = read_json(self._receipts_file(), default={}) or {}
        return str(idempotency_key) in data if isinstance(data, dict) else False

    def run_once(
        self,
        job_id: str,
        idempotency_key: str,
        fn: Callable[[], Any],
        *,
        lock_dir: str | None = None,
    ) -> dict[str, Any]:
        key = str(idempotency_key or "").strip()
        if key and self.already_completed(key):
            return {"ok": True, "replayed": True, "job_id": job_id, "idempotency_key": key}

        ldir = lock_dir or os.path.join(state_dir(), "job_locks")
        os.makedirs(ldir, exist_ok=True)
        clean_id = "".join(c if c.isalnum() or c in "-_." else "_" for c in str(job_id))
        lock = PidLockFile(os.path.join(ldir, f"{clean_id}.lock"), metadata={"job_id": job_id})
        ok, owner = lock.acquire()
        if not ok:
            return {"ok": False, "skipped": True, "reason": f"locked by PID {owner.get('pid')}", "job_id": job_id}
        try:
            if key and self.already_completed(key):
                return {"ok": True, "replayed": True, "job_id": job_id, "idempotency_key": key}
            out = fn()
            if key:
                data = read_json(self._receipts_file(), default={}) or {}
                if not isinstance(data, dict):
                    data = {}
                data[key] = {"job_id": job_id, "completed_at": time.time()}
                if len(data) > 1000:
                    oldest = sorted(data.items(), key=lambda kv: float((kv[1] or {}).get("completed_at") or 0))
                    data = dict(oldest[-800:])
                atomic_write_json(self._receipts_file(), data, private=True)
            return {"ok": True, "replayed": False, "job_id": job_id, "result": out}
        finally:
            lock.release()
