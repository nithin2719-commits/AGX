#!/usr/bin/env python3
"""AGX 2.0 Proactive Intelligence Engine (transparent, configurable, zero uncontrolled actions)."""
import json
import os
import subprocess
import time

import hud
import providers
import routines
import security
import watchers

from agx_env.core.paths import home as _agx_home

BASE = _agx_home()


def _state_dir():
    d = os.environ.get("AGX_STATE_DIR") or os.path.join(BASE, "state")
    os.makedirs(d, exist_ok=True)
    return d


def _cfg_path():
    return os.path.join(_state_dir(), "proactive.json")


def config():
    default = {
        "enabled": True,
        "vram_warn_pct": 85,
        "ram_warn_pct": 85,
        "disk_warn_pct": 90,
        "track_repos": [],
        "dismissed": {},
    }
    try:
        with open(_cfg_path(), encoding="utf-8") as f:
            loaded = json.load(f)
        if isinstance(loaded, dict):
            default.update(loaded)
    except (OSError, ValueError):
        pass
    return default


def set_config(updates):
    cfg = config()
    for k in ("enabled", "vram_warn_pct", "ram_warn_pct", "disk_warn_pct", "track_repos"):
        if k in updates:
            cfg[k] = updates[k]
    with open(_cfg_path(), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    return cfg


def dismiss(item_id):
    cfg = config()
    dis = dict(cfg.get("dismissed") or {})
    dis[str(item_id)] = time.time() + 6 * 3600
    cfg["dismissed"] = {k: v for k, v in dis.items() if v > time.time()}
    with open(_cfg_path(), "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)
    return {"ok": True, "dismissed": item_id}


def _repo_status(path):
    if not path or not os.path.isdir(os.path.join(path, ".git")):
        return None
    try:
        r = subprocess.run(["git", "-C", path, "status", "--short"], capture_output=True, text=True, timeout=2)
        dirty = len([l for l in r.stdout.splitlines() if l.strip()])
        return {"path": path, "name": os.path.basename(os.path.abspath(path)), "dirty": dirty}
    except Exception:
        return None


def scan(sys_metrics=None, gpu=None, workflows=None, personal_tasks=None):
    """Collect read-only proactive findings & suggested next actions without mutating user state."""
    cfg = config()
    if not cfg.get("enabled", True):
        return {"ok": True, "enabled": False, "suggestions": [], "scanned_at": time.time()}

    dis = cfg.get("dismissed") or {}
    now = time.time()
    suggestions = []

    def add(sid, severity, kind, title, detail, suggested_action=""):
        if float(dis.get(sid, 0)) > now:
            return
        suggestions.append({
            "id": sid,
            "severity": severity,
            "kind": kind,
            "title": title,
            "detail": detail,
            "suggested_action": suggested_action,
            "at": now,
        })

    # 1. System resource pressure (RTX 3070 Ti 8GB VRAM / 32GB RAM / Disk)
    sy = sys_metrics if sys_metrics is not None else hud._sys_metrics()
    if sy.get("mem_pct", 0) >= cfg.get("ram_warn_pct", 85):
        add("sys_ram", "warn", "system", f"High RAM usage ({sy['mem_pct']}%)",
            f"{sy.get('mem_used_gb', '?')} / {sy.get('mem_total_gb', '?')} GB used.",
            "agx workspace system")
    if sy.get("disk_pct", 0) >= cfg.get("disk_warn_pct", 90):
        add("sys_disk", "warn", "system", f"Disk almost full ({sy['disk_pct']}%)",
            "Consider clearing caches under Computer -> Free up space.",
            "agx space")
    g = gpu if gpu is not None else (providers.gpu_stats() if hasattr(providers, "gpu_stats") else None)
    if isinstance(g, dict) and g.get("vram_total_mb"):
        v_pct = round(100.0 * g.get("vram_used_mb", 0) / max(g["vram_total_mb"], 1), 1)
        if v_pct >= cfg.get("vram_warn_pct", 85):
            add("gpu_vram", "warn", "gpu", f"RTX 3070 Ti VRAM high ({v_pct}%)",
                f"{g['vram_used_mb']} / {g['vram_total_mb']} MiB allocated.",
                "Switch active models to cloud or low-VRAM quant")

    # 2. Failed or overdue routines
    try:
        for rec in routines.list_all():
            reps = routines.reports(rec["slug"], 1)
            if not reps:
                continue
            r0 = reps[0]
            if isinstance(r0, dict) and r0.get("error"):
                add(f"rt_err_{rec['slug']}", "error", "routine",
                    f"Routine failed: {rec.get('name', rec['slug'])}",
                    str(r0["error"])[:140],
                    f"agx routine log {rec['slug']}")
            elif isinstance(r0, str) and os.path.isfile(r0):
                with open(r0, encoding="utf-8", errors="replace") as rf:
                    head = rf.read(600)
                if any(tok in head.lower() for tok in ("error:", "failed", "traceback", "exception")):
                    add(f"rt_err_{rec['slug']}", "error", "routine",
                        f"Routine failed: {rec.get('name', rec['slug'])}",
                        head.splitlines()[0][:140] if head.splitlines() else "Routine reported an error",
                        f"agx routine log {rec['slug']}")
    except Exception:
        pass

    # 3. Active folder watchers with recent hits
    try:
        for w in watchers.list_all():
            if w.get("enabled"):
                reps = watchers.reports(w["slug"], 1)
                if not reps:
                    continue
                r0 = reps[0]
                if isinstance(r0, dict) and (now - float(r0.get("at", 0))) < 3600:
                    add(f"watch_{w['slug']}", "info", "watcher",
                        f"Watcher updated: {w.get('name', w['slug'])}",
                        str(r0.get("summary") or r0.get("files") or "")[:140],
                        f"agx watch log {w['slug']}")
                elif isinstance(r0, str) and os.path.isfile(r0) and (now - os.path.getmtime(r0)) < 3600:
                    with open(r0, encoding="utf-8", errors="replace") as wf:
                        snippet = wf.read(300).replace("\n", " ").strip()
                    add(f"watch_{w['slug']}", "info", "watcher",
                        f"Watcher updated: {w.get('name', w['slug'])}",
                        snippet[:140] or os.path.basename(r0),
                        f"agx watch log {w['slug']}")
    except Exception:
        pass

    # 4. Paused/incomplete workflows & overdue personal tasks
    for wf in (workflows or []):
        if wf.get("status") in ("paused", "failed"):
            add(f"wf_{wf['id']}", "warn" if wf["status"] == "paused" else "error", "workflow",
                f"Workflow {wf['status']}: {wf.get('name', wf['id'])}",
                f"Done nodes: {len(wf.get('done_nodes') or [])}",
                f"Resume workflow {wf['id']}")
    pending_tasks = [t for t in (personal_tasks or []) if t.get("status") != "done"]
    overdue = [t for t in pending_tasks if t.get("due_at") and float(t["due_at"]) < now]
    if overdue:
        add("personal_overdue", "warn", "personal",
            f"{len(overdue)} overdue personal task(s)",
            ", ".join(t.get("title", "") for t in overdue[:3]),
            "Open Personal workspace")
    elif len(pending_tasks) >= 5:
        add("personal_backlog", "info", "personal",
            f"{len(pending_tasks)} open personal tasks",
            pending_tasks[0].get("title", ""),
            "Review pending checklist")

    # 5. Tracked git repositories
    for rpath in cfg.get("track_repos") or []:
        st = _repo_status(rpath)
        if st and st["dirty"] > 0:
            add(f"repo_{st['name']}", "info", "repo",
                f"Uncommitted changes in {st['name']} ({st['dirty']} files)",
                st["path"],
                f"Inspect git diff in Dev workspace")

    # 6. Recent denied / high-risk security audit items
    for ev in security.audit_log(limit=10):
        if not ev.get("ok") and (now - float(ev.get("ts", 0))) < 1800:
            add(f"sec_{int(ev.get('ts', 0))}", "warn", "security",
                f"Blocked or denied: {ev.get('event')}",
                json.dumps(ev.get("detail", ""))[:120],
                "Review Audit Log")
            break

    return {
        "ok": True,
        "enabled": True,
        "count": len(suggestions),
        "suggestions": suggestions[:20],
        "scanned_at": now,
    }
