# Collective Session Model

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**File:** `arrc/mmaed/session.py`

## CollectiveEngineeringSession

A session represents one engineering objective and its associated team.
Sessions provide explicit boundaries, isolation between sessions, and
authorization-aware access.

### Fields

| Field | Type | Description |
|---|---|---|
| session_id | SessionID | Unique session identifier (`sess-*`) |
| objective_id | ObjectiveID | Referenced engineering objective |
| specification_id | str | IES EngineeringSpecification ID |
| workflow_id | WorkflowID | AWE WorkflowGraph ID |
| project_id | ProjectID | Referenced project |
| team_composition_ref | str | ACS team composition reference |
| members | dict[str, SessionMember] | Participating agents |
| status | SessionStatus | Session lifecycle state |
| shared_context_ref | str | Reference to shared context |
| task_assignments | dict[str, TaskAssignment] | Task ownership records |
| dependency_state | dict[str, list[str]] | Task dependency states |
| communication_records | list[str] | Communication record IDs |
| contribution_records | list[str] | Contribution record IDs |
| progress_summary | dict | Cached progress summary |
| blockers | list[str] | Blocker IDs |
| decisions | list[str] | Decision record IDs |
| created_at | str | ISO-8601 timestamp |
| updated_at | str | ISO-8601 timestamp |

### SessionStatus

| State | Description |
|---|---|
| FORMING | Session created, agents being onboarded |
| ACTIVE | Team collaborating on the objective |
| BLOCKED | Blocked by unresolved dependency/decision |
| COMPLETED | Objective achieved |
| FAILED | Objective could not be achieved |
| CANCELLED | Session cancelled before completion |
| ARCHIVED | Session closed for record-keeping |

Terminal states: COMPLETED, FAILED, CANCELLED, ARCHIVED.

### SessionMember

| Field | Type | Description |
|---|---|---|
| agent_id | AgentID | Participating agent |
| role_profile | str | ACS role profile |
| capabilities | list[str] | Agent capabilities |
| joined_at | str | Join timestamp |
| left_at | str | Leave timestamp (nullable) |
| is_active | bool | Whether member is active |

### TaskAssignment

| Field | Type | Description |
|---|---|---|
| task_id | TaskID | Task identifier |
| workflow_node_id | str | AWE workflow node ID |
| assigned_agent_id | AgentID | Primary owner (nullable) |
| responsibility | str | Task responsibility description |
| status | str | unassigned/assigned/accepted/in_progress/blocked/awaiting_review/completed/failed/reassignment_requested |
| dependencies | list[str] | Dependent task IDs |
| expected_outputs | list[str] | Expected deliverables |
| acceptance_criteria | list[str] | Acceptance criteria |
| completion_evidence | str | Evidence of completion |
| assignment_history | list[dict] | History of ownership changes |
| created_at | str | Creation timestamp |
| updated_at | str | Last update timestamp |

### Session Isolation

- Agents only access sessions they are authorized members of
- Session contexts are never mixed across sessions
- Each session has explicit boundaries
- `has_member(agent_id)` checks active membership

## Methods

- `add_member(member)` — add a participating agent
- `remove_member(agent_id)` — soft-remove (marks left_at, is_active=False)
- `active_members()` — return currently active members
- `is_terminal()` — check if in terminal state
- `to_dict()` / `from_dict()` — persistence round-trip

---
