# Engineering Specification Model

**Project:** swarm_gateway (ARRC)
**Subsystem:** IES — Intent Engineering System
**Status:** Implemented (NG3 Prompt 1)

## 1. Purpose

`EngineeringSpecification` is the canonical structured representation of a
user's engineering objective. It translates natural-language intent into a
form that downstream subsystems (AWE, ACTIS, Orchestrator) can act on.

## 2. Data Model

| Field | Type | Purpose |
|---|---|---|
| specification_id | str | Stable identifier |
| original_objective | str | Raw user objective |
| normalized_objective | str | Whitespace-normalized objective |
| project_id | ProjectID (optional) | Link to PIS project |
| objective_category | SpecificationCategory | Bug fix, feature, greenfield, etc. |
| requested_outcome | str | What the user wants |
| functional_requirements | list[Requirement] | Stated/inferred functional reqs |
| non_functional_requirements | list[Requirement] | Non-functional reqs |
| technical_constraints | list[Constraint] | Technical constraints |
| operational_constraints | list[Constraint] | Operational constraints |
| user_preferences | dict | User preferences |
| acceptance_criteria | list[str] | Success criteria |
| expected_deliverables | list[str] | Expected output artifacts |
| dependencies | list[str] | Dependencies |
| assumptions | list[Assumption] | Explicit assumptions (unconfirmed) |
| unresolved_questions | list[Unknown] | Open questions |
| identified_risks | list[Risk] | Identified risks |
| scope_boundaries | dict | Scope boundaries |
| confidence | float (0-1) | Overall spec confidence |
| provenance | str | How spec was established |
| created_at / updated_at | str | Timestamps |
| version | int | Specification version |
| approval_status | ApprovalStatus | Lifecycle state |
| clarification_questions | list[str] | Guided-mode questions |
| answers_received | dict | User answers |
| superseded_by / supersedes | str | Revision links |

## 3. Supporting Models

- **Requirement** — requirement_id, description, category, source (stated/inferred), acceptance_criterion, confidence, provenance
- **Constraint** — constraint_id, description, category, source, confidence
- **Assumption** — assumption_id, description, rationale, confidence, requires_confirmation
- **Unknown** — unknown_id, question, importance, affects
- **Risk** — risk_id, description, severity, mitigation

## 4. Provenance & Confidence

Every requirement, constraint, assumption, and unknown carries:
- **source** — stated (from objective text), inferred (derived), assumed
- **confidence** — 0.0–1.0
- **provenance** — how the information was established

A model-generated hypothesis never silently becomes a confirmed user
requirement. Stated requirements are clearly separated from inferred ones.

## 5. Serialization

`to_dict()` / `from_dict()` provide full JSON-serializable round-trips for
SQLite persistence and API exchange.

## 6. Lifecycle

Specification lifecycle states:
`draft → specified → planned → executing → verifying → completed / failed / cancelled`

Terminal states cannot be re-entered. Revision history is preserved via
`supersedes` / `superseded_by` links and version numbers.
