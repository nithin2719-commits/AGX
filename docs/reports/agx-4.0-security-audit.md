# AGX 4.0 Security Audit Baseline

**Target Repository / Sandbox:** `/home/nithin/agx-4.0-sandbox` (`development/agx-4.0` branched from `main` `1f3121c`)  
**Audit Date:** 2026-12-10  
**Methodology:** Direct read-only source audit of `security.py`, `dashboard.py`, `api.py`, `workspace.py`, `agent.py`, `providers.py`, `memory_os.py`, `browser.py`, `mcpclient.py`, `mcp.py`, `tgbot.py`, `wabot.py`, `SECURITY.md`, and `tests/test_voice_realtime.py`.

---

## 1. Security Boundary Summary

AGX 3.1.1 already implements meaningful local-first security controls: loopback binding (`127.0.0.1`), constant-time token checks (`hmac.compare_digest`), Tailscale `Forwarded`-header remote session verification with `HttpOnly; SameSite=Strict` cookies, SSRF IP/CGNAT filtering with manual redirect validation (`api.py`, `browser.py`), `safe_path()` symlink-resolving root containment, bubblewrap (`bwrap`) sandboxing for `run_code`, prompt-injection wrapping (`security.wrap_untrusted`), secret redaction (`security.redact_secrets` / `redact_obj`), and centralized `security.check_tool_policy()`.

However, several cross-platform, structural, and defense-in-depth gaps must be resolved in AGX 4.0.

---

## 2. Authentication & Network Exposure

| Control | Current Implementation | Verified Strengths | Gaps & AGX 4.0 Requirements |
|---|---|---|---|
| **HTTP Bind & Gate** | `dashboard.py:787-859,1277-1341` (`H._gate`, `_origin_ok`, `_token_ok`) | Binds `127.0.0.1:PORT`. Validates `Host` against `LOCAL_HOSTS` (`localhost`, `127.0.0.1`) to stop DNS rebinding; checks `Origin` against allowed hosts. | On Windows, `allow_reuse_address = True` (`SO_REUSEADDR`) does not prevent port-stealing by another local process unless `SO_EXCLUSIVEADDRUSE` is used. `dashboard.py:1060` exposes `TOKEN` on unauthenticated local `GET /ext/token` (mitigated across websites by `Host` gate and absent CORS headers, though readable by any local process or host-permitted browser extension). |
| **Token Auth & Cookies** | `dashboard.py:25-56,804-880` | `state/token` >=32 chars generated via `secrets.token_urlsafe(32)`, opened `O_EXCL` `0o600`; compared via `hmac.compare_digest`; remote `agx_session` HMAC-SHA256 cookie with `HttpOnly; SameSite=Strict` (+ `Secure` on HTTPS proxy). | Single static shared secret for localhost UI, `/v1` API clients, `/rc`, and Chrome extension; no token rotation/expiry metadata and `0o600` chmod is ineffective as an NTFS ACL barrier on Windows. `_login()` `time.sleep(1)` blocks a request worker rather than per-IP rate limiting. |
| **Remote Phone Gateways** | `tgbot.py`, `wabot.py`, `wa/bridge.js`, `rc.py` | Telegram pairs a single owner chat ID (`tgbot.py`); WhatsApp restricts to self-chat / paired chats (`wa/bridge.js`) and uses `ASK_EVERY_TIME` for dangerous tools. | Remote command authorization rules (`ASK_EVERY_TIME`, `SHELL_JOIN`) live separately inside `tgbot.py`/`wabot.py` instead of being sourced strictly from unified core `security.py` policy. |

---

## 3. Central Authorization & Approval Parity

- **Verified centralized guard (`security.py:30-50,185-203`)**:
  - `SENSITIVE_TOOLS`: `write_file`, `edit_file`, `make_dir`, `run_command`, `run_code`, `browser`, `computer`, `mcp_install`, `mcp`.
  - `check_tool_policy()` enforces `allowed_tools`, `allow_write`, `allow_exec`, and `approve(name, args)` before execution and logs `policy_allow`, `policy_deny`, or `approval_denied`.
  - `is_sensitive_computer_action()` guards `sleep`, `reboot`, `poweroff`, `launch`, `type_text`, `press_key`, `clipboard_set` (`workspace.py` `auto` mode and `_os_approve()` verified by `tests/test_voice_realtime.py`).
- **Remaining fragmentation & gaps**:
  1. `mcpclient.py:392,406`: An external MCP server self-declaring `annotations.readOnlyHint: true` (or configured `"trust": true`) sets `read_only = True` and bypasses the `approve("mcp", ...)` prompt in `mcpclient.run()`. AGX 4.0 should require explicit user/server trust opt-in rather than blindly trusting server-supplied `readOnlyHint` annotations for unverified servers, and always pass `mcp` through `security.check_tool_policy()`.
  2. `dashboard.py` legacy Crew actions (`/action` non-`ws_*`: `run_claude`, `run_agy`, `run_both`, `add_task`, `save_settings`) execute directly without going through `security.check_tool_policy()` or recording structured `security.audit_event()` entries. Note from `SECURITY.md:78`: external CLI `agy` runs with `--dangerously-skip-permissions`.
  3. Tool approvals in `workspace.py` (`ASKS` dict, `_run_with_asks`) and `agent.py` (`NEEDS_APPROVAL`) maintain parallel lists instead of one single canonical policy registry in `core/security.py`.

---

## 4. Filesystem & Execution Sandboxing

- **`safe_path` & `_inside` (`security.py:106-112`, `agent.py:645-648`)**:
  - `security.safe_path()` uses `os.path.realpath` + prefix check (`target == base or target.startswith(base + os.sep)`).
  - **Cross-platform gap (`agent.py:645-648`)**: `_inside()` uses `os.path.commonpath([real, root])`, which raises uncaught `ValueError` on Windows when comparing paths across different drives (`C:\...` vs `D:\...`).
  - `dashboard.py:1074-1079` (`GET /file?p=...`) relies on `allowed(p)` matching registered `projects.conf` directories via `os.path.realpath`.
- **Bubblewrap (`agent.py:969-989,1171-1225`)**:
  - `run_code()` (`_bwrap`) uses `bwrap --unshare-all --die-with-parent --new-session --clearenv` (strong Linux namespace isolation).
  - **Gap 1**: `run_command(..., sandbox=True)` (`agent.py:972-976`) mounts `--ro-bind / /` with `--unshare-net` and inherits full host `env` (exposing API keys in environment variables to sandboxed shell commands if env leaks) and omits `--unshare-pid` / `--unshare-ipc` / `--unshare-uts`.
  - **Gap 2 (Windows)**: `bwrap` does not exist on Windows 10/11; `run_code` is stripped from schemas (`agent.py:2285`) and `run_command` falls back to unsandboxed execution (`["bash", "-c", ...]`, broken on Windows). AGX 4.0 needs explicit platform sandbox adapters (Linux `bwrap` hardened with clean env; Windows isolated tempdir + restricted env + Job Object process containment + optional WSL2/container backend, transparently labeled `sandboxed: False` when kernel isolation is unavailable).

---

## 5. SSRF, Browser Trust Boundaries & Prompt Injection

- **SSRF Protection (`api.py:95-136`, `browser.py:85-127`)**:
  - Both modules check `socket.getaddrinfo()` IPs against loopback, private, link-local, multicast, reserved, unspecified, and Tailscale `100.64.0.0/10` (`CGNAT`), and `api._fetch()` uses `_NoRedirect` to validate up to 4 redirect hops.
  - **Gap 1 (DNS rebinding TOCTOU)**: `api._fetch()` resolves DNS in `_public(host)` before `opener.open(url)`, allowing a short-TTL DNS record to change IP on connect; should connect/pin to the validated IP where feasible.
  - **Gap 2 (`browser.off_limits` scheme hole at `browser.py:114`)**: `if u.scheme not in ("http", "https") or not u.hostname: return ""` treats non-HTTP schemes like `file:///` as allowed unless blocked later by Chromium navigation checks. AGX 4.0 must explicitly deny `file://`, `javascript:`, `data:`, `chrome://`, and `about:` (except safe `about:blank` internal init) inside `off_limits()`.
- **Prompt Injection Defense (`security.py:20-26,82-104`)**:
  - `scan_untrusted()` & `wrap_untrusted()` wrap flagged external content from URLs, files, and browser reads.
  - **Gap**: `mcpclient.py:292-309` (`Server.call()`) returns external MCP server text/resource responses raw without passing through `security.wrap_untrusted()` or size/secret scrubbing (`redact_secrets`), and `fileanalyze.py` / `knowledge.py` outputs should enforce consistent secret redaction & untrusted framing.
- **Browser Credential Safety (`browser.py:24-29,55-65`)**:
  - Persists shared user profile in `~/.agx/browser`, enforces `GRADED` read-only list on exam/quiz domains, and states no automated password entry.
- **Web Frontend CDN Dependencies (`web/login.html`, `web/app.js:1033`)**:
  - External CDN calls (`fonts.googleapis.com`, `cdn.jsdelivr.net/npm/mermaid@11.4.1`) bypass strict offline mode and leak page load metadata when rendering diagrams remotely; bundle locally or gate strictly on offline policy.

---

## 6. Secret Storage & Audit Logs

- **Secret files**: `config.env` (`*_API_KEY`), `state/token`, `~/.agx/mcp.json`, and `wa/auth/` / `seen.json` rely on POSIX `0o600`.
  - **Gap 1**: `providers.py:1906-1915` writes `config.env` non-atomically without `0o600` (`save_custom_provider()`).
  - **Gap 2**: On Windows, `0o600` does not set restrictive NTFS DACLs; AGX 4.0 platform adapter must apply `icacls` current-user-only permissions cleanly.
- **Secret Redaction (`security.py:13-79,133-157,269-296`)**:
  - Covers `Bearer`, `nvapi-`, `gsk_`, `sk-`, `sk-or-`, `hf_`, `ghp_`, `github_pat_`, `AIza`, `tvly-`, env vars, and PEM private keys.
  - **Gap**: Should expand secret patterns (Slack `xox*`, AWS `AKIA`, Stripe/Anthropic `sk-ant-`, Telegram bot tokens `\d{8,10}:[A-Za-z0-9_-]{30,}`, URL userinfo `https://user:pass@...`) and verify zero secret leakage in exception tracebacks, `proactive.py`, and debug logs.
- **Audit Logging (`security.py:133-182`)**:
  - Appends secret-redacted JSONL to `state/audit.jsonl` with 2 MB rotation under `_AUDIT_LOCK`.
  - **Gap**: Rotation is single-process (`threading.Lock`, not inter-process lock) and keeps only 1 backup (`.1`); legacy Crew actions (`dashboard.py`) and failed remote login attempts should also emit structured audit events.

---

## 7. Security Test Coverage & AGX 4.0 Hardening Backlog

- **Covered in tests**: Loopback token `403`/`401` gating, DNS-rebinding `Host` checks, `api._public` / `browser.off_limits` SSRF + redirect checks (`test_dashboard_api.py`, `test_browser.py`, `test_agx3_integration.py`), `safe_path` traversal & symlink escape (`test_agent.py`), `check_tool_policy("mcp", ...)`, `run_command` caches & Ask secret redaction, `_os_approve` gates, `is_sensitive_computer_action`, and `wrap_untrusted` (`test_voice_realtime.py`).
- **Priority AGX 4.0 Security Upgrades**:
  1. Deny dangerous URL schemes (`file://`, `javascript:`, etc.) explicitly in `browser.off_limits()` (`core/net.py` shared SSRF module).
  2. Pass all MCP server outputs (`mcpclient.Server.call`) through `wrap_untrusted()` + `redact_secrets()`, and require explicit opt-in before treating unverified third-party MCP `readOnlyHint` as auto-approved.
  3. Unify `config.env` + secret file writes behind `core/config.py` atomic writer with POSIX `0o600` AND Windows NTFS user-only DACL enforcement.
  4. Strip inherited API key env vars from sandboxed `run_command` child processes and implement OS-aware path containment handling cross-drive Windows paths cleanly.
  5. Bundle/gate frontend Mermaid & font assets so strict offline mode produces zero external requests.
  6. Add audit events + rate-limit tracking on `/login` failures and Crew actions, and cover all new boundaries with dedicated `tests/security/` tests.
