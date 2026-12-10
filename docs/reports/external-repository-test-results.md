# AGX 4.0 External Repository Research & Integration Test Results

Covers all **15 initial external repositories** plus the **5 desktop/assistant reference repositories** (`javis-os`, `kalliope`, `Jarvis-Desktop-Voice-Assistant`, `J.A.R.V.I.S`, `JARVIS-on-Messenger`) evaluated inside `/home/nithin/agx-4.0-refs/` with strict license isolation (`AGPL-3.0` OpenViking & `GPL-3.0` Kalliope: **zero code reused**, clean-room concepts only where MIT-safe).

## 1. Integrated Concepts & Verification Results

| Source Repo | Concept Integrated (Clean-Room MIT) | AGX 4.0 Module | Automated Test Coverage |
|---|---|---|---|
| **OpenUltron** | Desktop orb, Win32 UIA guards, Job Object, virtual-mic exclusion, ReDoS/Luhn/SSRF | `agx_env/{core,platforms,interfaces}` | `test_core_foundation.py`, `test_platforms.py`, `test_interfaces_and_voice.py` (All OK) |
| **javis-os** (Primary Ref) | `LimitLearner` adaptive provider limits (`shrink`/`wait`/`wait_long`), orphaned `tool_calls` handoff sanitization, multi-file `CodingCheckpointManager`, large output spills (`spill_large_output`), `detect_unbacked_promise()`, daily `AgentCallLedger` | `agx_env/core/resilience.py`, `agx_env/intelligence/workforce.py`, `agx_env/agents/coding.py`, `agx_env/automation/job_runner.py` | `test_core_foundation.py`, `test_workforce_and_coding.py`, `test_security_agx4.py` (All OK) |
| **langgraph** | Pre-flight cyclic DAG validation & checkpoint replay semantics | `agx_env/intelligence/dag.py`, `supervisor.py`, `workflows.py` | `test_workforce_and_coding.py` (All OK) |
| **pydantic-ai** / **openai-agents-python** | Formal `AgentContract` I/O schema, `MAX_HANDOFF_HOPS = 4` recursion bound, secret-redacted handoffs | `agx_env/intelligence/workforce.py`, `agentsys.py` | `test_workforce_and_coding.py` (All OK) |
| **litellm** | Unified circuit-breaker abort safety + adaptive provider cooldown & failover | `providers.py`, `agx_env/core/resilience.py` | `test_runtime_resilience.py` (All OK) |
| **mem0** | Secret scrubbing before storage, redacted export, stale/superseded retention pruning | `memory_os.py`, `agx_env/core/security.py` | `test_security_agx4.py`, `test_agx2_os.py` (All OK) |
| **OpenViking** *(Concept only — AGPL-3.0 rejected for code)* | Markdown heading chunking, 5-gram near-duplicate collapsing, RRF fusion, L0/L1/L2 progressive disclosure tiers | `agx_env/intelligence/knowledge_utils.py`, `knowledge.py` | `test_security_agx4.py` (All OK) |
| **livekit/agents** | Punctuation/conjunction-aware turn endpointing & min-word echo barge-in guard | `agx_env/interfaces/voice_runtime.py` | `test_interfaces_and_voice.py` (All OK) |
| **browser-use** | Strict scheme allowlisting (`http`/`https`), `@` userinfo rejection, AXTree DOM perception | `agx_env/core/net.py`, `browser.py` | `test_security_agx4.py`, `test_browser.py` (All OK) |
| **OpenHands** / **goose** | Layered `ToolInspectorPipeline`, file ownership `WorkspaceLockRegistry`, large output disk spill | `agx_env/core/security.py`, `agx_env/intelligence/workforce.py`, `agx_env/agents/coding.py` | `test_core_foundation.py`, `test_workforce_and_coding.py` (All OK) |
| **langfuse** / **promptfoo** | Hierarchical `TraceSpan` + deterministic `order_observations()` parent-child tree & adversarial prompt-injection/MCP red-team tests | `agx_env/core/events.py`, `tests/agx4/security/test_security_agx4.py` | `test_core_foundation.py`, `test_security_agx4.py` (All OK) |
| **Jarvis-Desktop-Voice-Assistant** | Bilingual voice preset map (`en`/`hi`/`es`/`fr`) | `agx_env/interfaces/voice_runtime.py` | `test_interfaces_and_voice.py` (All OK) |
| **Kalliope** *(GPL-3.0 conflict)* / **Gaurav J.A.R.V.I.S** / **JARVIS-on-Messenger** | Architectural reference only (intent->permission->validation->execution pipeline). Zero code copied. | Already covered & surpassed by `security.py`, `supervisor.py`, `voice.py` | Audited & documented |

## 2. Rejected Packages / Patterns
- Heavy framework runtime dependencies (`langgraph`, `pydantic-ai`, `litellm`, `mem0`, `livekit-agents`, `openai-agents`, `pywin32`/`pyaudio` hard requirements) rejected to preserve AGX's lightweight stdlib-first footprint and fast cold startup (`import agx: 97.95 ms`).
- **License Exclusions**: `OpenViking` (`AGPL-3.0`), `Kalliope` (`GPL-3.0` vs `setup.py` `MIT` conflict), `langfuse/ee/*`, and `litellm/enterprise/*` strictly excluded from any source copy.
