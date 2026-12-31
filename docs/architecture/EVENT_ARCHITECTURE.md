# Event Architecture

**Project:** swarm_gateway (ARRC)
**Milestone:** NG1 — Core Architecture, Contracts & Performance Foundations (Prompt 1)
**Source of truth:** `arrc/engineering/events.py`

NG1 subsystems communicate through a common typed event envelope rather than
tight coupling. Events are *data*; subscription/dispatch is left to the
consumer. No new event broker is introduced.

## Event envelope (`EventEnvelope`)

Every event carries a stable envelope:

| Field | Type | Description |
|---|---|---|
| `event_id` | `ExecutionEventID` | Stable unique id; idempotency key |
| `event_type` | `str` | Human-readable type within a category |
| `event_version` | `int` | Payload schema version (enables migration) |
| `timestamp` | `str` | ISO-8601 UTC |
| `source_subsystem` | `str` | Owning subsystem (e.g. `ies`, `awe`, `pis`) |
| `project_id` | `ProjectID` (optional) | Owning project |
| `objective_id` | `ObjectiveID` (optional) | Owning objective |
| `execution_session_id` | `ExecutionSessionID` (optional) | Owning execution session |
| `correlation_id` | `str` (optional) | Cross-subsystem trace identifier |
| `payload` | `dict` | Structured event data (JSON-serializable) |
| `provenance` | `str` | How the event data was established |

## Event categories

One category per subsystem responsibility:

`intent`, `workflow`, `project_intelligence`, `agent_configuration`,
`agent_lifecycle`, `capability_execution`, `collaboration`, `workspace`,
`integration`, `verification`, `recovery`, `execution_history`.

## Construction

Use `new_event(...)` to build an envelope with a generated id and timestamp.
Event type → category mapping is in `category_for()`; unknown types default
to `execution_history`.

## Integration with existing observability

NG1 reuses the existing ARRC observability infrastructure
(`arrc.core.observability.EventRecorder`, SQLite-backed, best-effort,
secret-redacting) as the durable backend — no duplicate event system.

`EventEnvelopeAdapter` converts bidirectionally:

- `to_observability_event(envelope)` → Core `ObservabilityEvent` (NG1 fields
  folded into `metadata` so nothing is lost). Per the Core contract,
  `ObservabilityEvent.metadata` is a **pre-serialized JSON string**, so the
  adapter serializes the NG1 payload + provenance metadata with `json.dumps`
  before storing. `metadata` is therefore a string in Core storage, not a
  live dict.
- `from_observability_event(event)` → NG1 `EventEnvelope` (parses the JSON
  `metadata` back into a dict).

This lets NG1 subsystems publish durable events to the same SQLite store
used by Core.

## Event ownership

| Category | Owning subsystem | Example event types |
|---|---|---|
| intent | IES | `intent.received`, `intent.specification_created` |
| workflow | AWE | `workflow.planned`, `workflow.adapted` |
| project_intelligence | PIS | `project.discovered`, `project.model_updated` |
| agent_configuration | ACS | `agent_configuration.resolved` |
| agent_lifecycle | Core / AgentRegistry | `agent.spawned`, `agent.completed` |
| capability_execution | ACTIS | `capability.registered`, `capability.executed` |
| collaboration | M-Ma'ed | `collaboration.requested`, `contribution.tracked` |
| workspace | EWIS | `workspace.created`, `workspace.conflict_detected` |
| integration | EWIS | `integration.requested`, `integration.merged` |
| verification | CEFS | `verification.run_completed`, `verification.regression_found` |
| recovery | Core / recovery policy | `recovery.attempted`, `recovery.exhausted` |
| execution_history | ELRS | `execution.session_started`, `execution.checkpoint` |

## Durability and ordering

- Event recording is best-effort: an observability failure never corrupts
  task execution and never raises to the caller (matches existing Core
  behavior).
- Duplicate `event_id`s are ignored idempotently.
- No guaranteed global ordering; `correlation_id` provides traceability
  across subsystems.

## Status

Implemented and covered by tests (`tests/test_ng1_events.py`). The adapter
read path is implemented; the write path (publishing NG1 events to SQLite
from subsystem code) is wired in Prompt 2 as subsystems are implemented.
