# Collective Accountability

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**File:** `arrc/mmaed/progress.py`

## Overview

Team progress is derived from actual task and execution state — not from
agent-reported percentages. Contributions have full provenance.

## ProgressMetric

| Metric | Description |
|---|---|
| ASSIGNED | Tasks assigned to agents |
| ACCEPTED | Assignments accepted by agents |
| ACTIVE | Tasks currently in progress |
| BLOCKED | Tasks blocked by dependencies/external factors |
| COMPLETED | Tasks finished and verified |
| FAILED | Tasks that failed permanently |
| PENDING_REVIEW | Tasks awaiting QA/review |
| OUTSTANDING_DEPS | Unresolved dependencies |
| ACCEPTED_DECISIONS | Accepted technical decisions |
| UNRESOLVED_BLOCKERS | Unresolved blockers |
| VERIFIED_CONTRIBUTIONS | Verified agent contributions |

## TeamProgressSummary

| Field | Type | Description |
|---|---|---|
| session_id | SessionID | Owning session |
| total_tasks | int | Total tasks in session |
| assigned_tasks | int | Tasks assigned |
| accepted_tasks | int | Tasks accepted |
| active_tasks | int | Tasks in progress |
| blocked_tasks | int | Tasks blocked |
| completed_tasks | int | Tasks completed |
| failed_tasks | int | Tasks failed |
| pending_review | int | Tasks awaiting review |
| outstanding_dependencies | int | Unresolved dependencies |
| accepted_decisions | int | Accepted decisions |
| unresolved_blockers | int | Unresolved blockers |
| verified_contributions | int | Verified contributions |
| total_contributions | int | Total contributions |
| last_updated | str | Last update timestamp |

### Computed Properties

| Property | Description |
|---|---|
| completion_rate | completed_tasks / total_tasks |
| is_stalled | active_tasks > 0 AND completed_tasks == 0 AND blocked_tasks > 0 |
| has_blockers | blocked_tasks > 0 OR unresolved_blockers > 0 |

## ContributionRecord

| Field | Type | Description |
|---|---|---|
| contribution_id | str | Unique contribution ID |
| session_id | SessionID | Owning session |
| agent_id | AgentID | Contributing agent |
| task_id | TaskID | Related task (nullable) |
| objective_id | str | Related objective (nullable) |
| description | str | Contribution description |
| artifacts | list[str] | Produced artifact IDs |
| findings | list[str] | Finding IDs |
| accepted_decisions | list[str] | Decision IDs contributed to |
| verification_status | str | pending/verified/rejected |
| integration_status | str | pending/integrated/conflicted |
| rework_count | int | Number of rework cycles |
| created_at | str | Creation timestamp |
| updated_at | str | Last update timestamp |

## Progress Rules

1. **Progress derived from actual state** — not agent self-reported percentages
2. **Distinguish reported vs completed vs verified** — a task is not verified merely because its agent reports completion
3. **Contributions have provenance** — agent, task, artifacts, findings, verification status
4. **Do not reward message volume** — meaningful evidence of contribution, not raw communication
5. **Integration status tracked** — pending/integrated/conflicted

## Example

```python
summary = TeamProgressSummary(session_id=session_id)
summary.total_tasks = 10
summary.completed_tasks = 7
summary.blocked_tasks = 2
summary.active_tasks = 1

print(f"Completion rate: {summary.completion_rate:.0%}")  # 70%
print(f"Stalled: {summary.is_stalled}")  # False
print(f"Has blockers: {summary.has_blockers}")  # True
```

---
