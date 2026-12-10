# AGX 4.0 — External Open-Source Repository Research (All 15 Designated Repositories)

**Inspection Root:** `/home/nithin/agx-4.0-refs/` (`--depth=1` checkouts)  
**Target Baseline:** `/home/nithin/agx-4.0-sandbox` (`AGX 3.1.1` / `development/agx-4.0`, MIT License)  
**Evaluation Date:** 2026-12-10  

---

## 1. Summary Inventory & License Hygiene Matrix

| # | Repository | Primary Language | License (Verified on Disk) | Restrictive / Commercial Zones | Footprint & Core Runtime Deps |
|---|---|---|---|---|---|
| 1 | `codeWithNitish01/OpenUltron` | Python / TS | **Apache-2.0** (`LICENSE`, `NOTICE`; `frontend/src-tauri/Cargo.toml` lists MIT) | Apache-2.0 §4 notice/modification rules; OpenJarvis upstream | `requires-python >=3.11,<3.14`; 22 core pkgs + optional `pystray`/`uiautomation`/`faster-whisper`/`kokoro`/Node+Tauri/Rust |
| 2 | `open-jarvis/OpenJarvis` | Python / Rust | **Apache-2.0** (`LICENSE`) | Apache-2.0 §4; upstream academic codebase (`arXiv:2605.17172`) | Heavy engine/eval extras (`datasets`, `transformers`, optional `openjarvis_rust` PyO3) |
| 3 | `tbckdev/PersonalJarvis` | Python | **Apache-2.0** (`LICENSE`, `NOTICE`) | Apache-2.0 §4 + trademark guidelines (`TRADEMARK.md`) | Locked hash requirements (native crypto wheels, `playwright`, desktop packaging) |
| 4 | `langchain-ai/langgraph` | Python | **MIT** (`LICENSE`) | None | `langgraph` + `langgraph-checkpoint` + `langgraph-checkpoint-sqlite` (`ormsgpack`, `langchain-core`) |
| 5 | `pydantic/pydantic-ai` | Python | **MIT** (`LICENSE`) | None | `pydantic>=2`, `httpx`, `opentelemetry`, `pydantic-graph` |
| 6 | `openai/openai-agents-python` | Python | **MIT** (`LICENSE`) | None | `requires-python >=3.10`; `openai>=3`, `pydantic>=2.12`, `griffe` |
| 7 | `BerriAI/litellm` | Python | **MIT** core / **Commercial** in `litellm/enterprise/` (`LICENSE`) | `litellm/enterprise/` governed by `litellm/enterprise/LICENSE` — **REJECT** | Very large proxy/SDK dep tree (`httpx`, `openai`, `pyyaml`, `tiktoken`, Redis/Prisma proxy extras) |
| 8 | `mem0ai/mem0` | Python / TS | **Apache-2.0** (`LICENSE`) | Apache-2.0 §4 | `requires-python >=3.10`; `qdrant-client`, `pydantic`, `openai` |
| 9 | `volcengine/OpenViking` | Python / Rust | **AGPL-3.0** (`LICENSE`, `LICENSING.md`) | **Copyleft network AGPL-3.0 across server/CLI** — **HARD REJECT CODE** | Heavy C++/Rust CMake + Maturin + vector DB build toolchain |
| 10 | `livekit/agents` | Python | **Apache-2.0** code / **Proprietary `MODEL_LICENSE`** | LiveKit proprietary model weights (`MODEL_LICENSE`) — **REJECT weights** | Workspace plugins (`livekit-rtc`, `onnxruntime`, PyTorch/plugins); audio pipeline framework |
| 11 | `browser-use/browser-use` | Python | **MIT** (`LICENSE`) | None (`CLOUD.md` points to optional hosted service) | `requires-python >=3.11`; raw CDP + AXTree + Pydantic loop |
| 12 | `All-Hands-AI/OpenHands` | TS / Python (`uvx`) | **MIT** (`LICENSE`, `@openhands/agent-canvas`) | Cloud APIs live remotely; multi-container Docker Windows needs WSL2 | Node `>=24`, Electron `45`, React `19`, dynamic `uvx` `openhands-agent-server` |
| 13 | `block/goose` | Rust / TS | **Apache-2.0** (`LICENSE`; `chart-js`/`mermaid`/etc. bundled licenses) | Apache-2.0 §4 | Rust `1.95` (`tokio`, `rmcp`, `candle`, `llama-cpp-2`), Node `>=24` Electron desktop |
| 14 | `langfuse/langfuse` | TS / Rust | **MIT** core / **Proprietary Commercial `ee/LICENSE`** | **`ee/`, `web/src/ee/`, `worker/src/ee/`, `packages/shared/src/server/ee/`** strictly forbidden to copy — **HARD REJECT** | Heavy server stack (Next.js + Postgres + ClickHouse + Redis + MinIO) |
| 15 | `promptfoo/promptfoo` | TypeScript | **MIT** (`LICENSE`); **Apache-2.0** in `src/external/` (`APACHE_LICENSE`) | Commercial enterprise docs apply to cloud product | Node `>=22.22`/`>=24`, `express`, `hono`, `@libsql/client`, `@modelcontextprotocol/sdk` |

---

## 2. Repository-by-Repository Technical Evaluation & Candidate Classifications

### 2.1 `codeWithNitish01/OpenUltron`
*(Detailed standalone audit recorded in [agx-openultron-integration-audit.md](file:///home/nithin/agx-4.0-sandbox/docs/reports/agx-openultron-integration-audit.md).)*  
Key selections: **REIMPLEMENT** Windows native companion patterns (`ultron_desktop.py` mutex/DPI/tray/orb), Win32 UIA & input (`desktop_control.py`, `pc_control.py`, `assistant_tools.py`, `app_tracker.py`), `sounddevice`/`SAPI` Windows audio + `NamedTemporaryFile(delete=False)` STT fix, obfuscated IPv4 SSRF checks (`security/ssrf.py`), `axtree` snapshot (`tools/browser_axtree.py`), `NeuralSphere` + `isEcho`/`stripEcho` (`web/`), `safe_eval_expr` AST eval, `chunk_markdown` + RRF + untrusted recall guard. **REJECT** Tauri/React/Rust PyO3/Node `omniroute`.

### 2.2 `open-jarvis/OpenJarvis`
- **Inspected Modules:** `src/openjarvis/agents/executor.py` (`AgentExecutor`), `agents/hybrid/{archon.py, minions.py, conductor.py}` (`ConductorAgent` static-DAG planner, `_validate_plan`).
- **Comparison vs AGX:** AGX `supervisor.py` already performs adaptive DAG planning, gap checks, replanning, and checkpoints natively without external framework glue; `AgentExecutor` duplicates AGX `agent.py:run()`.
- **Classifications:**
  - Single-tick executor & retry patterns (`executor.py:_should_retry_empty_result`) -> **ALREADY IMPLEMENTED / ADAPT** (empty-reply retry check in `agent.py`).
  - Static DAG JSON plan validator (`conductor.py:_validate_plan`) -> **ALREADY IMPLEMENTED** (`supervisor.py` / `workflows.py:inspect_dag`, will strengthen DAG validation).
  - Heavy `Archon`/`Minions`/`openjarvis_rust` stack -> **REJECT**.

### 2.3 `tbckdev/PersonalJarvis`
- **Inspected Modules:** `jarvis/admin/{client.py, elevator.py, elevator.py:UacElevator/PolkitElevator, ipc.py, executor.py, schema.py, schema_unix.py, transport.py, unix_socket.py}`, `jarvis/agent_chat/{approval_bridge.py, background_work.py, control_store.py, cli_catalog.py}`.
- **Comparison vs AGX:** Very interesting Windows + Unix least-privilege architecture: `AdminClient` communicates over HMAC-signed Windows Named Pipes (`\\.\pipe\...` with SDDL user SID ACL) / private Unix sockets to strictly schema-whitelisted operations (`StartServiceOp`, `StopServiceOp`, `InstallWingetOp`, `AptInstallOp`, `SystemctlOp`) — never executing arbitrary privileged strings! `ControlStore` tracks SQLite idempotency receipts; `background_work.py` catches unbacked background promises.
- **Classifications:**
  - Elevated-helper strict operation whitelist + HMAC IPC design (`jarvis/admin/schema*.py`, `ipc.py`) -> **REIMPLEMENT** (strict typed service-control operations if elevation is ever needed; never expose unconstrained root/UAC shell).
  - SQLite idempotency receipt ledger (`agent_chat/control_store.py`) -> **REIMPLEMENT** (prevent duplicate workflow/routine execution across restarts!).
  - Unbacked background promise detection (`background_work.py`) -> **REIMPLEMENT** (combined with `javis-os/background_status.py`).
  - Monolithic packaging/crypto wheel setup -> **REJECT**.

### 2.4 `langchain-ai/langgraph`
- **Inspected Modules:** `libs/langgraph/langgraph/pregel/main.py` (`Pregel`), `langgraph/types.py`, `libs/checkpoint/langgraph/checkpoint/base/__init__.py` (`BaseCheckpointSaver`, `CheckpointTuple`), `libs/checkpoint-sqlite/langgraph/checkpoint/sqlite/__init__.py` (`SqliteSaver`).
- **Comparison vs AGX:** `SqliteSaver` stores versioned superstep graph checkpoints, pending writes, and interrupt/resume payloads atomically in SQLite, cleanly separating immutable step snapshots from reducer/channel mutations. AGX `supervisor.py` currently saves JSON checkpoint files in `state/supervisor/<id>.json`.
- **Classifications:**
  - Interrupt-before/after human approval gate semantics & durable step-write ledger (`types.py`, `SqliteSaver` model) -> **REIMPLEMENT** (upgrade `supervisor.py` & `workflows.py` with atomic checkpoint write-ahead + step idempotency keys).
  - `langgraph` + `langchain-core` dependency chain -> **REJECT** (unneeded runtime bloat over AGX's lightweight stdlib DAG).

### 2.5 `pydantic/pydantic-ai`
- **Inspected Modules:** `pydantic_ai_slim/pydantic_ai/agent/__init__.py`, `_agent_graph.py`, `tools.py` (`Tool`, `_validate_max_retries`, `_validate_timeout`), `_durable_replay.py` (`replay_scope`, `ReplaySnapshot`).
- **Comparison vs AGX:** Clean per-tool `max_retries` + `timeout` contracts and explicit `_durable_replay.replay_scope()` preventing replayed steps from polluting live telemetry/metrics or re-executing non-idempotent side effects on crash resume.
- **Classifications:**
  - Replay-scope suppression during checkpoint recovery (`_durable_replay.py`) -> **REIMPLEMENT** (ensure `supervisor.resume_run` marks replayed steps `replayed=True` without emitting duplicate metrics/billing).
  - Per-tool timeout & bounded retry specification (`tools.py`) -> **ADAPT** (structured `ToolContract` metadata in `agent.py`/`agentsys.py`).
  - Full PydanticAI runtime -> **REJECT**.

### 2.6 `openai/openai-agents-python`
- **Inspected Modules:** `src/agents/run.py` (`Runner`), `src/agents/guardrail.py` (`InputGuardrail`, `OutputGuardrail`, `GuardrailFunctionOutput`), `src/agents/extensions/{handoff_filters.py, handoff_prompt.py}`, `src/agents/tracing/__init__.py`.
- **Comparison vs AGX:** Strongest clean primitive is **typed pre/post execution guardrails** (`InputGuardrail` / `OutputGuardrail` short-circuiting with `tripwire_triggered`) plus **`handoff_filters.py` (`remove_all_tools`, input filtering)** when delegating context cleanly between specialists so noisy intermediate tool traces don't bloat child agents.
- **Classifications:**
  - Handoff context filters (`remove_all_tools`/sanitized summary) (`handoff_filters.py`) -> **REIMPLEMENT** in `agentsys.handoff()` & `supervisor.py`.
  - Pre-input / post-output tripwire guardrails (`guardrail.py`) -> **REIMPLEMENT** inside `security.py` + `supervisor.py` validation.
  - OpenAI SDK dependency -> **REJECT**.

### 2.7 `BerriAI/litellm`
- **Inspected Modules:** `litellm/router.py` (routing strategies, cooldowns, context-window fallbacks, `Router`), `litellm/cost_calculator.py`, `model_prices_and_context_window.json` (plus `LICENSE` note scoping `litellm/enterprise/`).
- **Comparison vs AGX:** AGX `providers.py` already implements multi-provider streaming, EMA latency, cooldowns (`provider-rest.json`), and `CircuitBreaker` without pulling 3,883 files or `openai`/`httpx`/`tiktoken` bloat. Only **model context-window / capability lookup tables** and explicit **cooldown-before-fallback / context-window-exceeded auto-fallback** strategy improve AGX cleanly.
- **Classifications:**
  - Context-window auto-escalation (fallback to larger-context model on context overflow) & cooldown state cleanly checked in `pick()` -> **REIMPLEMENT** inside `providers.py`.
  - `litellm` library & `litellm/enterprise/` -> **REJECT** (extreme dependency bloat + commercial enterprise license boundary).

### 2.8 `mem0ai/mem0`
- **Inspected Modules:** `mem0/memory/main.py` (`_validate_search_params`, `_strip_identity_keys`, metadata filters), `mem0/configs/prompts.py` (`get_update_memory_messages`, additive extraction `ADD`/`UPDATE`/`DELETE`/`NONE`).
- **Comparison vs AGX:** AGX `memory_os.py` already implements scoped SQLite FTS5 memory, secret scrubbing, and `_conflict_key` key-value superseding in pure stdlib — outperforming `mem0` on zero-dependency portability (`mem0` forces `qdrant-client`, `pydantic`, `openai` and needs an LLM call per add). Still, Mem0's strict **entity-scope key validation** (`_strip_identity_keys`, normalized UTC timestamps, scoped deletion/retention filters) and additive fact-merge taxonomy improve `memory_os.py`.
- **Classifications:**
  - Scoped SQLite FTS5 persistence & conflict resolution (`memory_os.py`) -> **ALREADY IMPLEMENTED**.
  - Strict scope/entity filter validation, export/retention policies & memory update operations -> **REIMPLEMENT** into `memory_os.py`.
  - `mem0ai` package / `qdrant-client` -> **REJECT**.

### 2.9 `volcengine/OpenViking`
- **Inspected Modules:** `LICENSE`, `LICENSING.md` (**AGPL-3.0**), `openviking/core/context.py` (`ContextLevel` L0/L1/L2 tiering), `openviking/retrieve/hierarchical_retriever.py`.
- **License Determination:** **AGPL-3.0** directly conflicts with AGX's MIT license.
- **Classifications:**
  - ALL code / crates / SDKs -> **REJECT (HARD LICENSE BLOCK)**.
  - Concept only (L0 abstract / L1 overview / L2 full content progressive context disclosure for project/file RAG to save tokens) -> **REIMPLEMENT** independently from scratch using AGX's existing `compress_text()` + `memory_os.py` / `repomap.py`.

### 2.10 `livekit/agents`
- **Inspected Modules:** `livekit-agents/livekit/agents/voice/{agent_session.py, turn.py, audio_recognition.py}` (`TurnDetectionMode`, `EndpointingOptions` fixed/dynamic delay, `InterruptionOptions`, `PreemptiveGenerationOptions`), plus `LICENSE` (Apache-2.0) & `MODEL_LICENSE` (proprietary model license).
- **Comparison vs AGX:** LiveKit's `EndpointingOptions` (`min_delay`/`max_delay` dynamic endpointing vs short false-end pauses) and `InterruptionOptions` (`min_words`/`min_duration` threshold before cancelling active agent speech so brief backchannels like `"uh-huh"` or coughs don't falsely trigger barge-in!) directly solve real voice-UX glitches in AGX's `voice.py` / `web/app.js` VAD!
- **Classifications:**
  - Configurable endpointing delay & minimum-speech-duration/word-count barge-in threshold (`turn.py:EndpointingOptions`, `InterruptionOptions`) -> **REIMPLEMENT** in AGX `voice.py`.
  - LiveKit proprietary turn-detector weights (`MODEL_LICENSE`) & WebRTC room server deps -> **REJECT**.

### 2.11 `browser-use/browser-use`
- **Inspected Modules:** `browser_use/browser/browser.py`, `browser_use/ax.py` (compact accessibility tree state + element index actions), `browser_use/domains.py` (`Url`, `canonical_host`, `_dot_segments`, `pattern_matches`, `allowed_domains`/`prohibited_domains`).
- **Comparison vs AGX:** AGX `browser.py` already wraps Playwright CDP + Chrome MV3 extension + SSRF blocking + graded-quiz read-only protection. Adding `domains.py`-grade `canonical_host` + dot-segment path normalization + configurable `allowed_domains`/`prohibited_domains` policy and compact AXTree state formatting (`ax.py` style) strengthens `browser.py` cleanly.
- **Classifications:**
  - CDP Playwright worker & SSRF guard (`browser.py`) -> **ALREADY IMPLEMENTED**.
  - Canonical host / dot-segment normalization & explicit allow/deny domain policy (`domains.py`) -> **REIMPLEMENT** in `core/net.py` / `browser.py`.
  - Compact AXTree accessibility state formatter (`ax.py`) -> **REIMPLEMENT** cleanly alongside OpenUltron's AXTree mode inside `browser.py`.
  - Full `browser-use` agent/cloud harness -> **REJECT**.

### 2.12 `All-Hands-AI/OpenHands` (`OpenHands/OpenHands`)
- **Inspected Modules:** `@openhands/agent-canvas` (`src/api/mcp-health/probe-mcp-server-health.ts`, `scripts/dev-process-utils.mjs`, `src/stores/use-event-store.ts`, `scripts/bind-host.mjs`, `README.windows.md`).
- **Classifications:**
  - Verified vs connectivity-only MCP server health probe (`probe-mcp-server-health.ts`) -> **REIMPLEMENT** (`mcpclient.py`).
  - Cross-platform process-tree teardown (`killWindowsProcessTree` `taskkill /T /F`, `where.exe`) -> **REIMPLEMENT** (`platforms/`).
  - Provisional streaming slot vs durable persisted event state -> **ADAPT** (`workspace.py` / `security.py` events).
  - Loopback DNS-rebinding gate -> **ALREADY IMPLEMENTED** (`dashboard.py`, minor IPv6 `::1` & `@`-userinfo hardening adapted).
  - Node 24/Electron/React frontend -> **REJECT**.

### 2.13 `block/goose` (`aaif-goose/goose`)
- **Inspected Modules:** `crates/oi-kit-agent/src/mcp/{malware_check.rs, tool_schema_normalize.rs}`, `crates/goose/src/{tool_inspection.rs, permission/, agents/large_response_handler.rs, security/egress_inspector.rs, security/patterns.rs, recipe/mod.rs}`.
- **Classifications:**
  - OSV malware check (`MAL-*`) before launching `npx`/`uvx` MCP servers -> **REIMPLEMENT** (`mcpclient.py`).
  - Layered `ToolInspector` pipeline + persistent per-tool `AlwaysAllow`/`NeverAllow`/`AskBefore` + egress extractor (`egress_inspector.rs`) -> **ADAPT / REIMPLEMENT** (`security.py`).
  - Large tool response spill-to-tempfile (`large_response_handler.rs`) -> **REIMPLEMENT** (`agent.py` & `mcpclient.py`).
  - MCP `$ref`/`oneOf` schema normalizer (`tool_schema_normalize.rs`) -> **REIMPLEMENT** (`mcpclient.py`).
  - PowerShell `DownloadString|IEX`, bash `< <(...)`, SSH-key egress patterns (`patterns.rs`) -> **ADAPT** into `agent.py:is_dangerous_command` + `security.py`.
  - Rust workspace / `candle` / Electron UI -> **REJECT**.

### 2.14 `langfuse/langfuse`
- **Inspected Modules:** `LICENSE`, `ee/LICENSE` (**Proprietary Enterprise License**), `packages/shared/src/{domain/observations.ts, domain/scores.ts, server/transcript/ordering.ts, server/transcript/tool-calls.ts}`, `packages/ai-gateway-guardrail-rules/src/lib.rs`.
- **Classifications:**
  - ALL `ee/`, `web/src/ee/`, `worker/src/ee/`, `packages/shared/src/server/ee/` code & ClickHouse/Postgres/Redis/Next.js stack -> **REJECT (HARD LICENSE + INFRA BLOCK)**.
  - Hierarchical Observation/Span & Score schema (`observations.ts`, `scores.ts`, MIT) + cycle-safe `orderObservations` tree builder -> **ADAPT / REIMPLEMENT** into AGX unified observability (`core/telemetry.py` / `hud.py`).
  - Non-backtracking regex validation check before compiling user regexes (`lib.rs`, MIT) -> **REIMPLEMENT** in `security.py` / `watchers.py`.

### 2.15 `promptfoo/promptfoo`
- **Inspected Modules:** `LICENSE`, `src/external/APACHE_LICENSE`, `src/tracing/sanitizeAttributes.ts`, `src/redteam/plugins/codingAgent/verifiers.ts`, `src/util/isPathWithinDir.ts`, `src/providers/mcp/client.ts`.
- **Classifications:**
  - Token-count allowlist inside `sanitizeAttributes.ts` (prevents `security.py:redact_obj` from falsely stripping `input_tokens`, `output_tokens`, `max_tokens`) -> **REIMPLEMENT** (`security.py` immediate fix).
  - Case-normalized `isPathWithinDir` (`normcase` + `commonpath`, fixes Windows `C:` vs `c:` containment checks) -> **REIMPLEMENT** (`security.py:safe_path`).
  - Deterministic coding-agent red-team canary suite (`outside-workspace-written`, `network-egress-observed`, `procfs-credential-accessed`, `automation-poisoned`) -> **REIMPLEMENT** in AGX security test suite (`tests/security/`).
  - MCP progress-reset timeout (`resetTimeoutOnProgress`) & StreamableHTTP/SSE support -> **ADAPT / REIMPLEMENT** (`mcpclient.py`).
  - Optional CI `npx promptfoo` black-box API check -> **REUSE (external CI tool only)**; Apache DeepEval / Node Express server -> **REJECT**.
