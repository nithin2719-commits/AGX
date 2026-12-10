# AGX 4.0 — External Repository Selective Integration Plan

**Basis:** Verified audit of all 15 designated external repositories (`external-repository-research.md`, `external-repository-compatibility.md`, `agx-openultron-integration-audit.md`) plus primary reference `blogminhquy/javis-os` (`agx-reference-repository-audit.md`).  
**Constraint:** Preserve AGX's MIT license, Python 3.10+ stdlib-first core, and zero-competing-singleton architecture (`providers.py`, `security.py`, `memory_os.py`, `supervisor.py`, `VoiceSessionManager`, `mcpclient.py`). Every adopted idea is cleanly **REIMPLEMENTED** or **ADAPTED** natively inside AGX modules with explicit unit/integration/security tests.

---

## 1. Prioritized Integration Backlog (Milestones 2–9)

| Priority | Capability to Integrate | Primary Concept Source(s) | Classification | Target AGX 4.0 Layer / File | Verification Target (`tests/`) |
|---|---|---|---|---|---|
| **P0** | **Token-safe attribute redaction** (`*_tokens` usage keys preserved; expand secrets/OTP/Luhn regex) | `promptfoo` (`sanitizeAttributes.ts`), `OpenUltron` (`ultron_safety.py`) | `REIMPLEMENT` | `core/security.py` / `security.py` | `tests/security/` unit tests proving `max_tokens`/`input_tokens` stay intact while API keys/OTP/cards redact |
| **P0** | **Cross-drive `safe_path` & `normcase` containment** + **disguised/embedded IPv4 SSRF** + **`file://`/scheme block** | `promptfoo` (`isPathWithinDir.ts`), `OpenUltron` (`ssrf.py`), `browser-use` (`domains.py`) | `REIMPLEMENT` | `core/security.py`, `core/net.py`, `browser.py` | Cross-drive `C:`/`D:` test, decimal/hex/octal IPv4 & `64:ff9b::` NAT64 tests, `file://` block test |
| **P0** | **Cross-platform Process-Tree & Win32 Job Object** (`CREATE_NO_WINDOW`, `taskkill /F /T`, `CreateJobObjectW` silent breakaway, non-POSIX `msvcrt` lock) | `OpenHands` (`dev-process-utils.mjs`), `OpenUltron` (`core/utils.py`, `memory/store.py`), `javis-os` (`winproc.py`) | `REIMPLEMENT` | `platforms/{process,locks,windows}.py`, `agent.py`, `browser.py`, `mcpclient.py` | Cross-platform & Win32 mocked process-group cleanup + orphan prevention tests |
| **P0** | **Windows Native System / Audio / CUDA DLL Adapters** (`GlobalMemoryStatusEx`, `disk_usage`, `sounddevice` + `winsound` + `SAPI`, `add_dll_directory` `bin/*.dll`, `NamedTemporaryFile(delete=False)`) | `OpenUltron` (`core/config.py`, `speech/voice_io.py`, `speech/faster_whisper.py`) | `REIMPLEMENT` | `platforms/{system,audio,gpu,desktop}.py`, `voice.py` | Platform adapter & fallback tests across mocked Win32 + real Linux hosts |
| **P1** | **Layered Tool Inspection & Per-Tool Policy** (`AlwaysAllow`/`AskBefore`/`NeverAllow`, egress URL/SSH sniff, expanded PowerShell/exfil dangerous patterns) | `goose` (`tool_inspection.rs`, `egress_inspector.rs`, `patterns.rs`) | `ADAPT` / `REIMPLEMENT` | `core/security.py`, `agent.py` | Policy & blocked command regression tests |
| **P1** | **MCP Supply-Chain & Health Hardening** (OSV `MAL-*` preflight check, verified read-only tool health vs connectivity-only, JSON schema `$ref`/`const` normalization, `wrap_untrusted` on MCP outputs) | `goose` (`malware_check.rs`, `tool_schema_normalize.rs`), `OpenHands` (`probe-mcp-server-health.ts`) | `REIMPLEMENT` | `mcpclient.py` | MCP malware refusal, schema collapse, and injection-wrap tests |
| **P1** | **Large Tool Result Spill-to-Tempfile** (prevent silent loss of middle output beyond 20–30k chars) | `goose` (`large_response_handler.rs`), `javis-os` (`tool_result_shaper.py`) | `REIMPLEMENT` | `agent.py`, `mcpclient.py` | Verify oversized outputs write temp artifact & return inspectable handle |
| **P1** | **Provider Limit Learning + Context-Window Auto-Fallback** (`LimitFact` shrink vs wait vs wait_long, context overflow tier escalation) | `javis-os` (`limit_learner.py`), `litellm` (`router.py`) | `REIMPLEMENT` | `runtime/llm/` (`providers.py`) | Simulated Groq/Anthropic/Gemini rate & context error tests |
| **P1** | **Durable Supervisor Checkpoints, Replay Guard & Idempotency Receipts** (`replayed=True` telemetry isolation, disk idempotency keys, cross-process cancel) | `langgraph` (`SqliteSaver`), `pydantic-ai` (`_durable_replay.py`), `PersonalJarvis` (`control_store.py`) | `REIMPLEMENT` | `agents/supervisor.py`, `workflows.py` | Restart/resume idempotency & cross-process cancellation tests |
| **P1** | **Voice Turn Endpointing, Min-Word Barge-in, Word-Overlap Echo Filter & Instant Command Fast-Path** | `livekit/agents` (`turn.py`), `OpenUltron` (`UltronPage.tsx`, `ultron_brain.py`), `Kalliope` (signal->intent concept) | `REIMPLEMENT` | `voice.py`, `web/app.js` | Unit tests for endpointing delay, short backchannel non-interrupt, echo filter, fast-path |
| **P1** | **Windows Native Desktop Assistant (Tray + Neural Orb + UIA Controls)** + **Web Neural Sphere Canvas** | `OpenUltron` (`ultron_desktop.py`, `desktop_control.py`, `neuralSphere.ts`) | `ADAPT` / `REIMPLEMENT` | `platforms/windows/desktop.py`, `scripts/agx_hud_win.py`, `web/app.js` | Mocked UIA click/type/password-refusal tests + HUD snapshot/SSE sync tests |
| **P2** | **Hierarchical Trace Spans + Deterministic Coding-Agent Red-Team Canary Suite** + **Safe AST Eval** | `langfuse` MIT (`observations.ts`, `ordering.ts`, `lib.rs`), `promptfoo` (`codingAgent/verifiers.ts`), `OpenUltron` (`safe_eval_expr`) | `REIMPLEMENT` | `core/telemetry.py`, `workflows.py`, `tests/security/` | Red-team canary suite (`procfs`, traversal, obfuscated SSRF, ReDoS guard) |
| **P2** | **Browser AXTree Snapshot + Domain Allow/Deny Rules** + **RAG Markdown Breadcrumb Chunking / RRF / Quarantine** | `browser-use` (`ax.py`, `domains.py`), `OpenUltron` (`browser_axtree.py`, `dense.py`, `hybrid.py`, `context.py`) | `REIMPLEMENT` | `browser.py`, `knowledge.py`, `memory_os.py` | Browser AXTree/domain-rule tests, RAG dedupe/RRF tests, untrusted memory quarantine tests |

---

## 2. Explicit Rejection Boundary

The following remain strictly **OUT OF SCOPE** (`REJECT`) to preserve AGX 4.0's MIT license, stdlib-first architecture, single-host simplicity, and Python 3.10+ compatibility:
- All **AGPL-3.0** (`OpenViking`) and **GPL-3.0** (`Kalliope`) source code.
- All **Commercial / Proprietary** modules & model weights (`langfuse/ee/*`, `litellm/enterprise/*`, LiveKit proprietary `MODEL_LICENSE` weights).
- External heavy frameworks & runtimes: `langchain-core`, `langgraph`, `pydantic-ai`, `openai`, `litellm`, `mem0ai`, `qdrant-client`, `datasets`, `posthog`, `fastapi`/`uvicorn`, `openjarvis_rust` PyO3 / Rust toolchains, Node 24/React/Vite/Tauri/Electron UIs, and Dockerized multi-DB stacks (Postgres/ClickHouse/Redis/MinIO).
- Any duplicate manager classes (`OmniRouteEngine`, `ultron_safety.db`, `GuardrailsEngine`, `LocalFactStore`, `ApprovalStore`).
