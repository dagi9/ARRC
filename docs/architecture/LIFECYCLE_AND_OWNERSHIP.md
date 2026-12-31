# Lifecycle & Ownership — ARRC 2.3.0

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 2 of 2

## Runtime Lifecycle

### Service Startup Order

1. **Redis** — Started by Runtime Supervisor; coordination backend
2. **LiteLLM** — Started by Runtime Supervisor; sole inference gateway
3. **ARRC Backend (Orchestrator)** — Started by Runtime Supervisor; central execution authority
4. **MCP Server** — Started by Kilo (external); Desktop configures only

### Service Shutdown Order

1. **Desktop** — Graceful shutdown; no persistent state
2. **ARRC Backend** — Cancels agent runtimes, stops scheduler loop
3. **LiteLLM** — Stops inference gateway
4. **Redis** — Stops coordination backend

### Desktop Lifecycle

- Desktop does NOT launch a competing persistent MCP process
- Desktop does NOT manage the Orchestrator lifecycle independently
- Desktop connects to existing BackendClient for all data
- Desktop configuration is stored in Kilo's agent-manager.json

## Agent Lifecycle

1. **Configuration** — ACS creates immutable agent configuration snapshot
2. **Spawn** — AgentRegistry spawns agent with role, model, permissions
3. **Assignment** — Orchestrator assigns task to agent via ResourceGovernor
4. **Execution** — AgentRuntime executes agent with bounded tools
5. **Handoff** — M-Ma'ed facilitates agent-to-agent work transfer
6. **Completion** — QA verifies agent output via CEFS quality gates
7. **Termination** — AgentRuntime cleans up agent resources

### Agent Cap (7 total including Orchestrator)

- Enforced by ResourceGovernor
- Desktp shows current count in Engineering Team view
- Cannot be exceeded without explicit ResourceGovernor override

## Task Lifecycle

1. **Created** — Orchestrator creates task with objective, role, acceptance criteria
2. **Pending** — Task waits in scheduler queue
3. **Assigned** — Orchestrator delegates task to agent
4. **Running** — AgentRuntime executes task
5. **Awaiting Review** — Task submitted to QA for verification
6. **Completed** — QA passes; task marked complete
7. **Rejected** — QA fails; task returns to retry queue
8. **Failed** — Max retries exhausted; task marked failed
9. **Blocked** — Task waits for dependency or external event

### Checkpoint Types

| Type | When Created | Purpose |
|------|-------------|---------|
| Workflow | Workflow boundary | Resume workflow execution |
| Task | Task boundary | Resume individual task |
| Agent Handoff | Agent transfer | Resume from handoff point |
| Workspace Integration | After EWIS integration | Resume from integration point |
| Verification | After CEFS verification | Resume from verification point |
| Recovery | After subsystem failure | Resume from recovery point |

### Checkpoint Validity

| Classification | Meaning | Can Resume |
|---------------|---------|------------|
| VALID | All checks passed | Yes |
| VALID_WITH_LIMITATIONS | Valid with known limitations | Yes (with caution) |
| STALE | Expired (past valid_until) | No |
| CORRUPTED | Integrity hash mismatch | No |
| INCOMPLETE | Missing references | No |
| UNSAFE_TO_RESUME | Side effects possible | No |

## Object Lifecycle

### Specification (IES)
- Created → Revised → Accepted → Archived

### Workflow (AWE)
- Created → Adapted → Executed → Completed/Failed

### Change Set (EWIS)
- Draft → Submitted → Validated → Integrated → Accepted/Rolled Back

### Verification Plan (CEFS)
- Created → Gates Executed → Evidence Recorded → Complete/Failed

### Execution Event (ELRS)
- Recorded → Correlated → Causal Chain → Timeline → Audit

### Replay Request (ELRS)
- Requested → Authorized → Executed → Completed/Rejected/Failed

## Authorization Lifecycle

1. **Requested** — Subsystem creates authorization request
2. **Pending** — Waiting for human decision
3. **Approved** — Human approved; action can execute
4. **Rejected** — Human rejected; action cannot execute
5. **Executed** — Action completed successfully
6. **Failed** — Action attempted but failed

### Authorization Rules

- Missing response is NOT treated as approval
- No blanket future authorization
- Each request must be individually approved or rejected
- Decisions recorded through ELRS audit mechanisms
- Destructive operations always require authorization

## Recovery Lifecycle

1. **Failure Detected** — Agent, QA, or system detects failure
2. **Recovery Initiated** — Orchestrator starts recovery process
3. **Checkpoint Validated** — ELRS validates latest checkpoint
4. **State Reconstructed** — ELRS reconstructs execution state
5. **Recovery Executed** — Orchestrator resumes from checkpoint
6. **Recovery Completed** — Execution continues from resume point

## Desktop Lifecycle

1. **Launch** — Desktop starts; connects to BackendClient
2. **Refresh** — 5-second polling for backend data
3. **Navigate** — User switches between six primary areas
4. **Inspect** — User views real backend data
5. **Authorize** — User approves/rejects authorization requests
6. **Shutdown** — Desktop closes; no persistent state
