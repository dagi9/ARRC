# Coordination Intelligence

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**File:** `arrc/mmaed/coordination.py`

## Overview

M-Ma'ed identifies coordination problems and provides actionable signals to
the Orchestrator. M-Ma'ed recommends or reports — it never executes changes
autonomously.

## CoordinationIssueType

| Type | Description |
|---|---|
| STALLED_ASSIGNMENT | Assignment inactive too long |
| MISSING_HANDOFF | Expected handoff didn't occur |
| UNRESOLVED_BLOCKER | Blocker without resolution path |
| CONTRADICTORY_FINDINGS | Conflicting context entries |
| DEPENDENCY_DEADLOCK | Circular dependency chain |
| DUPLICATED_EFFORT | Multiple agents on same responsibility |
| MISSING_CONTEXT | Agent lacks necessary context |
| EXCESSIVE_COMMUNICATION | Communication rate too high |
| ABANDONED_ASSIGNMENT | Assignment left unattended |
| UNBALANCED_WORKLOAD | Uneven task distribution |

## CoordinationSeverity

| Level | Description |
|---|---|
| LOW | Minor coordination issue |
| MEDIUM | Moderate impact on progress |
| HIGH | Significant impact on progress |
| CRITICAL | Blocks progress entirely |

## CoordinationSignal

| Field | Type | Description |
|---|---|---|
| signal_id | str | Unique signal ID |
| session_id | SessionID | Owning session |
| signal_type | str | Type of recommendation |
| target_agent | AgentID | Agent to act (nullable) |
| target_task | TaskID | Task to act on (nullable) |
| description | str | Human-readable description |
| rationale | str | Why this signal was raised |
| priority | int | Priority 1–10 |
| requires_orchestrator_action | bool | Whether Orchestrator must act |
| created_at | str | Creation timestamp |
| acknowledged | bool | Whether Orchestrator acknowledged |

## CoordinationIntelligence

### Detection Methods

| Method | Detects |
|---|---|
| detect_stalled_assignments(records, max_stall_seconds) | Assignments inactive beyond threshold |
| detect_dependency_deadlocks(records) | Circular dependency chains |
| detect_unresolved_blockers(records) | Blocked tasks without resolution |
| detect_contradictory_findings(context_entries) | Verified + rejected entries for same key |
| detect_duplicated_effort(ownership_records) | Same responsibility assigned multiple times |
| detect_unbalanced_workload(ownership_records) | Uneven task distribution |
| analyze_all(records, context_entries, max_stall_seconds) | Run all detectors |

### Signal Examples

| Signal Type | Description | Priority | Orchestrator Action |
|---|---|---|---|
| reassign | Reassign stalled task | 7 | Yes |
| escalate | Escalate deadlock | 9 | Yes |
| notify | Notify of blocked task | 6 | Yes |
| clarify | Resolve contradictory findings | 8 | Yes |
| reduce_parallelism | Reduce duplicated effort | 5 | Yes |
| rebalance | Rebalance workload | 4 | Yes |

## Design Principles

- **M-Ma'ed recommends or reports** — never executes changes autonomously
- **Orchestrator authorizes execution changes** — signals require Orchestrator action
- **No competing autonomous scheduler** — M-Ma'ed coordinates, doesn't schedule
- **Evidence-based** — signals backed by actual session state
- **No arbitrary majority voting** — conflicts resolved by evidence and authority

## Example

```python
ci = CoordinationIntelligence(session_id)
signals = ci.analyze_all(ownership_records, context_entries)

for signal in signals:
    if signal.requires_orchestrator_action:
        orchestrator.handle_coordination_signal(signal)
```

---
