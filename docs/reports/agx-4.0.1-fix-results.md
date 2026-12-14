# AGX 4.0.1 — Fix Results

**Date:** 2026-12-11
**Worktree:** `agx-4.0-sandbox` (branch `development/agx-4.0`; `development/agx-4.0-reference-integration` points at the same base commit)
**Base commit:** `0d16293` — all 4.0.1 work is **uncommitted** in the worktree (nothing merged, pushed, tagged or released)
**Production checkout:** not modified. Its running dashboard (pid on `127.0.0.1:8765`) was not touched or tested against.
**Input:** `docs/reports/agx-4.0-independent-audit.md` (C1–C2 critical, H1–H5 high, M1–M5 medium, L1–L4 low)

Live and mocked evidence are kept apart throughout. **LIVE** means real sockets, a real HTTP server, a real bubblewrap sandbox, a real Chromium, a real Ollama, a real package install or a real container. **MOCKED** means a patched platform or function. Mocked results never count as live integration results.

---

## 1. Status summary

| ID | Severity | Finding (short) | Status | Evidence class |
|----|----------|-----------------|--------|----------------|
| C1 | Critical (P0) | `/api/health` read the wrong provider schema | **Resolved** | LIVE HTTP + real providers |
| C2 | Critical (P0) | Windows runtime/CLI lifecycle broken; zero Windows runs | **Code resolved; native verification NOT done** | MOCKED Win32 + PowerShell 7.4 parse |
| H1 | High (P1) | `run_command(sandbox=True)` leaked env and mounted `/` | **Resolved** | LIVE bwrap |
| H2 | High (P1) | Tool and computer calls bypassed central policy | **Resolved** | unit + architecture guard |
| H3 | High (P1) | MCP `readOnlyHint` spoofing; unredacted errors | **Resolved** | unit |
| H4 | High (P1) | Command blocklist bypasses; no offline enforcement | **Resolved** | LIVE sockets + LIVE Chromium + unit |
| H5 | High (P1) | Broken package entry point and modules | **Resolved**; the wheel now also runs the dashboard with its UI | LIVE build + clean-venv install + live UI check |
| M1 | Medium | Subsystems unwired ("library-only code") | **Resolved** (all wired; see limitations) | unit/integration |
| M2 | Medium | FTS5 corruption crashed `check_integrity` | **Resolved** | real SQLite file corruption |
| M3 | Medium | CI discovery broken on Python 3.10 | **Resolved** | 3 discovery modes × 2 Pythons |
| M4 | Medium | Dangling bwrap symlinks; cross-drive crash | **Resolved** | unit + LIVE bwrap on Arch |
| M5 | Medium | `/ext/token` unauthenticated; installer defects; `planner` import | **Resolved** | LIVE HTTP + unit |
| L1 | Low | Overlapping-alternation ReDoS accepted | **Resolved** | unit |
| L2 | Low | `SendInput` non-BMP truncation; empty `APPDATA` | **Resolved** (+ a struct-size bug found) | MOCKED Win32 + layout check |
| L3 | Low | `agx diagnose` cold latency of about 4.4 s | **Resolved** (5.4 s → 3.1–3.3 s cold, 3.2 s → 2.1–2.2 s warm on this host) | LIVE timing + unit, mutation-checked |
| L4 | Low | No TOML check on Python 3.10 | **Resolved** | unit, runs on 3.10 |

**Open P0/P1 items:** none at code level. **C2 carries a verification gap.** No native Windows 10/11 execution was possible in this environment, so Windows support is **not claimed** (see `agx-4.0.1-release-readiness.md`).

---

## 2. Findings

### C1 — `/api/health` structural bug (Critical)

- **Original finding:** `dashboard.py:950-962` iterated `providers.status()` as a `{name: dict}` map and read `circuit_open`, so every request reported `degraded` with `providers_ready: 0`. `LIFECYCLE.health_report()` was ignored.
- **Root cause:** `providers.status()` returns top-level keys (`providers`, `health`, `offline_mode`, …). Readiness lives in `status["providers"]`, a `list[dict]` with `id`, `ready` and `local`. Breaker state lives in `status["health"][name]["circuit"]` as `"open"`/`"closed"`, plus a per-provider `circuit` field. The handler was written against an imagined schema.
- **Files changed:** `dashboard.py`
- **Fix:**
  - `_summarize_provider_health()` parses the real schema into `ready_providers`, `local_ready`, `cloud_ready`, `open_circuits` and `usable_ready`.
  - `_dashboard_health()` merges this with `LIFECYCLE.health_report()`.
  - Two lifecycle probes are registered: `providers` (reuses the same snapshot) and `memory_db` (SQLite reachability).
  - **Status rules:**
    - `unavailable`: no provider ready.
    - `degraded`: an open circuit, or any lifecycle subsystem not healthy.
    - `healthy`: everything else.
  - `version` comes from `agx_env.VERSION` instead of a literal.
  - The HTTP code stays **200** in every state, deliberately: `agx up/status` (`agx._dashboard_healthy`) treats non-200 as "dashboard not running". The state is in the JSON body (`status`, `ok`, `degraded`, `unavailable`).
- **Regression test:** `tests/agx4/reliability/test_runtime_resilience.py::test_dashboard_api_health_http_all_states`. It drives a real `ThreadingHTTPServer(dashboard.H)` over real HTTP, with provider readiness patched, across five states: local Ollama ready, cloud ready, open circuit via a real `CircuitBreaker`, zero providers, and a degraded lifecycle probe.
- **Actual result:**
  - The unit test **passes**.
  - **LIVE verification:** the real sandbox handler and real `providers.status()`, no mocks, each state in its own process. The probe script is in §4.

| State (live) | How produced | `/api/health` result |
|---|---|---|
| 1. Real host state | nothing changed | 200, `healthy`, ready `3` (local `ollama`; cloud `ovh`, `opencode`) |
| 2. Ollama unreachable | `OLLAMA_HOST=127.0.0.1:9` | 200, `healthy`, local_ready `[]`, cloud still ready |
| 3. Offline mode | `AGX_OFFLINE=1` | 200, `healthy`, ready `1` (`ollama` only), `offline_mode: true` |
| 4. Real 404s | 6 real calls to a missing Ollama model | 200, `healthy`. 404 rests the model and does not trip the breaker, by design |
| 5. Real open circuit | loopback fault injector: `/api/version` and `/api/tags` OK, `/api/chat` → HTTP 500 | 200, **`degraded`**, `open_circuits: ["ollama"]`, usable `2`. Calls 4–6 refused with "circuit 'ollama' is open" |
| 6. Real unavailable | `AGX_OFFLINE=1` + `OLLAMA_HOST=127.0.0.1:9` | 200, **`unavailable`**, ready `0`, `providers` subsystem `unavailable` |

  - Live Ollama inference: `tests.test_agx3_integration...test_live_ollama_inference_and_streaming` with `AGX_LIVE_TESTS=1` → **ok**.
- **Remaining limitations:**
  - A provider that is down but optional (state 2) reports `healthy` as long as another provider is usable. This is documented semantics, not a defect.
  - The HTTP code is always 200.
  - The cloud live test was **skipped**: no cloud key is configured in the sandbox, so it is not counted as passed.

### C2 — Windows runtime & CLI lifecycle (Critical)

- **Original finding:**
  - Circular `agx.py` ↔ `agx.ps1` lifecycle delegation.
  - `uninstall.ps1` read `$_.CommandLine` from `Get-Process`, which is null on PowerShell 5.1.
  - `install.ps1` ignored native exit codes.
  - POSIX-only code throughout: `fcntl` in `tgbot`/`wabot`, `bash -c` and `os.killpg` in `run_command`, mandatory bwrap in `run_code`, `hyprctl`/`wtype`/`wl-copy` in `computer`, `os.killpg` in `providers`, `bash *.sh` in dashboard crew actions, `systemctl` in `workspace`, no `play_wav_file` in voice.
  - `update.ps1` did not update.
  - Zero native Windows runs.
- **Root cause:** the code was written and tested only on Linux. The 4.0 platform adapters (`agx_env.platforms.*`) existed but most runtime modules never called them.
- **Files changed:** `agx.py`, `agent.py`, `providers.py`, `dashboard.py`, `workspace.py`, `workspaces_os.py`, `voice.py`, `tgbot.py`, `wabot.py`, `browser.py`, `mcpclient.py`, `agx_env/platforms/system.py`, `agx_env/platforms/windows_uia.py`, `installers/windows/{install,uninstall,update,setup,requirements-check}.ps1`
- **Fix:**
  - **Lifecycle:** `agx.py` has a native `_python_dashboard_cmd` for `up/start/down/stop/restart/status`. It writes a PID file, waits for the health check, and stops via `kill_tree`. It is used on Windows, when the bash launcher is absent (pip installs), and for `status`. The bash launcher answers lifecycle commands itself and never re-enters `agx.py`, so the delegation loop is gone.
  - **Installers:**
    - `install.ps1`: `Invoke-NativeChecked` throws on non-zero `$LASTEXITCODE` for every native step.
    - `uninstall.ps1`: uses `Get-CimInstance Win32_Process` plus the PID file. *(4.0.1 follow-up: limited to processes whose command line names a script under this install's root, excluding itself. It previously force-stopped any process containing `agx.py`.)*
    - `update.ps1`: backs up config and DBs, stops the dashboard, then `git fetch` plus `pull --ff-only` when the tree is clean and has an upstream, with rollback instructions on failure. *(4.0.1 follow-up: native git calls run through `Invoke-GitQuiet` under `ErrorActionPreference=Continue`. Under 5.1 with `Stop`, redirected stderr such as "no upstream configured" became a terminating NativeCommandError before the exit-code check ran. A null `.Trim()` is also guarded.)*
  - **Runtime:**
    - `tgbot`/`wabot` use `agx_env.core.locks.FileLock` instead of `fcntl`.
    - `run_command`, providers and mcpclient use `process.shell_argv`, `popen_kwargs` and `kill_tree`.
    - `run_code` runs under bwrap on Linux; on Windows only with `AGX_ALLOW_UNSANDBOXED_CODE=1`, then inside a `Win32JobObject` with a scrubbed environment. It returns `sandboxed: false` honestly.
    - `computer` has Win32 paths: `GetCursorPos`/`SetCursorPos`, `ShowWindow`, UIA window listing and focus, Start-Menu launch, `SendInput` typing, PowerShell clipboard. Unsupported actions (`press_key`, `switch_workspace`) return a clear error instead of crashing.
    - Dashboard crew actions return "requires Linux/WSL bash" when bash is absent.
    - `workspace.computer_state` has a non-`/proc` path; `computer_do` has Windows lock/sleep/reboot/poweroff.
    - `workspaces_os` skips `systemctl`/`ip`/`ps` off Linux.
    - `voice.play_audio` falls back to `agx_env.platforms.audio.play_wav_file`.
    - `wabot.desktop_screenshot` uses `platforms.desktop` off Linux.
- **Regression test:**
  - `tests/agx4/cross_platform/test_platforms.py::test_windows_runtime_no_posix_crashes_and_ps_scripts` (MOCKED `sys.platform="win32"`).
  - `tests/agx4/security/test_agx401_hardening.py::TestLowSeverityAndPackagingFixes::test_l2_sendinput_layout_surrogates_and_return_checks` (MOCKED `ctypes.windll`).
  - PowerShell parse of all 7 scripts.
  - A scan for PowerShell-7-only syntax.
- **Actual result:**
  - The mocked tests pass on Python 3.10.14 and 3.14.10.
  - *Added later in 4.0.1, LIVE on Linux:* the lifecycle code Windows uses (`_python_dashboard_cmd`) now starts, restarts and stops a **real** dashboard (`tests/agx4/cross_platform/test_agx401_lifecycle.py::TestNativePythonLifecycle`: temp HOME and state, free port, offline). This found and fixed two defects in it (A15). Its Windows-only parts (`CREATE_NEW_PROCESS_GROUP`/hidden-window flags, `taskkill /T`) are still unexercised.
  - *4.0.1 test fix:* the cross-platform test patched `sys.platform` process-wide, so stdlib `shutil.which` (Python ≥3.12) took its Win32 branch and called `_winapi`, which is `None` on Linux. It failed on Ubuntu 24.04 (Python 3.12) and Python 3.14. The test now models a Windows host with no Linux tools (`shutil.which → None`). This was a test bug, not a product bug.
  - All 7 `.ps1` files parse with zero errors under **PowerShell 7.4.7** (`mcr.microsoft.com/powershell:lts-alpine-3.20`, `--network none`).
  - No PowerShell-7-only constructs (`??`, `?.`, `&&`/`||` chains, `-Parallel`, `$IsWindows`, …) were found.
- **Remaining limitations:**
  - **No native Windows 10/11 execution and no Windows PowerShell 5.1 run.** PowerShell 7 parsing does not prove 5.1 behaviour.
  - The `windows-cross-platform` CI job is defined in `.github/workflows/ci.yml` but was **not run**: pushing is not permitted.
  - Desktop UIA, audio, `SendInput`, job objects and the PowerShell installers are unverified on real Windows.
  - Windows support must not be claimed until native CI passes.

### H1 — Sandbox environment & filesystem isolation (High)

- **Original finding:** `agent.run_command(sandbox=True)` ran `bwrap --ro-bind / /` without `--clearenv`. The full host `os.environ` (API keys) and every host file (`~/.ssh`, `config.env`, `state/token`) were visible.
- **Root cause:** the sandbox was built to stop *writes* (read-only root), not *reads*. The environment was inherited wholesale, and the 4.0 `build_bwrap_argv` helper was unused.
- **Files changed:** `agent.py`, `agx_env/platforms/sandbox.py`
- **Fix:**
  - `build_bwrap_argv` (now used by `run_command` and `run_code`) applies `--unshare-user/pid/ipc/uts/net`, `--clearenv` and an explicit `--setenv` allowlist (`PATH HOME TMPDIR LANG CI GIT_PAGER PAGER TERM` plus vetted extras).
  - Only `/usr`, the usr-merge symlinks, `/opt`, `/etc/{alternatives,java-openjdk,ssl,ca-certificates}` and `/etc/ld.so.cache` are bound, all read-only.
  - The workspace is the only writable bind (`/work`). `/tmp` is a fresh tmpfs.
  - `minimal_sandbox_env()` builds the environment from scratch, and `extra` keys matching secret patterns are dropped.
  - **Approved host-mode commands** (not sandboxed) still get `scrub_command_env()`, the minimal environment plus `VIRTUAL_ENV`/`PYTHONPATH`/display variables, so they never inherit API keys either.
- **Regression test:**
  - `test_security_agx4.py::test_sandbox_env_isolation_and_arch_symlinks`
  - **LIVE** `test_agx401_hardening.py::TestLiveSandboxIsolation::test_sandboxed_command_cannot_see_host_credentials_or_env`: a real bwrap run with canary secrets in the environment (`OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY`, `GITHUB_TOKEN`) and a canary credential file under `$HOME`.
  - **LIVE** `test_agx401_hardening.py::TestLiveHostCommandEnv::test_unsandboxed_approved_command_gets_scrubbed_env` (also runs inside the Debian, Ubuntu and Arch containers)
- **Actual result (LIVE, bubblewrap 0.13.1, Arch Linux):**
  - Canary file unreadable (`FILE_UNREADABLE`); its directory and the host `$HOME` invisible (`CANARY_DIR_HIDDEN`, `HOST_HOME_HIDDEN`).
  - No canary value or secret variable name in `env` or `/proc/1/environ`.
  - The PID namespace leaves fewer than 10 visible processes, so host processes' `environ` cannot be read.
  - Work-dir files are readable; `PWD=/work`.
  - The host-mode test shows `sk-ant-…`/`tok-…` canaries absent.
  - All **pass**.
- **Remaining limitations:**
  - `run_command` is sandboxed only when `sandbox=True` or `AGX_SANDBOX_CMDS=1`. The default agent `run_command` runs on the host **after user approval**, with a scrubbed environment but full filesystem visibility.
  - No sandbox exists on Windows or macOS: `run_code` refuses unless explicitly opted in.
  - MCP servers are user-configured processes and still inherit the host environment, because many need their keys.

### H2 — Central tool authorization (High)

- **Original finding:** `agent.run_tool` (`agent.py:1815-2080`) never called `security.check_tool_policy` or `ToolInspectorPipeline`. `computer()` performed `windows`, `focus`, `minimize`, `maximize` and `cursor_move` without `approve()` or protected-PID checks.
- **Root cause:** approval was implemented ad hoc per tool (`if not approve(...)`), and the central policy layer added in 4.0 was never put in front of the dispatcher.
- **Files changed:** `agent.py`, `agx_env/core/security.py`, `security.py`, `mcpclient.py`, `wabot.py`, `workspaces_os.py`, `workspace.py`, `tests/test_agent.py`, `tests/test_computer_phone.py`
- **Fix:**
  - `run_tool` calls `security.check_tool_policy` (which runs `ToolInspectorPipeline`) **before** dispatch for every tool.
  - Unknown tools are denied by default (`KNOWN_TOOLS` plus `mcp__*`).
  - `read_only`/`plan` modes block write, exec and mutating computer or browser actions.
  - Sensitive tools (`write_file`, `edit_file`, `make_dir`, `run_command`, `run_code`, `computer`) are `ASK` and go through the same approval call, audited with the actor.
  - **Computer:** each action is classified as read-only, safe media control, approval-required (`focus`, `minimize`, `maximize`, `cursor_move`, `switch_workspace`, `clipboard_*`, `launch`, `type_text`, `press_key`, power) or unknown (denied).
  - The protected-PID check (`windows_uia.is_protected_pid`) blocks automating AGX's own windows on Hyprland and Win32, with `protected_pid_blocked` audit events.
  - **4.0.1 follow-ups:**
    - WhatsApp `!command` and quick actions now go through `wabot._gated_command` → `agent.run_tool` instead of calling `agent.run_command` directly.
    - `workspaces_os.dev_run_tests` calls `check_tool_policy`.
    - Every `workspace.computer_do` call (dashboard Computer page, CLI `/pc`, agent) is audited with actor and real outcome, plus a pre-execution record for power actions.
    - An architecture test fails the build if a new direct `agent.run_command`/`run_code` call appears outside the reviewed list.
- **Regression test:**
  - `test_security_agx4.py::test_run_tool_and_computer_authorization_audit`
  - `test_agx401_hardening.py::TestCentralAuthorizationCallers`, four tests: wabot routing, dev-tests policy denial, computer-control audit, and the architecture guard.
- **Actual result:**
  - Unknown tool → `denied by default`. Plan mode blocks `write_file` even with `approve=True`.
  - Focus, minimize, maximize, cursor_move and switch_workspace without approval → error. Unknown computer action → denied.
  - Self-PID window → refused.
  - Audit log contains `policy_deny`, `approval_denied` and `protected_pid_blocked`.
  - wabot `"/bin/rm -rf /"` → refused, `run_command` never called.
  - `dev_run_tests` with a `curl … | sh` runner → `policy denied` even with `approved=True`.
  - All **pass**.
- **Remaining limitations:**
  - The dashboard Computer page and CLI `/pc` are user-initiated (authenticated dashboard / local terminal). They are audited, but not re-prompted: the user is the approver.
  - The wabot `STATUS_SCRIPT` call (a fixed constant) and `run_code` (bwrap-only) remain direct calls, reviewed and listed in the architecture test.

### H3 — MCP security (High)

- **Original finding:** tools with `readOnlyHint: true` were trusted unless their name started with one of 12 prefixes, so `apply_patch`/`fs_write` were treated as read-only. Error payloads were neither redacted nor quarantined.
- **Root cause:** server-supplied metadata was treated as an authorization source, and the mutation check was a short prefix list.
- **Files changed:** `mcpclient.py`
- **Fix:**
  - `_is_conservative_readonly()`: read-only **only if** `readOnlyHint` is true **and** the name's first token is an explicit read verb (`read`, `get`, `list`, `search`, …) **and** no token is a mutation keyword (`write`, `patch`, `apply`, `exec`, `send`, `install`, `fs`, …). Otherwise approval is required. The server-level `trust` flag still overrides.
  - `run()` re-checks this on prebuilt tables and calls `check_tool_policy(actor="mcp")`.
  - `text` **and** `error` results are run through `redact_secrets` + `scan_untrusted` and wrapped as untrusted when needed. `MCPError` messages are redacted.
  - Remote MCP URLs are refused in offline mode; `npx`/`uvx` get `--offline`.
- **Regression test:** `test_security_agx4.py::test_mcp_conservative_policy_and_error_quarantine`
- **Actual result:**
  - `apply_patch` with spoofed `readOnlyHint` → `read_only=False` and refused without approval.
  - `list_records` → read-only.
  - An error containing `Bearer topsecret_token…` and `sk-ant-secret…` → both redacted.
  - **Pass.**
- **Remaining limitations:**
  - Classification is name-based and conservative. A read tool with an unusual verb (for example `lookup_user`) will ask for approval.
  - Local MCP server processes can still use the network themselves; the offline guard is in-process.

### H4 — Dangerous-command bypasses & offline mode (High)

- **Original finding:**
  - `is_dangerous_command` missed `/bin/rm -rf /`, `r'm -rf /`, `… | base64 -d | sh` and `python3 -c "…shutil.rmtree('/')"`.
  - With `AGX_OFFLINE=1`, `http_fetch_public`, `web_search` and `read_url` still reached the network.
- **Root cause:** a single regex blocklist over raw text, and offline mode checked only in the provider router.
- **Files changed:** `agx_env/core/security.py`, `agent.py`, `agx_env/core/net.py`, `agx_env/__init__.py`, `providers.py`, `images.py`, `browser.py`, `mcpclient.py`
- **Fix (commands):** `inspect_command_execution()`:
  - Splits unquoted `; | && || \n` segments, `shlex`-parses each, and normalizes the executable (strips quotes, backslashes and path prefixes).
  - Blocks power commands, mkfs, dd to devices, recursive or forced rm/shred/wipefs on protected paths, inline interpreter scripts with destructive or credential markers, credential-path reads, and decoded or fetched payloads piped into any shell or interpreter.
  - Unterminated quoting → denied as ambiguous.
  - Every `run_command` is still `ASK`. The regex list stays as defence in depth.
- **Fix (offline), in layers:**
  1. **Shared socket boundary (new in 4.0.1).** Importing `agx_env`, which every AGX entry point does, installs a `sys.addaudithook` on `socket.connect`, `socket.getaddrinfo`, `socket.sendto` and `socket.sendmsg`. While offline it raises `OfflineNetworkBlocked` (an `OSError`) before the syscall for any non-loopback destination. This covers urllib, http.client, bots and third-party libraries in-process.
  2. **Per-builder guards with clear errors:**
     - `http_fetch_public`
     - `providers._request`, the one builder for every provider HTTP call. *New: it now also refuses "local"/custom providers whose URL points at a remote host.*
     - `images._open` and its gradio stream.
     - Every search backend.
     - `web_search`: loopback SearXNG only.
     - `read_url`
  3. **Browser:**
     - `off_limits()` blocks navigation.
     - *New:* the Chromium launch adds `--proxy-server=http://127.0.0.1:9` while offline.
     - *New:* a Playwright route on the AGX context aborts every non-loopback request, **subresources included**, re-checked on every action so a mid-session toggle applies.
  4. **MCP:** remote URLs refused; `npx`/`uvx --offline`.
  - **Documented local-only exceptions:** loopback (`127/8`, `::1`, `localhost`) and Unix sockets. Private-LAN IP literals only with the opt-in `AGX_OFFLINE_ALLOW_LAN=1`; host names never bypass.
- **Regression test:**
  - `test_security_agx4.py::test_offline_mode_boundary_enforcement`
  - `::test_structured_dangerous_command_policy`
  - `test_agx401_hardening.py::TestOfflineNetworkBoundary` (6 tests, 4 LIVE)
  - `::TestLiveBrowserOffline` (2 LIVE)
- **Actual result:**
  - All 5 evasion commands blocked through `run_tool` even with `approve=True`.
  - **LIVE:** `socket.create_connection(("203.0.113.1", 80))` refused in under 1 s, so no network timeout occurred and no packet was sent. Public DNS and UDP `sendto` refused. `urllib` sees an ordinary `URLError(reason=OfflineNetworkBlocked)`. Loopback HTTP and Unix sockets work.
  - **LIVE:** a fresh interpreter that only imports `agx_env` is blocked.
  - **LIVE Chromium 158:** a loopback page's `fetch()` to `203.0.113.1` is `blocked`, both with offline at launch and when toggled mid-session.
  - **Mutation check:** with `_offline_guard` disabled, the mid-session browser test **fails**, so the test detects the regression.
  - All **pass**.
- **Remaining limitations:**
  - Child processes outside AGX's browser and MCP launchers (for example a shell command the user approves) are not covered by the in-process hook. Commands in bwrap have `--unshare-net`; host-mode commands do not.
  - `safe_compile_regex` and the command policy are heuristics, not a parser of every shell dialect. Approval remains mandatory for every command.

### H5 — Packaging (High)

- **Original finding:** `[project.scripts] agx = "agx:main"` pointed at `main(argv)`, which requires an argument. Only `agx_env*` was packaged, so the root modules were missing.
- **Root cause:** `pyproject.toml` was never exercised by an actual build and install.
- **Files changed:** `agx.py`, `pyproject.toml`, `agx_env/core/paths.py`, `providers.py`, `dashboard.py`, `.github/workflows/ci.yml`, `requirements.txt`
- **Fix:**
  - `main(argv=None)` defaults to `sys.argv[1:]`.
  - `[tool.setuptools] py-modules` lists all 37 root modules; a check confirmed none is missing.
  - The state directory falls back to the user data directory when the code lives in `site-packages` or a read-only location.
  - New extras `crew` (`crewai`); `tomli` for Python < 3.11.
  - CI builds the wheel and sdist, installs into a fresh venv, and runs `agx --version/--help/diagnose` from `/tmp`.
- **Regression test:** CI step "Wheel and sdist build plus isolated CLI check"; `test_platforms.py` calls `agx.main()` with no arguments.
- **Actual result (LIVE):**
  - `python -m build --no-isolation` on a clean export (outside the worktree, so it leaves no build/ or egg-info droppings) built `agx-4.0.0-py3-none-any.whl` and `agx-4.0.0.tar.gz`.
  - **Wheel → fresh Python 3.10.14 venv** and **sdist → fresh Python 3.14.10 venv**, run from a neutral directory with no `PYTHONPATH`: `agx --version` rc 0 (`agx 4.0.0`); `agx --help` rc 0 (82 lines); `agx diagnose` rc 0 (valid JSON).
  - `python -I` imports of `agx`, `agent`, `dashboard`, `providers`, `security`, `memory_os` and `agx_env` all resolve from `site-packages`, never the checkout. The offline hook is installed. `agx.main.__defaults__ == (None,)`.
- **Packaging follow-up (final round, approved scope "make the pip wheel include the dashboard web assets"):**
  - **Fix:**
    - `web/` ships as package data at `agx_env/web/` (`packages` list plus `package-dir` and `package-data` in `pyproject.toml`).
    - The dashboard looks for its UI in `AGX_WEB_DIR`, then the checkout's `web/`, then the installed `agx_env/web/`.
    - Installed packages keep `settings.json`, `logs/`, `projects.conf` and state in the user data directory (`agx_env.core.paths.app_files_dir`).
    - A missing UI is an actionable error: the startup message and the 503 page list the folders searched and the fix, and `agx up` exits non-zero. It is never a blank 200 page.
    - Crew controls that need the checkout's shell scripts say so instead of reporting success.
  - **Files changed:** `pyproject.toml`, `dashboard.py`, `agx.py`, `agx_env/core/paths.py`, `.github/workflows/ci.yml`, new `tools/diagnostics/verify_wheel_dashboard.py`, `docs/PACKAGING.md`, `docs/platforms/INSTALLATION.md`.
  - **Regression tests:**
    - `test_h5_packaging_ships_every_agx_env_package_and_ui_file`
    - `test_h5_dashboard_finds_its_ui_and_explains_when_it_cannot`
    - `test_h5_dashboard_serves_ui_files_or_503_never_a_blank_200` (LIVE HTTP)
    - `test_h5_installed_package_keeps_user_files_out_of_site_packages`
    - `test_h5_missing_crew_scripts_are_reported_not_hidden`
    - the LIVE end-to-end script `verify_wheel_dashboard.py`
  - **Actual result:** see `agx-4.0.1-final-verification.md`.
- **Remaining limitations:**
  - A pip install has no crew shell scripts, systemd units or optional extras; those controls report that clearly.
  - `/login` is served only to remote tailnet browsers, so the live check loads it through the installed dashboard rather than over HTTP.
  - The version is still `4.0.0`. The bump to 4.0.1 and its CHANGELOG entry are release steps awaiting approval.

### M1 — Unwired subsystems (Medium)

- **Original finding:** `LIMIT_LEARNER` (read path), `CodingCheckpointManager`, `spill_large_output`/`read_spill_slice`, `discover_project_intelligence`, `AgentCallLedger`, `WorkspaceLockRegistry`, `AgentContract`, `IdempotentJobRunner`, `detect_unbacked_promise`, the voice-runtime helpers, `build_bwrap_argv` and `browser.axtree_snapshot_script` had no runtime callers.
- **Root cause:** 4.0 shipped these as library code with unit tests but never connected them to runtime paths.
- **Files changed:** `providers.py`, `agent.py`, `agentsys.py`, `supervisor.py`, `routines.py`, `voice.py`, `browser.py`
- **Fix (each wired, none removed):**

| Subsystem | Runtime caller |
|---|---|
| `LIMIT_LEARNER` | `providers.pick` / `pick_for_task` skip models on cooldown and escalate on learned "shrink" limits |
| `CodingCheckpointManager` | checkpoint before `write_file`/`edit_file` in `run_tool` |
| `spill_large_output` | oversized tool results in `agent.run` |
| `discover_project_intelligence` | new `project_summary` tool |
| `AgentCallLedger` / `AgentContract` | `agentsys.handoff` and `supervisor.execute_plan` |
| `WorkspaceLockRegistry` | `supervisor.execute_plan` step path claims |
| `IdempotentJobRunner` | `routines.run_now` and the scheduler |
| `detect_unbacked_promise` | `supervisor.verify_output` |
| voice runtime (`match_fast_path`, `evaluate_turn_endpoint`, `is_echo_or_noise`) | `voice.stream_fast`, `record_vad`, `run_loop` |
| `play_wav_file` | `voice.play_audio` |
| `build_bwrap_argv` | `agent.run_command` and `run_code` |
| `axtree_snapshot_script` | `browser._view` |

  - *4.0.1 follow-up:* `project_summary` and `read_spill_slice` were handled in `run_tool` but **not declared in `agent.TOOLS`**, so the model could not call them, and the spill notice pointed at an unreachable tool. Both are now declared, and they are in `PLAN_TOOLS` and `HELPER_TOOLS`. `read_spill_slice` stays confined to `state/spills` via `safe_path`.
- **Regression test:**
  - `tests/agx4/integration/test_workforce_and_coding.py::test_runtime_wiring_limit_learner_checkpoint_workforce_job_runner`
  - `tests/agx4/unit/test_interfaces_and_voice.py::test_voice_stream_fast_path_wiring`
  - `test_agx401_hardening.py::...::test_m1_spill_and_project_tools_reachable_and_confined`
- **Actual result:** **pass**. The cooldown reroutes `pick()`, a checkpoint is created before an edit, the handoff carries a contract, unbacked promises are rejected, a routine replay executes once, the spill path round-trips, and an outside path is refused.
- **Remaining limitations:** wiring is verified by unit and integration tests, not by long-running live sessions. Voice endpointing and echo suppression have not been exercised with a real microphone.

### M2 — FTS5 corruption recovery (Medium)

- **Original finding:** `check_integrity(repair=True)` raised an uncaught `sqlite3.DatabaseError: vtable constructor failed` on a corrupted FTS5 index.
- **Root cause:** neither `PRAGMA integrity_check` nor the FTS5 `rebuild` was wrapped, and there was no fallback.
- **Files changed:** `memory_os.py`
- **Fix:**
  - Both are wrapped. On rebuild failure, the code verifies that `memories` still reads, then drops and recreates `memories_fts` and its triggers from the canonical schema, and rebuilds from `memories`. **Base rows are preserved.**
  - Results report `repaired`, `recoverable_from_backup` and `latest_backup` honestly. Repair failure returns `fts_ok: False` with the error.
  - `restore_memory` restores into a temporary file, removes WAL/SHM sidecars, then `os.replace`s, so it is atomic.
- **Regression test:** `test_runtime_resilience.py::test_memory_fts5_corruption_repair_and_hard_corruption_honest_failure` (real on-disk SQLite corruption).
- **Actual result:** **pass**. A corrupted FTS index is rebuilt with rows intact. Hard corruption returns `ok: False` and `recoverable_from_backup: True` with no exception, and backup/restore recovers.
- **Remaining limitations:** repair cannot recover rows from a corrupted base `memories` B-tree; that case reports failure and points to the backup.

### M3 — Python 3.10 CI discovery (Medium)

- **Original finding:** `unittest discover -s tests/agx4 -t . -v` failed on Python 3.10 (`No module named 'tests.agx4'`). Without `-t`, `tests/agx4/security` shadowed the root `security.py`. Distro and Windows jobs ran only 34 tests.
- **Root cause:** `tests/` was not a package.
- **Files changed:** `tests/__init__.py` (new), `.github/workflows/ci.yml`
- **Fix:**
  - `tests/__init__.py` makes `tests` a package.
  - *4.0.1 follow-up:* the package marker broke the legacy sibling import in `tests/test_mcp.py` (`from test_coding_agent import FakeModel`) under `-t .`. `tests/__init__.py` now **appends**, never prepends, the tests directory to `sys.path`, so root modules keep precedence.
  - CI runs both `discover -s tests -t .` and `discover -s tests/agx4 -t .`.
  - An Ubuntu 24.04 container job was added. The workflow also builds the package.
- **Regression test:** the three discovery commands themselves, on two interpreters. Results are in `agx-4.0.1-cross-platform-results.md`.
- **Actual result:** **Pass.** Python 3.10.14: `-s tests -t .` → 611 run, OK (4 skipped); `-s tests/agx4 -t .` → 64 run, OK; legacy `-s tests` → 611 run, OK (4 skipped). Python 3.14.10: 609 OK (7 skipped) / 62 OK (1 skipped) / 609 OK (7 skipped). Debian 12, Ubuntu 24.04 and Arch containers: `tests/agx4 -t .` passes (see the cross-platform report).
- **Remaining limitations:** the container and Windows CI jobs still run only the `tests/agx4` subset (they install without Playwright, Pillow or bwrap), not the full suite.

### M4 — bwrap symlinks & cross-drive paths (Medium)

- **Original finding:** `build_bwrap_argv` emitted `--symlink usr/{d}`, which leaves dangling links on Arch (`/lib64 → usr/lib`, `/sbin → usr/bin`). `dashboard.allowed()` crashed when `commonpath` raised a cross-drive `ValueError`.
- **Root cause:** the code assumed a link target instead of reading it, and missed `ValueError` from `commonpath` across Windows drives.
- **Files changed:** `agx_env/platforms/sandbox.py`, `dashboard.py`
- **Fix:** the real target via `os.readlink`; `allowed()` treats a cross-drive root as not-contained and continues.
- **Regression test:**
  - `test_security_agx4.py::test_sandbox_env_isolation_and_arch_symlinks` (mocked `/lib64 → usr/lib`, `/bin → usr/bin`)
  - `test_workforce_and_coding.py` (mocked `commonpath` `ValueError`)
  - LIVE bwrap tests on Arch (H1)
- **Actual result:** **pass**. Real sandboxed commands run on Arch's usr-merge layout.
- **Remaining limitations:** none known.

### M5 — `/ext/token`, installers, `planner` (Medium)

- **Original finding:**
  - Unauthenticated loopback `GET /ext/token` returned the bearer token.
  - Linux installers hid optional `pip` failures with `|| true`.
  - `update.ps1` did not update.
  - `planner.py` failed its cold import (`crewai` missing).
- **Root cause:** the extension bootstrap trusted any loopback caller; error suppression was too broad; `crewai` was a hard top-level import in a now-packaged module.
- **Files changed:** `dashboard.py`, `installers/{arch,debian,ubuntu}/install.sh`, `installers/windows/update.ps1`, `planner.py`, `pyproject.toml`, `requirements.txt`
- **Fix:**
  - `/ext/token` requires a local request **and** one of: the signed-in session cookie, the token itself, or an `Origin` of `chrome-extension://` / `moz-extension://` (an origin web pages cannot forge). It returns `Cache-Control: no-store`.
  - Optional installs use `if …; then pip install …; fi`, so failures surface.
  - `update.ps1`: see C2.
  - `planner.py` imports `crewai` optionally and raises a clear `RuntimeError` from `plan()`; new `crew` extra.
- **Regression test:**
  - `test_security_agx4.py::test_ext_token_requires_auth_or_extension_origin` (LIVE HTTP server)
  - `test_agx401_hardening.py::...::test_m5_planner_imports_without_crewai`
  - Container installer runs
- **Actual result:** **pass**. Anonymous request → 403; `Origin: https://evil.example` → 403; extension origin → 200 with the token and `no-store`. `import planner` works without crewai, and `plan()` gives the crewai message.
- **Remaining limitations:** a local non-browser process can still send a forged `Origin` header. Such a process already runs as the same user and can read the token file, so this is outside the threat model, which is browser-based local CSRF.

### L1 — Overlapping-alternation ReDoS (Low)

- **Fix:** a repeated alternation group (`+`, `*`, `{n,}`) is rejected unless every alternative is a plain literal and none is a prefix of another. Prefix-free literal alternatives can match in at most one way at any position, so repeating them backtracks linearly. *Refined 2026-12-14:* the 12-11 version rejected every repeated alternation, `(foo|bar)+` included.
- **Regression tests:** `test_l1_overlapping_alternation_redos_rejected` (11 rejected shapes, among them `(a|aa)+`, `(ab|a)*`, `(\w|x)+`, `(?:a|aa){2,}`, `(?=a|b)+` and nested `(a+)+b`; 8 allowed, among them `(foo|bar)+` and `(?:jpg|png|gif)*`) and `test_l1_guard_stays_linear_on_the_patterns_it_allows` (24 kB hostile subject, < 1 s).
- **Actual result:** pass. Mutants: the 12-11 rule fails the allowed cases; dropping the prefix check fails the rejected cases.
- **Remaining limitations:** still conservative for anything that is not a plain literal (a character class inside a repeated alternation is rejected). `safe_compile_regex` has no runtime caller today.

### L2 — `SendInput` non-BMP and empty `APPDATA` (Low)

- **Root cause:** `ord(ch)` was cast into a 16-bit `wScan`. `Path("")` resolves to the working directory.
- **Fix:**
  - Characters are sent as UTF-16 code units, so astral characters become surrogate pairs.
  - Empty `APPDATA` is skipped (`_start_menu_roots`).
  - **4.0.1 additional defect found:** the `INPUT` union declared only `KEYBDINPUT`, so `sizeof(INPUT)` was 32 bytes on x64 instead of Win32's 40. Windows rejects `SendInput` when `cbSize` mismatches, and the code ignored the return value and reported success. The union now includes `MOUSEINPUT`/`KEYBDINPUT`/`HARDWAREINPUT` (40/28 bytes), and `SendInput`'s count is checked, with `GetLastError` reported on failure.
- **Files changed:** `agx_env/platforms/windows_uia.py`
- **Regression test:** `test_agx401_hardening.py::...::test_l2_sendinput_layout_surrogates_and_return_checks` (MOCKED `windll`; struct layout checked with ctypes on x86-64)
- **Actual result:** pass.
- **Remaining limitations:** not run on real Windows.

### L3 — `agx diagnose` cold latency (Low)

- **Original finding:** `agx diagnose` took about 4.4 s.
- **Root cause (profiled):** two independent slow probes ran one after the other:
  - `gpu.has_cuda_runtime()` takes ~1.5 s, almost all of it `import torch`.
  - `providers.status()` takes ~2.5–3.4 s. Inside it, **one report fetched Ollama's `/api/tags` 30 times**: once directly, again through `models()` → `ollama_models()` for every tier pick, and again in `vram_budget_ok()` for each installed model. The opencode CLI model listing (~1.3 s, cached 10 min) adds to a cold run.
- **Files changed:** `providers.py`, `agx.py`
- **Fix:**
  - `providers.status()` runs inside `_probe_snapshot()`: within one report, `ollama_model_meta()` fetches the inventory once and hands out copies. The snapshot is limited to the calling thread and the `with` block, so every other caller still gets a live answer.
  - `agx diagnose` runs the CUDA check and `providers.status()` side by side in a 2-thread pool. Output keys and order are unchanged, and an exception in either probe still propagates.
- **Regression tests (`test_agx401_hardening.py::TestLowSeverityAndPackagingFixes`):**
  - `test_l3_status_reads_the_ollama_inventory_once_per_report`: exactly 1 `/api/tags` read per report (17 without the snapshot, for 6 models); same `local_models`/`tiers` either way; live reads outside a report; copies, not shared state; other threads unaffected.
  - `test_l3_diagnose_runs_the_slow_probes_side_by_side`: two 1 s probes finish in under 1.6 s; key order kept; errors still raised.
- **Mutation check:** without the snapshot, **17 != 1** (killed). With a synchronous pool, **2.03 s ≥ 1.6 s** (killed).
- **Actual result (LIVE, real `agx diagnose` on this host, 3 runs each):**
  - Cold state (fresh state dir): **5.40 / 5.40 / 5.41 s → 3.11 / 3.29 / 3.14 s**.
  - Warm state: **3.15 / 3.19 / 3.20 s → 2.16 / 2.13 / 2.18 s**.
  - Before and after outputs match: same keys and order, same CUDA result (`torch-cuda`), same 14 provider rows, 17 local models, tier picks and ready set.
- **Remaining limitations:** a cold run still pays for the opencode CLI listing and the `torch` import. These now overlap but are not removed.

### L4 — TOML check on Python 3.10 (Low)

- **Fix:** `checks._toml_module()` uses `tomllib`, else the `tomli` backport (now a dependency for Python < 3.11), else returns "no check" instead of a silent pass.
- **Files changed:** `checks.py`, `tests/test_checks.py`, `pyproject.toml`, `requirements.txt`
- **Regression test:** `tests/test_checks.py::test_toml_ok_and_bad` now **runs** on 3.10 instead of skipping; `test_agx401_hardening.py::...::test_l4_toml_check_runs_on_every_supported_python`.
- **Actual result:** pass on 3.10.14 (tomli 2.4.1) and 3.14.10 (tomllib).

---

## 3. Additional defects found and fixed during 4.0.1

| # | Defect | Fix | Test |
|---|--------|-----|------|
| A1 | `tests/__init__.py` broke `tests/test_mcp.py` under `-t .` (`ModuleNotFoundError: test_coding_agent`); the full suite errored | append the tests dir to `sys.path` | full suite |
| A2 | Offline mode: "local"/custom provider with a remote URL could still be called | guard in `providers._request` | `test_provider_image_and_search_builders_refuse_public_hosts_offline` |
| A3 | Offline mode: browser **subresources** (fetch/img/script) left the machine; only navigation was checked | launch proxy flag plus Playwright route guard | `TestLiveBrowserOffline` (LIVE, mutation-checked) |
| A4 | No process-wide offline backstop (bots, images, third-party libraries) | socket audit hook installed on `import agx_env` | `TestOfflineNetworkBoundary` (LIVE) |
| A5 | WhatsApp `!cmd`/quick actions and dashboard dev tests bypassed `check_tool_policy` | `wabot._gated_command`; policy call in `dev_run_tests` | `TestCentralAuthorizationCallers` |
| A6 | Dashboard/CLI computer controls left no audit record | audit wrapper in `workspace.computer_do` | `test_computer_controls_audited_with_actor_and_outcome` |
| A7 | `update.ps1`: Windows PowerShell 5.1 turns redirected native stderr into terminating errors under `Stop` | `Invoke-GitQuiet` | PowerShell parse; static review |
| A8 | `uninstall.ps1` force-stopped **any** process with `agx.py` in its command line | limited to this install's root; excludes self | static review |
| A9 | `SendInput` `cbSize` mismatch (32 vs 40 bytes on x64); return value ignored | full union; checked return | `test_l2_…` |
| A10 | `read_spill_slice`/`project_summary` unreachable by the model | declared in `TOOLS`, `PLAN_TOOLS`, `HELPER_TOOLS` | `test_m1_…` |
| A11 | Cross-platform test patched `sys.platform` globally, crashing `shutil.which` on Python ≥ 3.12 | stub `shutil.which` in simulated-Windows blocks | `test_platforms.py` on 3.12/3.14 |
| A12 | **Dashboard never stopped on SIGTERM or SIGINT** (in 4.0, not production). The handler ran `srv.shutdown()` on the thread inside `serve_forever()`: a deadlock (stack captured with faulthandler). **Observed under real systemd** (transient user unit, `TimeoutStopSec=15`): 4.0 code → `State 'stop-sigterm' timed out. Killing.` / `Failed with result 'timeout'` after 15.2 s; fixed → clean stop in 0.9 s. With the installed unit's 90 s timeout, every 4.0 `stop`/`restart` would hang 90 s and leave the unit failed; Ctrl+C on a foreground dashboard did nothing | `dashboard._shutdown_srv` asks from a helper thread | `test_agx401_lifecycle.py::TestDashboardStopsOnSignals` (LIVE SIGTERM + SIGINT; mutant killed: both fail after 10 s) |
| A13 | **`kill_tree` could kill its own caller** (in 4.0, `agx_env/platforms/process.py`). It sent the signal to the target's whole process group without checking the target led it. A dashboard started by the launcher's `nohup … &` shares its starter's group, so stopping it also killed the caller. This was found when it killed the test runner. Bare PIDs also got SIGKILL immediately after SIGTERM, with no grace period | group signal only when the target leads its own group and that group is not the caller's; otherwise the PID plus its `/proc` descendants; bare PIDs get the SIGTERM grace period | `TestKillTreeNeverHitsTheCallersGroup` (LIVE, runs in an isolated session; mutant killed) |
| A14 | Launcher process mode (Linux without systemd), in 4.0. `down` sent SIGTERM and returned without checking, so a hung dashboard kept running after "AGX is down". `restart` slept a fixed 0.3 s before starting the new one. `up` printed success with a dead PID when the port was taken or the dashboard crashed | `stop_dashboard` waits up to 5 s, then SIGKILL; `up` refuses a busy port and reports a crash with the log tail | `TestLauncherProcessMode` (4 LIVE; the 4.0 launcher fails 3) |
| A15 | Native lifecycle (`_python_dashboard_cmd`, added in 4.0.1 for C2). With the port taken: misleading "exited immediately with code 0". After any failed start: a PID file pointing at a dead process | refuse a busy port up front; remove the PID file on failure | `TestNativePythonLifecycle` (3 LIVE; mutant killed) |
| A16 | `test_agx.UpDown` assumed a systemd host. On Linux without systemd (any container, Python 3.13 run) the launcher correctly uses process mode, so the fake `systemctl` was never called: 3 errors | skip with the reason when `/run/systemd/system` is absent; process mode is covered by A14's tests | Python 3.13 container run |
| A17 | Pip-installed dashboard served a blank page | explanation page (see H5) | `test_h5_dashboard_without_web_files_…` |
| A18 | Offline mode: the dashboard's model discovery still ran the `agy models` cloud CLI at startup. It runs as a child process, so the in-process offline guard could not see it. Found because the live lifecycle tests (`AGX_OFFLINE=1`, temp HOME) left `~/.gemini` writes in their temp HOME | `_find_models` skips `agy` when offline and serves the fallback list | `test_offline_dashboard_never_spawns_the_agy_cloud_cli` |
| A19 | **Policy loosening caught in the final git review** (a decision-by-decision comparison of the 4.0 and 4.0.1 policy modules): earlier 4.0.1 work (a) took `volume` and `brightness` out of the sensitive computer actions, so voice and Command Center auto modes changed them without asking where 4.0 asked; and (b) let plan/read_only mode use computer reads (`screenshot`, `search_local`, `status`, …), which 4.0 denied outright | 4.0 restored on every path: those auto modes ask again; plan/read_only deny the computer tool; the agent's own computer tool keeps 4.0's no-prompt volume and brightness | `test_volume_and_brightness_keep_their_4_0_approval_rules` (calls the voice and Command Center approvers directly), `test_plan_and_read_only_modes_still_block_every_computer_action`; the pre-review policy fails both |
| A20 | CI's new wheel step installed with `--no-index` from a folder holding only the wheel, so `rich` and `prompt-toolkit` could never resolve. The step would fail on its first run | CI runs `tools/diagnostics/verify_wheel_dashboard.py` (clean export, dependencies from PyPI, CLI and UI checks) | the script, run locally |
| A21 | Dashboard `stop`/`stop_all` reported "nothing was running" when `stop.sh` was missing (bash's error went to stderr); `add-project` showed bash's error | `_crew_script` returns a clear "not installed here" message | `test_h5_missing_crew_scripts_are_reported_not_hidden` |
| A22 | **Test defect (this work's own test), found by the 2026-12-13 mutation sweep:** `test_offline_dashboard_never_spawns_the_agy_cloud_cli` could not fail. Its fake `subprocess.run` raised `AssertionError` inside `_find_models`, whose `except Exception` swallowed it, so the test passed with A18's guard removed (mutant survived) | the fake records every spawn and the test asserts there were none | A18 mutant now killed; control passes |
| A23 | **Test defect, same pattern:** `test_provider_image_and_search_builders_refuse_public_hosts_offline` asserted `ProviderError`, but `images._open` turns any exception into `ProviderError("unreachable: …")`. With the images offline guard deleted, the mocked `urlopen` was reached and the test still passed | the fake `urlopen` records every attempt; the test asserts none | images-guard mutant now killed; the provider-guard mutant was already killed |
| A24 | **Untested guard:** MCP offline mode (a remote `url` refused before any process starts; `npx`/`uvx` launched with `--offline`). Removing either guard broke no test in the full suite | new `test_mcp_remote_url_blocked_and_package_runners_forced_offline` (also checks loopback URLs still start, `--prefer-offline` is not doubled, and online mode is untouched) | both mutants killed |
| A25 | **Untested guard:** H4's widened secret-read/exfiltration rule (`cat ~/.aws/…`, `~/.gnupg/…`, `printenv \| curl`). The regex is the only layer that enforces these; restoring 4.0's narrower pattern broke no test | new `TestDangerousCommandRules` (7 blocked, 4 harmless commands still allowed) | mutant killed. The other two H4 widenings (`/bin/rm` prefix, `curl \| zsh/dash`) are **equivalent mutants**: the shell-segment layer still denies every probe |
| A26 | **Untested guard (round-2 sweep):** MCP tool output text redaction. The only test fed text that was also a prompt injection, and the quarantine wrapper redacts on its own, so with `redact_secrets` removed from the plain-text path a key in ordinary output (`sk-…`, `ghp_…`) reached the model and no test failed | new `TestMcpOutputRedaction` (two key formats in benign output; clean output untouched) | mutant killed |
| A27 | **Untested fix (round-2 sweep):** M4's cross-drive `ValueError` handling in `dashboard.allowed()`. The test cited for M4 exercises `agent._inside`, not the dashboard; restoring the bare `commonpath` call broke no test | new `test_m4_dashboard_allowed_survives_cross_drive_roots` (skips a cross-drive root and still matches the next; all roots cross-drive → `False`, no exception) | mutant killed |
| A28 | **Release tooling defect (in 4.0):** `scripts/release.sh` bumped `VERSION` only in `agx.py`, but 4.x stores the version in `agx.py`, `agx_env/__init__.py` and `pyproject.toml`, so `release.sh 4.0.1` would have built a wheel still named 4.0.0. `verify_os_containers.sh` hard-coded `4.0.0` | `scripts/bump_version.py` sets all three; `release.sh` uses it and commits all three; the container check compares with `agx_env.VERSION` | `test_release_version_is_the_same_in_every_file_and_bumps_together`; mutants (bump skips pyproject, 4.0 `release.sh`) killed |
| A29 | **Test defect, same pattern as A23:** `test_offline_mode_boundary_enforcement` asserted only `MCPError` for a remote MCP URL. Its spec has no `command`, so with the offline URL guard removed `start()` still raised `MCPError("missing executable command")` and the test passed. The security report had cited it as proof that remote MCP URLs are refused | assertion now requires the offline reason (`assertRaisesRegex(MCPError, "offline")`) | mutant killed by this test as well as by A24's |

---

## 4. Commands used (exact)

```bash
# full suite, Python 3.10.14 (pyenv) — three discovery forms
cd agx-4.0-sandbox   # the worktree
AGX_STATE_DIR=$(mktemp -d) AGX_CHROMIUM=google-chrome PYTHONPATH=. ~/Tools/venv/bin/python3 -m unittest discover -s tests -t . -v
AGX_STATE_DIR=$(mktemp -d) AGX_CHROMIUM=google-chrome PYTHONPATH=. ~/Tools/venv/bin/python3 -m unittest discover -s tests/agx4 -t . -v
AGX_STATE_DIR=$(mktemp -d) AGX_CHROMIUM=google-chrome PYTHONPATH=. ~/Tools/venv/bin/python3 -m unittest discover -s tests -v
# same three on Python 3.14.10 (fresh venv with rich, prompt-toolkit, pillow; no Playwright)

# live provider tests (cloud skipped: no key; dashboard test NOT run — it targets production :8765)
AGX_LIVE_TESTS=1 AGX_STATE_DIR=$(mktemp -d) PYTHONPATH=. python -m unittest \
  tests.test_agx3_integration.TestAGX3IntegrationLive.test_live_ollama_inference_and_streaming \
  tests.test_agx3_integration.TestAGX3IntegrationLive.test_live_configured_cloud_inference

# live /api/health probe (real dashboard.H, real providers.status(), no mocks)
env AGX_STATE_DIR=$(mktemp -d) PYTHONPATH=. python health_probe.py <label> [trip_circuit [model]]
#   + OLLAMA_HOST=127.0.0.1:9 | AGX_OFFLINE=1 | OLLAMA_HOST=<loopback fault injector returning HTTP 500 on /api/chat>

# packaging (clean export outside the worktree)
git ls-files -co --exclude-standard -z | xargs -0 -I{} cp --parents {} $SP/pkg/src/
python -m build --no-isolation --outdir $SP/pkg/dist $SP/pkg/src
python3.10 -m venv v310 && v310/bin/pip install dist/agx-4.0.0-py3-none-any.whl
python3.14 -m venv v314 && v314/bin/pip install dist/agx-4.0.0.tar.gz
cd $SP/pkg/run && AGX_STATE_DIR=... v3XX/bin/agx --version | --help | diagnose

# PowerShell parse (syntax only; PowerShell 7.4.7, no network)
docker run --rm --network none -v "$PWD/installers/windows:/ps:ro" mcr.microsoft.com/powershell:lts-alpine-3.20 \
  pwsh -NoProfile -Command '[System.Management.Automation.Language.Parser]::ParseFile(...)'

# disposable Linux distro containers (sandbox mounted read-only)
bash tools/diagnostics/verify_os_containers.sh debian|ubuntu|arch

# L3 timing: 3 cold (fresh state) + 3 warm runs of the real `agx diagnose`, before and after
$SP/time_diag.sh before|after

# live lifecycle tests (real dashboards; temp HOME/state, free port, offline; never :8765)
AGX_STATE_DIR=$(mktemp -d) PYTHONPATH=. ~/Tools/venv/bin/python3 -m unittest -v tests.agx4.cross_platform.test_agx401_lifecycle

# mutation checks: copy the tree, restore the old code, run the matching tests (must FAIL)
$SP/mutate.sh <name> '<python that restores the old code in the copy>' <test ids>

# SIGTERM under real systemd: transient user unit (no unit files written), TimeoutStopSec=15
systemd-run --user --unit=agx401-sigtest-<label> -p TimeoutStopSec=15 --working-directory=<tree> \
  --setenv=HOME=<tmp> --setenv=AGX_STATE_DIR=<tmp> --setenv=AGX_PORT=<free> --setenv=AGX_OFFLINE=1 python3 <tree>/dashboard.py
time systemctl --user stop agx401-sigtest-<label>; journalctl --user -u agx401-sigtest-<label>

# Python 3.13 (disposable container; sandbox mounted read-only)
docker run --rm -v "$PWD:/src:ro" -v $SP/py313:/out python:3.13-slim bash /out/inner.sh   # pip: rich, prompt-toolkit, pillow; 3 discovery modes, -v

# CI lint steps
python -m py_compile *.py scripts/*.py agx_env/*.py agx_env/*/*.py
python scripts/release_notes.py 4.0.0; node --check web/app.js; bash -n <every .sh + agx>; git diff --check
```
