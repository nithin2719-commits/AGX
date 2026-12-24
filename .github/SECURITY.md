# Security policy

This document details the threat model and security protections implemented across the AGX codebase, and how to report vulnerabilities.

## Threat model

AGX runs as a local operations console that coordinates autonomous coding agents (Claude Code, Antigravity/`agy`, and free-tier model APIs), serves a local web dashboard, and provides an OpenAI-compatible API.

The threat model addresses the following attack vectors:
- **Cross-site request forgery (CSRF) and DNS rebinding:** Preventing malicious websites open in the user's browser from interacting with the local dashboard server or executing agent commands on local repositories.
- **Unauthorized network access:** Ensuring the dashboard and API do not expose administrative functions to the local network or unauthorized remote clients.
- **Secret exposure:** Protecting third-party API credentials stored on disk from being leaked via the dashboard web interface or API responses.
- **Server-side request forgery (SSRF):** Preventing arbitrary internal network scanning or access to loopback, LAN, and Tailscale endpoints when the API fetches remote images for vision models.
- **Agent sandbox breakout:** Constraining autonomous agents and chat models from modifying files outside registered project directories or executing unreviewed destructive system commands.

## Implemented protections

### Local token authentication

- The dashboard authentication secret is generated and stored in `state/token` (`TOKEN_FILE`).
- When initialized in `dashboard.py` (`load_token()`), the file is created with `os.open` using `os.O_WRONLY | os.O_CREAT | os.O_EXCL` with mode `0o600`, and explicitly updated with `os.chmod(TOKEN_FILE, 0o600)`. Only the local operating system user running the process can read this file.
- The token consists of at least 32 characters generated via `secrets.token_urlsafe(32)`. Deleting `state/token` forces regeneration and signs out all active sessions.

### Token verification and request headers

- Every mutating HTTP request (`/action`, `/stream`, and `/v1/*` routes) must present valid credentials, verified by `_token_ok()` in `dashboard.py`.
- `_token_ok()` accepts credentials either from the `X-AGX-Token` header or an `Authorization: Bearer <token>` header.
- Token values are verified using constant-time comparison via `hmac.compare_digest()` to eliminate timing attack vectors.
- Browsers cannot send custom headers (such as `X-AGX-Token`) cross-origin without issuing a CORS preflight (`OPTIONS`) request. Because the dashboard server does not answer CORS preflight requests, external websites cannot forge cross-origin state-changing actions.

### Host verification against DNS rebinding

- Request routing is gated by `_gate()` in `dashboard.py`.
- For local connections (requests containing no proxy forwarding headers), the `Host` header is parsed and validated against `LOCAL_HOSTS = {"localhost", "127.0.0.1"}`.
- If an external website attempts DNS rebinding by resolving an external domain to `127.0.0.1`, the browser includes that external domain in the `Host` header. The dashboard rejects the request with HTTP 403 (`host not allowed`).
- In addition, `_origin_ok()` validates that when an `Origin` header is supplied, its host matches `LOCAL_HOSTS` or the configured tailnet host.

### Remote access via Tailscale and session cookies

- The dashboard server binds strictly to the loopback address (`127.0.0.1:PORT`) and does not listen on public or LAN interfaces.
- Remote access is enabled only via Tailscale through `tailnet.sh on`, which configures `tailscale serve` to proxy incoming HTTPS traffic from `<machine>.<tailnet>.ts.net` to the loopback port.
- Proxy forwarding headers (`X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto`, `Forwarded`, `Tailscale-User-Login`) mark a request as remote. The host is validated against the hostname recorded in `state/tailnet-host`.
- Remote browser sessions require authentication at `/login`. Verifying the token sets an `agx_session` cookie derived from HMAC-SHA256:
  ```python
  SESSION = hmac.new(TOKEN.encode(), b"agx-session-v1", hashlib.sha256).hexdigest()
  ```
- The session cookie includes the attributes `HttpOnly`, `SameSite=Strict`, and `Secure` (when HTTPS is forwarded).
- Remote requests without a valid session cookie or token are redirected to `/login` for `GET` requests, or denied with HTTP 401 for `POST` requests.

### Key storage in config.env

- External model API keys are stored in `config.env` with file permissions restricted to mode 600.
- When the dashboard queries provider status via `workspace.py`'s `state()` function, it checks whether a key is configured using `bool(providers.key_for(prov))` and exposes only a boolean `has_key` flag to the frontend.
- API key strings are never serialized into JSON payloads, returned to the browser, or logged.

### Image URL fetching and SSRF prevention

- When fetching image URLs for vision models in `api.py` (`_fetch` and `_public`), incoming URLs are validated to prevent SSRF against loopback, LAN, and metadata services.
- `_public(host)` resolves the target hostname with `socket.getaddrinfo()` and inspects every resolved IP address using Python's `ipaddress` module:
  - Checks reject loopback (`is_loopback`), private networks (`is_private`), link-local addresses (`is_link_local`), multicast (`is_multicast`), reserved (`is_reserved`), unspecified (`is_unspecified`), and Tailscale CGNAT addresses (`100.64.0.0/10`).
- Automated HTTP redirects are disabled using a custom `_NoRedirect` handler. Instead, `_fetch()` tracks up to 4 redirect hops manually, re-checking `_public()` against the new hostname on each hop before establishing a connection.
- Downloaded payloads are restricted to a maximum size of 8 MB (`MAX_IMG`) and verified against expected image magic bytes (`images._sniff()`).

### OpenCode chat sandbox

- Chat queries using OpenCode Zen free models execute via `opencode run` using OpenCode's built-in `plan` agent (`providers.py`).
- Tool permissions are locked down using `OC_DENY`:
  - Tools `edit`, `webfetch`, `websearch`, `task`, `question`, `external_directory`, `todowrite`, `skill`, and `lsp` are explicitly set to `"deny"`.
  - Shell execution is restricted: `bash` is set to `{"*": "deny", "pwd": "allow"}` because OpenCode Zen requires the tool entry to remain present, but all command execution beyond `pwd` is prohibited.
- Each chat completion executes in a fresh, isolated temporary directory (`tempfile.mkdtemp(prefix="chat-", dir=OC_BOX)`).
- No repository files or parent directories are visible inside this working directory. Only explicitly attached images are written to the folder for the duration of the call and subsequently cleaned up.

### Agent permission allowlists

- **Claude Code:** Headless worker and meeting runs are executed with explicit tool allowlists configured in `permissions.sh`:
  - Worker runs (`claude_worker_tools`): permissions are restricted to project-scoped file access (`Read(/$proj/**)`, `Edit(/$proj/**)`), safe git operations (`git status`, `git diff`, `git add`, `git commit`, `git log`), and the project test command. File deletion (`rm`), git destructive commands (`git push`, `git reset`, `git clean`, `git checkout`), and network tools are prohibited.
  - Planning meetings (`claude_meet_tools`): restricted to read-only tools (`Read(/$proj/**)`, `git log`, `git diff`, `git show`).
- **Antigravity (`agy`):** As documented in `README.md`, `agy` does not provide an allowlist configuration flag and runs with `--dangerously-skip-permissions`. Its boundary enforcement relies entirely on system prompt instructions. Users should run `agy` only on dedicated git branches that can be cleanly discarded if necessary.

### AGX Core Security Architecture (`agx_env/core/`)
- **Unified Security & Redaction (`agx_env/core/security.py`)**: Scrubs Anthropic/OpenAI/NVIDIA/Groq/HF/GitHub/AWS/Slack/Bot keys, JWTs, URL userinfo credentials, private keys, active secret env vars, OTPs, and Luhn payment numbers while preserving numeric token metrics (`input_tokens`, `output_tokens`, `max_tokens`). Guards regex compilation against nested-quantifier ReDoS and enforces a layered `ToolInspectorPipeline` (`AlwaysAllow`, `AskBefore`, `NeverAllow`) including PowerShell encoded/IEX and process-substitution blocks.
- **Unified Network & Browser SSRF Boundary (`agx_env/core/net.py`, `browser.py`, `api.py`)**: Rejects `file://`, `javascript:`, `data:`, `chrome://`, `@` userinfo confusion, disguised decimal/hex/octal IPv4 notations, NAT64/6to4 embedded IPs, loopback, LAN, metadata IPs, and CGNAT (`100.64.0.0/10`), and disables automatic HTTP redirects (`NoRedirectHandler`).
- **MCP & Dashboard Protection (`mcpclient.py`, `dashboard.py`)**: Prevents mutating MCP tool names (`delete*`, `write*`, `exec*`, `run*`, etc.) from trusting unverified `readOnlyHint` annotations, quarantines/redacts external MCP output via `wrap_untrusted()`, rejects `@` Host/Origin spoofing, and rate-limits `/login` attempts per IP.

## Reporting a vulnerability

If you discover a security vulnerability in AGX, do not disclose it in a public issue or forum.

Write to us privately on GitHub: [report a vulnerability](https://github.com/nithin2719-commits/AGX/security/advisories/new). Only the maintainer sees it. (By hand: the repository's **Security** tab, then **Report a vulnerability**.)

Include a description of the vulnerability, step-by-step reproduction instructions, and an assessment of the security impact.
