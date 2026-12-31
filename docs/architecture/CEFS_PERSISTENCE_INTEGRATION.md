# CEFS Persistence & Store

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/cefs/store.py`

## Purpose

`CEFStore` provides durable SQLite persistence for all CEFS state through
`arrc/persistence/database.py`. Schema version 59 with migrations v59–67.

## Schema Version

`CEF_SCHEMA_VERSION = 59`

## Migrations (v59–67)

| Version | Table | Purpose |
|---------|-------|---------|
| 59 | `cefs_verification_plans` | Verification plans |
| 60 | `cefs_quality_gate_results` | Quality gate evaluation results |
| 61 | `cefs_verification_runs` | Verification run records |
| 62 | `cefs_tool_results` | Individual tool execution results |
| 63 | `cefs_evidence` | Verification evidence |
| 64 | `cefs_failures` | Classified failures |
| 65 | `cefs_feedback` | Feedback messages |
| 66 | `cefs_remediation` | Remediation attempts |
| 67 | `cefs_events` | Lifecycle events |

## Tables

**cefs_verification_plans (25 columns):**
plan_id, objective_id, project_id, scope, verification_profile,
applicable_gates, created_at, updated_at

**cefs_quality_gate_results (20 columns):**
result_id, plan_id, gate_id, gate_category, gate_name, status, score,
mandatory, created_at

**cefs_verification_runs (12 columns):**
run_id, plan_id, gate_id, overall_status, total_duration_ms, started_at,
completed_at

**cefs_tool_results (15 columns):**
result_id, run_id, tool_name, tool_version, exit_status, normalized_result,
start_timestamp, completion_timestamp, execution_duration_ms, stdout, stderr,
error, tool_available

**cefs_evidence (25 columns):**
evidence_id, verification_run_id, plan_id, gate_id, project_id, objective_id,
task_id, change_set_id, tool_name, tool_version, execution_environment,
start_timestamp, completion_timestamp, exit_status, normalized_result,
relevant_output, failure_details, artifact_refs, provenance, source,
confidence, freshness, is_real_execution, created_at, metadata

**cefs_failures, cefs_feedback, cefs_remediation, cefs_events:**
Corresponding domain model fields.

## CEFStore Methods

- `save_plan(plan_data)` → None
- `get_plan(plan_id)` → dict | None
- `save_gate_result(result_data)` → None
- `save_verification_run(run_data)` → None
- `save_tool_result(result_data)` → None
- `save_evidence(evidence_data)` → None
- `save_failure(failure_data)` → None
- `save_feedback(feedback_data)` → None
- `save_remediation(remediation_data)` → None
- `save_event(event_data)` → None
- Corresponding `get_*` / `list_*` methods for each table.

## Integration

All writes go through `self.db.execute()` using the shared database
connection from `arrc/persistence/database.py`. Foreign keys enforced
where applicable (evidence → verification_run, etc.).
