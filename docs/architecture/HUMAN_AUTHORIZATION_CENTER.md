# Human Authorization Center

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 1 of 2
**Module:** `arrc/desktop/views/authorization_center_view.py`, `arrc/desktop/widgets/components/permission_prompt.py`

## Purpose

ARRC is autonomous, but consequential actions require clear authorization boundaries. The Authorization Center provides a centralized interface for humans to review, approve, or reject authorization requests from subsystems.

## Authorization Policy

| Principle | Implementation |
|-----------|---------------|
| Explicit approval required | Missing response is NOT treated as approval |
| No blanket authorization | Each request must be individually approved or rejected |
| Revocable | Decisions are recorded; no permanent grants |
| Informative | Every request explains what, why, who, what resources, consequences, reversibility |
| Auditable | All decisions recorded through ELRS audit mechanisms |
| Backend-enforced | BackendClient validates authorization before executing |

## Authorization Request Fields

Every request must explain:

| Field | Description |
|-------|-------------|
| Action | What action is proposed |
| Reason | Why the action is needed |
| Subsystem | Which subsystem initiated it |
| Objective | Which objective it belongs to |
| Resources Affected | What files, services, or data are impacted |
| Consequences | What happens if approved |
| Reversible | Whether the action can be undone |
| Request ID | Unique identifier for tracking |

## UI Behavior

1. Pending requests displayed in a table with: Request ID, Action, Subsystem, Objective, Resources, Status
2. User selects a request and clicks "Approve Selected" or "Reject Selected"
3. A PermissionPrompt dialog shows full details before confirming
4. Approval/rejection is sent to BackendClient
5. Authorization history displayed in a separate table
6. Missing response is never treated as approval

## PermissionPrompt Dialog

The PermissionPrompt component (`widgets/components/permission_prompt.py`) displays:

- Header: "Authorization Required" with warning that missing response is not approval
- Action details card: Action, Subsystem, Objective, Request ID, Resources Affected, Consequences, Reversible
- Reason: Why the action is needed
- Warning: "A missing response is NOT treated as approval"
- Buttons: Approve (primary) / Reject (secondary)

## Backend Integration

Authorization requests flow through BackendClient:

- `get_authorization_requests()` — retrieve pending requests
- `get_authorization_history()` — retrieve past decisions
- `approve_authorization(request_id)` — approve a request
- `reject_authorization(request_id)` — reject a request

BackendClient enforces authorization before executing consequential operations. Desktop does not bypass backend authorization.

## Files Created

- `arrc/desktop/views/authorization_center_view.py` — Authorization Center view
- `arrc/desktop/widgets/components/permission_prompt.py` — PermissionPrompt dialog component

### Modified Files
- None
