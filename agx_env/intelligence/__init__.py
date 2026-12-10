"""AGX 4.0 Layer 3 Intelligence Engine — DAG verification, contracts, and workforce ledger."""

from agx_env.intelligence.dag import validate_dag, verify_evidence
from agx_env.intelligence.workforce import (
    DEFAULT_LEDGER,
    MAX_HANDOFF_HOPS,
    WORKSPACE_LOCKS,
    AgentCallLedger,
    AgentContract,
    WorkspaceLockRegistry,
    sanitize_handoff_messages,
)

__all__ = [
    "validate_dag",
    "verify_evidence",
    "MAX_HANDOFF_HOPS",
    "AgentContract",
    "AgentCallLedger",
    "WorkspaceLockRegistry",
    "sanitize_handoff_messages",
    "DEFAULT_LEDGER",
    "WORKSPACE_LOCKS",
]
