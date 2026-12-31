"""ELRS — SQLite persistence store.

ELRS reuses the existing ARRC SQLite database and applies additive,
versioned migrations starting at v22 (right after the current DB v21).
CEFS migrations start at v59, so ELRS occupies v22-58.

No existing tables are modified or dropped; existing ARRC data is preserved.

Durable ELRS data:
- execution events (elrs_execution_events)
- execution sessions (elrs_execution_sessions)
- event relationships (elrs_event_relationships)
- extended checkpoints (elrs_checkpoints)
- checkpoint artifact references (elrs_checkpoint_artifacts)
- replay requests (elrs_replay_requests)
- replay operations (elrs_replay_operations)
- replay safety assessments (elrs_replay_safety)
- provenance relationships (elrs_provenance)
- execution branches (elrs_execution_branches)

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
# Schema migrations (additive, v22+)
# ---------------------------------------------------------------------------

ELRS_SCHEMA_VERSION = 22

ELRS_MIGRATIONS = [
    (
        22,
        """
        CREATE TABLE IF NOT EXISTS elrs_execution_events (
            event_id                     TEXT PRIMARY KEY,
            event_type                   TEXT NOT NULL,
            event_version                INTEGER NOT NULL DEFAULT 1,
            timestamp                    TEXT NOT NULL,
            source_subsystem             TEXT NOT NULL,
            category                     TEXT NOT NULL,
            objective_id                 TEXT,
            workflow_id                  TEXT,
            workflow_node_id             TEXT,
            task_id                      TEXT,
            agent_id                     TEXT,
            agent_configuration_snapshot_id TEXT,
            session_id                   TEXT,
            workspace_id                 TEXT,
            change_set_id                TEXT,
            verification_run_id          TEXT,
            parent_event_id              TEXT,
            correlation_id               TEXT,
            causation_id                 TEXT,
            sequence_number              INTEGER,
            payload                      TEXT,
            provenance                   TEXT NOT NULL DEFAULT 'inferred',
            artifact_refs                TEXT NOT NULL DEFAULT '[]'
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_events_objective ON elrs_execution_events(objective_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_workflow ON elrs_execution_events(workflow_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_task ON elrs_execution_events(task_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_agent ON elrs_execution_events(agent_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_session ON elrs_execution_events(session_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_correlation ON elrs_execution_events(correlation_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_parent ON elrs_execution_events(parent_event_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_causation ON elrs_execution_events(causation_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_sequence ON elrs_execution_events(sequence_number);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_timestamp ON elrs_execution_events(timestamp);
        CREATE INDEX IF NOT EXISTS idx_elrs_events_type ON elrs_execution_events(event_type);
        """,
    ),
    (
        23,
        """
        CREATE TABLE IF NOT EXISTS elrs_execution_sessions (
            session_id            TEXT PRIMARY KEY,
            objective_id          TEXT NOT NULL,
            project_id            TEXT NOT NULL,
            workflow_id           TEXT,
            started_at            TEXT NOT NULL,
            completed_at          TEXT,
            status                TEXT NOT NULL DEFAULT 'active',  -- active, completed, interrupted, resumed
            final_state           TEXT,                              -- JSON summary
            created_at            TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (objective_id) REFERENCES tasks(task_id)
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_sessions_objective ON elrs_execution_sessions(objective_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_sessions_status ON elrs_execution_sessions(status);
        CREATE INDEX IF NOT EXISTS idx_elrs_sessions_started ON elrs_execution_sessions(started_at);
        """,
    ),
    (
        24,
        """
        CREATE TABLE IF NOT EXISTS elrs_event_relationships (
            relationship_id   TEXT PRIMARY KEY,
            parent_event_id   TEXT NOT NULL,
            child_event_id    TEXT NOT NULL,
            relationship_type TEXT NOT NULL DEFAULT 'causes',  -- causes, correlates, precedes, follows
            created_at        TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (parent_event_id) REFERENCES elrs_execution_events(event_id),
            FOREIGN KEY (child_event_id) REFERENCES elrs_execution_events(event_id)
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_relationships_parent ON elrs_event_relationships(parent_event_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_relationships_child ON elrs_event_relationships(child_event_id);
        """,
    ),
    (
        25,
        """
        CREATE TABLE IF NOT EXISTS elrs_checkpoints (
            checkpoint_id            TEXT PRIMARY KEY,
            checkpoint_type          TEXT NOT NULL,  -- workflow, task, agent_handoff, workspace_integration, verification, recovery
            objective_id             TEXT NOT NULL,
            workflow_id              TEXT,
            workflow_node_id         TEXT,
            execution_session        TEXT NOT NULL,
            task_state               TEXT NOT NULL DEFAULT '{}',        -- JSON
            agent_references         TEXT NOT NULL DEFAULT '[]',        -- JSON array of agent_ids
            agent_configuration_snapshots TEXT NOT NULL DEFAULT '[]',  -- JSON array of snapshot IDs
            workspace_references     TEXT NOT NULL DEFAULT '[]',        -- JSON array of workspace_ids
            change_set_references    TEXT NOT NULL DEFAULT '[]',        -- JSON array of change_set_ids
            last_verified_revisions  TEXT NOT NULL DEFAULT '{}',        -- JSON map
            artifact_references      TEXT NOT NULL DEFAULT '[]',        -- JSON array of artifact_ids
            cefs_evidence_references TEXT NOT NULL DEFAULT '[]',        -- JSON array of evidence_ids
            execution_sequence_position INTEGER NOT NULL DEFAULT 0,
            creation_timestamp       TEXT NOT NULL,
            schema_version           INTEGER NOT NULL DEFAULT 1,
            integrity_hash           TEXT,                              -- SHA-256 of checkpoint content
            recovery_eligibility     TEXT NOT NULL DEFAULT 'UNKNOWN',   -- ELIGIBLE, LIMITED, INELIGIBLE, UNSAFE
            recovery_limitations     TEXT,                              -- JSON array of limitation descriptions
            created_at               TEXT NOT NULL DEFAULT (datetime('now')),
            valid_until              TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_checkpoints_objective ON elrs_checkpoints(objective_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_checkpoints_session ON elrs_checkpoints(execution_session);
        CREATE INDEX IF NOT EXISTS idx_elrs_checkpoints_type ON elrs_checkpoints(checkpoint_type);
        CREATE INDEX IF NOT EXISTS idx_elrs_checkpoints_eligibility ON elrs_checkpoints(recovery_eligibility);
        CREATE INDEX IF NOT EXISTS idx_elrs_checkpoints_created_at ON elrs_checkpoints(creation_timestamp);
        """,
    ),
    (
        26,
        """
        CREATE TABLE IF NOT EXISTS elrs_checkpoint_artifacts (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            checkpoint_id   TEXT NOT NULL,
            artifact_id     TEXT NOT NULL,
            artifact_type   TEXT,
            content_hash    TEXT,
            reference_type  TEXT NOT NULL DEFAULT 'input',  -- input, output, modified, referenced
            created_at      TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (checkpoint_id) REFERENCES elrs_checkpoints(checkpoint_id)
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_checkpoint_artifacts_checkpoint ON elrs_checkpoint_artifacts(checkpoint_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_checkpoint_artifacts_artifact ON elrs_checkpoint_artifacts(artifact_id);
        """,
    ),
    (
        27,
        """
        CREATE TABLE IF NOT EXISTS elrs_replay_requests (
            request_id          TEXT PRIMARY KEY,
            session_id          TEXT NOT NULL,
            objective_id        TEXT NOT NULL,
            replay_mode         TEXT NOT NULL,  -- resume, retry, selective, verification, diagnostic, dry_run
            safety_classification TEXT NOT NULL DEFAULT 'UNKNOWN_SAFETY',
            authorization_state TEXT NOT NULL DEFAULT 'PENDING',  -- PENDING, AUTHORIZED, DENIED
            preconditions       TEXT NOT NULL DEFAULT '[]',       -- JSON array
            selected_operations TEXT NOT NULL DEFAULT '[]',       -- JSON array of event_ids
            excluded_operations TEXT NOT NULL DEFAULT '[]',       -- JSON array of event_ids
            requested_at        TEXT NOT NULL,
            requested_by        TEXT NOT NULL,
            completed_at        TEXT,
            final_status        TEXT,  -- requested, in_progress, completed, rejected, failed
            result_summary      TEXT,  -- JSON
            linked_branch_id    TEXT  -- new execution branch created by replay
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_requests_session ON elrs_replay_requests(session_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_requests_objective ON elrs_replay_requests(objective_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_requests_mode ON elrs_replay_requests(replay_mode);
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_requests_status ON elrs_replay_requests(final_status);
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_requests_requested_at ON elrs_replay_requests(requested_at);
        """,
    ),
    (
        28,
        """
        CREATE TABLE IF NOT EXISTS elrs_replay_operations (
            operation_id   TEXT PRIMARY KEY,
            request_id     TEXT NOT NULL,
            original_event_id TEXT NOT NULL,
            operation_type TEXT NOT NULL,
            safety_assessment TEXT NOT NULL DEFAULT 'UNKNOWN',  -- SAFE_TO_REPLAY, SAFE_WITH_VALIDATION, REQUIRES_AUTHORIZATION, NOT_REPLAYABLE, UNKNOWN_SAFETY
            execution_result TEXT,  -- JSON
            verification_outcome TEXT,  -- JSON
            executed_at      TEXT,
            error_message    TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_operations_request ON elrs_replay_operations(request_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_operations_original_event ON elrs_replay_operations(original_event_id);
        """,
    ),
    (
        29,
        """
        CREATE TABLE IF NOT EXISTS elrs_replay_safety (
            assessment_id   TEXT PRIMARY KEY,
            operation_id    TEXT NOT NULL,
            operation_type  TEXT NOT NULL,
            classification  TEXT NOT NULL,  -- SAFE_TO_REPLAY, SAFE_WITH_VALIDATION, REQUIRES_AUTHORIZATION, NOT_REPLAYABLE, UNKNOWN_SAFETY
            idempotent      INTEGER NOT NULL DEFAULT 0,
            external_side_effects INTEGER NOT NULL DEFAULT 0,
            filesystem_impact INTEGER NOT NULL DEFAULT 0,
            database_mutations INTEGER NOT NULL DEFAULT 0,
            network_operations INTEGER NOT NULL DEFAULT 0,
            requires_permission INTEGER NOT NULL DEFAULT 0,
            requires_resource INTEGER NOT NULL DEFAULT 0,
            state_compatible INTEGER NOT NULL DEFAULT 0,
            duplicate_risk   INTEGER NOT NULL DEFAULT 0,
            reason           TEXT NOT NULL,
            assessed_at      TEXT NOT NULL,
            assessor         TEXT NOT NULL DEFAULT 'elrs',
            FOREIGN KEY (operation_id) REFERENCES elrs_replay_operations(operation_id)
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_safety_operation ON elrs_replay_safety(operation_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_replay_safety_classification ON elrs_replay_safety(classification);
        """,
    ),
    (
        30,
        """
        CREATE TABLE IF NOT EXISTS elrs_provenance (
            provenance_id    TEXT PRIMARY KEY,
            objective_id     TEXT NOT NULL,
            specification_id TEXT,
            workflow_id      TEXT,
            workflow_node_id TEXT,
            agent_id         TEXT,
            agent_configuration_snapshot_id TEXT,
            model_reference  TEXT,
            capability_id    TEXT,
            tool_id          TEXT,
            tool_invocation_id TEXT,
            input_refs       TEXT NOT NULL DEFAULT '[]',   -- JSON array
            output_refs      TEXT NOT NULL DEFAULT '[]',   -- JSON array
            workspace_id     TEXT,
            change_set_id    TEXT,
            file_modifications TEXT NOT NULL DEFAULT '[]', -- JSON array
            decision_id      TEXT,
            verification_plan_id TEXT,
            verification_evidence_id TEXT,
            deliverable_id   TEXT,
            is_modified      INTEGER NOT NULL DEFAULT 0,
            in_final_deliverable INTEGER NOT NULL DEFAULT 0,
            created_at       TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_provenance_objective ON elrs_provenance(objective_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_provenance_agent ON elrs_provenance(agent_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_provenance_workflow ON elrs_provenance(workflow_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_provenance_change_set ON elrs_provenance(change_set_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_provenance_deliverable ON elrs_provenance(deliverable_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_provenance_verification_evidence ON elrs_provenance(verification_evidence_id);
        """,
    ),
    (
        31,
        """
        CREATE TABLE IF NOT EXISTS elrs_execution_branches (
            branch_id          TEXT PRIMARY KEY,
            parent_session_id  TEXT NOT NULL,
            branch_type        TEXT NOT NULL,  -- replay_resume, replay_retry, replay_selective, diagnostic
            created_from_event TEXT,           -- event_id that spawned this branch
            created_at         TEXT NOT NULL,
            status             TEXT NOT NULL DEFAULT 'active',  -- active, completed, abandoned
            final_state        TEXT           -- JSON
        );
        CREATE INDEX IF NOT EXISTS idx_elrs_branches_parent ON elrs_execution_branches(parent_session_id);
        CREATE INDEX IF NOT EXISTS idx_elrs_branches_type ON elrs_execution_branches(branch_type);
        CREATE INDEX IF NOT EXISTS idx_elrs_branches_status ON elrs_execution_branches(status);
        """,
    ),
]


class ELRSStore:
    """SQLite persistence store for ELRS entities."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def migrate(self) -> None:
        """Apply ELRS migrations (v22+) to the database."""
        conn = self.db.connect()
        row = conn.execute("PRAGMA user_version").fetchone()
        current_version = row[0] if row else 0

        for version, sql in ELRS_MIGRATIONS:
            if current_version < version:
                conn.executescript(sql)
                conn.execute(f"PRAGMA user_version = {version}")
                current_version = version

    # ------------------------------------------------------------------
    # Execution event persistence
    # ------------------------------------------------------------------

    def save_event(self, event_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO elrs_execution_events
               (event_id, event_type, event_version, timestamp, source_subsystem,
                category, objective_id, workflow_id, workflow_node_id, task_id,
                agent_id, agent_configuration_snapshot_id, session_id, workspace_id,
                change_set_id, verification_run_id, parent_event_id, correlation_id,
                causation_id, sequence_number, payload, provenance, artifact_refs)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                event_data["event_id"],
                event_data["event_type"],
                int(event_data.get("event_version", 1)),
                event_data["timestamp"],
                event_data["source_subsystem"],
                event_data.get("category", "execution_history"),
                event_data.get("objective_id"),
                event_data.get("workflow_id"),
                event_data.get("workflow_node_id"),
                event_data.get("task_id"),
                event_data.get("agent_id"),
                event_data.get("agent_configuration_snapshot_id"),
                event_data.get("session_id"),
                event_data.get("workspace_id"),
                event_data.get("change_set_id"),
                event_data.get("verification_run_id"),
                event_data.get("parent_event_id"),
                event_data.get("correlation_id"),
                event_data.get("causation_id"),
                event_data.get("sequence_number"),
                _json(event_data.get("payload", {})),
                event_data.get("provenance", "inferred"),
                _json(event_data.get("artifact_refs", [])),
            ),
        )

    def get_event(self, event_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM elrs_execution_events WHERE event_id = ?",
            (event_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_events(
        self,
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        task_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        session_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM elrs_execution_events WHERE 1=1"
        params = []
        if objective_id:
            query += " AND objective_id = ?"
            params.append(objective_id)
        if workflow_id:
            query += " AND workflow_id = ?"
            params.append(workflow_id)
        if task_id:
            query += " AND task_id = ?"
            params.append(task_id)
        if agent_id:
            query += " AND agent_id = ?"
            params.append(agent_id)
        if session_id:
            query += " AND session_id = ?"
            params.append(session_id)
        if correlation_id:
            query += " AND correlation_id = ?"
            params.append(correlation_id)
        if event_type:
            query += " AND event_type = ?"
            params.append(event_type)
        query += " ORDER BY timestamp ASC, sequence_number ASC LIMIT ? OFFSET ?"
        params.append(limit)
        params.append(offset)
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def save_event_relationship(
        self,
        parent_event_id: str,
        child_event_id: str,
        relationship_type: str = "causes",
    ) -> None:
        self.db.execute(
            """INSERT OR IGNORE INTO elrs_event_relationships
               (relationship_id, parent_event_id, child_event_id, relationship_type)
               VALUES (?, ?, ?, ?)""",
            (
                f"rel-{parent_event_id}-{child_event_id}",
                parent_event_id,
                child_event_id,
                relationship_type,
            ),
        )

    # ------------------------------------------------------------------
    # Execution session persistence
    # ------------------------------------------------------------------

    def save_session(self, session_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO elrs_execution_sessions
               (session_id, objective_id, project_id, workflow_id, started_at,
                completed_at, status, final_state, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                session_data["session_id"],
                session_data["objective_id"],
                session_data["project_id"],
                session_data.get("workflow_id"),
                session_data["started_at"],
                session_data.get("completed_at"),
                session_data.get("status", "active"),
                _json(session_data.get("final_state", {})),
                session_data.get("created_at"),
            ),
        )

    def get_session(self, session_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM elrs_execution_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------
    # Extended checkpoint persistence
    # ------------------------------------------------------------------

    def save_checkpoint(self, checkpoint_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO elrs_checkpoints
               (checkpoint_id, checkpoint_type, objective_id, workflow_id,
                workflow_node_id, execution_session, task_state, agent_references,
                agent_configuration_snapshots, workspace_references,
                change_set_references, last_verified_revisions, artifact_references,
                cefs_evidence_references, execution_sequence_position,
                creation_timestamp, schema_version, integrity_hash,
                recovery_eligibility, recovery_limitations, created_at, valid_until)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                checkpoint_data["checkpoint_id"],
                checkpoint_data["checkpoint_type"],
                checkpoint_data["objective_id"],
                checkpoint_data.get("workflow_id"),
                checkpoint_data.get("workflow_node_id"),
                checkpoint_data["execution_session"],
                _json(checkpoint_data.get("task_state", {})),
                _json(checkpoint_data.get("agent_references", [])),
                _json(checkpoint_data.get("agent_configuration_snapshots", [])),
                _json(checkpoint_data.get("workspace_references", [])),
                _json(checkpoint_data.get("change_set_references", [])),
                _json(checkpoint_data.get("last_verified_revisions", {})),
                _json(checkpoint_data.get("artifact_references", [])),
                _json(checkpoint_data.get("cefs_evidence_references", [])),
                int(checkpoint_data.get("execution_sequence_position", 0)),
                checkpoint_data["creation_timestamp"],
                int(checkpoint_data.get("schema_version", 1)),
                checkpoint_data.get("integrity_hash"),
                checkpoint_data.get("recovery_eligibility", "UNKNOWN"),
                _json(checkpoint_data.get("recovery_limitations", [])),
                checkpoint_data.get("created_at"),
                checkpoint_data.get("valid_until"),
            ),
        )

    def get_checkpoint(self, checkpoint_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM elrs_checkpoints WHERE checkpoint_id = ?",
            (checkpoint_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_checkpoints(
        self,
        objective_id: Optional[str] = None,
        session_id: Optional[str] = None,
        checkpoint_type: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM elrs_checkpoints WHERE 1=1"
        params = []
        if objective_id:
            query += " AND objective_id = ?"
            params.append(objective_id)
        if session_id:
            query += " AND execution_session = ?"
            params.append(session_id)
        if checkpoint_type:
            query += " AND checkpoint_type = ?"
            params.append(checkpoint_type)
        query += " ORDER BY creation_timestamp DESC"
        rows = self.db.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Replay request persistence
    # ------------------------------------------------------------------

    def save_replay_request(self, request_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO elrs_replay_requests
               (request_id, session_id, objective_id, replay_mode,
                safety_classification, authorization_state, preconditions,
                selected_operations, excluded_operations, requested_at,
                requested_by, completed_at, final_status, result_summary,
                linked_branch_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                request_data["request_id"],
                request_data["session_id"],
                request_data["objective_id"],
                request_data["replay_mode"],
                request_data.get("safety_classification", "UNKNOWN_SAFETY"),
                request_data.get("authorization_state", "PENDING"),
                _json(request_data.get("preconditions", [])),
                _json(request_data.get("selected_operations", [])),
                _json(request_data.get("excluded_operations", [])),
                request_data["requested_at"],
                request_data["requested_by"],
                request_data.get("completed_at"),
                request_data.get("final_status"),
                _json(request_data.get("result_summary", {})),
                request_data.get("linked_branch_id"),
            ),
        )

    def get_replay_request(self, request_id: str) -> Optional[dict[str, Any]]:
        row = self.db.execute(
            "SELECT * FROM elrs_replay_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------
    # Replay operation persistence
    # ------------------------------------------------------------------

    def save_replay_operation(self, operation_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO elrs_replay_operations
               (operation_id, request_id, original_event_id, operation_type,
                safety_assessment, execution_result, verification_outcome,
                executed_at, error_message)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                operation_data["operation_id"],
                operation_data["request_id"],
                operation_data["original_event_id"],
                operation_data["operation_type"],
                operation_data.get("safety_assessment", "UNKNOWN"),
                _json(operation_data.get("execution_result", {})),
                _json(operation_data.get("verification_outcome", {})),
                operation_data.get("executed_at"),
                operation_data.get("error_message"),
            ),
        )

    # ------------------------------------------------------------------
    # Replay safety assessment persistence
    # ------------------------------------------------------------------

    def save_replay_safety(self, safety_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO elrs_replay_safety
               (assessment_id, operation_id, operation_type, classification,
                idempotent, external_side_effects, filesystem_impact,
                database_mutations, network_operations, requires_permission,
                requires_resource, state_compatible, duplicate_risk, reason,
                assessed_at, assessor)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                safety_data["assessment_id"],
                safety_data["operation_id"],
                safety_data["operation_type"],
                safety_data["classification"],
                1 if safety_data.get("idempotent", False) else 0,
                1 if safety_data.get("external_side_effects", False) else 0,
                1 if safety_data.get("filesystem_impact", False) else 0,
                1 if safety_data.get("database_mutations", False) else 0,
                1 if safety_data.get("network_operations", False) else 0,
                1 if safety_data.get("requires_permission", False) else 0,
                1 if safety_data.get("requires_resource", False) else 0,
                1 if safety_data.get("state_compatible", False) else 0,
                1 if safety_data.get("duplicate_risk", False) else 0,
                safety_data["reason"],
                safety_data["assessed_at"],
                safety_data.get("assessor", "elrs"),
            ),
        )

    # ------------------------------------------------------------------
    # Provenance persistence
    # ------------------------------------------------------------------

    def save_provenance(self, provenance_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO elrs_provenance
               (provenance_id, objective_id, specification_id, workflow_id,
                workflow_node_id, agent_id, agent_configuration_snapshot_id,
                model_reference, capability_id, tool_id, tool_invocation_id,
                input_refs, output_refs, workspace_id, change_set_id,
                file_modifications, decision_id, verification_plan_id,
                verification_evidence_id, deliverable_id, is_modified,
                in_final_deliverable, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                provenance_data["provenance_id"],
                provenance_data["objective_id"],
                provenance_data.get("specification_id"),
                provenance_data.get("workflow_id"),
                provenance_data.get("workflow_node_id"),
                provenance_data.get("agent_id"),
                provenance_data.get("agent_configuration_snapshot_id"),
                provenance_data.get("model_reference"),
                provenance_data.get("capability_id"),
                provenance_data.get("tool_id"),
                provenance_data.get("tool_invocation_id"),
                _json(provenance_data.get("input_refs", [])),
                _json(provenance_data.get("output_refs", [])),
                provenance_data.get("workspace_id"),
                provenance_data.get("change_set_id"),
                _json(provenance_data.get("file_modifications", [])),
                provenance_data.get("decision_id"),
                provenance_data.get("verification_plan_id"),
                provenance_data.get("verification_evidence_id"),
                provenance_data.get("deliverable_id"),
                1 if provenance_data.get("is_modified", False) else 0,
                1 if provenance_data.get("in_final_deliverable", False) else 0,
                provenance_data.get("created_at"),
            ),
        )

    # ------------------------------------------------------------------
    # Execution branch persistence
    # ------------------------------------------------------------------

    def save_execution_branch(self, branch_data: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO elrs_execution_branches
               (branch_id, parent_session_id, branch_type, created_from_event,
                created_at, status, final_state)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                branch_data.get("branch_id"),
                branch_data.get("parent_session_id"),
                branch_data.get("branch_type", "replay"),
                branch_data.get("created_from_event"),
                branch_data.get("created_at"),
                branch_data.get("status", "active"),
                _json(branch_data.get("final_state", {})),
            ),
        )
