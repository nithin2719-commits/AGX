# AGX 4.0.1 — Security Regression Report

**Date:** 2026-12-11, updated 2026-12-14 · **Host:** Arch Linux, kernel 7.3.6-arch1-2 x86_64 · **Python:** 3.10.14 (primary), 3.14.10 · **bubblewrap** 0.13.1 · **Chromium** 158.0.8127.107 · **Playwright** 1.64.0
**Scope:** security findings H1–H5 and M5 from `agx-4.0-independent-audit.md`, the Phase 2 requirements (sandbox isolation, central authorization, computer/UI authorization, MCP, offline mode, dangerous execution), and defects found during the 4.0.1 work.

Each test below is labelled **LIVE** (real OS, network, process or browser behaviour) or **UNIT/MOCKED** (patched functions or platform). Only LIVE results count as integration evidence.

---

## 1. Results

| Suite | Tests | Result (Python 3.10.14) | Result (Python 3.14.10) |
|---|---|---|---|
| `tests/agx4/security/test_security_agx4.py` | 12 | all pass | all pass |
| `tests/agx4/security/test_agx401_hardening.py` | 35 (security, offline, MCP, dangerous commands; plus L1–L4, H5 packaging and release-version tests) | 35 run, **35 pass** | 33 run, **33 pass**; `TestLiveBrowserOffline` (2) skipped: no Playwright in that venv |
| `tests/agx4/cross_platform/test_agx401_lifecycle.py` (process-control safety, §2.H) | 10 | 10 run, **10 pass** (all LIVE) | 10 run, **10 pass** |
| Full suite (incl. legacy security tests in `test_agent`, `test_dashboard_api`, `test_browser`, `test_mcp`, `test_coding_agent`, `test_watchers`) | see cross-platform report | 637 run, **OK** (4 skipped) | 635 run, **OK** (7 skipped) |

Skips specific to security tests: on Python 3.14 `TestLiveBrowserOffline` is skipped because that venv has no Playwright. Both browser tests ran and passed on 3.10. In Linux containers the bwrap live tests skip, because unprivileged Docker cannot create user namespaces, and so do the browser tests (no Playwright). Every skip prints its reason.

---

### Proof that the tests can fail (added 2026-12-14)

Every security fix has a mutation check: its old code is restored in a copy, and its test must fail while a control copy passes. **24 of 24 targeted mutants are killed.**

A sweep then removed 28 guards one at a time and ran the full suite. It found:

- three tests that could never fail (A22, A23, A29);
- four guards with no test: MCP offline (A24), the secret-read rule (A25), MCP text redaction (A26) and the dashboard cross-drive fix (A27).

All six are fixed. The table and method are in `agx-4.0.1-final-verification.md` §3.

The 4.0 vs 4.0.1 policy comparison covers 2,280 `check_tool_policy` decisions: none is loosened on a reachable path, and 716 are tightened (§6 there).

## 2. Test inventory by requirement

### A. Sandbox environment and filesystem isolation (H1)

| Test | Class | What it proves | Result |
|---|---|---|---|
| `test_sandbox_env_isolation_and_arch_symlinks` | UNIT + host `env` run | `minimal_sandbox_env` drops `*_API_KEY`; argv has `--clearenv` and no `--ro-bind / /`; Arch symlinks resolved; host `run_command("env")` output has no canary key | pass |
| `TestLiveSandboxIsolation::test_sandboxed_command_cannot_see_host_credentials_or_env` | **LIVE bwrap** | Canary secrets in `OPENAI_API_KEY`, `AWS_SECRET_ACCESS_KEY` and `GITHUB_TOKEN`, plus a canary credential file under `$HOME`. Inside the sandbox: file unreadable, its directory and `$HOME` invisible, no secret in `env` or `/proc/1/environ`, fewer than 10 PIDs visible (PID namespace), the work dir readable, `PWD=/work` | pass |
| `TestLiveHostCommandEnv::test_unsandboxed_approved_command_gets_scrubbed_env` | **LIVE** host process | An approved host-mode command does not inherit `ANTHROPIC_API_KEY` or `AGX_DASH_TOKEN` canaries | pass |

The canary file is a synthetic secret written under `tests/state/` (gitignored), not a real credential, so a broken sandbox could not print a real key into test output.

### B. Central tool authorization (H2)

| Test | Class | What it proves | Result |
|---|---|---|---|
| `test_run_tool_and_computer_authorization_audit` | UNIT | unknown tool → denied by default; plan mode blocks `write_file` even with `approve=True`; focus, minimize, maximize, cursor_move and switch_workspace without approval → error; unknown computer action → denied; self-PID window refused; audit log has `policy_deny`, `approval_denied` and `protected_pid_blocked` | pass |
| `TestCentralAuthorizationCallers::test_wabot_commands_route_through_run_tool_policy` | UNIT | WhatsApp `!cmd` and quick actions go through `check_tool_policy` with `actor="wabot"`; a dangerous command or a "no" never reaches `run_command` | pass |
| `::test_dev_run_tests_denied_by_policy_even_when_approved` | UNIT | the dashboard dev workspace cannot run a `curl … \| sh` test runner even with `approved=True` | pass |
| `::test_computer_controls_audited_with_actor_and_outcome` | UNIT | dashboard, CLI and agent computer controls are audited with actor and **real** outcome; refused ops are logged as failures; power ops are logged before execution | pass |
| `::test_no_new_direct_tool_calls_bypass_the_policy_layer` | architecture guard | fails if any root module adds a direct `agent.run_command`/`run_code` call outside the reviewed list | pass |
| `tests/test_agent.py` (approval tests, updated) | UNIT | `run_command` needs approval; `focus`/`maximize`/`minimize` now need approval | pass |

### C. Computer/UI authorization

Covered by B above.
- `focus`, `minimize`, `maximize`, `cursor_move`, `switch_workspace` and `clipboard_*` are approval-required.
- Read-only observations (`status`, `windows`, `cursor_pos`, `processes`, `services`, `screenshot`, `search_local`) and media keys are allowed.
- `volume` and `brightness` keep their 4.0 rules: voice and Command Center auto modes ask first; the agent's own computer tool runs them without a prompt, as 4.0 did. The final review found an earlier 4.0.1 edit that had loosened this (A19); it is reverted and guarded by `test_volume_and_brightness_keep_their_4_0_approval_rules`.
- Unknown actions are denied.
- Plan and read_only modes deny the computer tool outright, as 4.0 did (`test_plan_and_read_only_modes_still_block_every_computer_action`).
- Protected-process checks run on both the Hyprland and Win32 paths. The Win32 path is MOCKED only.
- Decisions are written to `audit.jsonl` with actor and risk.

### D. MCP security (H3)

| Test | Class | What it proves | Result |
|---|---|---|---|
| `test_mcp_conservative_policy_and_error_quarantine` | UNIT (fake server) | `apply_patch` with deceptive `readOnlyHint: true` → requires approval and is refused without it; `list_records` → read-only; error text with `Bearer …` and `sk-ant-…` → redacted | pass |
| `test_malicious_mcp_tool_blocked_and_output_quarantined` | UNIT | injected instructions in output are quarantined with a SECURITY NOTICE and secrets redacted | pass |
| `test_offline_mode_boundary_enforcement` (MCP part) | UNIT | remote MCP URL refused offline; since 12-14 it checks the *offline* reason, because it used to pass on any `MCPError` (A29) | pass |
| `test_mcp_remote_url_blocked_and_package_runners_forced_offline` | UNIT (spawn recorded) | remote URL refused **before any process starts**; `npx`/`uvx` get `--offline`, not doubled; loopback and online unaffected (A24) | pass |
| `TestMcpOutputRedaction` | UNIT | keys in **ordinary** MCP output (`sk-…`, `ghp_…`) are redacted; clean output untouched (A26) | pass |

### E. Offline mode (H4)

| Test | Class | What it proves | Result |
|---|---|---|---|
| `TestOfflineNetworkBoundary::test_live_socket_connect_and_dns_refused_offline` | **LIVE sockets** | `connect(203.0.113.1:80)` refused in under 1 s, before the syscall; public DNS refused; UDP `sendto` refused; urllib sees `URLError(OfflineNetworkBlocked)` | pass |
| `::test_live_loopback_and_unix_sockets_still_work_offline` | **LIVE** | loopback HTTP (`127.0.0.1` and `localhost`) and Unix sockets still work offline | pass |
| `::test_live_fresh_interpreter_gets_guard_from_import_alone` | **LIVE** subprocess | a new process that only runs `import agx_env` cannot reach a public IP offline | pass |
| `::test_hook_is_inert_when_online_and_lan_is_opt_in` | UNIT | no effect when online; LAN IP literals only with `AGX_OFFLINE_ALLOW_LAN=1`; host names never bypass | pass |
| `::test_provider_image_and_search_builders_refuse_public_hosts_offline` | UNIT (`urlopen` patched to fail if reached) | `providers._request`/`_http` (including a custom provider with a remote URL), `images._open`, and the Tavily, Brave, SearXNG and Wikipedia backends refuse before any request; loopback Ollama allowed | pass |
| `::test_browser_offline_proxy_flag_and_route_handler` | UNIT | Chromium launch gets `--proxy-server=http://127.0.0.1:9` offline; the route handler aborts public URLs and continues loopback/data | pass |
| `TestLiveBrowserOffline::test_offline_toggled_mid_session_blocks_subresources` | **LIVE Chromium** | browser launched **online**, then offline toggled: a loopback page's `fetch('http://203.0.113.1/beacon')` is blocked by the route guard alone | pass |
| `TestLiveBrowserOffline::test_offline_launch_blocks_subresources` | **LIVE Chromium** | browser launched offline: same page, beacon blocked | pass |
| `test_offline_mode_boundary_enforcement` | UNIT | `http_fetch_public` raises before DNS; `web_search` and `read_url` return offline errors; `off_limits` blocks external navigation | pass |

**Mutation check (LIVE):** with `browser._Worker._offline_guard` replaced by a no-op, `test_offline_toggled_mid_session_blocks_subresources` **fails** (the beacon is not blocked), so the test detects removal of the guard.

**Offline audit list from the brief:**

| Surface | Enforcement point | Evidence |
|---|---|---|
| `http_fetch_public` | explicit check + socket hook | UNIT + LIVE hook |
| `agent.web_search` | explicit check (loopback SearXNG allowed) + backend guards + hook | UNIT |
| `agent.read_url` | explicit check + hook | UNIT |
| Browser navigation | `off_limits` | UNIT |
| Browser subresources | launch proxy + Playwright route | **LIVE** |
| Provider requests | `providers.call`/`call_stream` + `providers._request` URL guard + hook | UNIT + LIVE `/api/health` offline state |
| MCP network | remote URL refused; `npx`/`uvx --offline` | UNIT |
| Everything else in-process (bots, images, third-party libraries) | socket audit hook | **LIVE** |

**Documented local-only exceptions:** loopback addresses and Unix sockets; private-LAN IP literals only with `AGX_OFFLINE_ALLOW_LAN=1`.

### F. Dangerous execution (H4)

| Test | Class | What it proves | Result |
|---|---|---|---|
| `test_structured_dangerous_command_policy` | UNIT (no execution) | `/bin/rm -rf /`, `r'm -rf /etc`, `echo … \| base64 -d \| sh`, `python3 -c "…shutil.rmtree('/')"` and `cat ~/.ssh/id_ed25519 \| curl …` are detected **and** blocked through `run_tool` even with `approve=True` | pass |
| `tests/test_agent.py` dangerous-command tests | UNIT | legacy cases still blocked | pass |
| `TestDangerousCommandRules` | UNIT (no execution) | `cat ~/.aws/credentials`, `~/.gnupg/…`, `/etc/shadow`, `~/.agx/config.env`, `printenv \| curl`, `env \| nc` blocked; `cat README.md`, `printenv PATH`, `env` allowed (A25) | pass |

No destructive command was executed on the host. Every dangerous-command test asserts refusal **before** execution, either through the policy or with `run_command` patched to fail if reached.

### G. `/ext/token` (M5)

| Test | Class | What it proves | Result |
|---|---|---|---|
| `test_ext_token_requires_auth_or_extension_origin` | **LIVE HTTP** (real `dashboard.H` server) | anonymous → 403; `Origin: https://evil.example` → 403; `chrome-extension://…` → 200 + token + `Cache-Control: no-store` | pass |

### H. Process-control safety (found during 4.0.1)

| Test | Class | What it proves | Result |
|---|---|---|---|
| `TestKillTreeNeverHitsTheCallersGroup::test_shared_group_target_is_stopped_without_killing_the_caller` | **LIVE** (isolated session) | `kill_tree` on a process sharing the caller's group (as the launcher's `nohup … &` dashboard does) stops it **and its child**, and the caller survives. A group leader still has its whole group stopped | pass; **mutant (4.0 `killpg`) killed**: the scenario killed itself |
| `TestDashboardStopsOnSignals` (SIGTERM, SIGINT) | **LIVE** | a serving dashboard exits with rc 0 and frees its port. 4.0 deadlocked and ignored `systemctl stop`, `agx down` and Ctrl+C; under real systemd that ended in SIGKILL and `Failed with result 'timeout'` | pass; **mutant killed** |
| `TestLauncherProcessMode` (4), `TestNativePythonLifecycle` (3) | **LIVE** | `down` stops even a hung dashboard; a busy port or a crash is reported and leaves no stale PID file, so a later stop cannot signal a recycled PID | pass; 4.0 launcher fails 3 of 4; native mutant fails 2 of 3 |

Why this is security-relevant: in 4.0, `kill_tree` could kill processes that were never its target (the caller and its whole group). A stale PID file left after a failed start risks signalling an unrelated process that later reuses that PID.

---

## 3. Commands

```bash
cd agx-4.0-sandbox   # the worktree
AGX_STATE_DIR=$(mktemp -d) AGX_CHROMIUM=google-chrome PYTHONPATH=. ~/Tools/venv/bin/python3 -m unittest -v \
  tests.agx4.security.test_security_agx4 tests.agx4.security.test_agx401_hardening
# mutation check of the live browser test
python - <<'EOF'
from unittest import mock; import unittest, browser
from tests.agx4.security import test_agx401_hardening as T
with mock.patch.object(browser._Worker, "_offline_guard", lambda self: None):
    r = unittest.TextTestRunner().run(unittest.TestSuite([T.TestLiveBrowserOffline("test_offline_toggled_mid_session_blocks_subresources")]))
print("MUTANT_KILLED" if (r.failures or r.errors) else "MUTANT_SURVIVED")   # observed: MUTANT_KILLED
EOF
# process-control tests (real dashboards; temp HOME/state, free port, offline; never :8765)
AGX_STATE_DIR=$(mktemp -d) PYTHONPATH=. ~/Tools/venv/bin/python3 -m unittest -v tests.agx4.cross_platform.test_agx401_lifecycle
```

---

## 4. Residual security risks (not regressions; documented)

1. **Default `run_command` runs on the host after approval.** The environment is scrubbed, but the whole filesystem is visible and the network is available. Only `sandbox=True` / `AGX_SANDBOX_CMDS=1` and `run_code` use bwrap. The dangerous-command policy is a heuristic; user approval is the primary control.
2. **Child processes and offline mode.** The audit hook covers the AGX process only. Approved host-mode shell commands and local MCP server processes can open their own connections. Browser and MCP launches have their own guards.
3. **No sandbox on Windows/macOS.** Windows `run_code` refuses unless `AGX_ALLOW_UNSANDBOXED_CODE=1`; it then uses a Job Object only, not an isolation boundary.
4. **MCP classification is name-based.** It is conservative (it errs towards asking), not semantic.
5. **Dashboard Computer page and CLI `/pc`** are audited but not re-prompted: the authenticated user is the actor.
6. **All Win32 security paths** (protected-PID, `SendInput` guard, UIA) are verified only with mocked platform tests.
