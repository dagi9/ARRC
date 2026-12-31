# End-to-End Execution Flow — ARRC 2.3.0

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 2 of 2

## Complete Execution Flow

The ARRC next-generation system processes a user objective through nine
integrated subsystems:

```
1. USER OBJECTIVE
   └─→ User submits objective via Kilo or Desktop

2. IES (Intent Engineering)
   └─→ Structures intent into engineering specification
   └─→ Records objective.received event in ELRS

3. PIS (Project Intelligence)
   └─→ Provides repository context, architecture, knowledge
   └─→ Records project intelligence in ELRS provenance

4. AWE (Adaptive Workflow)
   └─→ Designs workflow from specification
   └─→ Creates workflow nodes with dependencies
   └─→ Records workflow.created event in ELRS

5. ACS (Agent Configuration)
   └─→ Generates agent configurations for workflow roles
   └─→ Records agent.configured event in ELRS

6. ACTIS (Capability & Tool)
   └─→ Grants tool access via permission boundaries
   └─→ Records capability.execution event in ELRS

7. M-Ma'ed (Collective Engineering)
   └─→ Facilitates agent collaboration and coordination
   └─→ Records collaboration events in ELRS

8. EWIS (Workspace & Integration)
   └─→ Provides isolated workspaces and change sets
   └─→ Detects and resolves conflicts
   └─→ Records workspace.change_set.created event in ELRS

9. CEFS (Continuous Feedback)
   └─→ Creates verification plans
   └─→ Executes quality gates
   └─→ Records evidence, classifies failures, manages remediation
   └─→ Records verification.quality_gate.executed event in ELRS

10. ELRS (Execution Ledger & Replay)
    └─→ Records all execution events durably
    └─→ Creates checkpoints at execution boundaries
    └─→ Enables state reconstruction and safe replay
    └─→ Provides provenance traceability

11. DESKTOP (Command Center)
    └─→ Displays real operational state across all six areas
    └─→ Provides authorized control (pause, resume, cancel, approve)
    └─→ Does NOT modify execution flow directly
```

## Event Flow Details

### Objective Received → Specification

1. User submits objective via Kilo
2. IES creates engineering specification
3. ELRS records `objective.received` event
4. Desktop Overview shows active objective

### Specification → Workflow

1. AWE creates workflow from specification
2. Workflow nodes created with dependencies
3. ELRS records `workflow.created` event
4. Desktop Workflows shows workflow graph

### Workflow → Agent Assignment

1. ACS generates agent configurations
2. Orchestrator delegates tasks to agents
3. ELRS records `agent.started` event
4. Desktop Engineering Team shows agent status

### Agent Execution → Tool Use

1. Agent executes task via AgentRuntime
2. Tool execution through ACTIS gateway
3. ELRS records `capability.execution` event
4. Desktop Engineering Team shows agent activity

### Agent Output → Change Set

1. Agent produces code changes
2. EWIS creates change set in isolated workspace
3. ELRS records `workspace.change_set.created` event
4. Desktop Deliverables & QA shows change set

### Change Set → Verification

1. CEFS creates verification plan
2. Quality gates executed against change set
3. Evidence recorded with revision reference
4. ELRS records `verification.quality_gate.executed` event
5. Desktop Deliverables & QA shows verification results

### Verification → Acceptance

1. If gates pass: task marked complete
2. If gates fail: CEFS classifies failure, remediation initiated
3. Remediation attempted (bounded)
4. Re-verification after remediation
5. Final acceptance or permanent failure

## Recovery Flow

1. Failure detected (agent crash, QA failure, subsystem failure)
2. ELRS records `runtime.recovery.initiated` event
3. Latest valid checkpoint retrieved
4. Checkpoint validated (integrity, references, eligibility)
5. State reconstructed from checkpoint + subsequent events
6. Orchestrator resumes from checkpoint
7. ELRS records `runtime.recovery.completed` event

## Replay Flow

1. User requests replay via Desktop
2. ELRS assesses replay safety (classification)
3. If SAFE_TO_REPLAY: proceed automatically
4. If SAFE_WITH_VALIDATION: validate state compatibility
5. If REQUIRES_AUTHORIZATION: request human authorization
6. If NOT_REPLAYABLE or UNKNOWN_SAFETY: block replay
7. If authorized: execute through appropriate authority
8. ELRS records `replay.requested` and `replay.completed` events
9. Original history preserved; new execution branch created

## Desktop Data Flow

```
BackendClient ←→ Orchestrator/AgentRuntime
     ↓
Subsystem Adapters (CEFS, ELRS, PIS, AWE, M-Ma'ed, EWIS)
     ↓
View Models → Qt Widgets → User
     ↓
User Action → BackendClient → Appropriate Authority
```

## Cross-Subsystem Event Correlation

All events carry correlation IDs that link related events across subsystems:

- `correlation_id`: Shared identifier for events in the same execution flow
- `parent_event_id`: Direct parent in execution chain
- `causation_id`: Direct cause of this event

This enables causal timeline reconstruction in Desktop Execution History.

## Evidence Chain

For any delivered artifact, the complete evidence chain is:

```
Artifact → ChangeSet (EWIS) → Verification Evidence (CEFS) → 
Quality Gates (CEFS) → Failure Classification (CEFS) → 
Remediation (CEFS) → Execution Events (ELRS) → 
Provenance (ELRS) → Agent Configuration (ACS) → 
Tool Execution (ACTIS) → Workflow Node (AWE) → 
Specification (IES) → User Objective
```

## Failure Modes

| Failure | Detection | Recovery |
|---------|-----------|----------|
| Agent crash | AgentRuntime reports failure | ELRS records; Orchestrator resumes from checkpoint |
| QA failure | CEFS classifies failure | Remediation initiated; re-verification |
| Subsystem unavailable | BackendClient reports error | Desktop shows honest error state |
| Provider failure | LiteLLM connection error | Bounded retries; clear status |
| Resource pressure | ResourceGovernor admission control | Queue; wait for slots |
| Checkpoint corruption | Integrity hash mismatch | Reject checkpoint; use earlier one |

## Validation Scenarios (A-O)

All 17 scenarios validated with real SQLite persistence:

A. Complete objective produces coherent execution timeline ✅
B. Events preserve correlation and causation ✅
C. Duplicate event ingestion is idempotent ✅
D. Event sequences consistent after restart ✅
E. Checkpoints preserve execution references ✅
F. Corrupted checkpoints rejected ✅
G. State reconstruction uses checkpoints + events ✅
H. Incomplete history identified (not fabricated) ✅
I. Safe operations replayable under policy ✅
J. Non-idempotent operations blocked ✅
K. Unauthorized replay rejected ✅
L. Dry-run replay performs no side effects ✅
M. Changed workspace triggers compatibility checks ✅
N. Replay creates separate linked history ✅
O. CEFS evidence linked to exact revision ✅
P. Stale evidence preserved but not reused ✅
Q. Provenance traces artifact to task and agent ✅
R. Secrets not exposed through ledger ✅
S. Database restart and interrupted writes handled ✅
T. Retention preserves recovery dependencies ✅
U. Existing regression tests healthy ✅
