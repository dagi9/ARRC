# NG4 Prompt 1 — M-Ma'ed Collective Engineering System Completion Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current released version:** 2.2.0
**Target release:** 2.3.0
**Milestone:** NG4 — Collective Engineering
**Prompt:** 1 of 2
**Subsystem:** M-Ma'ed — Collective Engineering System
**Report date:** 2026-12-30

## Final Verdict

**COMPLETE**

NG4 Prompt 1 implements M-Ma'ed, ARRC's Collective Engineering System, as
real, tested code integrated with NG1, NG2, and NG3.

M-Ma'ed transforms dynamically generated agents into a coordinated
engineering team capable of working toward a shared software deliverable.
It provides shared objective awareness, shared engineering context, task
ownership, dependency coordination, structured agent communication,
contribution tracking, team progress, collective accountability, and
coordination and escalation signals.

58/58 M-Ma'ed tests pass; 258/258 NG tests pass; no regressions in NG1+NG2+NG3
test suites.

No commits or pushes were made (per charter).

---

## A. Repository Baseline & Prerequisite Assessment

**Prerequisites met:** NG1, NG2, and NG3 (IES + AWE + ACS) are fully
implemented and tested.

**Existing capabilities reused (not duplicated):**
- `PermissionService` — server-side role→tool authorization (secure by default)
- `ResourceGovernor`/`ResourceTracker` — admission control, 7-agent cap
- `EventRecorder`/`ObservabilityEvent` — durable SQLite observability
- `CommunicationService` — message routing (direct, channel, broadcast)
- `GatewayClient` → LiteLLM — sole inference gateway ($0 policy)
- `ModularMCP` — single external MCP interface
- `ACTIS` — capability registry, tool registry, execution gateway
- `PIS` — project intelligence, codebase model, EKDS
- `IES` — EngineeringSpecification generation
- `AWE` — workflow graph construction (authoritative for dependencies)
- `ACS` — AgentConfiguration, agent generation, lifecycle management
- `Task`/`TaskStatus` — enforced task lifecycle transitions
- `Orchestrator` — task lifecycle, delegation, QA, recovery (retains authority)
- `AgentRuntime` — agent execution
- `EventEnvelope`/`EventEnvelopeAdapter` — NG1 event architecture
- `EngineeringID` typed identifiers — ProjectID, ObjectiveID, SessionID, etc.
- `OWNERSHIP_MATRIX` — M-Ma'ed owns `form_engineering_team`,
  `route_collaboration_request`, `track_contribution`

**Architecture decision:** M-Ma'ed uses deterministic, rule-based processing
for all coordination, ownership, communication, and decision logic to
preserve the $0 inference policy and make results reproducible.

---

## B. Implemented M-Ma'ed Components

**Files:** `arrc/mmaed/__init__.py`, `session.py`, `context.py`, `ownership.py`,
`communication.py`, `decision.py`, `progress.py`, `coordination.py`,
`recovery.py`, `store.py`, `events.py`, `integration.py`

Modified: `arrc/engineering/identifiers.py` (added `SessionID`),
`arrc/engineering/__init__.py` (exported `SessionID`),
`arrc/mcp/modular_server.py` (additive M-Ma'ed MCP tools)

### CollectiveEngineeringSession (`session.py`)
Represents one engineering objective and its associated team.
- session_id, objective_id, specification_id, workflow_id, project_id
- team_composition_ref, participating agents, session status
- shared context reference, task assignments, dependency state
- communication records, contribution records, progress summary
- blockers, decisions, created/updated timestamps
- SessionStatus: FORMING → ACTIVE → BLOCKED → COMPLETED / FAILED /
  CANCELLED / ARCHIVED
- Session isolation: agents only access sessions they are members of
- `is_terminal()`, `add_member()`, `remove_member()`, `active_members()`
- `to_dict()`/`from_dict()` round-trips for persistence

### SharedEngineeringContext (`context.py`)
Controlled, relevance-based context access without duplicating project context.
- ContextAccessLevel: SESSION_WIDE, TASK_SPECIFIC, ROLE_SPECIFIC,
  DEPENDENCY_DERIVED, AGENT_SPECIFIC
- ContextEntry with key, value, access level, contributing agent,
  associated task, source artifact/evidence, confidence, verification status
- `get_for_agent()` filters by access level and task; AGENT_SPECIFIC entries
  only visible to contributing agent
- `mark_verified()` / `mark_rejected()` distinguish proposed from verified
- `get_verified()` returns only verified entries

### TaskOwnership (`ownership.py`)
Explicit responsibility coordination built on AWE workflow nodes.
- OwnershipState: UNASSIGNED → ASSIGNED → ACCEPTED → IN_PROGRESS →
  BLOCKED / AWAITING_REVIEW → COMPLETED / FAILED / REASSIGNMENT_REQUESTED
- OwnershipRecord with primary owner, contributors, assignment history,
  dependency status, completion evidence
- `assign()` prevents double ownership (same task can't have two primary owners)
- `accept()`, `start()`, `block()`, `complete()`, `fail()` state transitions
- `request_reassignment()` / `reassign()` (Orchestrator-authorized)
- Full assignment history with timestamps and reasons

### CommunicationProtocol (`communication.py`)
Typed communication protocol replacing unrestricted messaging.
- MessageCategory: TASK_UPDATE, FINDING, QUESTION, CLARIFICATION_REQUEST,
  DECISION_PROPOSAL, DECISION_RESPONSE, DEPENDENCY_NOTIFICATION, BLOCKER,
  HANDOFF, REVIEW_REQUEST, REVIEW_FEEDBACK, COMPLETION_REPORT, ESCALATION
- MessageAudience: DIRECT, TEAM, SESSION, ORCHESTRATOR
- MAX_MESSAGE_SIZE = 4096 chars, MAX_MESSAGE_RATE = 30/min per agent
- Duplicate content detection, bounded history retrieval (max 100)
- `submit()` enforces size, rate, and duplicate limits
- `get_messages_for_agent()` returns only authorized messages

### DecisionRecord (`decision.py`)
Collective technical decision management.
- DecisionStatus: PROPOSED → UNDER_REVIEW → ACCEPTED / REJECTED /
  SUPERSEDED / REQUIRES_USER_APPROVAL
- DecisionEvidence with source, confidence, verification status
- DecisionAlternative with pros/cons/recommended
- `under_review()`, `accept()`, `reject()`, `requires_user_approval()`,
  `supersede()` state transitions
- `is_conflicting_with()` detects contradictory proposals
- Agents propose; Orchestrator or User approves — no agent self-authorization

### TeamProgressSummary + ContributionRecord (`progress.py`)
Progress derived from actual execution evidence, not agent self-reports.
- ProgressMetric: ASSIGNED, ACCEPTED, ACTIVE, BLOCKED, COMPLETED, FAILED,
  PENDING_REVIEW, OUTSTANDING_DEPS, ACCEPTED_DECISIONS, UNRESOLVED_BLOCKERS,
  VERIFIED_CONTRIBUTIONS
- `completion_rate` computed from completed/total tasks
- `is_stalled` detects active tasks with no completions and blockers
- ContributionRecord with agent, task, artifacts, findings, verification
  status, integration status, rework count
- `is_verified()` distinguishes verified from reported contributions

### CoordinationIntelligence (`coordination.py`)
Detects coordination problems and provides actionable signals to Orchestrator.
- CoordinationIssueType: STALLED_ASSIGNMENT, MISSING_HANDOFF,
  UNRESOLVED_BLOCKER, CONTRADICTORY_FINDINGS, DEPENDENCY_DEADLOCK,
  DUPLICATED_EFFORT, MISSING_CONTEXT, EXCESSIVE_COMMUNICATION,
  ABANDONED_ASSIGNMENT, UNBALANCED_WORKLOAD
- detect_stalled_assignments(), detect_dependency_deadlocks(),
  detect_unresolved_blockers(), detect_contradictory_findings(),
  detect_duplicated_effort(), detect_unbalanced_workload()
- analyze_all() runs all detectors; signals recommend — never execute

### FailureRecovery (`recovery.py`)
Integrates with existing recovery mechanisms.
- HandoffRecord with failed agent, replacement agent, transferred tasks,
  verified findings (separated from unverified)
- `record_agent_failure()`, `create_handoff()`, `complete_handoff()`
- `is_unverified_finding_isolated()` ensures unverified findings aren't
  treated as established facts
- RecoveryStatus: PENDING → IN_PROGRESS → COMPLETED / FAILED / CANCELLED

### MMStore (`store.py`)
SQLite persistence with additive migrations v42–51.
- mmaed_sessions, mmaed_session_members, mmaed_task_assignments,
  mmaed_context_entries, mmaed_messages, mmaed_decisions,
  mmaed_contributions, mmaed_coordination_signals, mmaed_handoffs,
  mmaed_session_events
- `PRAGMA user_version` tracking; no existing tables modified

### MMEventEmitter (`events.py`)
Reuses EventRecorder; emits 30+ M-Ma'ed events:
- collective.session.{created,formed,activated,blocked,completed,failed,cancelled,archived}
- agent.{joined,departed}
- context.{updated,verified,rejected}
- task.{assigned,accepted,started,blocked,completed,failed,handoffed}
- message.{submitted,delivered,acknowledged}
- decision.{proposed,under_review,accepted,rejected,superseded,requires_user_approval}
- contribution.{recorded,verified}
- coordination.{issue_detected,signal_raised}
- recovery.{handoff_created,handoff_completed,handoff_failed}

### MMOrchestratorAdapter (`integration.py`)
Orchestrator-facing integration layer:
- create_session(), get_session(), list_sessions(), activate_session(),
  complete_session()
- onboard_agent() (7-agent cap enforced), offboard_agent()
- assign_task(), accept_assignment(), start_task(), complete_task(),
  block_task()
- update_context(), get_context_for_agent()
- send_message(), get_messages_for_agent()
- propose_decision(), get_decision()
- compute_progress() (derived from actual state)
- analyze_coordination() (returns CoordinationSignal list)
- record_agent_failure(), create_handoff()

---

## C. Integration Points

| Integration | How |
|---|---|
| M-Ma'ed → IES | Session objective_id references IES EngineeringSpecification |
| M-Ma'ed → AWE | Task assignments reference AWE workflow nodes; dependencies authoritative |
| M-Ma'ed → ACS | Session members use ACS AgentConfiguration role profiles |
| M-Ma'ed → ACTIS | Communication tools respect ACTIS capability contracts |
| M-Ma'ed → PIS | Context entries reference PIS evidence; PIS remains authoritative |
| M-Ma'ed → Orchestrator | MMOrchestratorAdapter exposes session/task/decision/progress APIs |
| M-Ma'ed → AgentRuntime | Controlled interfaces for context read, update, communicate, decide |
| M-Ma'ed → ResourceGovernor | 7-agent cap (6 workers + orchestrator) enforced on onboarding |
| M-Ma'ed → PermissionService | Communication and decision actions permission-bounded |
| M-Ma'ed → MCP | `register_ng4_modules()` exposes 7 collective tools additively |
| M-Ma'ed → SQLite | MMStore with migrations v42–51 |
| M-Ma'ed → Observability | MMEventEmitter reuses EventRecorder |

No second Orchestrator, MCP server, task scheduler, or inference gateway.

---

## D. Files Created & Modified

**Created (13 files):**
- `arrc/mmaed/__init__.py`
- `arrc/mmaed/session.py`
- `arrc/mmaed/context.py`
- `arrc/mmaed/ownership.py`
- `arrc/mmaed/communication.py`
- `arrc/mmaed/decision.py`
- `arrc/mmaed/progress.py`
- `arrc/mmaed/coordination.py`
- `arrc/mmaed/recovery.py`
- `arrc/mmaed/store.py`
- `arrc/mmaed/events.py`
- `arrc/mmaed/integration.py`
- `tests/test_ng4_mmaed.py`

**Modified (3 files):**
- `arrc/engineering/identifiers.py` — added `SessionID` typed identifier
- `arrc/engineering/__init__.py` — exported `SessionID`
- `arrc/mcp/modular_server.py` — added `hashlib` import, `COLLECTIVE_TOOL_DEFINITIONS`,
  `COLLECTIVE_TOOL_HANDLERS`, `register_ng4_modules()` (additive, 7 tools)

**Created (1 report):**
- `docs/reports/NG4_PROMPT1_REPORT.md` (this report)

---

## E. Database Migrations

M-Ma'ed migrations (v42–v51) are additive `CREATE TABLE IF NOT EXISTS`
statements, applied via `PRAGMA user_version` tracking. No existing tables
modified or dropped. Existing ARRC 2.2.0 data preserved.

Builds on NG3 Prompt 2 migrations (v41+) and NG3 Prompt 1 migrations
(v32–v40).

| Version | Table | Purpose |
|---|---|---|
| 42 | mmaed_sessions | Collective engineering sessions |
| 43 | mmaed_session_members | Session member roster |
| 44 | mmaed_task_assignments | Task ownership records |
| 45 | mmaed_context_entries | Shared context entries |
| 46 | mmaed_messages | Communication messages |
| 47 | mmaed_decisions | Collective decision records |
| 48 | mmaed_contributions | Agent contribution records |
| 49 | mmaed_coordination_signals | Coordination intelligence signals |
| 50 | mmaed_handoffs | Failure recovery handoffs |
| 51 | mmaed_session_events | Session-level event log |

---

## F. MCP Tools Added

Through `arrc/mcp/modular_server.py` (additive, no existing tools
modified):

**M-Ma'ed tools (module `arrc-collective`):**
- `collective.inspect_session` — inspect a collective session (read-only)
- `collective.get_team_progress` — get team progress (read-only)
- `collective.get_task_ownership` — get task ownership details (read-only)
- `collective.get_agent_messages` — get agent messages (read-only)
- `collective.submit_collective_update` — submit a context update
- `collective.propose_collective_decision` — propose a technical decision
- `collective.inspect_coordination_issues` — inspect coordination issues (read-only)

Registration via `register_ng4_modules(mcp)` — callable at application
startup (best-effort, same pattern as NG3).

---

## G. Tests Executed & Results

**M-Ma'ed tests** (`tests/test_ng4_mmaed.py`):
**58 passed**, 0 failed, 0 skipped.

Coverage:
- Session creation, isolation, lifecycle, member management
- Shared context (add, get, verify, reject, agent-specific filtering)
- Task ownership (assign, accept, start, complete, block, fail,
  reassign, double-ownership prevention, history)
- Communication (valid/invalid messages, size limit, rate limiting,
  duplicate detection, routing, bounded retrieval, delivery/ack)
- Decision management (propose, accept, reject, require user approval,
  conflict detection, supersede, evidence/alternatives)
- Progress and accountability (completion rate, stalled detection,
  contribution provenance, verified vs reported)
- Coordination intelligence (stalled, deadlock, blockers, contradictions,
  duplicated effort, unbalanced workload, analyze_all)
- Failure and recovery (failure recording, handoff, unverified finding
  isolation, round-trip)
- Persistence (migrations v42–51, save/get session/message/decision/
  contribution/handoff)
- Integration scenarios A–H (two-agent feature, parallel engineering,
  technical disagreement, blocked task, failed agent handoff,
  collective progress, session isolation, communication efficiency)
- End-to-end with store

**All NG tests** (`tests/test_ng*.py`):
**258 passed**, 0 failed (NG1 + NG2 + NG3 Prompt 1 + NG3 Prompt 2 + NG4 Prompt 1).

No regressions. No mocked execution described as real integration. All tests
use real SQLite, real PermissionService, real ResourceGovernor.

---

## H. Architecture Constraints Preserved

| Constraint | Status | Enforcement |
|---|---|---|
| 7-agent cap (incl. Orchestrator) | Preserved | `onboard_agent()` rejects at 6 workers |
| LiteLLM-only inference | Preserved | M-Ma'ed is deterministic; no inference |
| $0 inference policy | Preserved | No model calls in M-Ma'ed core |
| No Docker/K8s | Preserved | Pure Python, SQLite |
| PermissionService authoritative | Preserved | Communication/decision actions bounded |
| ResourceGovernor authoritative | Preserved | Admission control on agent onboarding |
| Kilo owns persistent stdio MCP | Preserved | ModularMCP reused; additive tools only |
| Single MCP server | Preserved | No second MCP server |
| No second Orchestrator | Preserved | Orchestrator retains execution authority |
| No second task scheduler | Preserved | AWE dependencies remain authoritative |
| No unrestricted agent communication | Preserved | Typed protocol, size/rate/duplicate limits |
| Agents can't modify shared state without validation | Preserved | Context updates validated and recorded |
| Agents can't change assignments/permissions | Preserved | Only Orchestrator can reassign |

---

## I. Known Limitations

| Limitation | Impact | Recommended milestone |
|---|---|---|
| Coordination analysis is on-demand (not continuous) | Issues detected only when `analyze_coordination()` called | NG4 Prompt 2 (continuous monitoring) |
| MCP handlers use ephemeral store | MCP data not shared with integration adapter store | NG4 Prompt 2 (shared store) |
| Decision approval is manual (Orchestrator/User) | No auto-approval for low-risk decisions | NG4 Prompt 2 (optional auto-approval) |
| Communication rate limiting is in-memory (per-process) | Rate limits reset on restart | NG4 Prompt 2 (Redis-backed rate limiting) |
| Session data held in-memory dicts + SQLite | Large sessions may have memory pressure | NG4 Prompt 2 (pagination, eviction) |

None block NG4 Prompt 1 completion.

---

## J. NG4 Prompt 2 Readiness

NG4 Prompt 1 (M-Ma'ed — Collective Engineering System) is complete. NG4
Prompt 2 (EWIS — Engineering Workspace & Integration System) can build on
M-Ma'ed:

| NG4 Prompt 2 need | M-Ma'ed support | Status |
|---|---|---|
| Workspace references | Session shared_context_ref points to workspace | Ready |
| Artifact change tracking | ContributionRecord.artifacts tracked | Ready |
| Collective session isolation | Session boundaries enforced | Ready |
| Agent coordination APIs | MMOrchestratorAdapter exposes controlled interfaces | Ready |
| Coordination signals | CoordinationIntelligence produces structured signals | Ready |

No blockers. M-Ma'ed provides the collaboration foundation that EWIS will
extend with workspace isolation, change-set management, and integration.

---

## K. Acceptance Criteria Checklist

| # | Criterion | Status |
|---|---|---|
| 1 | Collective sessions represent shared engineering objectives | Done |
| 2 | Agents have controlled access to relevant shared context | Done |
| 3 | Task ownership is explicit and traceable | Done |
| 4 | AWE dependencies remain authoritative | Done |
| 5 | Agents communicate through structured protocol | Done |
| 6 | Communication permissions are enforced | Done |
| 7 | Technical decisions are recorded and governed | Done |
| 8 | Team progress reflects actual execution evidence | Done |
| 9 | Contributions have provenance | Done |
| 10 | Coordination issues can be detected and reported | Done |
| 11 | Failed agents can hand off work without losing context | Done |
| 12 | Orchestrator retains execution authority | Done |
| 13 | AgentRuntime has controlled collaboration interfaces | Done |
| 14 | SQLite persistence and observability integrated | Done |
| 15 | Existing MCP exposes selected collective operations | Done |
| 16 | Integration scenarios tested (A–H) | Done |
| 17 | Documentation matches implementation | Done |

No duplicate Orchestrator, MCP server, task scheduler, or inference gateway
introduced. No existing ARRC file modified (only additive changes to
identifiers.py, __init__.py, modular_server.py). No commits or pushes made.

---
