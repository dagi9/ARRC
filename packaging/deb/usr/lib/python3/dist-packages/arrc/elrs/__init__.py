"""ELRS — Execution Ledger & Replay System (NG5 Prompt 2).

ELRS provides ARRC with durable execution history, traceability, state
reconstruction, checkpoints and controlled replay.

Architectural boundaries:
- No second Orchestrator — Orchestrator remains the central execution authority
- No second event bus — reuses EventRecorder/ObservabilityEvent (SQLite)
- No second database — reuses existing SQLite (additive migrations v22+)
- No second recovery engine — reuses RecoveryManager and CheckpointManager
- No second MCP server — extends existing ModularMCP with read-only tools
- Orchestrator, AgentRuntime, ACTIS, EWIS, CEFS remain authoritative in their domains
- ELRS is the durable execution history, provenance and reconstruction layer
- Strict $0 inference policy: no paid fallback, no direct NVIDIA NIM clients
"""

from __future__ import annotations

__version__ = "1.0.0-ng5-p2"

from arrc.elrs.event_model import (
    ExecutionEvent,
    EventCategory,
    new_execution_event,
)
from arrc.elrs.store import ELRSStore, ELRS_SCHEMA_VERSION
from arrc.elrs.ledger import ExecutionLedger
from arrc.elrs.events import ELREventEmitter
from arrc.elrs.timeline import ExecutionTimeline, ExecutionTimelineService
from arrc.elrs.provenance import ProvenanceManager
from arrc.elrs.checkpoint import ExtendedCheckpoint, CheckpointType, ELSCheckpointManager
from arrc.elrs.reconstruction import StateReconstructionEngine, ReconstructionState
from arrc.elrs.replay_safety import ReplaySafetyPolicy, ReplaySafetyValidator, SafetyClassification
from arrc.elrs.replay_engine import ControlledReplayEngine, ReplayMode, ReplayRequest
from arrc.elrs.audit import ExecutionAuditEngine
from arrc.elrs.integration_adapter import ELRSOrchestratorAdapter

__all__ = [
    "__version__",
    "ELRS_SCHEMA_VERSION",
    "ELRSStore",
    "ExecutionLedger",
    "ELREventEmitter",
    "ExecutionTimeline",
    "ExecutionTimelineService",
    "ProvenanceManager",
    "ExtendedCheckpoint",
    "CheckpointType",
    "ELSCheckpointManager",
    "StateReconstructionEngine",
    "ReconstructionState",
    "ReplaySafetyPolicy",
    "ReplaySafetyValidator",
    "SafetyClassification",
    "ControlledReplayEngine",
    "ReplayMode",
    "ReplayRequest",
    "ExecutionAuditEngine",
    "ELRSOrchestratorAdapter",
    "ExecutionEvent",
    "EventCategory",
    "new_execution_event",
]
