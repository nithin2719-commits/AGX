# AGX 4.0 Workflows & Multi-Agent Automation

AGX 4.0 executes natural-language plans, saved workflows, and event-driven routines through a unified DAG runtime backed by `supervisor.py`, `workflows.py`, `agx_env/intelligence/dag.py`, `agx_env/intelligence/workforce.py`, and `agx_env/automation/job_runner.py`.

## DAG Execution & Pre-Flight Validation
Before any step launches (`supervisor.execute_plan`, `workflows.run_workflow`), `agx_env/intelligence/dag.py` (`validate_dag`) performs topological Kahn verification to reject:
- Cyclic dependencies (`a -> b -> a`)
- Self-dependencies (`a -> a`)
- Missing `depends_on` references
- Duplicate step IDs
- Empty prompts or out-of-bounds timeouts

## Evidence-Based Verification
`verify_output()` / `verify_evidence()` prevents downstream workflow stages from consuming empty, failed, or unverified claims, surfacing structured error reasons and triggering retries or human approval checkpoints when configured.

## Workforce Contracts, Caps & Ownership
- `AgentContract`: Explicitly defines allowed tools, read/write/exec permissions, token ceiling, timeout, and hop limits (`MAX_HANDOFF_HOPS = 4`).
- `AgentCallLedger`: Persists daily per-agent invocation counts inside `$AGX_STATE_DIR/agent_call_ledger.json` and enforces team concurrency ceilings.
- `sanitize_handoff_messages()`: Scrubs secrets and strips orphaned `tool_calls` before handing context between specialist agents.
- `WorkspaceLockRegistry`: Tracks file-level write ownership across parallel workers so agents cannot silently clobber each other's changes.

## Idempotent Scheduled Jobs & Promise Honesty
- `routines.py` and `watchers.py` use cross-platform `FileLock` (`fcntl.flock` / `msvcrt.locking`) plus `IdempotentJobRunner` receipts so restarted daemons do not re-execute completed runs for the same idempotency key.
- `detect_unbacked_promise()` flags assistant responses claiming background monitoring unless an actual tracked job ID exists.
- `proactive.scan()` parses routine and watcher markdown run reports cleanly to report genuine failures and updates.
