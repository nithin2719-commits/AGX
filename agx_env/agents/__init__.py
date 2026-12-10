"""AGX 4.0 Layer 4 Agent Environment — coding checkpoints, spills, and project intelligence."""

from agx_env.agents.coding import (
    CodingCheckpointManager,
    discover_project_intelligence,
    read_spill_slice,
    spill_large_output,
)

__all__ = [
    "CodingCheckpointManager",
    "discover_project_intelligence",
    "read_spill_slice",
    "spill_large_output",
]
