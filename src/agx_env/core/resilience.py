"""Resilience primitives for AGX 4.0: circuit breakers, adaptive limits, bounded retries."""

from __future__ import annotations

import os
import random
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Iterable

from agx_env.core.config import atomic_write_json, read_json
from agx_env.core.paths import state_dir


class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(RuntimeError):
    """Raised instead of calling an external backend whose circuit is open."""

    def __init__(self, name: str, retry_after: float) -> None:
        self.name = name
        self.retry_after = float(retry_after)
        super().__init__(f"circuit '{name}' is open; retry in {retry_after:.0f}s")


class CircuitBreaker:
    """Fail-fast breaker for local/remote model, STT, or TTS endpoints."""

    def __init__(
        self,
        name: str,
        failure_threshold: int = 2,
        recovery_timeout: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if recovery_timeout < 0:
            raise ValueError("recovery_timeout must be >= 0")
        self.name = name
        self.failure_threshold = int(failure_threshold)
        self.recovery_timeout = float(recovery_timeout)
        self._clock = clock
        self._lock = threading.Lock()
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._probe_in_flight = False

    def _current_state(self) -> CircuitState:
        if self._state == CircuitState.OPEN:
            if (self._clock() - self._opened_at) >= self.recovery_timeout:
                self._state = CircuitState.HALF_OPEN
                self._probe_in_flight = False
        return self._state

    @property
    def state(self) -> CircuitState:
        with self._lock:
            return self._current_state()

    def retry_after(self) -> float:
        with self._lock:
            if self._current_state() != CircuitState.OPEN:
                return 0.0
            return max(0.0, self._opened_at + self.recovery_timeout - self._clock())

    def allow(self) -> None:
        """Raise CircuitOpenError if calls should fail fast right now."""
        with self._lock:
            st = self._current_state()
            if st == CircuitState.OPEN:
                raise CircuitOpenError(
                    self.name,
                    max(0.0, self._opened_at + self.recovery_timeout - self._clock()),
                )
            if st == CircuitState.HALF_OPEN:
                if self._probe_in_flight:
                    raise CircuitOpenError(self.name, 1.0)
                self._probe_in_flight = True

    def abort_probe(self) -> None:
        """Release a HALF_OPEN probe slot without recording failure (e.g. generator closed early)."""
        with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._probe_in_flight = False

    def record_success(self) -> None:
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failures = 0
            self._probe_in_flight = False

    def record_failure(self) -> None:
        with self._lock:
            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()
                self._probe_in_flight = False
                return
            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._state = CircuitState.OPEN
                self._opened_at = self._clock()

    def call(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        """Execute fn under breaker protection cleanly releasing probes on BaseException."""
        self.allow()
        completed = False
        try:
            res = fn(*args, **kwargs)
            self.record_success()
            completed = True
            return res
        except Exception:
            self.record_failure()
            completed = True
            raise
        finally:
            if not completed:
                self.abort_probe()


@dataclass
class LimitFact:
    """Learned temporary constraint for a provider/model or tool target."""

    key: str
    action: str  # "shrink", "wait", "wait_long"
    detail: str = ""
    cooldown_s: float = 0.0
    updated_at: float = field(default_factory=time.time)
    ttl_s: float = 86400.0
    hits: int = 1

    def is_expired(self, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        return (ts - self.updated_at) > self.ttl_s

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "action": self.action,
            "detail": self.detail,
            "cooldown_s": self.cooldown_s,
            "updated_at": self.updated_at,
            "ttl_s": self.ttl_s,
            "hits": self.hits,
        }


class LimitLearner:
    """Adaptive provider/tool limit learner persisted cleanly inside AGX state."""

    DEFAULT_TTL_S = 86400.0

    def __init__(self, path: str | None = None, clock: Callable[[], float] = time.time) -> None:
        self._path = path
        self._clock = clock
        self._lock = threading.Lock()
        self._facts: dict[str, LimitFact] = {}
        self._loaded = False

    def _file_path(self) -> str:
        if self._path:
            return self._path
        return os.path.join(state_dir(), "limit_facts.json")

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        data = read_json(self._file_path(), default={})
        if isinstance(data, dict):
            now = self._clock()
            for k, row in data.items():
                if not isinstance(row, dict):
                    continue
                fact = LimitFact(
                    key=str(row.get("key") or k),
                    action=str(row.get("action") or "wait"),
                    detail=str(row.get("detail") or "")[:300],
                    cooldown_s=float(row.get("cooldown_s") or 0.0),
                    updated_at=float(row.get("updated_at") or now),
                    ttl_s=float(row.get("ttl_s") or self.DEFAULT_TTL_S),
                    hits=int(row.get("hits") or 1),
                )
                if not fact.is_expired(now):
                    self._facts[k] = fact

    def _save_unlocked(self) -> None:
        now = self._clock()
        self._facts = {k: v for k, v in self._facts.items() if not v.is_expired(now)}
        atomic_write_json(
            self._file_path(),
            {k: v.to_dict() for k, v in self._facts.items()},
            private=True,
        )

    def record(
        self,
        key: str,
        action: str,
        *,
        detail: str = "",
        cooldown_s: float = 0.0,
        ttl_s: float = DEFAULT_TTL_S,
    ) -> LimitFact:
        """Record a limit observation ('shrink', 'wait', 'wait_long')."""
        if action not in ("shrink", "wait", "wait_long"):
            raise ValueError(f"unsupported limit action: {action}")
        now = self._clock()
        with self._lock:
            self._ensure_loaded()
            prev = self._facts.get(key)
            hits = (prev.hits + 1) if prev and not prev.is_expired(now) else 1
            fact = LimitFact(
                key=key,
                action=action,
                detail=str(detail or "")[:300],
                cooldown_s=max(0.0, float(cooldown_s)),
                updated_at=now,
                ttl_s=float(ttl_s),
                hits=hits,
            )
            self._facts[key] = fact
            self._save_unlocked()
            return fact

    def get(self, key: str) -> LimitFact | None:
        with self._lock:
            self._ensure_loaded()
            fact = self._facts.get(key)
            if not fact:
                return None
            if fact.is_expired(self._clock()):
                self._facts.pop(key, None)
                self._save_unlocked()
                return None
            return fact

    def classify_error(self, message: str) -> tuple[str, float]:
        """Classify a provider/runtime error string into a limit action and suggested delay."""
        low = (message or "").lower()
        if any(tok in low for tok in ("context length", "context_length", "too many tokens", "maximum context", "token limit", "payload too large")):
            return "shrink", 0.0
        if any(tok in low for tok in ("daily limit", "quota exceeded", "billing", "insufficient_quota")):
            return "wait_long", 300.0
        if any(tok in low for tok in ("429", "rate limit", "too many requests", "retry-after", "timeout", "timed out")):
            return "wait", 5.0
        return "wait", 2.0

    def record_error(self, key: str, message: str) -> LimitFact:
        action, cooldown = self.classify_error(message)
        return self.record(key, action, detail=message, cooldown_s=cooldown)

    def clear(self, key: str | None = None) -> None:
        with self._lock:
            self._ensure_loaded()
            if key is None:
                self._facts.clear()
            else:
                self._facts.pop(key, None)
            self._save_unlocked()


def retry_bounded(
    fn: Callable[[], Any],
    *,
    attempts: int = 3,
    base_delay: float = 0.25,
    max_delay: float = 5.0,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
    should_retry: Callable[[BaseException], bool] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Any:
    """Execute fn up to attempts times with bounded exponential backoff + jitter."""
    max_tries = max(1, int(attempts))
    last_exc: BaseException | None = None
    for idx in range(max_tries):
        try:
            return fn()
        except retry_on as exc:
            last_exc = exc
            if idx + 1 >= max_tries:
                raise
            if should_retry is not None and not should_retry(exc):
                raise
            delay = min(max_delay, base_delay * (2 ** idx))
            jitter = random.uniform(0.0, delay * 0.2)
            sleep(delay + jitter)
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("retry_bounded exhausted unexpectedly")


def first_available(items: Iterable[Any], predicate: Callable[[Any], bool]) -> Any | None:
    """Return the first element satisfying predicate or None."""
    for item in items:
        if predicate(item):
            return item
    return None
