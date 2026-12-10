# AGX 4.0 — Agent Workforce, DAG Supervisor & Collaboration Design

**Reference Inputs:** `javis-os` (`agent_budget`, `agent_ledger`, `background_status`, `tasks`), `openai-agents-python` (`handoff_filters`), `langgraph` (`SqliteSaver` / interrupts), `pydantic-ai` (`_durable_replay`), `PersonalJarvis` (`control_store`)  
**Integration Modules:** `agx_env/agents/*`, `agentsys.py`, `supervisor.py`, `workflows.py`, `crews.py`, `workspace.py`

---

## 1. Unified Request Execution Pipeline

Every user turn (CLI, TUI, Web, Voice, API, Routine) passes through a single deterministic contract:
`Input -> Intent/Fast-Path Detection -> Central Security & Permission Check -> Capability/Agent Selection -> Bounded Execution -> Evidence Validation -> Final Response (+ Honesty Check)`

- Trivial single-step queries execute directly without DAG decomposition overhead.
- Complex multi-step queries build an explicit DAG verified before execution.

---

## 2. Specialist Workforce Contracts & Governance

Each of AGX's 12 specialist templates (`research`, `coding`, `debugging`, `code_review`, `linux_admin` + `windows_admin`, `cyber_learning`, `ctf_analysis`, `forensics`, `osint`, `documentation`, `data_analysis`, `project_management`) operates under an immutable `AgentContract`:
- **Declared Role & Instructions**: concise task-scoped prompt + project summary.
- **Explicit Tool Permissions**: strict `allowed_tools` subset (`allow_write`, `allow_exec`), enforced by central `security.check_tool_policy()` (`READ_ONLY_TOOLS` vs `SENSITIVE_TOOLS`), capped by `min(agent_perm, run_mode)`.
- **Budgets & Deadlines** *(from Javis OS `agent_budget.py` & `agent_ledger.py`)*:
  - Per-agent `max_steps`, `max_tokens`, `timeout_s`, and `daily_call_cap` recorded in thread/WAL-safe `AgentCallLedger` (`state/agent_ledger.db` or inside `memory_os.db`? Keep JSON/SQLite cleanly inside `supervisor`/`agentsys` state without adding extra DB bloat!).
  - Team-wide concurrency ceiling (`TeamCeiling`) & max recursive handoff hops (`MAX_HANDOFF_HOPS = 4`, blocking unbounded agent-to-agent loops!).

---

## 3. Multi-Agent Handoffs & Filtered Context

- **`agentsys.handoff()`** *(from OpenAI Agents SDK `handoff_filters.py`)*: Supports sanitized context transfer (`keep_last_n`, `drop_raw_tool_outputs=True`) plus explicit handoff reason, target role, and verification criteria so intermediate tool dumps do not poison downstream specialist context windows.
- **Shared Conflict-Free Workspace Ledger (`WorkspaceLockRegistry`)**:
  - Whenever parallel DAG steps modify repository files, each coding agent registers intended/modified paths in `run_workspace_claims`.
  - Conflicting concurrent writes to the same file across parallel steps are serialized or flagged cleanly (`ConflictDetected`), and every modification captures pre-edit restore snapshots (`state/undo/` + shadow checkpointing) so user uncommitted edits are never silently overwritten.

---

## 4. Hardened Supervisor DAG Planner & Evidence Gate

Upgrades to `supervisor.py`:
1. **Strict Pre-Flight DAG Validator**:
   - Rejects empty graphs, duplicate step IDs, unknown `depends_on` targets, **cycles** (Kahn/DFS topological validation BEFORE any step starts!), missing required inputs, and impossible resource budgets.
2. **Evidence-Based Completion Contract (`verify_output`)**:
   - Steps producing edits/tests/commands must attach machine-verified `evidence` (`files_modified`, `tests_executed`, `commands_run`, `sources_retrieved`, `exit_codes`).
   - Empty claims (`"done"` / `"fixed"` with no diff, command exit `!= 0`, or zero sources on research steps) fail verification automatically and trigger bounded retry/replan (`MAX_ADAPT_ROUNDS = 2`) or user escalation.
3. **Durable Replay, Cross-Process Cancel & Idempotency**:
   - Cross-process cancel checks disk checkpoint `status == "cancelled"` alongside `security.is_cancelled(run_id)` **before, during, and after** every step so CLI `agx cancel <id>` reliably halts runs hosted in `dashboard.py`.
   - Replayed steps on `resume_run()` propagate `replayed=True` *(PydanticAI pattern)* and idempotency keys (`PersonalJarvis control_store` pattern) so completed non-idempotent side effects are never re-executed or double-counted in telemetry/budgets.
4. **Honesty Guard *(Javis OS `background_status.py`)*:**
   - Scans assistant text responses (excluding fenced code) for unbacked promises (`"I'll run in the background and report back"`) when no background task/routine/workflow was actually created, appending an explicit correction notice instead of silent failure.
