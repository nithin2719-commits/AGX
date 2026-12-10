# AGX 4.0 Architecture Audit Baseline

**Target Repository / Sandbox:** `/home/nithin/agx-4.0-sandbox` (`development/agx-4.0` branched from `main` `1f3121c`)  
**Audit Date:** 2026-12-10  
**Scope:** Full static AST import inspection, line-count survey (`wc -l`), endpoint/interface inventory, global state/storage audit, and modularization roadmap from current AGX 3.1.1 baseline to the 7-layer AGX 4.0 architecture.

---

## 1. Baseline Repository Metrics

- **Python Root Modules:** 37 `.py` files (`29,920` lines across root modules; `38,266` lines total including `scripts/*.py` and `tests/*.py`).
- **Entrypoints & UI Assets:** `agx` bash launcher (`103` LoC), `web/index.html` (`820`), `web/app.js` (`5,368`), `web/app.css` (`2,235`), `web/login.html` (`41`), `wa/bridge.js` (`355`), `graph/memory.py` (`134`), `scripts/agx_hud_win.py` (`125`), plus 20 root `.sh` automation scripts.
- **Automated Test Suite Baseline (`AGX_STATE_DIR` isolated sandbox run):** `547` tests (`33.393s` unittest wall time, `OK`, `skipped=4` optional hardware/model checks), `import agx` `114.3ms`, `agx.py --version` `140.4ms`.
- **Tarjan Strongly Connected Components (verified by AST import scan):**
  - Top-level imports only: `0` cycles (hidden by widespread deferred function-local imports).
  - Top-level + deferred imports: **2 SCCs**:
    1. `['browser', 'hud', 'providers']`
    2. **15-module cyclic cluster**: `['agent', 'api', 'crews', 'knowledge', 'proactive', 'routines', 'supervisor', 'tgbot', 'trends', 'voice', 'wabot', 'watchers', 'workflows', 'workspace', 'workspaces_os']`
- **Highest Coupling Nodes:**
  - Highest inbound fan-in: `providers` (22 callers), `agent` (13), `security` (12), `hud` (8), `routines` (8).
  - Highest outbound fan-out: `agx.py` (24 deferred), `workspace.py` (2 top + 19 deferred), `agent.py` (1 top + 15 deferred), `dashboard.py` (12 deferred), `workspaces_os.py` (10 top).

---

## 2. Subsystem Inventory (Verified Baseline)

### Layer Candidates: Entry, UI & Gateways
- **`agx` (103 LoC)** & **`agx.py` (3,421 LoC)**: CLI argument parser, interactive REPL, local vs remote transport (`Local`/`Remote`), kitty graphics helpers, voice/supervisor/workflow/project commands (`VERSION = "3.1.1"`). *Known bug:* `agx.py:3209,3211` references undefined `HERE` (`NameError`) in `agx hud --gui`.
- **`agxui.py` (952 LoC)** & **`agxtui.py` (1,119 LoC)**: Cleanly isolated Rich + `prompt_toolkit` UI (`Logo`, `Shimmer`, `MD`, `StreamView`, `TUI`, `ChatView`). `agxui` has 0 local imports; `agxtui` imports only `agxui`.
- **`dashboard.py` (1,342 LoC)**: Loopback HTTP server (`ThreadingTCPServer` on `127.0.0.1:8765`), auth token/Tailscale cookie gate (`_gate`), SSE stream (`/api/os/stream`), NDJSON proxies (`/stream`, `/api/voice/stream`), static SPA delivery, crew bash/Neo4j bridge (`projects.conf`, `do_action`), and uncoordinated daemon thread launcher.
- **`workspace.py` (2,431 LoC)**: God-facade exporting `ACTIONS` (70 handlers), interactive ask queue (`ASKS`), chat/compare/voice streaming orchestration, OS desktop control (`wpctl`, `brightnessctl`, `sensors`, `playerctl`, `nmcli`, HyDE wallpaper), cache cleaning (`space_state`), and weather. Mutually cyclic with `agent`, `tgbot`, and `wabot`.
- **`api.py` (357 LoC)**: OpenAI `/v1` adapter (`/v1/models`, `/v1/chat/completions`, `/v1/images/generations`, `/v1/images/edits`, `/v1/health`) plus shared private SSRF `_fetch`/`_public`. Mutually cyclic with `agent`.
- **`web/` (`app.js` 5,368 LoC, `index.html` 820 LoC, `app.css` 2,235 LoC, `login.html` 41 LoC)**: Zero-build SPA across 13 views, 3D canvas intro, WebAudio VAD/capture, SSE Command Center `#/os`. Has external CDN refs (`cdn.jsdelivr.net`, `fonts.googleapis.com`) and polling loops alongside SSE.
- **`rc.py` (337 LoC)**, **`tgbot.py` (903 LoC)**, **`tgformat.py` (218 LoC)**, **`wabot.py` (1,594 LoC)**, **`wa/bridge.js` (355 LoC)**: Remote terminal hub (`rc.py`, 0 local imports) and Telegram/WhatsApp gateways sharing duplicate `ASK_EVERY_TIME`/`Chat` abstractions; `wabot.py` also hosts `desktop_screenshot()` called by `agent.py` and `workspace.py`.

### Layer Candidates: Intelligence & Agents
- **`agent.py` (2,428 LoC)**: Tool registry (`TOOLS`, 24 tools), ReAct loop (`run()`), rolling context compaction, skill loader (`skills/` + `~/.agx/skills`), project storage (`state/projects/`), undo backups, `bwrap` sandbox (`_bwrap`, `run_code`). Reaches upward into `workspace`, `wabot`, `workspaces_os`, `api`, `crews`. Dual-writes `memory.md` and `memory_os.db`, yet `forget()`/`system_prompt()` still read flat `memory.md`.
- **`agentsys.py` (628 LoC)**: 12 specialist `TEMPLATES`, custom agents, agent state/perf tracking, conflict detection, JSONL inter-agent messages/findings.
- **`supervisor.py` (698 LoC)**: Adaptive DAG planner (`analyze_request`, `identify_gaps`, `build_plan`, `verify_output`, `_adapt_plan`, `execute_plan`), file checkpoints (`state/supervisor/`), `recover_interrupted_runs`.
- **`workflows.py` (476 LoC)**: 4 DAG templates, NL workflow planning, DAG validation (`inspect_dag`), approval/revert, coupled directly to `routines`.
- **`crews.py` (350 LoC)**: Multi-role crew presets (`run_crew`, `run_collaborative_crew`, `run_goal`, `run_graph`), mutually cyclic with `agent`.
- **`workspaces_os.py` (539 LoC)**: Backend for OS Workspaces A–E (dev, research, cyber, system, personal). *Known bug:* line 41 calls nonexistent `agent.proj_by_name`.
- **Crew v1 legacy (`planner.py` 188, `router.py` 249, `roles.py` 145, `mcp.py` 79, `graph/memory.py` 134, `*.sh`)**: Parallel project/planning system tied to bash scripts, CLI proxy `8317`, `projects.conf`, and Neo4j.

### Layer Candidates: Runtime, Memory, Core & Platform Automation
- **`providers.py` (2,198 LoC)**: 14-provider router, EMA latency/cost telemetry, model/provider cooldowns, OpenCode Zen adapter, VRAM governor (`ensure_vram_headroom`, `gpu_stats` via `nvidia-smi`), offline policy (`AGX_OFFLINE`). Forms SCC via deferred import of `hud.CircuitBreaker`; ignores `AGX_STATE_DIR` env override (`STATE` hardcoded to `<BASE>/state`).
- **`images.py` (488 LoC)**: 11 image engines, remix, gallery + JSON sidecars. Clean leaf depending only on `providers`.
- **`voice.py` (2,702 LoC)**: 11-state persisted `VoiceSessionManager`, Pipecat-style frames (`VoicePipeline`), Faster-Whisper CUDA STT, Kokoro CPU ONNX TTS, `StreamingSpeaker`, OpenWakeWord, Piper/Wyoming/Edge/Groq adapters, plus inline Linux recording/playback (`pw-record`, `arecord`, `mpv`, `ffplay`, `paplay`, `aplay`).
- **`memory_os.py` (754 LoC)** & **`knowledge.py` (393 LoC)**: Scoped SQLite `WAL` + `FTS5` memory (`6` scopes, conflict resolution, integrity check/backup/restore; dead `import projects` at line 475) and chunked SQLite/Chroma local RAG (`knowledge.py`).
- **`fileanalyze.py` (389 LoC)**, **`repomap.py` (223 LoC)**, **`checks.py` (172 LoC)**: Clean 0-local-import analysis/indexing/validation modules.
- **`trends.py` (206 LoC)** & **`localsearch.py` (132 LoC)**: RSS/HN/GitHub/arXiv radar (`api._fetch` coupling) and Docker SearXNG setup.
- **`security.py` (345 LoC)**: Policy gate, redaction, injection wrapping, audit JSONL log, cancellation registry, OS event bus (`emit_os_event`).
- **`hud.py` (401 LoC)** + **`scripts/agx_hud_win.py` (125 LoC)**: Combines `CircuitBreaker`, Hyprland UNIX socket IPC, Linux `/proc`/`/sys` metrics, and floating tkinter HUD.
- **`browser.py` (1,360 LoC)** & **`mcpclient.py` (527 LoC)**: Chromium CDP + Chrome MV3 extension worker, and stdio MCP JSON-RPC client (`~/.agx/mcp.json`).
- **`routines.py` (414 LoC)**, **`watchers.py` (337 LoC)**, **`proactive.py` (187 LoC)**: `routines` and `watchers` duplicate ~60% locking/reporting scaffolding (`fcntl`); `proactive.scan()` (`121-141`) calls `.get()` on `list[str]` report paths, silently catching `AttributeError`.

---

## 3. Structural Debt & Cross-Cutting Duplications

1. **Fragmented State/Config Resolution**: `security`, `memory_os`, `supervisor`, `workflows`, `agentsys`, `proactive`, `workspaces_os` honor `AGX_STATE_DIR`, while `providers.STATE` and `workspace`/`agx` resolve `<BASE>/state` or `~` independently. Five separate writers mutate `config.env`.
2. **Duplicate Infrastructure Primitives**: `api.py` and `browser.py` duplicate SSRF `_public()` checks; `routines.py` and `watchers.py` duplicate `running`/`fcntl` locking/reporting; `tgbot.py` and `wabot.py` duplicate conversation queues and approval rules; `memory.md` vs `memory_os.db` vs Neo4j split user memory.
3. **Global Lifecycle Coupling**: Background threads start ad-hoc inside `dashboard.py` or on import (`rc.py`), without unified start/stop orchestration, DI, or platform adapters.
4. **OS Assumptions Mixed into Domain Logic**: POSIX-only calls (`fcntl`, `pwd`, `os.uname`, `os.getloadavg`, `os.statvfs`, `os.killpg`, `libc.so.6 prctl`, `bwrap`, `hyprctl`, `pw-record`) sit directly inside `agent.py`, `voice.py`, `browser.py`, `workspace.py`, `dashboard.py`, `hud.py`, `routines.py`, `watchers.py`, `tgbot.py`, and `wabot.py`.

---

## 4. Target 7-Layer Architecture & Incremental Migration Strategy

AGX 4.0 restructures these capabilities under strict downward dependency rules (`interfaces -> {agents, automation} -> intelligence -> runtime -> platforms -> core`), maintaining top-level compatibility shims in root `.py` modules so every existing CLI, HTTP route, test, and import continues working throughout incremental extraction:

1. **Layer 1 — `agx_core` / `core/`**: Unified `paths.py`, `config.py`, `lifecycle.py` (owner + shutdown + task supervision), `resilience.py` (`CircuitBreaker`, bounded retry/backoff, normalized errors), `net.py` (SSRF-safe fetch), `events.py` (event bus + cross-process cancel + trace IDs), `security.py`, `locks.py`, `logging.py`.
2. **Layer 2 — `platforms/`**: Explicit ABC ports + implementations for `arch`, `debian`, `ubuntu`, `linux_common`, `windows` (process/job-object control, NTFS ACLs, Win32 hardware/desktop telemetry, UI Automation, audio, clipboard, toast notifications, service/task lifecycle, sandbox backends).
3. **Layer 3 — `runtime/`**: Modular LLM provider registry/router/streaming/VRAM governor, image engines, decoupled voice pipeline + Whisper/Kokoro/WakeWord engines using `platforms` audio & GPU adapters.
4. **Layer 4 — `intelligence/`**: Scoped SQLite `memory_os` (absorbing `memory.md`), `knowledge` RAG (no upward `agent` import), `repomap`, `fileanalyze`, `checks`, `trends`, project intelligence indexers, and workspace analyzers.
5. **Layer 5 — `agents/`**: Supervisor DAG validator & executor, specialist agent contracts & shared conflict-free workspace ledger, modular coding loop & tool plugins, workflows engine, crews.
6. **Layer 6 — `automation/`**: Unified `job_runner` backing `routines` & `watchers`, `proactive` monitors, `rc` hub, browser controller, MCP manager with central policy enforcement.
7. **Layer 7 — `interfaces/`**: Decomposed HTTP/SSE/NDJSON server + OpenAI `/v1` API + action handlers, modular Web SPA (offline-safe Mermaid), CLI command groups, TUI widgets, desktop HUD/tray/orb (Linux + Windows), and Telegram/WhatsApp gateways.

---

## 5. Unverified / Deferred Inspection Items at Baseline

- Detailed CSS selectors inside `web/app.css`, Chrome extension scripts in `extension/*`, individual `skills/*/SKILL.md` prompts, and auxiliary shell utilities (`tailnet.sh`, `set-key.sh`, `permissions.sh`, `migrate-to-agx.sh`, `systemd/*.service`) remain queued for targeted inspection during Milestone 2–8 implementation.
