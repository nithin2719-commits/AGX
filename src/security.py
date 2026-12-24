"""
AGX Security & Governance Compatibility Layer.

Re-exports Layer 1 `agx_env.core.security`, `agx_env.core.events`, and `agx_env.core.paths`
so existing modules and tests retain 100% API compatibility while using centralized,
cross-platform security, secret redaction, audit logging, and disk-backed cancellation.
"""

from __future__ import annotations

import os
import re
import threading

from agx_env.core.events import (
    cancel_reason,
    clear_cancel,
    emit_os_event,
    is_cancelled,
    recent_os_events,
    request_cancel as _core_request_cancel,
    subscribe_os_events,
    unsubscribe_os_events,
)
from agx_env.core.paths import safe_path, state_dir
from agx_env.core.security import (
    AUDIT_MAX_BYTES,
    KNOWN_TOOLS,
    READ_ONLY_TOOLS,
    SENSITIVE_COMPUTER_ACTIONS,
    SENSITIVE_TOOLS,
    PolicyDecision,
    ToolInspectorPipeline,
    audit_event,
    audit_log,
    check_tool_policy,
    desktop_input_command,
    inspect_command_execution,
    is_dangerous_command,
    is_sensitive_computer_action,
    lock_command,
    redact_obj,
    redact_secrets,
    run_with_timeout,
    safe_compile_regex,
    scan_untrusted,
    wrap_untrusted,
)

from agx_env.core import events as _core_events

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()
STATE = state_dir(BASE)

_CANCEL_LOCK = _core_events._CANCEL_LOCK
_CANCELLED = _core_events._CANCELLED_MEM
_EVENT_LOCK = _core_events._SUBS_LOCK
_EVENT_SUBS = _core_events._OS_SUBS
_EVENT_SEQ = 0


def _state_dir() -> str:
    return state_dir(BASE)


def _audit_path() -> str:
    return os.path.join(_state_dir(), "audit.jsonl")


def _events_path() -> str:
    return os.path.join(_state_dir(), "os_events.jsonl")


def request_cancel(run_id, reason="cancelled by user"):
    """Request cooperative + disk-persisted cancellation for a run and audit it."""
    res = _core_request_cancel(run_id, reason=reason)
    if res.get("ok"):
        with _CANCEL_LOCK:
            _CANCELLED[str(run_id).strip()] = res["reason"]
        audit_event(
            "run_cancel_requested",
            {"run_id": res["run_id"], "reason": res["reason"]},
            ok=True,
            risk="medium",
        )
    return res
