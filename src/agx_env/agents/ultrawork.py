"""Ultrawork: plan, do each step, prove it, then verify the whole against the goal.

It runs inside a worker, so it works in its own copy of the repository and can be stopped and reviewed like any
worker. `ask(prompt)` talks to the model and returns (text, tools_used); it is a parameter so the loop can be tested
without one. A step counts as proven only when the model's check actually ran something (a tool that runs code):
a model saying "looks good" is recorded as "not proven"."""
from __future__ import annotations

import json
import re
from typing import Any, Callable

MAX_PLAN_STEPS = 6
RETRIES = 1
RUNS_CODE = ("run_code", "run_command")


def parse_plan(text: str, goal: str) -> list[dict[str, str]]:
    """Steps from the model's reply (a JSON object or list, maybe inside a code fence); one step of the goal if unreadable."""
    raw = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    for cand in (raw, raw[raw.find("{"):raw.rfind("}") + 1], raw[raw.find("["):raw.rfind("]") + 1]):
        try:
            data = json.loads(cand)
        except ValueError:
            continue
        items = data.get("steps") if isinstance(data, dict) else data
        out = []
        for it in items if isinstance(items, list) else []:
            if isinstance(it, dict) and str(it.get("do") or "").strip():
                out.append({"do": str(it["do"]).strip()[:600], "prove": str(it.get("prove") or "").strip()[:400]})
        if out:
            return out[:MAX_PLAN_STEPS]
    return [{"do": goal, "prove": ""}]


def _verdict(text: str) -> tuple[bool, str]:
    m = re.search(r"\b(PASS|FAIL)\b[:\s-]*(.*)", text or "", re.S)
    return (bool(m) and m.group(1) == "PASS"), (m.group(2).strip()[:300] if m else (text or "").strip()[:300] or "no verdict given")


def run(goal: str, ask: Callable[[str], tuple[str, list[str]]], emit: Callable[[str], None], diff_summary: Callable[[], str]) -> dict[str, Any]:
    emit("planning")
    plan_text, _ = ask(
        "Plan this goal as 2 to %d small steps. Reply with only JSON: "
        '{"steps": [{"do": "what to change", "prove": "a command or test that shows it worked"}]}.\n\nGoal: %s' % (MAX_PLAN_STEPS, goal))
    steps = parse_plan(plan_text, goal)
    emit(f"plan: {len(steps)} step{'s' if len(steps) != 1 else ''}")
    results: list[dict[str, Any]] = []
    for i, st in enumerate(steps, 1):
        label = f"step {i}/{len(steps)}"
        note, proven, ok = "", False, False
        feedback = ""
        for attempt in range(RETRIES + 1):
            emit(f"{label}: {st['do'][:90]}" + (" (again)" if attempt else ""))
            ask(f"Overall goal: {goal}\nDo only this step: {st['do']}" + (f"\n\nThe last check failed: {feedback}\nFix that." if feedback else ""))
            emit(f"{label}: checking")
            said, used = ask(
                f"Now prove that this step worked: {st['do']}\n"
                + (f"Suggested check: {st['prove']}\n" if st["prove"] else "")
                + "Run a real check with your code tool (a test, a script, a command), then answer PASS or FAIL and one line of evidence.")
            ok, note = _verdict(said)
            proven = any(t in RUNS_CODE for t in used)
            if ok and proven:
                break
            feedback = note if not ok else "you answered PASS without running any check; run one"
        results.append({"step": st["do"], "passed": ok, "proven": ok and proven, "note": note})
        if not ok:
            emit(f"{label}: failed, stopping")
            break
    emit("verifying the whole")
    stat = diff_summary()
    final, _ = ask(f"Goal: {goal}\nChanges made:\n{stat or '(no files changed)'}\nDoes this fully meet the goal? Answer PASS or FAIL and one line why.")
    complete, why = _verdict(final)
    all_done = len(results) == len(steps) and all(r["passed"] for r in results)
    lines = [f"{'proven' if r['proven'] else 'passed, not proven' if r['passed'] else 'FAILED'}: {r['step'][:80]}" + (f" ({r['note']})" if r["note"] else "") for r in results]
    return {"results": results, "complete": complete and all_done, "summary": "\n".join(lines) + f"\nfinal check: {'PASS' if complete else 'FAIL'} {why}"}
