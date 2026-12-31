# Intent Engineering System (IES)

**Project:** swarm_gateway (ARRC)
**Milestone:** NG3 — Project Intelligence & Agent Capabilities (Prompt 1 of 2)
**Subsystem:** IES (Intent Engineering System)
**Status:** Implemented (NG3 Prompt 1)

## 1. Purpose

IES translates a user's natural-language objective into a structured,
validated, traceable EngineeringSpecification. It answers:

    WHAT does the user actually want ARRC to accomplish?

IES makes ARRC capable of understanding software-engineering objectives
before execution begins, rather than treating objectives as opaque task
strings. It is a foundational intelligence subsystem for the future
M-Ma'ed collective engineering system.

## 2. Architectural Context

IES sits between the user/Kilo and AWE (Adaptive Workflow Engine):

```
HUMAN/KILO → IES → EngineeringSpecification → AWE → WorkflowGraph → Orchestrator
```

IES integrates with:
- **PIS** — retrieves project context (repository structure, conventions,
  existing tests) to inform specification quality.
- **ACTIS** — not directly required for intent parsing, but capabilities
  inform what is realistically achievable.
- **Orchestrator** — receives approved specifications and workflow plans
  for execution.
- **ResourceGovernor** — not directly involved in IES (inference is
  deterministic/rule-based in Prompt 1).

IES does **not** execute engineering tasks and does **not** bypass security
boundaries. All model inference (if used in future prompts) routes through
LiteLLM; Prompt 1 uses deterministic, rule-based processing to preserve
the $0 inference policy.

## 3. What Is Implemented (NG3 Prompt 1)

- `arrc/intent/__init__.py` — package entry point
- `arrc/intent/specification.py` — `EngineeringSpecification` model,
  lifecycle stages (`ApprovalStatus`), requirement/constraint/assumption/
  unknown/risk data models, transition validation
- `arrc/intent/engine.py` — `IntentEngine`: the full processing pipeline
  (ingestion, context acquisition, requirement extraction, constraint
  identification, ambiguity detection, assumption generation, acceptance
  criteria, risk identification, validation, readiness assessment)
- `arrc/intent/modes.py` — `InteractionMode` (Direct/Guided/Expert),
  `ModeConfiguration`, `ModeSelector`, mode decision/result models
- `arrc/intent/clarification.py` — `ClarificationPolicy`,
  `ClarificationNeed`, `ClarificationSession` — distinguishes safe
  inference from consequential ambiguity
- `arrc/intent/persistence.py` — `IntentStore`: SQLite persistence with
  additive migrations (v32–v35), layered on the existing ARRC database
- `arrc/intent/events.py` — `ISEventEmitter`: event emission via the
  existing ARRC `EventRecorder` (no duplicate event system)
- Tests: `tests/test_ng3_intent.py`

## 4. Engineering Specification Model

`EngineeringSpecification` is a typed dataclass with:

| Field | Purpose |
|---|---|
| specification_id | Stable identifier |
| original_objective / normalized_objective | Raw and normalized objective text |
| project_id | Link to PIS project |
| objective_category | Bug fix, feature, greenfield, etc. |
| requested_outcome | What the user wants |
| functional_requirements / non_functional_requirements | Typed requirements with source (stated/inferred) |
| technical_constraints / operational_constraints | Constraints with source and confidence |
| acceptance_criteria | Success criteria |
| expected_deliverables | Expected output artifacts |
| assumptions / unresolved_questions / identified_risks | Explicit uncertainty tracking |
| confidence / provenance | Overall confidence and how the spec was established |
| approval_status | DRAFT → ... → APPROVED → COMPLETED lifecycle |
| clarification_questions / answers_received | Guided-mode Q&A |
| version / supersedes / superseded_by | Revision history |

## 5. Intent Processing Pipeline

1. **Objective ingestion** — validate input, record provenance
2. **Context acquisition** — retrieve PIS project intelligence (best-effort)
3. **Requirement extraction** — distinguish stated vs inferred
4. **Constraint identification** — technical, operational, resource, security
5. **Ambiguity detection** — identify missing information
6. **Assumption generation** — mark assumptions as unconfirmed
7. **Acceptance criteria construction** — derive from requirements
8. **Risk and dependency identification** — identify risks and dependencies
9. **Specification validation** — deterministic validation
10. **Readiness assessment** — determine if ready for AWE planning

All analysis is deterministic (stdlib-based); no model inference is required
in Prompt 1.

## 6. Interaction Modes

| Mode | Behavior |
|---|---|
| **Direct** | Clear objectives; infer low-risk defaults; avoid questioning; auto-approve if confidence >= threshold |
| **Guided** | Ambiguous objectives; ask targeted questions; update spec as answers arrive |
| **Expert** | Technical users; expose all assumptions/trade-offs; require explicit approval |

Mode selection is configurable and persistable. Explicit user preference
takes priority over defaults.

## 7. Clarification Policy

Distinguishes:
- **Safe to infer** — reversible implementation details, naming conventions,
  low-risk defaults, discoverable repository info
- **Investigate before asking** — existing architecture, dependencies,
  conventions, runtime capabilities, tests, config (via PIS)
- **Requires user clarification** — materially different interpretations,
  scope changes, irreversible actions, unclear security/data requirements
- **Requires user authorization** — security-sensitive, data-handling

IES never invents user approval and never asks about information PIS can
establish from repository evidence.

## 6. Specification Lifecycle

| State | Meaning |
|---|---|
| DRAFT | Initial specification |
| PROCESSING | Being processed |
| NEEDS_CLARIFICATION | User input required |
| READY_FOR_REVIEW | Ready for QA/orchestrator review |
| APPROVED | Approved for execution |
| SUPERSEDED | Replaced by a newer revision |
| REJECTED | Rejected |
| COMPLETED | Execution finished |

Terminal states cannot be re-entered. Revision history and provenance are
preserved; a changed objective produces a traceable revision, not a silent
overwrite.

## 7. Persistence

`IntentStore` persists specifications to SQLite via additive migrations
(v32–v35), layered on the existing ARRC database. No existing tables are
modified or dropped. Redis is not introduced; IES durable state lives in
SQLite.

## 8. Observability

IES reuses the existing ARRC `EventRecorder` (SQLite) via `ISEventEmitter`.
Events emitted: `intent.submitted`, `intent.specification_generated`,
`intent.clarification_required`, `intent.specification_revised`,
`intent.specification_approved`, `intent.specification.superseded`,
`intent.specification.rejected`, `intent.specification.completed`. No
duplicate event system.

## 9. Performance Measurements (real)

Intel Celeron N4120, ~8 GB RAM, eMMC, Linux Mint, Python 3.14:

| Measurement | Value |
|---|---|
| IES+AWE module import | < 1 ms |
| IES objective processing (avg) | ~168 ms |
| RSS | ~37 MB |

No invented numbers.

## 10. Constraints Preserved

- One central Orchestrator (IES does not execute)
- One primary ARRC MCP server
- Maximum seven agents (IES does not spawn agents)
- LiteLLM sole inference gateway (IES uses deterministic processing;
  no inference calls in Prompt 1)
- No Docker or Kubernetes
- Redis + SQLite infrastructure
- No destructive migrations
- No commits or pushes
