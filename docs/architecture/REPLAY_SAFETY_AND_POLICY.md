# ELRS Replay Safety & Policy

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/elrs/replay_safety.py`

## Purpose

Deterministic replay safety policy that classifies operations as safe or
unsafe to replay. Never assumes an operation is safe because it previously
succeeded. Unknown operations must not be replayed automatically.

## Safety Classifications

| Classification | Meaning | Auto-Replay? |
|---------------|---------|--------------|
| SAFE_TO_REPLAY | Read-only, idempotent, no side effects | Yes |
| SAFE_WITH_VALIDATION | Idempotent, requires state compatibility check | Yes (with validation) |
| REQUIRES_AUTHORIZATION | Has side effects, needs human approval | No |
| NOT_REPLAYABLE | Destructive, non-idempotent, external effects | No |
| UNKNOWN_SAFETY | Operation type not recognized | No |

## Classification Rules

### SAFE_TO_REPLAY (read-only)
`file.read`, `file.list`, `file.search`, `workspace.inspect`, `tool.info`,
`capability.list`, `verification.read`, `provenance.query`, `timeline.retrieve`,
`checkpoint.inspect`

### SAFE_WITH_VALIDATION (idempotent)
`test.run`, `lint.check`, `type.check`, `security.scan`, `syntax.validate`,
`artifact.verify`

### REQUIRES_AUTHORIZATION (side effects)
`file.write`, `file.modify`, `file.delete`, `change_set.create`,
`change_set.integrate`, `workspace.modify`, `tool.execute`, `bash.execute`,
`agent.spawn`, `agent.terminate`, `verification.execute`, `remediation.perform`,
`rollback.perform`

### NOT_REPLAYABLE (never)
`external.api.call`, `database.migration`, `deployment.publish`,
`repository.push`, `repository.commit`, `notification.send`, `email.send`,
`webhook.trigger`, `payment.process`, `resource.delete`

### UNKNOWN_SAFETY
Any operation type not in the above sets.

## Context-Aware Validation

Beyond static classification, `ReplaySafetyValidator` checks:

- **Workspace revision compatibility**: If current revision differs from
  original, SAFE_TO_REPLAY → SAFE_WITH_VALIDATION
- **Duplicate execution risk**: If already executed, SAFE_TO_REPLAY → SAFE_WITH_VALIDATION
- **State compatibility**: If context says state incompatible → SAFE_WITH_VALIDATION
- **Permission requirements**: If context requires permission → REQUIRES_AUTHORIZATION

## SafetyAssessment Fields

| Field | Description |
|-------|-------------|
| classification | One of 5 safety classifications |
| reason | Human-readable explanation |
| can_replay_automatically() | True only if SAFE_TO_REPLAY |
| requires_explicit_authorization() | True if REQUIRES_AUTHORIZATION or SAFE_WITH_VALIDATION |
| is_blocked() | True if NOT_REPLAYABLE or UNKNOWN_SAFETY |
| idempotent / external_side_effects / filesystem_impact / etc. | Detailed factor flags |

## Key Principles

- Never assume an operation is safe because it previously succeeded
- Unknown operations must not be replayed automatically
- Replay safety is deterministic — same inputs always produce same classification
- Models may provide explanations but must not override runtime safety policy
