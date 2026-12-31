# Workflow Graph Model

**Project:** swarm_gateway (ARRC)
**Subsystem:** AWE — Adaptive Workflow Engine
**Status:** Implemented (NG3 Prompt 1)

## 1. Purpose

`WorkflowGraph` is a typed, structured representation of how an objective
should be executed. It is produced by AWE's planner and consumed by the
Orchestrator for execution.

## 2. Workflow Graph Structure

| Field | Purpose |
|---|---|
| workflow_id | Stable identifier |
| version | Graph revision |
| objective_id | Link to IES objective |
| specification_id | Link to IES specification |
| classification_id | Link to AWE classification |
| pattern_id | Link to source pattern |
| nodes | Node ID → WorkflowNode |
| node_dependencies | Node ID → dependency node IDs |
| guards | Guard ID → Guard (conditional branching) |
| node_guards | Node ID → guard ID |
| checkpoints | Checkpoint IDs |
| completion_conditions | Conditions for completion |
| failure_conditions | Conditions for failure |
| risk_classification | low/medium/high/critical |
| estimated_resource_demand | low/medium/high/very_high |
| expected_artifacts | Expected output artifacts |
| status | draft/validated/running/adapted/completed/failed/cancelled/blocked |
| provenance | How the graph was established |
| adaptation_history | Record of adaptations |

## 3. Workflow Node

| Field | Purpose |
|---|---|
| node_id | Stable identifier |
| node_type | assess/decompose/plan/execute/verify/qa/recover/integrate/deliver/etc. |
| title | Human-readable title |
| description | Node description |
| depends_on | Dependency node IDs |
| required_capabilities | Required ACTIS capabilities |
| guard | Condition expression |
| checkpoint | Whether this is a checkpoint |
| timeout_seconds | Execution timeout |
| retryable / max_retries | Retry policy |
| verification_required | Whether QA verification is needed |
| parallel_safe | Whether safe for parallel execution |
| status | pending/ready/assigned/running/completed/failed/blocked/cancelled/skipped |
| assigned_agent_id | Assigned agent |
| result / error_message | Execution result or error |
| execution_count | Number of execution attempts |
| completed_at | Completion timestamp |

## 4. Node Status Lifecycle

```
pending → ready → assigned → running → completed
                              ↘ failed → ready (retry) / blocked / cancelled
```

Terminal states: completed, failed, cancelled, skipped. Terminal states
cannot be re-entered.

## 5. Validation

`WorkflowGraph.validate()` checks:
- No dependency cycles
- All dependencies reference known nodes
- All node guards reference known guard definitions

Returns a list of error messages (empty if valid).

## 6. Query Methods

- `node_count()` — total nodes
- `pending_count()` — pending nodes
- `completed_count()` — completed nodes
- `failed_count()` — failed nodes
- `is_complete()` — all nodes completed/skipped
- `is_terminal()` — workflow in terminal state
- `ready_nodes()` — nodes whose dependencies are all completed

## 7. Adaptation Recording

`add_adaptation_record()` records:
- Reason, trigger, affected nodes
- Previous and new transitions
- Timestamp

Sets workflow status to `adapted`.
