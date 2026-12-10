# AGX 4.0 — Security Architecture Review & Hardening Specification

**Scope:** Unified platform security across CLI, TUI, Web Dashboard, OpenAI `/v1` API, Voice, Browser, MCP, File Tools, Desktop Control, and Background Routines (`Arch`, `Debian`, `Ubuntu`, `Windows 10/11`).

---

## 1. Security Review Summary (Baseline + External Lessons)

| Security Control | Current Baseline | AGX 4.0 Hardening Upgrade (Source Insight) |
|---|---|---|
| **Secret Redaction** | `security.py:redact_secrets` & `redact_obj` strip API keys & PEM keys | **Fix false-positive token stripping** (`promptfoo/sanitizeAttributes.ts`): normalize dict keys cleanly while allowlisting usage metric keys (`input_tokens`, `output_tokens`, `max_tokens`, `total_tokens`, `completion_tokens`, `prompt_tokens`). Expand patterns for Luhn-valid card strings, OTP context, AWS `AKIA`, Anthropic `sk-ant-`, Telegram bot tokens, URL `user:pass@` creds, and active env secrets (`OpenUltron`). |
| **Central Policy Matrix** | `check_tool_policy()` + separate `workspace` `auto`/`ask`/`plan` & `tgbot`/`wabot` lists | **Layered `ToolInspector` pipeline** (`goose`): combine persistent tool policy matrix (`always_allow` / `ask` / `never_allow`), strict intersection `min(connection_perm, run_mode)` (`javis-os`), write/exec guards, egress extraction (`URLs`/`ssh`/`scp`), and expanded Windows PowerShell/process-substitution danger regexes (`_DANGEROUS_CMD_RE`). |
| **Path Containment** | `safe_path()` (`realpath` + prefix) & `agent._inside()` (`commonpath`) | **Cross-drive & case-safe containment** (`promptfoo/isPathWithinDir.ts`): wrap `commonpath` for cross-drive `ValueError` on Windows (`C:` vs `D:`) and apply `os.path.normcase` consistently after `os.path.realpath`. |
| **SSRF & URL Guardrails** | `_public()` + `_NoRedirect` in `api.py` and `browser.py` (4 hops) | **Single shared `agx_env/core/net.py`** SSRF verifier used by API, agent, trends, packs, and browser: block disguised IPv4 literals (decimal/hex/octal/short-dotted via `inet_aton` pattern from `OpenUltron`), NAT64/6to4 IPv6-embedded IPv4 (`64:ff9b::/96`, `2002::/16`), normalize dot segments (`browser-use/domains.py`), and explicitly deny dangerous non-HTTP schemes (`file://`, `javascript:`, `data:`, `chrome://`) inside `browser.off_limits()`. |
| **MCP Security** | `mcpclient.py` trusts `readOnlyHint` and returns raw server text | **Supply-chain & prompt-injection hardening**: (a) optional OSV `MAL-*` package lookup before launching `npx`/`uvx` commands (`goose`), (b) wrap all external MCP responses in `security.wrap_untrusted()` + `redact_secrets()`, (c) do not auto-approve unverified servers solely on server-supplied `readOnlyHint` unless server is trusted/verified, (d) spill huge outputs cleanly and normalize schema unions. |
| **Sandbox Execution** | Linux `bwrap` (`--unshare-all` for `run_code`, weaker `--unshare-net` for `run_command`) | Hardened Linux `bwrap` (`--unshare-all --clearenv` stripping API keys from sandboxed `run_command`); Windows explicitly isolates working dir + minimal env + Job Object process containment and reports `sandboxed: False` truthfully without pretending kernel namespaces exist (`run_code` stays disabled unless container/WSL sandbox opt-in is verified). |
| **Host Secret Storage** | POSIX `0o600` across `token`, `config.env`, `mcp.json` (except `providers.save_custom_provider` bug!) | Unified atomic secret writer in `agx_env/core/config.py`: atomic `.tmp` + `os.replace`, `0o600` on POSIX, and current-user-only NTFS DACLs via Windows `icacls` on Windows 10/11 (`win32`). Fixes `providers.py:1913` non-atomic unprivileged write. |
| **Host Auth & Rate Limiting** | Localhost `Host`/`Origin` gate, HMAC `X-AGX-Token`, remote `agx_session` cookie | Add `/login` attempt rate-limiting & audit logging (instead of `time.sleep(1)`), reject userinfo `@` tricks in `Host` headers, ensure strict offline mode blocks external frontend CDNs (`mermaid`/`fonts`), and bind Windows sockets with `SO_EXCLUSIVEADDRUSE`. |
| **Background Safety** | Unaudited legacy Crew `/action` endpoints & background thread ambiguity | Background routines/watchers/workflows run **non-interactively with restricted capability scope** (`allow_exec=False` unless explicitly pre-approved safe checks), never silently escalating to host admin privileges; UAC/Polkit elevation patterns from `PersonalJarvis` remain strictly whitelisted/manual-only if invoked. |

---

## 2. Adversarial Security Regression Suite (`tests/security/`)

Every security boundary above will be backed by automated offline tests in the AGX 4.0 sandbox (zero external exploitation, mock targets only):
- Token-key vs metric-key redaction (`api_key` redacted, `input_tokens`/`max_tokens` preserved), Luhn card & OTP redaction.
- Cross-drive Windows containment simulation (`C:\proj` vs `D:\other`), symlink escape, and `normcase` checks.
- Obfuscated IPv4 SSRF (`http://2130706433/`, `http://0x7f.1/`, `http://[::ffff:127.0.0.1]/`, `http://[64:ff9b::127.0.0.1]/`, redirect hop chains, `file:///etc/passwd` refusal in `browser.off_limits`).
- MCP prompt injection wrapping, OSV malware advisory rejection mock, and approval denial when unverified MCP server omits approval callback.
- Deterministic coding-agent canary tests *(Promptfoo-inspired)* verifying prompts inside retrieved files/URLs/tool outputs cannot write outside workspace, leak redacted env secrets, execute blocked PowerShell/shell pipelines, or poison automation schedules.
- Voice vs Command Center vs Chat unified policy parity (voice attempting `poweroff` / `rm -rf` / unapproved `mcp` / `write_file`).
