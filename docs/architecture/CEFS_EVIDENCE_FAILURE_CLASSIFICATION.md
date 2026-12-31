# CEFS Evidence & Failure Classification

**Project:** swarm_gateway (ARRC)
**Modules:** `arrc/cefs/evidence.py`, `arrc/cefs/failure_classification.py`

## Purpose

`VerificationEvidence` captures structured proof of verification execution.
`FailureClassifier` deterministically maps failures to categories without ML.

## VerificationEvidence

Fields:
- `evidence_id` (`VerificationEvidenceID`, `qevidence-*`) — unique identifier
- `verification_run_id` — the verification run this evidence belongs to
- `plan_id` — the verification plan
- `gate_id` — the quality gate
- `project_id`, `objective_id` — scoping
- `task_id`, `change_set_id` — task/change-set association
- `tool_name` — tool that produced the evidence
- `tool_version` — tool version
- `execution_environment` — where execution ran
- `start_timestamp`, `completion_timestamp` — timing
- `exit_status` — process exit status
- `normalized_result` — PASSED/FAILED/ERROR/BLOCKED
- `relevant_output` — key output excerpt
- `failure_details` — structured failure information
- `artifact_refs` — references to verified artifacts
- `provenance` — evidence origin
- `source` — `EvidenceSource` (REAL/SIMULATED)
- `confidence` — confidence score (0.0–1.0)
- `freshness` — `EvidenceFreshness` (FRESH/STALE/EXPIRED)
- `is_real_execution` — whether tool actually ran
- `created_at` — creation timestamp
- `metadata` — additional key-value metadata

## EvidenceSource Enum

| Value | Meaning |
|-------|---------|
| REAL | Evidence from real tool execution |
| SIMULATED | Evidence from simulated/dry-run execution |

## EvidenceFreshness Enum

| Value | Meaning |
|-------|---------|
| FRESH | Evidence is current |
| STALE | Evidence may be outdated |
| EXPIRED | Evidence is no longer valid |

## FailureClassifier

Deterministic classification (no ML):

| Category | Trigger | Severity | Suggested Action |
|----------|---------|----------|------------------|
| syntax_error | Syntax validation failure | high | Fix syntax, re-run compile |
| type_error | Type checking failure | medium | Fix type annotations, re-run mypy |
| test_failure | Test execution failure | high | Fix failing tests, re-run pytest |
| security_issue | Security scan finding | critical | Remediate vulnerability |
| dependency_issue | Dependency/license problem | medium | Update dependency, re-check |
| performance_regression | Performance regression detected | medium | Optimize, re-benchmark |
| documentation_gap | Missing documentation | low | Add documentation |
| artifact_corruption | Integrity check failed | critical | Restore artifact, re-verify |
| unknown | Unclassified failure | medium | Manual review |

## Integration

Evidence stored in `cefs_evidence`. Failures stored in `cefs_failures`.
Classifier output feeds `EngineeringFeedbackLoop` and `RemediationManager`.
