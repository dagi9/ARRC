"""SQLite persistence store for CEFS (Continuous Engineering Feedback System).

CEFS reuses the existing ARRC SQLite database and applies additive,
versioned migrations (v59+) for CEFS-specific tables. No existing tables
are modified or dropped; existing ARRC data is preserved.

Durable CEFS data:
- verification plans and revisions
- quality gate definitions and results
- verification runs
- evidence records
- failure classifications
- feedback records
- remediation attempts
- final verification assessments

Uses PRAGMA user_version tracking, same as existing ARRC migrations.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from arrc.persistence.database import Database


def _json(value: Any) -> str:
    return json.dumps(value, default=str)


def _parse_json(value: Optional[str]) -> Any:
    if value is None or value == "":
        return None
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return value


# ---------------------------------------------------------------------------
# Schema migrations (additive, v59+)
# ---------------------------------------------------------------------------

CEF_SCHEMA_VERSION = 59

CEF_MIGRATIONS = [
    (
        59,
        """
        CREATE TABLE IF NOT EXISTS cefs_verification_plans (
            plan_id                 TEXT PRIMARY KEY,
            objective_id            TEXT NOT NULL,
            project_id              TEXT NOT NULL,
            workflow_id             TEXT,
            task_id                 TEXT,
            change_set_id           TEXT,
            scope                   TEXT NOT NULL DEFAULT 'individual_task',
            profile                 TEXT NOT NULL DEFAULT 'standard',
            risk_classification     TEXT NOT NULL DEFAULT 'medium',
            acceptance_criteria     TEXT,
            required_quality_gates  TEXT,
            verification_tools      TEXT,
            verification_dependencies TEXT,
            execution_budget_seconds REAL NOT NULL DEFAULT 300.0,
            timeout_policy          TEXT,
            retry_policy            TEXT,
            required_evidence       TEXT,
            completion_conditions   TEXT,
            created_at              TEXT NOT NULL DEFAULT (datetime('now')),
            revision                INTEGER NOT NULL DEFAULT 1,
            metadata                TEXT
        );
        """,
    ),
    (
        60,
        """
        CREATE TABLE IF NOT EXISTS cefs_quality_gate_results (
            gate_result_id  TEXT PRIMARY KEY,
            plan_id         TEXT NOT NULL,
            gate_id         TEXT NOT NULL,
            gate_category   TEXT NOT NULL,
            gate_name       TEXT NOT NULL,
            status          TEXT NOT NULL DEFAULT 'pending',
            score           REAL NOT NULL DEFAULT 0.0,
            details         TEXT,
            evidence_refs   TEXT,
            error_message   TEXT,
            execution_time_ms REAL,
            completed_at    TEXT,
            mandatory       INTEGER NOT NULL DEFAULT 1,
            FOREIGN KEY (plan_id) REFERENCES cefs_verification_plans(plan_id)
        );
        """,
    ),
    (
        61,
        """
        CREATE TABLE IF NOT EXISTS cefs_verification_runs (
            run_id                 TEXT PRIMARY KEY,
            plan_id                TEXT NOT NULL,
            gate_id                TEXT NOT NULL,
            overall_status         TEXT NOT NULL DEFAULT 'not_verifiable',
            total_duration_ms      REAL NOT NULL DEFAULT 0.0,
            started_at             TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at           TEXT,
            error_message          TEXT,
            FOREIGN KEY (plan_id) REFERENCES cefs_verification_plans(plan_id)
        );
        """,
    ),
    (
        62,
        """
        CREATE TABLE IF NOT EXISTS cefs_tool_results (
            tool_result_id  TEXT PRIMARY KEY,
            run_id          TEXT NOT NULL,
            tool_id         TEXT NOT NULL,
            tool_name       TEXT NOT NULL,
            command         TEXT,
            working_directory TEXT,
            exit_code       INTEGER,
            overall_status  TEXT NOT NULL DEFAULT 'not_verifiable',
            stdout          TEXT,
            stderr          TEXT,
            duration_ms     REAL NOT NULL DEFAULT 0.0,
            timeout_occurred INTEGER NOT NULL DEFAULT 0,
            tool_available  INTEGER NOT NULL DEFAULT 0,
            executed_at     TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (run_id) REFERENCES cefs_verification_runs(run_id)
        );
        """,
    ),
    (
        63,
        """
        CREATE TABLE IF NOT EXISTS cefs_evidence (
            evidence_id           TEXT PRIMARY KEY,
            verification_run_id   TEXT NOT NULL,
            plan_id               TEXT NOT NULL,
            gate_id               TEXT NOT NULL,
            project_id            TEXT NOT NULL,
            objective_id          TEXT NOT NULL,
            task_id               TEXT,
            change_set_id         TEXT,
            tool_name             TEXT NOT NULL DEFAULT '',
            tool_version          TEXT,
            execution_environment TEXT NOT NULL DEFAULT '',
            start_timestamp       TEXT NOT NULL DEFAULT (datetime('now')),
            completion_timestamp  TEXT,
            exit_status           INTEGER,
            normalized_result     TEXT NOT NULL DEFAULT '',
            relevant_output       TEXT NOT NULL DEFAULT '',
            failure_details       TEXT,
            artifact_refs         TEXT,
            provenance            TEXT,
            source                TEXT NOT NULL DEFAULT 'real',
            confidence            REAL NOT NULL DEFAULT 1.0,
            freshness             TEXT NOT NULL DEFAULT 'fresh',
            is_real_execution     INTEGER NOT NULL DEFAULT 1,
            created_at            TEXT NOT NULL DEFAULT (datetime('now')),
            metadata              TEXT,
            FOREIGN KEY (verification_run_id) REFERENCES cefs_verification_runs(run_id)
        );
        """,
    ),
    (
        64,
        """
        CREATE TABLE IF NOT EXISTS cefs_failures (
            failure_id          TEXT PRIMARY KEY,
            check_id            TEXT NOT NULL,
            gate_id             TEXT NOT NULL,
            category            TEXT NOT NULL DEFAULT 'unknown',
            severity            TEXT NOT NULL DEFAULT 'medium',
            affected_components TEXT,
            evidence_refs       TEXT,
            likely_cause        TEXT,
            confidence          REAL NOT NULL DEFAULT 0.0,
            recommended_next_action TEXT,
            remediation_safe    INTEGER NOT NULL DEFAULT 1,
            human_escalation_required INTEGER NOT NULL DEFAULT 0,
            description         TEXT NOT NULL DEFAULT '',
            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
            metadata            TEXT
        );
        """,
    ),
    (
        65,
        """
        CREATE TABLE IF NOT EXISTS cefs_feedback (
            feedback_id              TEXT PRIMARY KEY,
            session_id               TEXT NOT NULL,
            objective_id             TEXT NOT NULL,
            project_id               TEXT NOT NULL,
            task_id                  TEXT,
            change_set_id            TEXT,
            sender                   TEXT NOT NULL DEFAULT 'cefs',
            recipient_agent_id       TEXT,
            recipient_orchestrator   INTEGER NOT NULL DEFAULT 0,
            priority                 TEXT NOT NULL DEFAULT 'medium',
            failed_gates             TEXT,
            evidence_refs            TEXT,
            error_information        TEXT,
            expected_correction      TEXT,
            affected_acceptance_criteria TEXT,
            remediation_priority     TEXT NOT NULL DEFAULT 'medium',
            required_verification_after_correction TEXT,
            created_at               TEXT NOT NULL DEFAULT (datetime('now')),
            acknowledged             INTEGER NOT NULL DEFAULT 0,
            resolved                 INTEGER NOT NULL DEFAULT 0,
            metadata                 TEXT
        );
        """,
    ),
    (
        66,
        """
        CREATE TABLE IF NOT EXISTS cefs_remediation (
            attempt_id           TEXT PRIMARY KEY,
            session_id           TEXT NOT NULL,
            objective_id         TEXT NOT NULL,
            project_id           TEXT NOT NULL,
            task_id              TEXT,
            change_set_id        TEXT,
            failing_gate_ids     TEXT,
            failure_ids          TEXT,
            corrective_action    TEXT NOT NULL DEFAULT '',
            assigned_agent_id    TEXT,
            status               TEXT NOT NULL DEFAULT 'pending',
            started_at           TEXT,
            completed_at         TEXT,
            result_summary       TEXT,
            verification_rerun_ids TEXT,
            evidence_invalidated TEXT,
            escalation_reason    TEXT,
            attempt_number       INTEGER NOT NULL DEFAULT 1,
            max_attempts         INTEGER NOT NULL DEFAULT 3,
            created_at           TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """,
    ),
    (
        67,
        """
        CREATE TABLE IF NOT EXISTS cefs_events (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id       TEXT NOT NULL UNIQUE,
            session_id     TEXT NOT NULL,
            plan_id        TEXT,
            run_id         TEXT,
            gate_id        TEXT,
            agent_id       TEXT,
            task_id        TEXT,
            event_type     TEXT NOT NULL,
            correlation_id TEXT,
            timestamp      TEXT NOT NULL DEFAULT (datetime('now')),
            metadata       TEXT
        );
        """,
    ),
]


class CEFStore:
    """SQLite persistence store for CEFS entities."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def migrate(self) -> None:
        """Apply CEFS migrations (v59+) to the database."""
        conn = self.db.connect()
        row = conn.execute("PRAGMA user_version").fetchone()
        current_version = row[0] if row else 0

        for version, sql in CEF_MIGRATIONS:
            if current_version < version:
                conn.execute(sql)
                conn.execute(f"PRAGMA user_version = {version}")
                current_version = version

    # ------------------------------------------------------------------
    # Verification plan persistence
    # ------------------------------------------------------------------

    def save_plan(self, plan_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_verification_plans
               (plan_id, objective_id, project_id, workflow_id, task_id,
                change_set_id, scope, profile, risk_classification,
                acceptance_criteria, required_quality_gates,
                verification_tools, verification_dependencies,
                execution_budget_seconds, timeout_policy, retry_policy,
                required_evidence, completion_conditions, created_at,
                revision, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                plan_data["plan_id"],
                plan_data["objective_id"],
                plan_data["project_id"],
                plan_data.get("workflow_id"),
                plan_data.get("task_id"),
                plan_data.get("change_set_id"),
                plan_data.get("scope", "individual_task"),
                plan_data.get("profile", "standard"),
                plan_data.get("risk_classification", "medium"),
                _json(plan_data.get("acceptance_criteria", [])),
                _json(plan_data.get("required_quality_gates", [])),
                _json(plan_data.get("verification_tools", [])),
                _json(plan_data.get("verification_dependencies", [])),
                float(plan_data.get("execution_budget_seconds", 300.0)),
                _json(plan_data.get("timeout_policy", {})),
                _json(plan_data.get("retry_policy", {})),
                _json(plan_data.get("required_evidence", [])),
                _json(plan_data.get("completion_conditions", [])),
                plan_data.get("created_at"),
                int(plan_data.get("revision", 1)),
                _json(plan_data.get("metadata", {})),
            ),
        )

    def get_plan(self, plan_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM cefs_verification_plans WHERE plan_id = ?",
            (plan_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_plans(
        self,
        objective_id: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM cefs_verification_plans"
        params = []
        conditions = []
        if objective_id:
            conditions.append("objective_id = ?")
            params.append(objective_id)
        if project_id:
            conditions.append("project_id = ?")
            params.append(project_id)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Quality gate result persistence
    # ------------------------------------------------------------------

    def save_gate_result(self, result_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_quality_gate_results
               (gate_result_id, plan_id, gate_id, gate_category, gate_name,
                status, score, details, evidence_refs, error_message,
                execution_time_ms, completed_at, mandatory)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                result_data["gate_result_id"],
                result_data["plan_id"],
                result_data["gate_id"],
                result_data.get("gate_category"),
                result_data.get("gate_name"),
                result_data.get("status", "pending"),
                float(result_data.get("score", 0.0)),
                _json(result_data.get("details", {})),
                _json(result_data.get("evidence_refs", [])),
                result_data.get("error_message"),
                result_data.get("execution_time_ms"),
                result_data.get("completed_at"),
                1 if result_data.get("mandatory", True) else 0,
            ),
        )

    def list_gate_results(self, plan_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM cefs_quality_gate_results WHERE plan_id = ?",
            (plan_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Verification run persistence
    # ------------------------------------------------------------------

    def save_verification_run(self, run_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_verification_runs
               (run_id, plan_id, gate_id, overall_status,
                total_duration_ms, started_at, completed_at, error_message)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                run_data["run_id"],
                run_data["plan_id"],
                run_data["gate_id"],
                run_data.get("overall_status", "not_verifiable"),
                float(run_data.get("total_duration_ms", 0.0)),
                run_data.get("started_at"),
                run_data.get("completed_at"),
                run_data.get("error_message"),
            ),
        )

    def get_verification_run(self, run_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM cefs_verification_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------
    # Tool result persistence
    # ------------------------------------------------------------------

    def save_tool_result(self, result_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_tool_results
               (tool_result_id, run_id, tool_id, tool_name, command,
                working_directory, exit_code, overall_status, stdout,
                stderr, duration_ms, timeout_occurred, tool_available,
                executed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                result_data["tool_result_id"],
                result_data["run_id"],
                result_data["tool_id"],
                result_data["tool_name"],
                _json(result_data.get("command", [])),
                result_data.get("working_directory"),
                result_data.get("exit_code"),
                result_data.get("overall_status", "not_verifiable"),
                result_data.get("stdout", ""),
                result_data.get("stderr", ""),
                float(result_data.get("duration_ms", 0.0)),
                1 if result_data.get("timeout_occurred", False) else 0,
                1 if result_data.get("tool_available", False) else 0,
                result_data.get("executed_at"),
            ),
        )

    def list_tool_results(self, run_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT * FROM cefs_tool_results WHERE run_id = ? ORDER BY executed_at",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Evidence persistence
    # ------------------------------------------------------------------

    def save_evidence(self, evidence_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_evidence
               (evidence_id, verification_run_id, plan_id, gate_id,
                project_id, objective_id, task_id, change_set_id,
                tool_name, tool_version, execution_environment,
                start_timestamp, completion_timestamp, exit_status,
                normalized_result, relevant_output, failure_details,
                artifact_refs, provenance, source, confidence, freshness,
                is_real_execution, created_at, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                evidence_data["evidence_id"],
                evidence_data["verification_run_id"],
                evidence_data["plan_id"],
                evidence_data["gate_id"],
                evidence_data["project_id"],
                evidence_data["objective_id"],
                evidence_data.get("task_id"),
                evidence_data.get("change_set_id"),
                evidence_data.get("tool_name", ""),
                evidence_data.get("tool_version"),
                evidence_data.get("execution_environment", ""),
                evidence_data.get("start_timestamp"),
                evidence_data.get("completion_timestamp"),
                evidence_data.get("exit_status"),
                evidence_data.get("normalized_result", ""),
                evidence_data.get("relevant_output", ""),
                evidence_data.get("failure_details"),
                _json(evidence_data.get("artifact_refs", [])),
                _json(evidence_data.get("provenance", {})),
                evidence_data.get("source", "real"),
                float(evidence_data.get("confidence", 1.0)),
                evidence_data.get("freshness", "fresh"),
                1 if evidence_data.get("is_real_execution", True) else 0,
                evidence_data.get("created_at"),
                _json(evidence_data.get("metadata", {})),
            ),
        )

    def list_evidence(self, run_id: Optional[str] = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM cefs_evidence"
        params = []
        if run_id:
            query += " WHERE verification_run_id = ?"
            params.append(run_id)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Failure persistence
    # ------------------------------------------------------------------

    def save_failure(self, failure_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_failures
               (failure_id, check_id, gate_id, category, severity,
                affected_components, evidence_refs, likely_cause,
                confidence, recommended_next_action, remediation_safe,
                human_escalation_required, description, created_at, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                failure_data["failure_id"],
                failure_data["check_id"],
                failure_data["gate_id"],
                failure_data.get("category", "unknown"),
                failure_data.get("severity", "medium"),
                _json(failure_data.get("affected_components", [])),
                _json(failure_data.get("evidence_refs", [])),
                failure_data.get("likely_cause"),
                float(failure_data.get("confidence", 0.0)),
                failure_data.get("recommended_next_action"),
                1 if failure_data.get("remediation_safe", True) else 0,
                1 if failure_data.get("human_escalation_required", False) else 0,
                failure_data.get("description", ""),
                failure_data.get("created_at"),
                _json(failure_data.get("metadata", {})),
            ),
        )

    def list_failures(self, gate_id: Optional[str] = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM cefs_failures"
        params = []
        if gate_id:
            query += " WHERE gate_id = ?"
            params.append(gate_id)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Feedback persistence
    # ------------------------------------------------------------------

    def save_feedback(self, feedback_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_feedback
               (feedback_id, session_id, objective_id, project_id,
                task_id, change_set_id, sender, recipient_agent_id,
                recipient_orchestrator, priority, failed_gates,
                evidence_refs, error_information, expected_correction,
                affected_acceptance_criteria, remediation_priority,
                required_verification_after_correction, created_at,
                acknowledged, resolved, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                feedback_data["feedback_id"],
                feedback_data["session_id"],
                feedback_data["objective_id"],
                feedback_data["project_id"],
                feedback_data.get("task_id"),
                feedback_data.get("change_set_id"),
                feedback_data.get("sender", "cefs"),
                feedback_data.get("recipient_agent_id"),
                1 if feedback_data.get("recipient_orchestrator", False) else 0,
                feedback_data.get("priority", "medium"),
                _json(feedback_data.get("failed_gates", [])),
                _json(feedback_data.get("evidence_refs", [])),
                feedback_data.get("error_information"),
                feedback_data.get("expected_correction"),
                _json(feedback_data.get("affected_acceptance_criteria", [])),
                feedback_data.get("remediation_priority", "medium"),
                _json(feedback_data.get("required_verification_after_correction", [])),
                feedback_data.get("created_at"),
                1 if feedback_data.get("acknowledged", False) else 0,
                1 if feedback_data.get("resolved", False) else 0,
                _json(feedback_data.get("metadata", {})),
            ),
        )

    def list_feedback(
        self,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM cefs_feedback"
        params = []
        conditions = []
        if session_id:
            conditions.append("session_id = ?")
            params.append(session_id)
        if task_id:
            conditions.append("task_id = ?")
            params.append(task_id)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Remediation persistence
    # ------------------------------------------------------------------

    def save_remediation(self, attempt_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO cefs_remediation
               (attempt_id, session_id, objective_id, project_id,
                task_id, change_set_id, failing_gate_ids, failure_ids,
                corrective_action, assigned_agent_id, status, started_at,
                completed_at, result_summary, verification_rerun_ids,
                evidence_invalidated, escalation_reason, attempt_number,
                max_attempts, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                attempt_data["attempt_id"],
                attempt_data["session_id"],
                attempt_data["objective_id"],
                attempt_data["project_id"],
                attempt_data.get("task_id"),
                attempt_data.get("change_set_id"),
                _json(attempt_data.get("failing_gate_ids", [])),
                _json(attempt_data.get("failure_ids", [])),
                attempt_data.get("corrective_action", ""),
                attempt_data.get("assigned_agent_id"),
                attempt_data.get("status", "pending"),
                attempt_data.get("started_at"),
                attempt_data.get("completed_at"),
                _json(attempt_data.get("result_summary", {})),
                _json(attempt_data.get("verification_rerun_ids", [])),
                _json(attempt_data.get("evidence_invalidated", [])),
                attempt_data.get("escalation_reason"),
                int(attempt_data.get("attempt_number", 1)),
                int(attempt_data.get("max_attempts", 3)),
                attempt_data.get("created_at"),
            ),
        )

    def list_remediation(self, task_id: Optional[str] = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM cefs_remediation"
        params = []
        if task_id:
            query += " WHERE task_id = ?"
            params.append(task_id)
        query += " ORDER BY created_at DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Event persistence
    # ------------------------------------------------------------------

    def save_event(self, event_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO cefs_events
               (event_id, session_id, plan_id, run_id, gate_id,
                agent_id, task_id, event_type, correlation_id,
                timestamp, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_data["event_id"],
                event_data["session_id"],
                event_data.get("plan_id"),
                event_data.get("run_id"),
                event_data.get("gate_id"),
                event_data.get("agent_id"),
                event_data.get("task_id"),
                event_data["event_type"],
                event_data.get("correlation_id"),
                event_data.get("timestamp"),
                _json(event_data.get("metadata", {})),
            ),
        )

    def list_events(
        self,
        session_id: Optional[str] = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM cefs_events"
        params = []
        if session_id:
            query += " WHERE session_id = ?"
            params.append(session_id)
        query += " ORDER BY timestamp DESC LIMIT ?"
        params.append(limit)
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]
