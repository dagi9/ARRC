# Intent Processing & Clarification

**Project:** swarm_gateway (ARRC)
**Subsystem:** IES — Intent Engineering System
**Status:** Implemented (NG3 Prompt 1)

## 1. Intent Processing Pipeline

IES processes a user objective through 10 stages:

1. **Objective ingestion** — validate input, record provenance
2. **Context acquisition** — retrieve PIS project intelligence (best-effort)
3. **Requirement extraction** — distinguish stated vs inferred requirements
4. **Constraint identification** — technical / operational / resource / security
5. **Ambiguity detection** — identify missing information
6. **Assumption generation** — mark assumptions as unconfirmed
7. **Acceptance criteria construction** — derive from requirements
8. **Risk and dependency identification** — identify risks and dependencies
9. **Specification validation** — deterministic validation
10. **Readiness assessment** — determine if ready for AWE planning

PIS is used to retrieve repository and project context when applicable.
IES never executes engineering tasks and never bypasses security.

## 2. Interaction Modes

| Mode | Behavior | When to use |
|---|---|---|
| **Direct** | Infer low-risk defaults; avoid questioning; auto-approve if confidence >= 0.8 | Clear, sufficiently specified requests |
| **Guided** | Ask targeted questions; update spec as answers arrive | Objectives with meaningful ambiguity |
| **Expert** | Expose all assumptions/trade-offs; require explicit approval | Technically demanding users |

Mode selection is configurable and persistable. Explicit user preference
takes priority. High ambiguity (>0.6) auto-selects Guided mode.

## 3. Clarification Policy

Clarification needs are classified into:

| Category | Examples | Handling |
|---|---|---|
| safe_to_infer | Implementation details, naming conventions, low-risk defaults | Infer automatically |
| investigate_before_asking | Existing architecture, dependencies, conventions, tests | Investigate via PIS/ACTIS first |
| requires_user_clarification | Materially different interpretations, scope changes | Ask the user |
| requires_user_authorization | Security-sensitive, data-handling, irreversible actions | Request explicit authorization |

IES never invents user approval. It never asks about information PIS can
establish from repository evidence.

## 4. Clarification Session

A `ClarificationSession` tracks back-and-forth with the user:
- Needs (questions) are registered
- Answers are recorded per question
- Unanswered count tracked
- Session marked complete when all questions answered

## 5. Readiness Assessment

Before AWE planning, IES assesses specification readiness:
- Specification must be READY_FOR_REVIEW or APPROVED
- No unresolved questions
- At least one explicitly stated requirement
- Confidence >= 0.4

Blockers are reported with specific reasons.
