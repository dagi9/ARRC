# Shared Data Models

**Project:** swarm_gateway (ARRC)
**Milestone:** NG1 — Core Architecture, Contracts & Performance Foundations (Prompt 1)
**Source of truth:** `arrc/engineering/data_models.py` and `arrc/engineering/identifiers.py`

The nine NG1 subsystems share consistent identifiers and data structures so
they can exchange information without tight coupling or loosely structured
dictionaries.

## Strongly-typed identifiers (`arrc/engineering/identifiers.py`)

All engineering identifiers derive from `EngineeringID` (an immutable
`str` subclass with a stable prefix). This gives type safety: a `ProjectID`
cannot be mistaken for a `TaskID`.

| Identifier | Prefix | Owner / subsystem |
|---|---|---|
| `ProjectID` | `proj` | PIS / EWIS |
| `ObjectiveID` | `obj` | IES / Orchestrator |
| `SpecificationID` | `spec` | IES |
| `WorkflowID` | `wf` | AWE |
| `TaskID` | `task` | Core / Orchestrator |
| `TeamID` | `team` | M-Ma'ed |
| `AgentID` | `agent` | Core / ACS |
| `AgentConfigurationID` | `cfg` | ACS |
| `ConfigurationSnapshotID` | `snap` | ACS / ELRS |
| `CapabilityID` | `cap` | ACTIS |
| `ToolID` | `tool` | ACTIS |
| `WorkspaceID` | `ws` | EWIS |
| `ChangeSetID` | `changeset` | EWIS |
| `VerificationRunID` | `verify` | CEFS |
| `ExecutionSessionID` | `session` | ELRS |
| `ExecutionEventID` | `evt` | ELRS |
| `CheckpointID` | `ckpt` | ELRS |
| `ArtifactID` | `artifact` | EWIS / Core |

Every identifier:
- is non-empty and validated,
- is generatable via `.generate()` (UUID4 suffix),
- round-trips through `to_dict` / `from_dict` as a plain string.

Legacy plain-string Core ids remain supported via `new_id(prefix)`.

## Shared data contracts (`arrc/engineering/data_models.py`)

| Model | Subsystem | Purpose |
|---|---|---|
| `EngineeringSpecification` | IES | Structured spec from a human objective |
| `Requirement` | IES | A single extracted requirement |
| `WorkflowGraph` | AWE | Structured workflow (nodes, deps, guards, checkpoints) |
| `WorkflowNode` | AWE | A single workflow node |
| `AgentConfiguration` | ACS | Resolved agent configuration |
| `PermissionProfile` | ACS | Authoritative permission boundary |
| `AgentConfigurationSnapshot` | ACS | Immutable per-execution config record |
| `EngineeringTeam` | M-Ma'ed | Team coordinating toward a shared objective |
| `TeamMember` | M-Ma'ed | A team member (agent + role + capabilities) |
| `CollaborationRequest` | M-Ma'ed | Structured agent-to-agent request |
| `Contribution` | M-Ma'ed | A tracked contribution |
| `SharedObjective` | M-Ma'ed | Team-owned objective |
| `TeamProgress` | M-Ma'ed | Team-level progress |
| `ProjectWorkspace` | EWIS | Physical project workspace |
| `AgentWorkspace` | EWIS | Agent's isolated view |
| `WorkspaceOwnership` / `FileOwnership` | EWIS | Ownership boundaries |
| `ChangeSet` | EWIS | A set of file changes |
| `IntegrationRequest` / `Conflict` / `MergeResult` / `RollbackOperation` | EWIS | Integration lifecycle |
| `VerificationPlan` | CEFS | Plan for verifying work |
| `VerificationRun` | CEFS | A verification execution |
| `TestResult` / `BuildResult` | CEFS | Test/build outcomes |
| `RegressionFinding` | CEFS | A detected regression |
| `EngineeringFeedback` | CEFS | Feedback for correction |
| `CorrectionRequest` | CEFS | A correction request |
| `ReverificationResult` | CEFS | Re-verification after correction |
| `ExecutionEvent` | ELRS | A durable execution event |
| `ExecutionSession` | ELRS | A durable execution session |
| `WorkflowTransition` | ELRS | A workflow state transition |
| `AgentAction` | ELRS | An action taken by an agent |
| `ToolExecution` | ELRS | A tool invocation |
| `DecisionRecord` | ELRS | A decision with provenance |
| `ExecutionCheckpoint` | ELRS | A checkpoint at a stage boundary |
| `ReplayRequest` / `ReplayResult` | ELRS | Safe replay request/result |

## Common enums

- `Provenance`: discovered / inferred / confirmed / verified / assumed
- `VerificationStatus`: pending / passed / failed / skipped
- `AutonomyLevel`: supervised / semi_autonomous / autonomous
- `NodeType`: assess / decompose / plan / execute / verify / qa / recover / integrate / deliver
- `ArtifactIntegrity`: unverified / verified / corrupted

## Design properties

- Plain Python dataclasses (no external dependency such as pydantic).
- `__post_init__` validation where invariants exist.
- `to_dict()` / `from_dict()` round-trips for SQLite persistence.
- Timestamps and provenance recorded on every model.
- Compatible with the existing ARRC dataclass style (`arrc/core/task.py`,
  `arrc/core/observability.py`).

## Status

All data models are implemented and covered by tests
(`tests/test_ng1_data_models.py`, `tests/test_ng1_identifiers.py`). The
models are contracts; the subsystems that populate them are implemented in
Prompt 2.
