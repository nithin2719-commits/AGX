# AGX 4.0 — Reference Architecture Comparison & Target 7-Layer Design

**Baseline System:** AGX 3.1.1 (`/home/nithin/agx-4.0-sandbox`)  
**Primary Architectural Reference:** `blogminhquy/javis-os` (MIT)  
**Secondary & OSS Reference Set:** `OpenUltron` (Apache-2.0), `OpenJarvis`, `PersonalJarvis`, `LangGraph`, `PydanticAI`, `OpenAI Agents SDK`, `LiteLLM`, `Mem0`, `LiveKit Agents`, `browser-use`, `OpenHands`, `Goose`, `Langfuse` (MIT core only), `Promptfoo`, plus clean-room concepts from `Kalliope` (GPL-3.0 -> no code) & MIT Jarvis variants.

---

## 1. Side-by-Side Architecture Comparison (Current AGX vs Reference Patterns)

| Architectural Dimension | AGX 3.1.1 Baseline | Reference Best Practice | AGX 4.0 Design Decision |
|---|---|---|---|
| **Layering & Coupling** | 37 flat root `.py` modules with 2 cyclic SCCs (`['browser','hud','providers']` and 15-module agent/web/bot cluster) | `javis-os`: `routes/*` receive `deps` object & never import `main.py`; `pydantic-ai`/`langgraph` separate graph core from drivers | Enforce **7 strict downward layers** (`core` -> `platforms` -> `runtime` -> `intelligence` -> `agents` -> `automation` -> `interfaces`) with compatibility shims in root `.py` files |
| **Platform Separation** | Zero `sys.platform` checks; inline `fcntl`, `pwd`, `os.killpg`, `bwrap`, `hyprctl`, `pw-record` | `javis-os/server/winproc.py` + `OpenUltron` Win32/UIA/sounddevice adapters + `OpenHands` `taskkill /T /F` | Introduce `platforms/` ABC ports & implementations (`linux_common`, `arch`, `debian`, `ubuntu`, `windows`) loaded by runtime OS detection |
| **Provider Routing & Limits** | `providers.py`: 14 providers, EMA TTFT, VRAM guard, `CircuitBreaker` (with `HALF_OPEN` generator leak bug) | `javis-os/server/limit_learner.py` (`LimitFact` shrink vs wait vs wait_long) + `litellm/router.py` context-window escalation | Fix `HALF_OPEN` release via `finally`, move `CircuitBreaker` to `core/resilience.py`, add `LimitLearner` + context-overflow model escalation |
| **Pipeline & Execution Lifecycle** | Socket-coupled `/stream` (`dashboard.py`) + uncoordinated daemon threads | `javis-os/server/chat_runtime.py` (`ChatJob` + slow-client backlog folding `_xep_hang`) + clean event pipeline | Decouple `ChatJob` execution from HTTP connection lifecycle via `core/lifecycle.py` & buffered subscribers; unify pipeline: `Input -> Intent -> Policy -> Skill/Tool -> Execute -> Evidence Verify -> Respond` |
| **Multi-Agent & Workflows** | `supervisor.py` DAG + `agentsys.py` (12 roles) + `workflows.py` + `crews.py` | `langgraph` atomic checkpoints, `pydantic-ai` `replay_scope`, `openai-agents` `handoff_filters`, `javis-os` `agent_budget`/`agent_ledger` | Add DAG cycle/reference validator, cross-process cancel, per-agent daily budget/ledger, handoff history filters, and shared file-ownership conflict ledger |
| **Background Reliability** | `routines.py` / `watchers.py` (`fcntl`, 2h mtime stale lock), `proactive.py` broken `.get()` bug | `javis-os/server/background_status.py` (`detect_promise` honesty guard), `incident_desk.py`, `PersonalJarvis/control_store.py` | Unify `automation/job_runner.py` with OS lock adapter + PID liveness checks + SQLite idempotency receipts + unbacked-promise detection + working `sentinel`/`proactive` scan |
| **Memory & Knowledge** | `memory_os.py` (SQLite WAL+FTS5) + `knowledge.py` + stale `memory.md` split | `mem0` strict entity/scope filters + `OpenUltron` `chunk_markdown` / RRF / untrusted quarantine | Consolidate around `memory_os.py` (retain migration/fallback from `memory.md`), add markdown chunking, 5-gram dedupe, RRF, untrusted quarantine, export/retention controls |
| **MCP, Browser & Security** | `mcpclient.py` (trusts `readOnlyHint`, raw output), `browser.py` (`off_limits` misses `file://`), `security.redact_obj` (strips `*_tokens`) | `goose` OSV malware check + `ToolInspector` + large-response spill, `OpenHands` verified MCP probe, `promptfoo` token-safe redaction | Centralize `ToolInspector` chain, `min(perm, mode)` matrix, OSV advisory check + verified probe on MCP, output spill-to-tempfile, token-safe redaction, scheme-strict `browser.py` |
| **Voice & Desktop Companion** | `voice.py` (Strong `VoiceSessionManager`, CUDA Whisper, ONNX Kokoro, Linux-only audio CLI); basic `agx_hud_win.py` | `livekit` endpointing + min-word barge-in, `OpenUltron` Win32 orb/tray/UIA/`sounddevice`/`SAPI`, `Jarvis` bilingual `VOICE_MAP` | Keep single `VoiceSessionManager`; add Cross-platform audio (`sounddevice`/`SAPI`/`pw-record`), Win32 CUDA `.dll` loader, smart interruption/echo filter, tray + animated orb HUD |

---

## 2. Clean 7-Layer Target Structure (`agx_env/` + Compatibility Shims)

Using a top-level package `agx_env/` (since root `agx.py` already occupies module name `agx`) preserves 100% backward compatibility with `python3 agx.py`, `python3 dashboard.py`, `import agent`, and all existing 547 unit tests while delivering a clean 7-layer modular codebase:

- **Layer 1 — `agx_env/core/`**: `paths.py`, `config.py`, `errors.py`, `resilience.py`, `events.py`, `locks.py`, `net.py`, `security.py`, `telemetry.py`, `lifecycle.py`, `diagnostics.py`
- **Layer 2 — `agx_env/platforms/`**: `base.py` (ABCs), `detect.py` (`arch`, `debian`, `ubuntu`, `linux`, `windows`), `linux.py`, `windows.py` (`winproc`, Win32 locks/ACL/memory/screen/UIA/process trees), `audio.py`, `gpu.py`, `sandbox.py`
- **Layer 3 — `agx_env/runtime/`**: `llm/` (registry, router, `limit_learner`, streaming, VRAM governor), `voice/` (endpointing, interruption, echo filter, fast intent router, CUDA DLL preload), `images/`
- **Layer 4 — `agx_env/intelligence/`**: `memory.py`, `knowledge.py` (`chunk_markdown`, dedupe, RRF), `project.py` (unified repo/deps/tests/git indexer), `context_layers.py` (L0/L1/L2 progressive disclosure), `observability.py` (Langfuse-inspired trace tree)
- **Layer 5 — `agx_env/agents/`**: `contracts.py` (Typed roles, budgets, tool scopes), `workforce.py` (`CallLedger`, conflict-free workspace ownership map), `supervisor.py` (DAG validator, replay guard, evidence verification, cross-process cancel), `coding.py` (shadow restore checkpoints, large response spill)
- **Layer 6 — `agx_env/automation/`**: `job_runner.py` (scheduler/watcher base + idempotency + promise honesty guard + sentinel incident scan), `workflows.py`, `mcp.py` (OSV malware check, schema normalizer, verified health, `min(perm, mode)`), `browser.py` (`axtree`, canonical domain allow/deny)
- **Layer 7 — `agx_env/interfaces/`**: `http/` (`ChatJob` + `/api/health` truthful readiness), `cli/`, `tui/` (Windows Terminal UTF-8/VT aware), `desktop/` (Cross-platform tray/orb HUD synced via `hud.snapshot()` / SSE), `installers/{arch,debian,ubuntu,windows}/`

Root legacy modules (`security.py`, `memory_os.py`, `providers.py`, `hud.py`, `voice.py`, `supervisor.py`, `mcpclient.py`, `browser.py`, `workspace.py`, `dashboard.py`, `agx.py`) progressively delegate core primitives into `agx_env/*` with zero breakage to existing callers.
