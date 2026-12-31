# Task Ownership and Coordination

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**File:** `arrc/mmaed/ownership.py`

## Overview

M-Ma'ed provides explicit responsibility coordination built on AWE workflow
nodes as the authoritative source of planned work. M-Ma'ed does not create
a separate workflow engine or duplicate AWE dependency definitions.

## OwnershipState

| State | Description | Terminal |
|---|---|---|
| UNASSIGNED | No agent assigned | No |
| ASSIGNED | Assigned to agent, not yet accepted | No |
| ACCEPTED | Agent accepted the assignment | No |
| IN_PROGRESS | Agent actively working | No |
| BLOCKED | Blocked by dependency or external factor | No |
| AWAITING_REVIEW | Completed, waiting for QA/review | No |
| COMPLETED | Finished and verified | Yes |
| FAILED | Execution failed permanently | Yes |
| REASSIGNMENT_REQUESTED | Owner requested transfer | No |

## OwnershipRecord

| Field | Type | Description |
|---|---|---|
| task_id | TaskID | Task identifier |
| workflow_node_id | str | AWE workflow node ID |
| primary_owner | AgentID | Primary owner (nullable) |
| contributors | list[AgentID] | Additional contributors |
| state | OwnershipState | Current ownership state |
| responsibility | str | Task responsibility |
| dependencies | list[str] | Dependent task IDs |
| expected_outputs | list[str] | Expected deliverables |
| acceptance_criteria | list[str] | Acceptance criteria |
| completion_evidence | str | Evidence of completion |
| assignment_history | list[AssignmentHistoryEntry] | Ownership change history |
| dependency_status | dict[str, str] | Status of each dependency |
| created_at | str | Creation timestamp |
| updated_at | str | Last update timestamp |

## AssignmentHistoryEntry

| Field | Type | Description |
|---|---|---|
| agent_id | AgentID | Agent involved (nullable) |
| state | OwnershipState | New state |
| changed_by | str | Who made the change |
| reason | str | Reason for change (nullable) |
| timestamp | str | Change timestamp |

## TaskOwnership

### Methods

| Method | Description |
|---|---|
| create_record(task_id, node_id, responsibility, ...) | Create ownership record |
| get_record(task_id) | Get ownership record |
| assign(task_id, agent_id, changed_by, reason) | Assign primary owner |
| accept(task_id, agent_id, changed_by) | Agent accepts assignment |
| start(task_id, agent_id, changed_by) | Agent starts work |
| block(task_id, agent_id, changed_by, reason) | Mark task blocked |
| complete(task_id, agent_id, changed_by, evidence) | Mark task completed |
| fail(task_id, agent_id, changed_by, error) | Mark task failed |
| request_reassignment(task_id, agent_id, changed_by, reason) | Request transfer |
| reassign(task_id, new_owner, changed_by, reason) | Orchestrator reassigns |
| get_blocked_tasks() | List blocked tasks |
| get_unassigned_tasks() | List unassigned tasks |
| get_tasks_by_owner(agent_id) | List tasks owned by agent |

## Ownership Rules

1. **Each task has one primary owner** — prevents double ownership
2. **Only the primary owner can accept/start/complete** — prevents unauthorized state changes
3. **Double ownership prevented** — `assign()` returns False if task already owned by different agent
4. **Reassignment is Orchestrator-authorized** — `reassign()` can be called by Orchestrator
5. **Ownership history tracked** — every state change recorded with timestamp and reason
6. **Dependencies use AWE as authoritative** — M-Ma'ed tracks dependency status but doesn't redefine them

## Example

```python
ownership = TaskOwnership()
record = ownership.create_record(
    task_id=task_id,
    workflow_node_id="node-1",
    responsibility="implement_auth",
    dependencies=["task-2"],
)
ownership.assign(task_id, agent_id, "orchestrator")
ownership.accept(task_id, agent_id, "agent")
ownership.start(task_id, agent_id, "agent")
ownership.complete(task_id, agent_id, "orchestrator", evidence="auth implemented")
```

---
