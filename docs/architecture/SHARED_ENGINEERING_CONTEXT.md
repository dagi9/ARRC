# Shared Engineering Context

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**File:** `arrc/mmaed/context.py`

## Overview

Provides controlled, relevance-based access to shared engineering information
without duplicating the entire project context into every agent prompt.

PIS remains the authoritative source for project intelligence. M-Ma'ed
maintains session-specific collective knowledge and references PIS evidence.

Do not create a competing project knowledge database.

## ContextAccessLevel

| Level | Description |
|---|---|
| SESSION_WIDE | Full shared context visible to all session members |
| TASK_SPECIFIC | Context relevant to assigned tasks |
| ROLE_SPECIFIC | Context relevant to agent's role profile |
| DEPENDENCY_DERIVED | Context from dependency outputs |
| AGENT_SPECIFIC | Context scoped to the contributing agent only |

## ContextEntry

| Field | Type | Description |
|---|---|---|
| entry_id | str | Unique entry ID |
| session_id | SessionID | Owning session |
| key | str | Context key |
| value | Any | Context value |
| access_level | ContextAccessLevel | Who can see this |
| contributing_agent | AgentID | Who submitted it |
| associated_task | str | Related task ID (nullable) |
| source_artifact | str | Source artifact ID (nullable) |
| source_evidence | str | Source evidence ID (nullable) |
| confidence | float | Confidence score (0.0–1.0) |
| verification_status | str | proposed/verified/rejected |
| created_at | str | Creation timestamp |
| updated_at | str | Last update timestamp |

## ContextUpdate

Submitted by agents to update shared context. Contains:
- update_id, session_id, contributing_agent, key, value
- access_level, associated_task, source_artifact, source_evidence
- confidence, verification_status, created_at

## SharedEngineeringContext

### Methods

| Method | Description |
|---|---|
| add_entry(key, value, access_level, ...) | Add or update a context entry |
| get_entry(key) | Retrieve a specific entry |
| get_for_agent(agent_id, access_levels, task_id) | Get context relevant to an agent |
| get_for_task(task_id) | Get all context for a task |
| get_verified() | Return only verified entries |
| mark_verified(key, verified_by) | Mark entry as verified |
| mark_rejected(key) | Mark entry as rejected |
| list_keys() | List all context keys |

### Access Rules

- Agents receive only context relevant to their responsibility
- AGENT_SPECIFIC entries are only visible to the contributing agent
- TASK_SPECIFIC entries are visible when querying with matching task_id
- Proposed findings are distinguished from verified facts
- `is_verified()` returns True only when verification_status == "verified"

## Context Access Example

```python
ctx = SharedEngineeringContext(session_id)

# Agent 1 submits a finding
ctx.add_entry(
    key="auth_api_spec",
    value={"endpoints": ["/login", "/logout"]},
    access_level=ContextAccessLevel.TASK_SPECIFIC,
    contributing_agent=agent1,
    associated_task="task-1",
)
ctx.mark_verified("auth_api_spec")

# Agent 2 reads relevant context
agent2_ctx = ctx.get_for_agent(agent2)
assert "auth_api_spec" in agent2_ctx
```

---
