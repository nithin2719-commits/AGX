"""Pre-flight DAG validation and machine-verifiable completion evidence gates."""

from __future__ import annotations

import re
from typing import Any


def validate_dag(steps: list[dict[str, Any]], *, max_steps: int = 32) -> tuple[bool, list[str]]:
    """Validate DAG steps: no cycles, no duplicate IDs, valid depends_on, bounded count."""
    errors: list[str] = []
    if not isinstance(steps, list) or not steps:
        return False, ["plan has zero steps"]
    if len(steps) > max_steps:
        errors.append(f"plan exceeds max_steps={max_steps} (got {len(steps)})")

    ids: list[str] = []
    seen: set[str] = set()
    by_id: dict[str, dict[str, Any]] = {}
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            errors.append(f"step[{idx}] is not a dict")
            continue
        sid = str(step.get("id") or "").strip()
        if not sid:
            errors.append(f"step[{idx}] missing non-empty id")
            continue
        if sid in seen:
            errors.append(f"duplicate step id: '{sid}'")
            continue
        seen.add(sid)
        ids.append(sid)
        by_id[sid] = step
        if not str(step.get("prompt") or step.get("title") or "").strip():
            errors.append(f"step '{sid}' has empty prompt/title")
        timeout = step.get("timeout_s")
        if timeout is not None:
            try:
                if float(timeout) <= 0 or float(timeout) > 3600:
                    errors.append(f"step '{sid}' invalid timeout_s={timeout}")
            except (TypeError, ValueError):
                errors.append(f"step '{sid}' non-numeric timeout_s={timeout}")

    indeg: dict[str, int] = {sid: 0 for sid in ids}
    adj: dict[str, list[str]] = {sid: [] for sid in ids}
    for sid in ids:
        deps = step_deps(by_id[sid])
        if sid in deps:
            errors.append(f"step '{sid}' cannot depend on itself")
            continue
        for dep in deps:
            if dep not in seen:
                errors.append(f"step '{sid}' references missing dependency '{dep}'")
            else:
                indeg[sid] += 1
                adj[dep].append(sid)

    # Kahn topological sort to catch cycles
    q = [sid for sid in ids if indeg[sid] == 0]
    visited = 0
    while q:
        cur = q.pop(0)
        visited += 1
        for nxt in adj[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                q.append(nxt)

    if visited != len(ids) and not any("missing dependency" in e for e in errors):
        cycle_nodes = [sid for sid in ids if indeg[sid] > 0]
        errors.append(f"cyclic dependency detected involving: {', '.join(cycle_nodes)}")

    return len(errors) == 0, errors


def step_deps(step: dict[str, Any]) -> list[str]:
    deps = step.get("depends_on") or []
    return [str(d).strip() for d in deps if str(d).strip()]


_FAILURE_LINE_RE = re.compile(
    r"^(?:error:|failed:|fatal:|exception:|traceback\s*\(|cannot\b|unable to\b|not possible\b)",
    re.IGNORECASE,
)


def verify_evidence(
    step: dict[str, Any],
    raw_res: dict[str, Any] | None,
    *,
    require_tool_evidence: bool = False,
) -> tuple[bool, str, dict[str, Any]]:
    """Verify agent output using concrete execution evidence instead of blind text claims."""
    res = raw_res if isinstance(raw_res, dict) else {}
    if res.get("error"):
        return False, str(res["error"])[:200], {"verifiable": False}

    text = str(res.get("answer") or res.get("text") or "").strip()
    if len(text) < 4:
        return False, "empty agent response", {"verifiable": False}

    first_line = text.splitlines()[0].strip()
    if _FAILURE_LINE_RE.match(first_line) and len(text) < 200:
        return False, f"reported failure: {first_line[:120]}", {"verifiable": False}

    ev = {
        "files_modified": list(res.get("files_modified") or []),
        "tests_executed": list(res.get("tests_executed") or []),
        "commands": list(res.get("commands") or []),
        "sources": list(res.get("sources") or []),
        "steps": list(res.get("steps") or []),
    }
    has_concrete = any(bool(v) for v in ev.values())
    if require_tool_evidence and not has_concrete:
        return False, "missing execution evidence (files, commands, tests, steps, or sources)", {"verifiable": False, **ev}

    return True, "ok", {"verifiable": has_concrete, **ev}
