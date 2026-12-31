# Security & Resource Boundaries — ARRC 2.3.0

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 2 of 2

## Security Model

### Defense in Depth

ARRC uses multiple layers of security:

1. **PermissionService** — Server-side role→tool authorization
2. **ResourceGovernor** — Admission control, 7-agent cap, concurrency limits
3. **ACTIS** — Capability and tool contract enforcement
4. **EWIS** — Workspace isolation and ownership
5. **CEFS** — Verification and evidence integrity
6. **ELRS** — Audit trail and provenance

### Permission Boundaries

| Layer | Enforces | Scope |
|-------|----------|-------|
| PermissionService | Tool access | Role → allowed tools |
| ResourceGovernor | Agent count, concurrency | Max 7 agents, max tool executions |
| ACTIS | Capability contracts | Tool signature, parameters |
| EWIS | Workspace ownership | File writes respect ownership |
| CEFS | Verification policy | Mandatory gates cannot be bypassed |
| ELRS | Replay safety | Unsafe operations cannot auto-replay |

### Agent Permission Model

- Agents cannot acquire permissions outside their authorized configuration
- Agent configuration snapshots are immutable
- Permission boundaries are enforced at tool execution time
- Tool execution passes through ACTIS gateway
- Workspace writes respect EWIS ownership restrictions

### Secret Management

- No API keys, secrets, or credentials stored in ledger records
- `_redact_secrets()` patterns applied to sensitive data (nvapi_*, rc_live_*, sk-*, AIza*)
- `get_safe_config()` only returns non-secret configuration values
- Secrets never exposed through Desktop views
- LiteLLM API keys managed by Kilo; Desktop never sees them

### Replay Safety

| Classification | Auto-Replay | Authorization Required |
|---------------|-------------|----------------------|
| SAFE_TO_REPLAY | Yes | No |
| SAFE_WITH_VALIDATION | Yes (with validation) | No |
| REQUIRES_AUTHORIZATION | No | Yes |
| NOT_REPLAYABLE | No | N/A (blocked) |
| UNKNOWN_SAFETY | No | N/A (blocked) |

### Destructive Operations

- No automatic repository reset
- No automatic Git commit or push
- No automatic destructive rollback
- Database migrations require authorization
- External API calls cannot be automatically replayed

## Resource Boundaries

### Agent Concurrency

- Maximum 7 agents (including Orchestrator)
- Maximum 6 worker agents
- ResourceGovernor enforces admission control
- Desktop shows current count in Engineering Team view

### Model Requests

- Maximum 7 concurrent model requests
- Rate limiting: 100 RPM
- ResourceGovernor tracks and enforces limits

### Tool Executions

- Maximum 5 concurrent tool executions
- Bounded by ResourceGovernor
- Timeout policies configurable

### Queue Limits

- Maximum 100 queued tasks
- Lease TTL: 300 seconds
- Heartbeat interval: 30 seconds

### Safety Margin

- 0.9 (90% resource utilization threshold)

## Database Integrity

### Migration Safety

- All migrations are additive (no existing tables modified or dropped)
- Schema version tracked via PRAGMA user_version
- Migrations tested against existing data
- Reversible where practical

### Event Persistence

- Transactional writes for logically atomic operations
- Duplicate detection via INSERT OR IGNORE on event_id
- Sequence validation for event ordering
- Process interruption handled gracefully

### Checkpoint Integrity

- SHA-256 integrity hash on checkpoint content
- Integrity verified on every validation
- Corrupted checkpoints rejected with explicit reasons

## Audit & Accountability

### Event Recording

- All execution events recorded through ELRS
- Correlation IDs link related events across subsystems
- Causation IDs track direct causation chains
- Provenance links actions to agents, tools, changes, evidence

### Audit Findings

| Severity | Meaning | Action |
|----------|---------|--------|
| Critical | Unrecovered failure, missing authorization | Immediate intervention |
| High | Missing verification, missing correlation ID | Review before proceeding |
| Medium | Missing sequence numbers, inferred provenance | Investigate |
| Low | Informational | Monitor |

### Failed Subsystem Behavior

- A failed subsystem cannot fabricate successful completion
- Failed tasks are NOT marked as completed
- Partial failures remain visible in ELRS
- Cancellation cleans up owned resources
