# Execution Ledger & Replay System (ELRS) Architecture

**Project:** swarm_gateway (ARRC)
**Milestone:** NG5 — Continuous Engineering Feedback System
**Prompt:** 2 of 2
**Subsystem:** ELRS — Execution Ledger & Replay System

## Purpose

ELRS provides ARRC with durable execution history, traceability, state
reconstruction, checkpoints and controlled replay. It is the durable
execution memory, provenance and reconstruction layer of ARRC.

ELRS answers:
1. What happened during an engineering objective?
2. Which subsystem initiated each operation?
3. Which agent performed each action?
4. What information and project context influenced the action?
5. Which files and artifacts changed?
6. Which verification gates passed or failed?
7. What decisions were made, and why?
8. What was the state of execution at a particular point?
9. Can interrupted work be resumed?
10. Which previous operations can safely be replayed?

## Architectural Boundaries (Strict Non-Goals)

ELRS does NOT:
- Build another Orchestrator — Orchestrator retains execution authority
- Build another MCP server — extends existing ModularMCP with read-only tools
- Build another database — reuses existing SQLite (additive migrations v22-31)
- Replace the existing observability infrastructure — reuses EventRecorder
- Duplicate CEFS — CEFS determines quality outcomes; ELRS preserves history
- Duplicate recovery logic — reuses RecoveryManager and CheckpointManager
- Create a second workflow engine — AWE remains the workflow authority
- Automatically reset repositories or overwrite later code changes
- Replay unknown or unsafe operations automatically
- Store secrets or API keys
- Store unlimited model conversations
- Introduce Docker, Kubernetes, or paid inference
- Automatically commit or push

## Logical Components

| Component | Module | Responsibility |
|-----------|--------|----------------|
| Execution Ledger | `arrc/elrs/ledger.py` | Append-oriented execution event persistence |
| Event Recorder | `arrc/elrs/events.py` | Emits to existing EventRecorder/ObservabilityEvent |
| Execution Timeline | `arrc/elrs/timeline.py` | Chronological and causal reconstruction |
| Checkpoint Manager | `arrc/elrs/checkpoint.py` | Extended checkpoints with integrity validation |
| State Reconstruction | `arrc/elrs/reconstruction.py` | Reconstructs execution state from checkpoints + events |
| Replay Safety | `arrc/elrs/replay_safety.py` | Deterministic safety classification |
| Replay Engine | `arrc/elrs/replay_engine.py` | Controlled replay through existing authorities |
| Provenance Manager | `arrc/elrs/provenance.py` | Traces actions to agents, tools, changes, evidence |
| Audit Engine | `arrc/elrs/audit.py` | Investigation and historical analysis |
| Store | `arrc/elrs/store.py` | SQLite persistence (migrations v22-31) |
| Integration Adapter | `arrc/elrs/integration_adapter.py` | Orchestrator bridging |

## Data Flow

```
Agent action / Subsystem event
        ↓
ExecutionLedger.append() → elrs_execution_events table
        ↓
ELREventEmitter → EventRecorder → observability_events table
        ↓
ExecutionTimelineService → chronological / causal views
        ↓
CheckpointManager → elrs_checkpoints (integrity-validated)
        ↓
StateReconstructionEngine → ReconstructionState (with uncertainty)
        ↓
ReplaySafetyValidator → SafetyAssessment (deterministic)
        ↓
ControlledReplayEngine → routes through Orchestrator/AgentRuntime/ACTIS/EWIS/CEFS
        ↓
New execution branch (original history preserved)
```

## Persistence Schema

ELRS uses additive SQLite migrations v22-31 (right after DB v21, before CEFS v59):

| Version | Table | Purpose |
|---------|-------|---------|
| 22 | `elrs_execution_events` | Full execution event model with causal fields |
| 23 | `elrs_execution_sessions` | Execution session tracking |
| 24 | `elrs_event_relationships` | Parent/causation/correlation links |
| 25 | `elrs_checkpoints` | Extended checkpoints (6 types) |
| 26 | `elrs_checkpoint_artifacts` | Checkpoint artifact references |
| 27 | `elrs_replay_requests` | Replay requests with safety/auth state |
| 28 | `elrs_replay_operations` | Individual replay operation records |
| 29 | `elrs_replay_safety` | Safety assessments per operation |
| 30 | `elrs_provenance` | Provenance relationships |
| 31 | `elrs_execution_branches` | Replay-created execution branches |

## Integration Points

| Target | Mechanism | Direction |
|--------|-----------|-----------|
| `EventRecorder` | `ELREventEmitter` | ELRS → observability |
| `Orchestrator` | `ELRSOrchestratorAdapter` | Advisory (read-only input) |
| `AgentRuntime` | `ControlledReplayEngine` | Replay routing |
| `ACTIS` / ModularMCP | `ControlledReplayEngine` | Tool execution replay |
| `EWIS` | `ControlledReplayEngine` | Workspace/change-set replay |
| `CEFS` | `ControlledReplayEngine` + `ProvenanceManager` | Verification evidence linking |
| `PermissionService` | Tool authorization | Replay authorization |
| `ResourceGovernor` | 7-agent cap | Admission control |
| `ModularMCP` | `register_cefs_modules()`, `register_elrs_modules()` | Read-only MCP tools |

## Identifiers (already defined in `arrc/engineering/identifiers.py`)

- `ExecutionSessionID` — `session-*`
- `ExecutionEventID` — `evt-*`
- `CheckpointID` — `ckpt-*`

## MCP Interfaces

### CEFS (register_cefs_modules) — 6 read-only tools
- `cefs.list_plans`, `cefs.get_plan`, `cefs.get_evidence`
- `cefs.get_failures`, `cefs.get_feedback`, `cefs.get_remediation`

### ELRS (register_elrs_modules) — 7 read-only/dry-run tools
- `elrs.get_timeline`, `elrs.inspect_checkpoint`, `elrs.list_checkpoints`
- `elrs.reconstruct_state`, `elrs.inspect_provenance`
- `elrs.assess_replay_safety`, `elrs.dry_run_replay`

All MCP tools are read-only. Actual replay execution requires authorization
through existing execution authorities and is not exposed through MCP.

## Security

- Secret redaction via existing `EventRecorder._redact()` patterns
- No API keys, secrets, or credentials stored in ledger records
- Replay safety enforced deterministically — unknown operations blocked
- Unsafe operations cannot be automatically replayed
- Authorization required for side-effecting operations
- Existing permission boundaries enforced on historical records

## Known Limitations

- CEFS MCP integration was not implemented in NG5 Prompt 1 — added in NG5 Prompt 2
- Replay through external authorities (Orchestrator, AgentRuntime, etc.) is
  delegated but not all execution paths are instrumented for event capture
- Uninstrumented execution paths are identified in the test report
- Replay creates a new linked execution branch; original history is preserved
- No automatic Git commit or push
- $0 inference policy maintained — no direct model calls from ELRS
