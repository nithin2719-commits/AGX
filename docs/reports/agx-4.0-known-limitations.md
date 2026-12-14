# AGX 4.0 Known Limitations

This document records verified runtime, security, packaging, and cross-platform limitations observed in AGX `4.0.0` (`development/agx-4.0` at `0d16293`) at the time of the independent release-readiness audit.

---

## 1. Platform & Operating System Limitations

1. **Windows 10 / Windows 11 Live Verification Absent:** Zero native Windows bare-metal, VM, or `windows-latest` runner tests have executed. Claims of full native Windows support remain unverified.
2. **Windows POSIX Runtime Blockers:**
   - `tgbot.py` and `wabot.py` fail to import without POSIX `fcntl` (plus `wabot.py` relies on `os.getuid()`, `hyprctl`, and `systemctl`).
   - `agent.py` `run_command` hardcodes `["bash", "-c", command]` and `os.killpg(..., signal.SIGKILL)`; `run_code` requires Linux `bwrap` (refuses execution when absent); `computer()` hardcodes `hyprctl`, `wtype`, `wl-paste`, `wl-copy`, and `wabot.desktop_screenshot`.
   - `providers.py:1470` (`_opencode_stream_iter`) calls `os.killpg(..., signal.SIGKILL)`.
   - `dashboard.py` crew buttons invoke `bash run.sh`, `meet.sh`, `team.sh`, `cycle.sh`, `build-graph.sh`, `stop.sh`, and `add-project.sh`; `dashboard.allowed()` raises `ValueError` if paths span different Windows drive letters.
   - `workspace.py` power controls (`sleep`, `reboot`, `poweroff`) hardcode `systemctl`.
   - `voice.py:play_audio()` hardcodes Linux players (`mpv`, `ffplay`, `paplay`, `aplay`) rather than delegating to `agx_env.platforms.audio.play_wav_file()` (`winsound`).
3. **Windows Installer & CLI Launcher Defects:**
   - `agx.py down | stop | restart | status` on `win32` redirects to `installers/windows/agx.ps1`, which invokes `agx.py`, producing a circular error loop; `agx up` does not track or check existing PID state.
   - `installers/windows/uninstall.ps1` uses `$_.CommandLine` on `Get-Process`, which returns `$null` under Windows 10/11 default Windows PowerShell `5.1` (leaving AGX processes running).
   - `installers/windows/install.ps1` does not verify `$LASTEXITCODE` on native `pip` / `python` calls.
   - `installers/windows/update.ps1` does not fetch/pull updated code (runs `git status --short` + `install.ps1`).
   - `installers/windows/requirements-check.ps1` fails drive-space lookup on UNC paths (`\\server\share`).
4. **Linux `bwrap` Symlink Construction Bug (`agx_env/platforms/sandbox.py`):** `build_bwrap_argv` emits `--symlink usr/lib64 /lib64` and `--symlink usr/sbin /sbin` verbatim rather than calling `os.readlink()`, breaking non-matching layouts such as Arch Linux (`/lib64 -> usr/lib`, `/sbin -> usr/bin`).
5. **Host Environment Audio/Video Dependency:** System `ffmpeg` on host Arch Linux failed externally due to missing `libjxl.so.0.13` shared library (voice WAV decoding uses pure-Python / `soundfile` fallback).

---

## 2. Functional & Architectural Limitations

1. **Unwired Library Subsystems:** Several AGX 4.0 modules exist under `agx_env/` and pass unit tests in `tests/agx4/` without being called by root production loops:
   - `providers.LIMIT_LEARNER` records errors (`providers.py:1228,1238`) but is never queried by `providers.pick()`.
   - `CodingCheckpointManager`, `spill_large_output`, `read_spill_slice`, and `discover_project_intelligence` (`agx_env/agents/coding.py`) have no runtime callers.
   - `AgentCallLedger`, `WorkspaceLockRegistry`, and `AgentContract` validation (`agx_env/intelligence/workforce.py`) are not enforced in `supervisor` / `agentsys` tool runs.
   - `IdempotentJobRunner` and `detect_unbacked_promise` (`agx_env/automation/job_runner.py`) are not integrated into `workflows.py`, `routines.py`, or `supervisor.py`.
   - `agx_env/interfaces/voice_runtime.py` (`evaluate_turn_endpoint`, `is_echo_or_noise`, `match_fast_path`) and `browser.axtree_snapshot_script()` have zero production callers.
2. **Health Endpoint Bug:** `dashboard.py:/api/health` misreads `providers.status()` and always reports `status="degraded"`, `providers_ready=0`, while never consulting `LIFECYCLE.health_report()`.
3. **SQLite FTS5 Corruption Handling:** `memory_os.check_integrity(repair=True)` raises an uncaught `sqlite3.DatabaseError: vtable constructor failed: memories_fts` if corruption damages FTS5 shadow-table pages; restoring from `backup_memory()` is required.
4. **Unpackaged Optional Legacy Module:** `planner.py` fails cold import unless optional external `crewai` is manually installed (`ModuleNotFoundError: No module named 'crewai'`).
5. **Packaging Incomplete (`pyproject.toml`):** `pip install .` does not install root `.py` modules (`py-modules` missing), and `[project.scripts] agx = "agx:main"` crashes when called without `argv`.
6. **Python 3.10 TOML Validation & CI Discovery:** `checks.py` cannot validate `.toml` files on Python `3.10` (`tomllib` requires Python `3.11+`), and `unittest discover -s tests/agx4 -t .` fails on Python `3.10` without `tests/__init__.py`.
7. **Diagnostics Latency:** `agx diagnose` takes ~4.37s cold due to synchronous provider/GPU probing (`bench_agx4.py`).

---

## 3. Security Limitations Pending Remediation

1. **Sandboxed `run_command` Secret Visibility (`agent.py:973-990`):** Invoking `bwrap --ro-bind / /` without `--clearenv` exposes host environment secrets and readable local credential files to sandboxed commands.
2. **`agent.run_tool` & `agent.computer` Policy Gaps (`agent.py:1815-2080`):** Direct dispatch skips `ToolInspectorPipeline`/`check_tool_policy`, and `focus`/`minimize`/`maximize`/`cursor_move` skip `approve` and `is_protected_pid`.
3. **MCP Read-Only Spoofing & Error Payload Exposure (`mcpclient.py:386-433`):** Unlisted mutating tool verbs (e.g., `apply_patch`, `fs_write`) claiming `readOnlyHint: True` skip user confirmation; `mcpclient.run` error dicts skip secret scrubbing and `<agx_untrusted>` quarantine.
4. **Offline Mode Network Bypass (`agx_env/core/net.py`, `agent.py`, `api.py`):** `AGX_OFFLINE=1` blocks cloud LLM providers and voice cloud fallbacks, but `http_fetch_public`, `agent.web_search`, and `agent.read_url` still attempt live outbound HTTPS requests.
5. **Loopback Token Endpoint (`dashboard.py:1097`):** `GET /ext/token` returns the bearer `TOKEN` on localhost without authentication.
6. **Command Blocklist & ReDoS Edge Cases:** Regex matching in `_DANGEROUS_CMD_RES` can be bypassed via full binary paths (`/bin/rm -rf /`), shell quoting (`r'm -rf /`), encoded pipes, or Python inline calls; `safe_compile_regex` permits alternation backtracking forms like `(a|aa)+$`.
7. **Unicode Input Truncation (`windows_uia.py:235`):** `type_unicode_text` truncates Unicode characters above `U+FFFF` when casting to `c_uint16`.
