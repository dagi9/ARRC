# CEFS Feedback & Remediation

**Project:** swarm_gateway (ARRC)
**Modules:** `arrc/cefs/feedback_loop.py`, `arrc/cefs/remediation.py`

## Purpose

`EngineeringFeedbackLoop` generates targeted agent-facing feedback from failure
classifications. `RemediationManager` tracks remediation attempts tied to
specific failures and agents.

## FeedbackMessage

Fields:
- `message_id` — unique identifier
- `agent_id` — target agent
- `message_type` — failure/remediation/verification/info
- `priority` — low/medium/high/critical
- `title`, `body` — message content
- `required_actions` — list of actions the agent must take
- `suggested_fixes` — suggested code/configuration fixes
- `context` — related plan/gate/failure IDs
- `status` — pending/acknowledged/addressed/resolved
- `created_at`, `updated_at` — timestamps

## EngineeringFeedbackLoop

Methods:
- `generate_feedback(failure, agent_id)` → `FeedbackMessage`
- `send_feedback(message)` → None (via CommunicationService)
- `acknowledge(message_id, agent_id)` → None
- `resolve(message_id, agent_id)` → None
- `list_pending(agent_id)` → list of messages

## RemediationAttempt

Fields:
- `attempt_id` — unique identifier
- `failure_id` — the failure being remediated
- `agent_id` — agent performing remediation
- `action_type` — fix_type/rewrite/update/configure
- `status` — pending/in_progress/completed/failed
- `before_state`, `after_state` — state snapshots
- `success` — whether remediation succeeded
- `started_at`, `completed_at` — timing

## RemediationManager

Methods:
- `create_attempt(failure_id, agent_id, action_type)` → `RemediationAttempt`
- `execute_attempt(attempt_id)` → bool (success/failure)
- `get_attempt(attempt_id)` → `RemediationAttempt | None`
- `list_attempts(failure_id=None, agent_id=None)` → list of attempts
- `mark_completed(attempt_id, success)` → None

## Integration

Feedback sent via `CommunicationService`. Remediation attempts stored in
`cefs_remediation`. Successful remediation triggers re-verification
(`VerificationExecutor.re_verify`).
