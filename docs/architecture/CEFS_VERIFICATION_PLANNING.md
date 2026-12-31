# CEFS Verification Planning

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/cefs/verification_plan.py`

## Purpose

`VerificationPlan` maps an agent's engineering objective to a structured set of
quality gates that must pass. `VerificationPlanManager` creates, stores,
retrieves, and lists plans.

## VerificationPlan

Fields:
- `plan_id` (`VerificationPlanID`, `verifyplan-*`) — unique plan identifier
- `objective_id` — the engineering objective being verified
- `project_id` — the project scope
- `scope` (`VerificationScope`) — INDIVIDUAL_TASK, CHANGE_SET, INTEGRATION, RELEASE
- `verification_profile` — MINIMAL, STANDARD, STRICT
- `applicable_gates` — list of `QualityGateID`s selected for this plan
- `created_at`, `updated_at` — timestamps

## VerificationScope Enum

| Value | Meaning |
|-------|---------|
| INDIVIDUAL_TASK | Single task/artifact verification |
| CHANGE_SET | Change set integration verification |
| INTEGRATION | Cross-component integration verification |
| RELEASE | Release readiness verification |

## VerificationProfile Enum

| Value | Meaning |
|-------|---------|
| MINIMAL | Fast, essential checks only |
| STANDARD | Balanced coverage (default) |
| STRICT | Full coverage, all gates |

## VerificationPlanManager

Methods:
- `create_plan(objective_id, project_id, scope, profile)` → `VerificationPlan`
- `get_plan(plan_id)` → `VerificationPlan | None`
- `list_plans(project_id=None, scope=None)` → list of plans
- `update_plan(plan)` → None
- `delete_plan(plan_id)` → None

## Integration

Plans are stored in `CEFStore` table `cefs_verification_plans`. Gate selection
delegates to `QualityGateManager.select_gates_for_scope(scope, profile)`.
