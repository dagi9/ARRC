# Collective Decision Management

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**File:** `arrc/mmaed/decision.py`

## Overview

Agents contribute to technical decisions without gaining unrestricted
authority. The Orchestrator remains authoritative for execution changes.
Agent agreement is not authorization for consequential actions.

## DecisionStatus

| State | Description |
|---|---|
| PROPOSED | Agent proposed a decision |
| UNDER_REVIEW | Decision under review |
| ACCEPTED | Decision accepted |
| REJECTED | Decision rejected |
| SUPERSEDED | Decision replaced by newer one |
| REQUIRES_USER_APPROVAL | Needs user sign-off |

Terminal states: ACCEPTED, REJECTED, SUPERSEDED.

## DecisionRecord

| Field | Type | Description |
|---|---|---|
| decision_id | str | Unique decision ID |
| session_id | SessionID | Owning session |
| subject | str | Decision subject |
| proposal | str | Proposal text |
| supporting_evidence | list[DecisionEvidence] | Evidence supporting proposal |
| alternatives | list[DecisionAlternative] | Alternatives considered |
| risks | list[str] | Identified risks |
| affected_tasks | list[str] | Task IDs affected |
| contributing_agents | list[AgentID] | Agents who contributed |
| decision_authority | str | "orchestrator" or "user" |
| status | DecisionStatus | Current state |
| timestamp | str | Creation timestamp |
| resolved_by | AgentID | Who resolved it (nullable) |
| resolved_at | str | Resolution timestamp (nullable) |
| resolution_notes | str | Resolution notes (nullable) |
| superseded_by | str | New decision ID if superseded |
| metadata | dict | Additional metadata |

## DecisionEvidence

| Field | Type | Description |
|---|---|---|
| evidence_id | str | Unique evidence ID |
| description | str | Evidence description |
| source | str | Source (artifact, finding, test, etc.) |
| confidence | float | Confidence score (0.0–1.0) |
| verification_status | str | proposed/verified/rejected |
| contributed_by | AgentID | Contributing agent |
| created_at | str | Creation timestamp |

## DecisionAlternative

| Field | Type | Description |
|---|---|---|
| alternative_id | str | Unique alternative ID |
| description | str | Alternative description |
| pros | list[str] | Advantages |
| cons | list[str] | Disadvantages |
| recommended | bool | Whether recommended |

## DecisionPolicy

**Agents may:**
- Propose technical decisions
- Provide evidence
- Identify trade-offs
- Challenge proposals
- Request review

**The Orchestrator may:**
- Approve decisions within delegated execution authority
- Reject decisions
- Require user approval for consequential decisions

**User approval remains necessary for:**
- Decisions outside Orchestrator's delegated authority

**Agent agreement is NOT:**
- Authorization for consequential actions

## Conflict Handling

- `is_conflicting_with(other)` detects contradictory proposals
- Conflicting proposals never silently overwrite each other
- Evidence-based resolution preferred over majority voting
- Explicit authority resolves conflicts

## Example

```python
decision = DecisionRecord(
    decision_id="dec-1",
    session_id=session_id,
    subject="Database choice",
    proposal="Use PostgreSQL",
)
decision.add_contributor(agent_id)
decision.add_evidence(evidence)
decision.add_alternative(alternative)

# Orchestrator reviews and accepts
decision.under_review(orchestrator_id)
decision.accept(orchestrator_id, "Approved based on evidence")
```

---
