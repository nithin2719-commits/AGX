# AGX 4.0 Release Readiness Assessment

**Sandbox Evaluated:** `/home/nithin/agx-4.0-sandbox` (`0d16293`)  
**Production Baseline:** `/home/nithin/agent-team` (`main` at `1f3121c`, untouched)  
**Overall Recommendation:** **NO-GO for AGX `v4.0.0` General Availability / Windows Release / PyPI Publish** (**CONDITIONAL HOLD** pending fixes below before merging to `main`)

---

## 1. Release Gate Summary

| Release Gate | Status | Basis |
|---|---|---|
| Git & Sandbox Isolation | **PASS** | `/home/nithin/agent-team` clean on `1f3121c`; sandbox isolated with `AGX_STATE_DIR` respected across runtime/tests. |
| Core Modularity (`agx_env/`) & Backward Compatibility | **PASS (with Shelfware Caveat)** | 29/29 `agx_env.*` modules import cleanly in forward & reverse order with 0 circular imports; 100% public top-level symbol preservation vs `main`. However, 8 major AGX 4.0 abstractions remain unwired from root entrypoints. |
| Unit & Regression Test Suite (`tests/`) | **PASS (Arch Linux Host Only)** | `581 tests in 38.055s -> OK (skipped=5)` (`576` pass, `5` skipped). Note CI command `tests/agx4 -t .` fails on Python 3.10. |
| Health Reporting & Observability | **FAIL (CRITICAL)** | `dashboard.py:/api/health` permanently returns `status: "degraded"` and `providers_ready: 0` due to dict/list schema mismatch, and ignores `LIFECYCLE.health_report()`. |
| Security Hardening | **FAIL (HIGH)** | `agent.run_command(sandbox=True)` leaks `os.environ` keys & mounts `/` read-only (`--ro-bind / /`, no `--clearenv`); `agent.run_tool` & `computer` bypass `check_tool_policy`/`ToolInspectorPipeline`/`is_protected_pid`; `mcpclient` trusts spoofed `readOnlyHint` for unlisted verbs (`apply_patch`, `fs_write`) & skips error quarantine; `http_fetch_public` bypasses `AGX_OFFLINE=1`; `/ext/token` exposes auth token on loopback without auth. |
| Reliability & Recovery | **CONDITIONAL PASS (1 Medium Defect)** | `supervisor` DAG cycles, retries, cancellation checkpoints, resume, `atomic_write_json` read-only protection, and concurrent SQLite WAL writes passed; `memory_os.check_integrity(repair=True)` crashed uncaught (`DatabaseError: vtable constructor failed: memories_fts`) on tail corruption (`restore_memory` recovered cleanly). |
| Packaging (`pyproject.toml`) | **FAIL (HIGH)** | `agx:main()` crashes with `TypeError` on 0-arg CLI console script invocation; root `.py` modules omitted from build config. |
| Arch / Debian / Ubuntu Verification | **CONDITIONAL (Not Re-Run Live in Audit)** | Linux installers parse cleanly (`bash -n`), but `verify_os_containers.sh` was not re-executed live in this independent audit; `|| true` hides optional pip failures; `build_bwrap_argv` creates bad `/lib64` & `/sbin` symlinks on Arch. |
| Windows 10 & Windows 11 Support | **FAIL (NO-GO)** | `0` native Windows runs; PowerShell 5.1 & CLI lifecycle bugs verified (`uninstall.ps1` `CommandLine`, `agx.ps1 <-> agx.py` loop, unchecked `$LASTEXITCODE`); POSIX `fcntl`, `bash`, `killpg`, `bwrap`, `hyprctl`, `wtype`, `systemctl` remain active in core/channel/dashboard tools. |

---

## 2. Exact Skipped Tests Evaluation (`tests/`, 5 of 581)

| Skipped Test | Skip Message | Acceptable for Release? |
|---|---|---|
| `test_agx3_integration.TestAGX3IntegrationLive.test_live_configured_cloud_inference` | `Set AGX_LIVE_TESTS=1 to run live provider & daemon integration tests` | **Acceptable for offline CI** (requires live external provider API key); must run manually/gated pre-release. |
| `test_agx3_integration.TestAGX3IntegrationLive.test_live_desktop_browser_and_dashboard_auth` | Same as above | **Acceptable for offline CI**; manual interactive verification required. |
| `test_agx3_integration.TestAGX3IntegrationLive.test_live_ollama_inference_and_streaming` | Same as above | **Acceptable for offline CI**; live local Ollama integration tested only when Ollama model loaded. |
| `test_voice_realtime.TestAGX31RealtimeVoiceAndReliability.test_10_live_kokoro_speed_and_faster_whisper_cuda_roundtrip` | `Real local speech models live in .venv + ~/.local/share/agx/models` | **Acceptable for sandbox CI** (model weights stored outside repo). |
| `test_checks.TestChecks.test_toml_ok_and_bad` | `tomllib not available in Python < 3.11` | **Not ideal for Python 3.10 support claim**: `pyproject.toml` declares `requires-python = ">=3.10"`, yet TOML checking silently becomes unavailable on Python 3.10 without a `tomli` fallback. |

---

## 3. Windows 10 & Windows 11 Verification Status

- **Native Windows 10 Tested?** **NO** (0 executions).
- **Native Windows 11 / `windows-latest` Runner Tested?** **NO** (0 executions).
- **What Actually Passed:** Linux-side unit assertions in `tests/agx4/cross_platform/test_platforms.py` patching `sys.platform = "win32"` and `shutil.which` (`7` tests under `tests/agx4/cross_platform`). Mocked Linux tests **do not verify** Windows kernel Job Objects, PowerShell 5.1 `Get-Process` / `Get-CimInstance`, WASAPI microphone hardware, Win32 `SendInput`, tkinter DPI scaling, or `setup.ps1` execution.
- **Must Fix Before Windows Sign-Off:** Resolve Findings **C2** (`agx.py`/`agx.ps1` loop, `uninstall.ps1` PS 5.1, `install.ps1` exit-code checks, `fcntl` in `tgbot`/`wabot`, `agent` `run_command`/`run_code`/`computer`, `providers` `killpg`, `dashboard` `bash *.sh`, `voice.play_audio`) and pass `.github/workflows/ci.yml` `windows-cross-platform` on a real Windows host/runner.

---

## 4. Backward Compatibility Results vs. `main` (`1f3121c`)

- **Public Module APIs:** Verified 100% preservation of top-level public functions/classes across all 12 core root modules (`agx`, `agent`, `supervisor`, `providers`, `memory_os`, `workflows`, `security`, `dashboard`, `api`, `mcpclient`, `browser`, `voice`), with additive helpers in `memory_os` (`export_memories`, `prune_stale_memories`) and `browser` (`axtree_snapshot_script`).
- **Database & Configuration Persistence:** SQLite WAL + FTS5 schema in `memory_os.py` remains backward compatible with existing `state/memory_os.db`; `config.env`, `settings.json`, `AGX_STATE_DIR`, CLI `./agx`, and HTTP routes preserve `3.1.1` behavior cleanly.
- **Regression Check:** Existing `main` runtime capabilities work cleanly on Arch Linux host under `unittest discover -s tests` (`576/576` runnable tests passed).

---

## 5. Mandatory Blockers to Transition NO-GO -> GO

1. **Fix `dashboard.py` `/api/health`** schema reading (`providers` list + `health[p]["circuit"]`) and integrate `LIFECYCLE.health_report()`.
2. **Close Security Highs (H1–H4):** `--clearenv` + minimal binds in `bwrap`; enforce `check_tool_policy` / `ToolInspectorPipeline` / `is_protected_pid` in `agent.run_tool` & `agent.computer`; invert `mcpclient` read-only heuristic to strict allowlist & sanitize MCP error dicts; enforce `AGX_OFFLINE=1` inside `http_fetch_public`, `web_search`, `read_url`; require auth or CSRF/Origin protections on `/ext/token` if exposed beyond strict same-origin.
3. **Fix `pyproject.toml` + `agx.main(argv=None)`** so `pip install .` produces a working `agx` binary containing all runtime modules.
4. **Fix `memory_os.check_integrity`** to handle FTS5 `DatabaseError` without crashing (`M2`).
5. **Fix `tests/__init__.py` & `ci.yml` discovery** on Python 3.10 and either complete native Windows fixes + live Windows CI verification **or** downgrade Windows status explicitly in docs to **Experimental / Partial**.
6. **Align docs & runtime wiring (`M1`):** Wire `LimitLearner` read path, `CodingCheckpointManager`, `WorkspaceLockRegistry`, `IdempotentJobRunner`, `voice_runtime`, `build_bwrap_argv`, and `play_wav_file`, or narrow CHANGELOG/report claims to reflect their current library-only status.
