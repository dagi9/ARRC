# Workflow Adaptation Policy

**Project:** swarm_gateway (ARRC)
**Subsystem:** AWE — Adaptive Workflow Engine
**Status:** Implemented (NG3 Prompt 1)

## 1. Purpose

AWE supports evidence-driven adaptation — workflows evolve as execution
evidence accumulates. Adaptation is controlled, auditable, and preserves
the original objective and acceptance criteria.

## 2. Adaptation Triggers

| Trigger | Description | Typical Adaptation |
|---|---|---|
| test_failure | A test failed during execution | Add correction + reverification branch |
| dependency_discovered | A new dependency was found | Add investigation node |
| capability_unavailable | A required capability is unavailable | Replan with available capabilities |
| risk_escalation | Risk level increased | Increase verification depth |
| resource_constraint | Resource limits exceeded | Reduce parallelism |
| agent_failure | An agent failed repeatedly | Change agent assignment |

## 3. Adaptation Decision Flow

1. **Trigger detected** — execution evidence signals a need to adapt
2. **Decision created** — `AdaptationEngine` evaluates the trigger and
   produces an `AdaptationDecision` (adaptation type, affected nodes,
   previous/new transitions, approval requirement)
3. **Approval** — high-severity adaptations require explicit approval;
   low-severity may be auto-approved
4. **Application** — `planner.adapt_workflow()` applies the decision,
   records an `AdaptationRecord` with full provenance

## 4. Adaptation Rules

- **Preserve objective and acceptance criteria** — adaptation never
  silently changes what the user asked for
- **Provenance recorded** — every adaptation records reason, trigger,
  affected nodes, previous/new transitions, timestamp
- **Terminal states protected** — cannot adapt a completed/failed/
  cancelled workflow
- **Approval required** — high-severity (high/critical) adaptations
  always require explicit approval

## 5. Adaptation Types

| Type | When Used |
|---|---|
| add_node | Add a new node (e.g., investigation) |
| remove_node | Remove an unnecessary node |
| change_guard | Modify a guard condition |
| add_verification | Add QA/verification step |
| reduce_parallelism | Reduce concurrent execution |
| change_assignment | Reassign to a different agent |
| replan | Replan the entire workflow |

## 6. Example

A test failure on the `implement` node:
1. Trigger: `test_failure` on node `implement`, severity `high`
2. Decision: `add_verification` — add a correction node + re-run test
3. Apply: `planner.adapt_workflow()` records the adaptation,
   sets workflow status to `adapted`
4. Evidence: `adaptation_history` contains the full record

## 7. Constraints

- Adaptation never changes user requirements or acceptance criteria
  without explicit approval
- No adaptation of terminal workflows
- High-severity adaptations require approval
- All adaptations are traceable via provenance records
