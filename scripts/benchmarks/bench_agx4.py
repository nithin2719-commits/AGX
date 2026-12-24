#!/usr/bin/env python3
"""AGX 4.0 isolated sandbox performance benchmark comparing startup & subsystem latencies."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time


REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))


def measure_import(mod_name: str) -> float:
    code = f"import time; t0=time.perf_counter(); import {mod_name}; print((time.perf_counter()-t0)*1000.0)"
    env = dict(os.environ, AGX_STATE_DIR=os.path.join(REPO, "state"), PYTHONPATH=os.path.join(REPO, "src"))
    r = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env, capture_output=True, text=True, check=True)
    return round(float(r.stdout.strip().splitlines()[-1]), 2)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, AGX_STATE_DIR=os.path.join(tmp, "state"), PYTHONPATH=os.path.join(REPO, "src"))
        os.makedirs(env["AGX_STATE_DIR"], exist_ok=True)

        t0 = time.perf_counter()
        subprocess.run([sys.executable, "src/agx.py", "--version"], cwd=REPO, env=env, check=True, capture_output=True)
        cli_version_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        t0 = time.perf_counter()
        subprocess.run([sys.executable, "src/agx.py", "diagnose"], cwd=REPO, env=env, check=True, capture_output=True)
        cli_diagnose_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        import memory_os
        from agx_env.agents.coding import CodingCheckpointManager, discover_project_intelligence
        from agx_env.intelligence.dag import validate_dag
        from agx_env.intelligence.knowledge_utils import rrf_fuse

        db_path = os.path.join(tmp, "mem.db")
        t0 = time.perf_counter()
        for i in range(50):
            memory_os.add_memory(f"AGX benchmark item {i} local cross-platform", scope="project", subject="bench", db_path=db_path)
        mem_insert_50_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        t0 = time.perf_counter()
        hits = memory_os.search_memory("cross-platform", db_path=db_path)
        mem_search_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        steps = [{"id": f"s{i}", "title": f"Step {i}", "depends_on": [f"s{i-1}"] if i > 0 else []} for i in range(20)]
        t0 = time.perf_counter()
        ok, _ = validate_dag(steps)
        dag_validate_20_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        assert ok

        t0 = time.perf_counter()
        intel = discover_project_intelligence(REPO, max_files=200)
        project_scan_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        cp_file = os.path.join(tmp, "sample.py")
        with open(cp_file, "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        mgr = CodingCheckpointManager(base_dir=os.path.join(tmp, "cps"))
        t0 = time.perf_counter()
        cp = mgr.capture([cp_file], label="bench")
        mgr.restore(cp["id"])
        checkpoint_roundtrip_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        list_a = [{"path": f"doc_{i}.md", "chunk": 0, "score": 1.0 / (i + 1), "snippet": f"Unique snippet {i} testing performance latency"} for i in range(25)]
        t0 = time.perf_counter()
        rrf_fuse([list_a, list_a], top_k=8)
        rrf_fuse_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        report = {
            "python": sys.version.split()[0],
            "imports_ms": {
                "agx": measure_import("agx"),
                "providers": measure_import("providers"),
                "memory_os": measure_import("memory_os"),
                "supervisor": measure_import("supervisor"),
                "security": measure_import("security"),
                "agx_env_core": measure_import("agx_env.core"),
                "agx_env_platforms": measure_import("agx_env.platforms"),
            },
            "operations_ms": {
                "cli_version": cli_version_ms,
                "cli_diagnose": cli_diagnose_ms,
                "memory_insert_50": mem_insert_50_ms,
                "memory_search_fts5": mem_search_ms,
                "memory_hits": len(hits),
                "dag_validate_20_nodes": dag_validate_20_ms,
                "project_intel_scan_200": project_scan_ms,
                "project_files_scanned": intel.get("total_scanned_files"),
                "coding_checkpoint_roundtrip": checkpoint_roundtrip_ms,
                "rrf_fuse_25_items": rrf_fuse_ms,
            },
        }
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
