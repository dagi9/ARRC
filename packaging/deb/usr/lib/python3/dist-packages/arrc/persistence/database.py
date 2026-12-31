"""SQLite persistence layer for ARRC.

SQLite is the durable source of truth. Redis is the fast coordination layer.
Critical operational state is recoverable from SQLite when Redis restarts.

Schema:
  agents             - agent registry and lifecycle state
  tasks              - task definitions and lifecycle state
  agent_history      - execution history per agent
  task_history       - state transitions per task
  model_config       - model routing and assignment config
  resource_accounting- resource usage records
  capability_registry- Modular MCP capability manifests
  pse_proposals      - PSE problem proposals and evaluations
  approval_decisions - approval/rejection decisions for proposals
  audit_logs         - system audit events
  system_events      - lifecycle and coordination events
  artifacts          - artifact metadata (files on disk)
  execution_traces   - per-iteration execution traces
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

CURRENT_SCHEMA_VERSION = 21


def _read_schema() -> str:
    with SCHEMA_PATH.open("r", encoding="utf-8") as f:
        return f.read()


class Database:
    """SQLite database connection manager with WAL mode and migrations."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        self._conn: sqlite3.Connection | None = None

    def connect(self) -> sqlite3.Connection:
        if self._conn is not None:
            return self._conn
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        self._conn = conn
        return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def migrate(self) -> None:
        """Apply schema and handle migrations.

        Uses additive-only changes: CREATE TABLE IF NOT EXISTS for new tables
        and ALTER TABLE ADD COLUMN with error handling for existing columns.
        Schema version is tracked via PRAGMA user_version.
        """
        conn = self.connect()

        # Additive task context columns (run regardless of schema version).
        for column_sql in (
            "ALTER TABLE tasks ADD COLUMN project_id TEXT",
            "ALTER TABLE tasks ADD COLUMN workspace_root TEXT",
        ):
            try:
                conn.execute(column_sql)
                conn.commit()
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    pass

        # Get current schema version
        row = conn.execute("PRAGMA user_version").fetchone()
        current_version = row[0] if row else 0

        if current_version >= CURRENT_SCHEMA_VERSION:
            return

        try:
            if current_version < 1:
                # Fresh database: apply full schema
                schema = _read_schema()
                conn.executescript(schema)
                conn.execute("PRAGMA user_version = 7")
                conn.commit()

            if current_version < 2:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 1 -> 2: additive changes only
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS artifacts (
                            artifact_id         TEXT PRIMARY KEY,
                            task_id             TEXT NOT NULL,
                            producing_agent_id  TEXT NOT NULL,
                            artifact_type       TEXT NOT NULL,
                            storage_location    TEXT NOT NULL,
                            integrity_hash      TEXT,
                            verification_status TEXT NOT NULL DEFAULT 'unverified',
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id),
                            FOREIGN KEY (producing_agent_id) REFERENCES agents(agent_id)
                        )
                    """)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS execution_traces (
                            trace_id           TEXT PRIMARY KEY,
                            execution_id       TEXT NOT NULL,
                            iteration          INTEGER NOT NULL,
                            agent_id           TEXT NOT NULL,
                            task_id            TEXT NOT NULL,
                            model_used         TEXT NOT NULL,
                            request_metadata   TEXT,
                            action_requested   TEXT,
                            tool_result        TEXT,
                            error_info         TEXT,
                            start_timestamp    TEXT NOT NULL,
                            finish_timestamp   TEXT,
                            final_status       TEXT NOT NULL,
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_artifacts_task ON artifacts(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_artifacts_agent ON artifacts(producing_agent_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_execution_traces_execution ON execution_traces(execution_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_execution_traces_task ON execution_traces(task_id)")

                    for column_sql in [
                        "ALTER TABLE tasks ADD COLUMN acceptance_criteria TEXT",
                        "ALTER TABLE tasks ADD COLUMN deliverable_refs TEXT",
                        "ALTER TABLE tasks ADD COLUMN execution_id TEXT",
                    ]:
                        try:
                            conn.execute(column_sql)
                        except sqlite3.OperationalError as exc:
                            if "duplicate column" not in str(exc).lower():
                                raise

                    try:
                        conn.execute("ALTER TABLE artifacts ADD COLUMN metadata TEXT")
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    conn.execute("PRAGMA user_version = 2")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 3:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 2 -> 3: communication tables
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS channels (
                            channel_id         TEXT PRIMARY KEY,
                            name               TEXT NOT NULL,
                            channel_type       TEXT NOT NULL DEFAULT 'direct',
                            associated_task_id TEXT,
                            created_by         TEXT NOT NULL,
                            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
                            metadata           TEXT
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_channels_type ON channels(channel_type)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_channels_task ON channels(associated_task_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS channel_members (
                            channel_id  TEXT NOT NULL,
                            agent_id    TEXT NOT NULL,
                            joined_at   TEXT NOT NULL DEFAULT (datetime('now')),
                            role        TEXT NOT NULL DEFAULT 'member',
                            PRIMARY KEY (channel_id, agent_id),
                            FOREIGN KEY (channel_id) REFERENCES channels(channel_id),
                            FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_channel_members_agent ON channel_members(agent_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS messages (
                            message_id         TEXT PRIMARY KEY,
                            conversation_id    TEXT NOT NULL,
                            channel_id         TEXT,
                            sender_id          TEXT NOT NULL,
                            sender_role        TEXT NOT NULL,
                            recipient_id       TEXT,
                            message_type       TEXT NOT NULL DEFAULT 'direct',
                            content            TEXT NOT NULL,
                            task_id            TEXT,
                            parent_message_id  TEXT,
                            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
                            metadata           TEXT,
                            FOREIGN KEY (channel_id) REFERENCES channels(channel_id),
                            FOREIGN KEY (sender_id) REFERENCES agents(agent_id),
                            FOREIGN KEY (recipient_id) REFERENCES agents(agent_id),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id),
                            FOREIGN KEY (parent_message_id) REFERENCES messages(message_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_channel ON messages(channel_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_sender ON messages(sender_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_recipient ON messages(recipient_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_task ON messages(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_created ON messages(created_at)")

                    conn.execute("PRAGMA user_version = 3")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 4:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 3 -> 4: communication governance table
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS communication_governance (
                            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                            agent_id           TEXT NOT NULL,
                            scope              TEXT NOT NULL DEFAULT 'agent',
                            scope_id           TEXT NOT NULL,
                            window_start       TEXT NOT NULL,
                            message_count      INTEGER NOT NULL DEFAULT 0,
                            last_message_at    TEXT NOT NULL DEFAULT (datetime('now')),
                            UNIQUE (agent_id, scope, scope_id, window_start)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_comm_governance_agent ON communication_governance(agent_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_comm_governance_scope ON communication_governance(scope, scope_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_comm_governance_window ON communication_governance(window_start)")

                    conn.execute("PRAGMA user_version = 4")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 5:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 4 -> 5: model registry and routing decisions tables (M4)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS model_registry (
                            model_id             TEXT PRIMARY KEY,
                            alias                TEXT NOT NULL UNIQUE,
                            deployment_id        TEXT NOT NULL,
                            provider             TEXT NOT NULL DEFAULT 'nim',
                            context_window       INTEGER NOT NULL DEFAULT 8192,
                            max_output_tokens    INTEGER NOT NULL DEFAULT 4096,
                            supports_tools       INTEGER NOT NULL DEFAULT 0,
                            supports_structured_output INTEGER NOT NULL DEFAULT 0,
                            supports_vision      INTEGER NOT NULL DEFAULT 0,
                            supports_streaming   INTEGER NOT NULL DEFAULT 0,
                            availability         TEXT NOT NULL DEFAULT 'UNKNOWN',
                            priority             INTEGER NOT NULL DEFAULT 50,
                            fallback_eligible    INTEGER NOT NULL DEFAULT 1,
                            metadata             TEXT,
                            created_at           TEXT NOT NULL DEFAULT (datetime('now')),
                            updated_at           TEXT NOT NULL DEFAULT (datetime('now'))
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_registry_alias ON model_registry(alias)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_registry_availability ON model_registry(availability)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_registry_deployment ON model_registry(deployment_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS routing_decisions (
                            routing_decision_id   TEXT PRIMARY KEY,
                            task_id               TEXT,
                            agent_id              TEXT,
                            agent_role            TEXT NOT NULL,
                            task_category         TEXT NOT NULL DEFAULT 'general_reasoning',
                            complexity            TEXT NOT NULL DEFAULT 'MEDIUM',
                            selected_model_alias  TEXT NOT NULL,
                            selected_deployment   TEXT NOT NULL,
                            required_capabilities TEXT NOT NULL,
                            selection_reason      TEXT NOT NULL,
                            fallback_used         INTEGER NOT NULL DEFAULT 0,
                            fallback_attempts     INTEGER NOT NULL DEFAULT 0,
                            rejected_candidates   TEXT,
                            timestamp             TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_routing_decisions_task ON routing_decisions(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_routing_decisions_model ON routing_decisions(selected_model_alias)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_routing_decisions_timestamp ON routing_decisions(timestamp)")
                    conn.execute("PRAGMA user_version = 5")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 6:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 5 -> 6: planning tables (M5)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS plans (
                            plan_id             TEXT PRIMARY KEY,
                            objective           TEXT NOT NULL,
                            status              TEXT NOT NULL DEFAULT 'drafting',
                            version             INTEGER NOT NULL DEFAULT 1,
                            created_by          TEXT NOT NULL,
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            parent_plan_id      TEXT,
                            revision_reason     TEXT,
                            explicit_objectives TEXT DEFAULT '[]',
                            required_outcomes   TEXT DEFAULT '[]',
                            acceptance_criteria TEXT DEFAULT '[]',
                            constraints         TEXT DEFAULT '[]',
                            assumptions         TEXT DEFAULT '[]',
                            known_uncertainties TEXT DEFAULT '[]',
                            relevant_context_refs TEXT DEFAULT '[]',
                            linked_task_ids     TEXT DEFAULT '[]',
                            FOREIGN KEY (parent_plan_id) REFERENCES plans(plan_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plans_status ON plans(status)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plans_created_by ON plans(created_by)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plans_parent ON plans(parent_plan_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS plan_steps (
                            step_id                TEXT PRIMARY KEY,
                            plan_id                TEXT NOT NULL,
                            title                  TEXT NOT NULL,
                            description            TEXT NOT NULL DEFAULT '',
                            assigned_role          TEXT NOT NULL,
                            task_category          TEXT NOT NULL DEFAULT 'general_reasoning',
                            complexity             TEXT NOT NULL DEFAULT 'MEDIUM',
                            acceptance_criteria    TEXT DEFAULT '[]',
                            dependencies           TEXT DEFAULT '[]',
                            required_capabilities  TEXT DEFAULT '[]',
                            expected_deliverables  TEXT DEFAULT '[]',
                            relevant_risks         TEXT DEFAULT '[]',
                            estimated_effort       TEXT,
                            verification_requirements TEXT DEFAULT '[]',
                            linked_task_id         TEXT,
                            execution_status       TEXT NOT NULL DEFAULT 'pending',
                            assigned_agent_id      TEXT,
                            actual_result          TEXT,
                            deliverable_refs       TEXT DEFAULT '[]',
                            completion_evidence    TEXT,
                            FOREIGN KEY (plan_id) REFERENCES plans(plan_id),
                            FOREIGN KEY (linked_task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_steps_plan ON plan_steps(plan_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_steps_status ON plan_steps(execution_status)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_steps_linked_task ON plan_steps(linked_task_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS plan_reviews (
                            review_id           TEXT PRIMARY KEY,
                            plan_id             TEXT NOT NULL,
                            reviewer_id         TEXT NOT NULL,
                            reviewer_role       TEXT NOT NULL,
                            decision            TEXT NOT NULL,
                            score               REAL NOT NULL DEFAULT 0.0,
                            findings            TEXT DEFAULT '[]',
                            evidence            TEXT DEFAULT '[]',
                            failed_criteria     TEXT DEFAULT '[]',
                            required_corrections TEXT DEFAULT '[]',
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (plan_id) REFERENCES plans(plan_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_reviews_plan ON plan_reviews(plan_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_reviews_decision ON plan_reviews(decision)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS plan_versions (
                            version             INTEGER NOT NULL,
                            plan_id             TEXT NOT NULL,
                            objective           TEXT NOT NULL,
                            steps               TEXT NOT NULL DEFAULT '[]',
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            revision_reason     TEXT,
                            triggering_event    TEXT,
                            PRIMARY KEY (version, plan_id),
                            FOREIGN KEY (plan_id) REFERENCES plans(plan_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_versions_plan ON plan_versions(plan_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS plan_events (
                            event_id     TEXT PRIMARY KEY,
                            plan_id      TEXT NOT NULL,
                            event_type   TEXT NOT NULL,
                            details      TEXT DEFAULT '{}',
                            created_at   TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (plan_id) REFERENCES plans(plan_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_events_plan ON plan_events(plan_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_plan_events_type ON plan_events(event_type)")

                    conn.execute("PRAGMA user_version = 6")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 7:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 6 -> 7: resource governance tables (M6)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS resource_reservations (
                            reservation_id     TEXT PRIMARY KEY,
                            resource_type      TEXT NOT NULL,
                            owner_id           TEXT NOT NULL,
                            task_id            TEXT,
                            requested_capacity REAL NOT NULL DEFAULT 1,
                            reserved_capacity  REAL NOT NULL DEFAULT 1,
                            consumed_capacity  REAL NOT NULL DEFAULT 0,
                            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
                            expires_at         TEXT,
                            heartbeat_at       TEXT,
                            status             TEXT NOT NULL DEFAULT 'active'
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_resource_reservations_owner ON resource_reservations(owner_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_resource_reservations_type ON resource_reservations(resource_type)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_resource_reservations_status ON resource_reservations(status)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_resource_reservations_task ON resource_reservations(task_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS token_accounting (
                            accounting_id   TEXT PRIMARY KEY,
                            resource_type   TEXT NOT NULL,
                            owner_id        TEXT NOT NULL,
                            task_id         TEXT,
                            model_alias     TEXT,
                            role            TEXT,
                            estimated       REAL NOT NULL DEFAULT 0,
                            actual          REAL NOT NULL DEFAULT 0,
                            unit            TEXT NOT NULL DEFAULT 'count',
                            recorded_at     TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_token_accounting_owner ON token_accounting(owner_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_token_accounting_type ON token_accounting(resource_type)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_token_accounting_model ON token_accounting(model_alias)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_token_accounting_recorded ON token_accounting(recorded_at)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS admission_decisions (
                            decision_id     TEXT PRIMARY KEY,
                            resource_type   TEXT NOT NULL,
                            owner_id        TEXT NOT NULL,
                            task_id         TEXT,
                            decision        TEXT NOT NULL,
                            reason          TEXT NOT NULL,
                            requested_capacity REAL NOT NULL DEFAULT 1,
                            current_usage   REAL NOT NULL DEFAULT 0,
                            capacity        REAL NOT NULL DEFAULT 0,
                            remaining       REAL NOT NULL DEFAULT 0,
                            created_at      TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_admission_decisions_owner ON admission_decisions(owner_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_admission_decisions_decision ON admission_decisions(decision)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_admission_decisions_created ON admission_decisions(created_at)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS adaptive_concurrency_state (
                            resource_type   TEXT PRIMARY KEY,
                            effective_max   INTEGER NOT NULL DEFAULT 1,
                            hard_max        INTEGER NOT NULL DEFAULT 1,
                            min_concurrency INTEGER NOT NULL DEFAULT 1,
                            ema_latency_ms  REAL NOT NULL DEFAULT 0,
                            error_rate      REAL NOT NULL DEFAULT 0,
                            last_adjusted   TEXT NOT NULL DEFAULT (datetime('now')),
                            adjustment_reason TEXT
                        )
                    """)

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS local_resource_snapshots (
                            snapshot_id   TEXT PRIMARY KEY,
                            recorded_at   TEXT NOT NULL DEFAULT (datetime('now')),
                            mem_total_kb  INTEGER,
                            mem_available_kb INTEGER,
                            mem_used_kb   INTEGER,
                            mem_pressure  TEXT NOT NULL DEFAULT 'NORMAL',
                            cpu_load_1m   REAL,
                            cpu_percent   REAL,
                            load_1m       REAL,
                            disk_total_bytes INTEGER,
                            disk_used_bytes  INTEGER
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_local_resource_snapshots_recorded ON local_resource_snapshots(recorded_at)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS reservation_leases (
                            lease_id          TEXT PRIMARY KEY,
                            reservation_id    TEXT NOT NULL,
                            owner_id          TEXT NOT NULL,
                            resource_type     TEXT NOT NULL,
                            expires_at        TEXT NOT NULL,
                            heartbeat_at       TEXT,
                            ttl_seconds        REAL NOT NULL,
                            status             TEXT NOT NULL DEFAULT 'active'
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_reservation_leases_owner ON reservation_leases(owner_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_reservation_leases_expires ON reservation_leases(expires_at)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_reservation_leases_status ON reservation_leases(status)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS queue_entries (
                            queue_id       TEXT PRIMARY KEY,
                            resource_type  TEXT NOT NULL,
                            owner_id       TEXT NOT NULL,
                            task_id        TEXT,
                            priority       INTEGER NOT NULL DEFAULT 0,
                            enqueued_at    TEXT NOT NULL DEFAULT (datetime('now')),
                            timeout_at     TEXT,
                            status         TEXT NOT NULL DEFAULT 'queued',
                            reason         TEXT,
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_queue_entries_resource ON queue_entries(resource_type)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_queue_entries_status ON queue_entries(status)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_queue_entries_priority ON queue_entries(priority)")

                    conn.execute("PRAGMA user_version = 7")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 8:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 7 -> 8: provider request event tracking (M6.5)
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS provider_request_events (
                            event_id           TEXT PRIMARY KEY,
                            provider           TEXT NOT NULL,
                            deployment_id      TEXT,
                            owner_id           TEXT NOT NULL,
                            task_id            TEXT,
                            routing_attempt_id TEXT,
                            dispatched_at      TEXT NOT NULL DEFAULT (datetime('now')),
                            result_status      TEXT,
                            tokens_in          INTEGER,
                            tokens_out         INTEGER,
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_request_events_provider ON provider_request_events(provider)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_request_events_dispatched ON provider_request_events(dispatched_at)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_request_events_owner ON provider_request_events(owner_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_request_events_task ON provider_request_events(task_id)")

                    conn.execute("PRAGMA user_version = 8")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 9:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 8 -> 9: plan approval persistence (M6.5-R1)
                    # Add approval metadata columns to plans table
                    for column_sql in [
                        "ALTER TABLE plans ADD COLUMN approved_by TEXT",
                        "ALTER TABLE plans ADD COLUMN approved_version INTEGER",
                        "ALTER TABLE plans ADD COLUMN approved_at TEXT",
                    ]:
                        try:
                            conn.execute(column_sql)
                        except sqlite3.OperationalError as exc:
                            if "duplicate column" not in str(exc).lower():
                                raise

                    # Add plan_id column to approval_decisions for plan approval audit
                    # (proposal_id remains for PSE proposals; plan_id is new for plan approvals)
                    try:
                        conn.execute("ALTER TABLE approval_decisions ADD COLUMN plan_id TEXT")
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    conn.execute("PRAGMA user_version = 9")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 10:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 9 -> 10: Make proposal_id nullable in approval_decisions
                    # so plan approvals can be recorded without a PSE proposal.
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS approval_decisions_new (
                            id                 INTEGER PRIMARY KEY AUTOINCREMENT,
                            proposal_id        TEXT,
                            decision           TEXT NOT NULL,
                            decided_by         TEXT NOT NULL,
                            decided_at         TEXT,
                            reason             TEXT,
                            plan_id            TEXT
                        )
                    """)
                    conn.execute("""
                        INSERT INTO approval_decisions_new
                        (id, proposal_id, decision, decided_by, decided_at, reason, plan_id)
                        SELECT id, proposal_id, decision, decided_by, decided_at, reason, plan_id
                        FROM approval_decisions
                    """)
                    conn.execute("DROP TABLE approval_decisions")
                    conn.execute("ALTER TABLE approval_decisions_new RENAME TO approval_decisions")
                    conn.execute("PRAGMA user_version = 10")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 11:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 10 -> 11: durable token and RPM accounting (M6.5-R1.1)
                    # Add role and model_alias columns to resource_reservations
                    # so _load_token_state() can restore per-scope token counters.
                    for column_sql in [
                        "ALTER TABLE resource_reservations ADD COLUMN role TEXT",
                        "ALTER TABLE resource_reservations ADD COLUMN model_alias TEXT",
                    ]:
                        try:
                            conn.execute(column_sql)
                        except sqlite3.OperationalError as exc:
                            if "duplicate column" not in str(exc).lower():
                                raise

                    # Add dispatched_ts (Unix timestamp) column to provider_request_events
                    # for restart-safe rolling-window comparison.
                    try:
                        conn.execute(
                            "ALTER TABLE provider_request_events ADD COLUMN dispatched_ts REAL"
                        )
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    # Backfill dispatched_ts from dispatched_at for existing rows.
                    conn.execute("""
                        UPDATE provider_request_events
                        SET dispatched_ts = (
                            SELECT CAST(strftime('%s', dispatched_at) AS REAL)
                        )
                        WHERE dispatched_ts IS NULL
                    """)

                    conn.execute("PRAGMA user_version = 11")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 12:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 11 -> 12: durable token accounting (M6.5-R1.1)
                    # Add reserved column to token_accounting so _load_token_state()
                    # can distinguish reservation records from reconciliation records.
                    try:
                        conn.execute(
                            "ALTER TABLE token_accounting ADD COLUMN reserved INTEGER NOT NULL DEFAULT 0"
                        )
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    # Backfill: treat existing records as consumed (reserved=0)
                    # since we cannot reliably distinguish them without the column.
                    conn.execute(
                        "UPDATE token_accounting SET reserved = 0 WHERE reserved IS NULL"
                    )

                    conn.execute("PRAGMA user_version = 12")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 13:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 12 -> 13: idempotent token reconciliation (M6.5-R1.3-A)
                    # Add request_id column to token_accounting for stable request
                    # identity across reservation, reconciliation, and release.
                    try:
                        conn.execute(
                            "ALTER TABLE token_accounting ADD COLUMN request_id TEXT"
                        )
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    # Add request_id column to resource_reservations to link
                    # reservations to their reconciliations.
                    try:
                        conn.execute(
                            "ALTER TABLE resource_reservations ADD COLUMN request_id TEXT"
                        )
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    # Unique index on token_accounting(request_id) where reserved=0
                    # enforces idempotent reconciliation: only one reconciliation
                    # row per request_id.
                    conn.execute(
                        """CREATE UNIQUE INDEX IF NOT EXISTS
                           idx_token_accounting_request_id_consumed
                           ON token_accounting(request_id)
                           WHERE reserved = 0 AND request_id IS NOT NULL"""
                    )

                    conn.execute("PRAGMA user_version = 13")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 14:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 13 -> 14: Model qualification tables (M6.6-R2)
                    # Provider discovery records
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS model_providers (
                            provider_id           TEXT PRIMARY KEY,
                            provider_name         TEXT NOT NULL,
                            provider_type         TEXT NOT NULL,          -- nim, litellm, cloudflare, runcrates, groq, openrouter, etc.
                            api_endpoint        TEXT,                     -- documented API endpoint
                            free_endpoint       INTEGER NOT NULL DEFAULT 0,  -- 0/1 boolean
                            requires_payment    INTEGER NOT NULL DEFAULT 0,  -- 0/1 boolean
                            billing_required    INTEGER NOT NULL DEFAULT 0,  -- 0/1 boolean
                            auto_recharge       INTEGER NOT NULL DEFAULT 0,  -- 0/1 boolean
                            free_quota          TEXT,                      -- JSON: quota limits and reset info
                            rate_limits         TEXT,                      -- JSON: rate limit info
                            documentation_url   TEXT,                      -- official docs URL
                            catalogue_url       TEXT,                      -- model catalogue URL
                            last_verified       TEXT,                      -- ISO timestamp
                            verification_status TEXT NOT NULL DEFAULT 'pending',  -- pending, verified, rejected
                            notes               TEXT,
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_providers_name ON model_providers(provider_name)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_providers_type ON model_providers(provider_type)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_providers_free ON model_providers(free_endpoint)")

                    # Model qualification records
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS model_qualifications (
                            qualification_id  TEXT PRIMARY KEY,
                            provider_id       TEXT NOT NULL,
                            model_alias       TEXT NOT NULL UNIQUE,
                            deployment_id     TEXT,
                            model_name        TEXT,                      -- exact provider model identifier
                            provider_model_id TEXT,                      -- provider's model ID
                            context_window    INTEGER,
                            max_output_tokens INTEGER,
                            supports_tools        INTEGER NOT NULL DEFAULT 0,
                            supports_structured_output INTEGER NOT NULL DEFAULT 0,
                            supports_vision       INTEGER NOT NULL DEFAULT 0,
                            supports_streaming    INTEGER NOT NULL DEFAULT 0,
                            supports_reasoning    INTEGER NOT NULL DEFAULT 0,
                            supports_coding       INTEGER NOT NULL DEFAULT 0,
                            state               TEXT NOT NULL DEFAULT 'DISCOVERED',  -- DISCOVERED, UNVERIFIED, FREE_ELIGIBLE, TECHNICALLY_COMPATIBLE, BENCHMARKING, QUALIFIED, CONDITIONALLY_QUALIFIED, REJECTED, DEPRECATED
                            free_eligible       INTEGER NOT NULL DEFAULT 0,          -- 0/1 boolean
                            overall_score       REAL,                                -- 0-100
                            role_suitability    TEXT,                                -- JSON: role -> suitability
                            failure_reason      TEXT,                              -- reason for rejection/failure
                            evidence            TEXT,                                -- JSON: supporting evidence
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            updated_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (provider_id) REFERENCES model_providers(provider_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_qualifications_provider ON model_qualifications(provider_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_qualifications_alias ON model_qualifications(model_alias)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_qualifications_state ON model_qualifications(state)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_model_qualifications_free ON model_qualifications(free_eligible)")

                    # Benchmark results
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS benchmark_results (
                            result_id           TEXT PRIMARY KEY,
                            qualification_id    TEXT NOT NULL,
                            benchmark_name      TEXT NOT NULL,            -- reasoning, coding, tool_calling, structured_output, context, reliability
                            test_version        TEXT NOT NULL,
                            score               REAL NOT NULL,            -- 0-100
                            details             TEXT,                     -- JSON: detailed results
                            latency_ms          REAL,
                            tokens_in           INTEGER,
                            tokens_out          INTEGER,
                            timestamp           TEXT NOT NULL DEFAULT (datetime('now')),
                            provider_response   TEXT,                     -- JSON: raw provider response (redacted)
                            error_message       TEXT,                     -- nullable
                            FOREIGN KEY (qualification_id) REFERENCES model_qualifications(qualification_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_benchmark_results_qual ON benchmark_results(qualification_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_benchmark_results_name ON benchmark_results(benchmark_name)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_benchmark_results_timestamp ON benchmark_results(timestamp)")

                    # Free eligibility verification records
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS free_eligibility (
                            eligibility_id    TEXT PRIMARY KEY,
                            provider_id       TEXT NOT NULL,
                            model_alias       TEXT NOT NULL,
                            eligible          INTEGER NOT NULL DEFAULT 0,   -- 0/1 boolean
                            category          TEXT NOT NULL,                -- free_hosted, free_tier, downloadable, paid, promotional
                            quota_info        TEXT,                         -- JSON: quota limits and reset
                            billing_required  INTEGER NOT NULL DEFAULT 0,   -- 0/1 boolean
                            auto_recharge     INTEGER NOT NULL DEFAULT 0,   -- 0/1 boolean
                            paid_fallback     INTEGER NOT NULL DEFAULT 0,   -- 0/1 boolean
                            verification_method TEXT,                       -- documentation, api_test, etc.
                            verified_at         TEXT NOT NULL DEFAULT (datetime('now')),
                            evidence_url        TEXT,                       -- official docs URL
                            notes               TEXT,
                            FOREIGN KEY (provider_id) REFERENCES model_providers(provider_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_free_eligibility_provider ON free_eligibility(provider_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_free_eligibility_model ON free_eligibility(model_alias)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_free_eligibility_eligible ON free_eligibility(eligible)")

                    conn.execute("PRAGMA user_version = 14")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 15:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 14 -> 15: Operational free quota enforcement (M6.6-R2.1)
                    # Tracks consumed and reserved quota per provider/model per time window.
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS provider_quota_config (
                            config_id          TEXT PRIMARY KEY,
                            provider_id        TEXT NOT NULL,
                            model_alias        TEXT NOT NULL,
                            quota_type         TEXT NOT NULL,       -- 'requests' or 'tokens'
                            limit_value        INTEGER NOT NULL,
                            window_seconds     INTEGER NOT NULL,   -- time window in seconds
                            window_start       TEXT NOT NULL,       -- ISO timestamp of window start
                            created_at         TEXT NOT NULL DEFAULT (datetime('now')),
                            updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (provider_id) REFERENCES model_providers(provider_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_quota_config_provider ON provider_quota_config(provider_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_quota_config_model ON provider_quota_config(model_alias)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_quota_config_type ON provider_quota_config(quota_type)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS provider_quota_usage (
                            usage_id         TEXT PRIMARY KEY,
                            provider_id      TEXT NOT NULL,
                            model_alias      TEXT NOT NULL,
                            quota_type       TEXT NOT NULL,       -- 'requests' or 'tokens'
                            consumed         INTEGER NOT NULL DEFAULT 0,
                            reserved         INTEGER NOT NULL DEFAULT 0,
                            window_start     TEXT NOT NULL,
                            updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (provider_id) REFERENCES model_providers(provider_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_quota_usage_provider ON provider_quota_usage(provider_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_quota_usage_model ON provider_quota_usage(model_alias)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_quota_usage_type ON provider_quota_usage(quota_type)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_provider_quota_usage_window ON provider_quota_usage(window_start)")

                    conn.execute("PRAGMA user_version = 15")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 16:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 15 -> 16: Quota integrity and crash recovery (M6.6-R2.1.1)
                    # Add reservation lifecycle state and reservation_id to provider_quota_usage
                    # Add quota_accounting_policy to provider_quota_config
                    try:
                        conn.execute(
                            "ALTER TABLE provider_quota_usage ADD COLUMN status TEXT NOT NULL DEFAULT 'ACTIVE'"
                        )
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    try:
                        conn.execute(
                            "ALTER TABLE provider_quota_usage ADD COLUMN reservation_id TEXT"
                        )
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    try:
                        conn.execute(
                            "ALTER TABLE provider_quota_config ADD COLUMN quota_accounting_policy TEXT NOT NULL DEFAULT 'INPUT_PLUS_OUTPUT'"
                        )
                    except sqlite3.OperationalError as exc:
                        if "duplicate column" not in str(exc).lower():
                            raise

                    conn.execute("PRAGMA user_version = 16")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 17:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 16 -> 17: Task leases and worker health (M6.8)
                    # Task leases provide bounded-duration ownership for running tasks,
                    # enabling safe recovery and preventing duplicate execution.
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS task_leases (
                            lease_id          TEXT PRIMARY KEY,
                            task_id           TEXT NOT NULL,
                            owner_id          TEXT NOT NULL,
                            acquired_at       TEXT NOT NULL,
                            expires_at        TEXT NOT NULL,
                            renewed_at        TEXT,
                            status            TEXT NOT NULL DEFAULT 'active',
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id),
                            FOREIGN KEY (owner_id) REFERENCES agents(agent_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_leases_task ON task_leases(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_leases_owner ON task_leases(owner_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_leases_status ON task_leases(status)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_leases_expires ON task_leases(expires_at)")

                    # Unique constraint on active leases per task: only one active lease per task.
                    conn.execute("""
                        CREATE UNIQUE INDEX IF NOT EXISTS idx_task_leases_active_task
                        ON task_leases(task_id)
                        WHERE status = 'active'
                    """)

                    # Worker health columns on agents table.
                    for column_sql in [
                        "ALTER TABLE agents ADD COLUMN health_status TEXT NOT NULL DEFAULT 'IDLE'",
                        "ALTER TABLE agents ADD COLUMN last_heartbeat_ts TEXT",
                        "ALTER TABLE agents ADD COLUMN failure_count INTEGER NOT NULL DEFAULT 0",
                    ]:
                        try:
                            conn.execute(column_sql)
                        except sqlite3.OperationalError as exc:
                            if "duplicate column" not in str(exc).lower():
                                raise

                    conn.execute("PRAGMA user_version = 17")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 18:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 17 -> 18: Observability event history (M9.2)
                    # Centralized lifecycle event table for task/agent/delegation/
                    # execution/QA/recovery events. Additive only; preserves
                    # all existing records.
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS observability_events (
                            event_id         TEXT PRIMARY KEY,
                            event_type       TEXT NOT NULL,
                            category         TEXT NOT NULL,
                            task_id          TEXT,
                            agent_id         TEXT,
                            execution_id     TEXT,
                            correlation_id   TEXT,
                            timestamp        TEXT NOT NULL,
                            duration_ms      REAL,
                            metadata         TEXT
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_observability_events_type ON observability_events(event_type)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_observability_events_task ON observability_events(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_observability_events_agent ON observability_events(agent_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_observability_events_correlation ON observability_events(correlation_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_observability_events_timestamp ON observability_events(timestamp)")

                    conn.execute("PRAGMA user_version = 18")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 19:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 18 -> 19: Intelligent orchestration (M9.3)
                    # Additive tables for task assessment, orchestration plans,
                    # and subtask assignments. Preserves all existing records.
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS task_assessments (
                            assessment_id       TEXT PRIMARY KEY,
                            task_id             TEXT NOT NULL,
                            correlation_id      TEXT NOT NULL,
                            assessment_version  TEXT NOT NULL,
                            complexity_score    REAL NOT NULL,
                            complexity_level    TEXT NOT NULL,
                            scope_score         REAL NOT NULL,
                            technical_score     REAL NOT NULL,
                            dependency_score    REAL NOT NULL,
                            risk_score          REAL NOT NULL,
                            parallelization_score REAL NOT NULL,
                            coordination_cost   REAL NOT NULL,
                            required_capabilities TEXT NOT NULL,
                            estimated_workstreams INTEGER NOT NULL,
                            confidence          REAL NOT NULL,
                            evidence            TEXT NOT NULL,
                            reasons             TEXT NOT NULL,
                            warnings            TEXT NOT NULL,
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_assessments_task ON task_assessments(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_assessments_correlation ON task_assessments(correlation_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS orchestration_decisions (
                            decision_id          TEXT PRIMARY KEY,
                            task_id              TEXT NOT NULL,
                            correlation_id       TEXT NOT NULL,
                            strategy             TEXT NOT NULL,
                            reasons              TEXT NOT NULL,
                            rejected_alternatives TEXT NOT NULL,
                            expected_coordination_cost REAL NOT NULL,
                            resource_constraints  TEXT NOT NULL,
                            confidence           REAL NOT NULL,
                            warnings             TEXT NOT NULL,
                            created_at           TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_orchestration_decisions_task ON orchestration_decisions(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_orchestration_decisions_correlation ON orchestration_decisions(correlation_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS subtask_assignments (
                            assignment_id   TEXT PRIMARY KEY,
                            subtask_id      TEXT NOT NULL,
                            task_id         TEXT NOT NULL,
                            agent_id        TEXT,
                            role            TEXT NOT NULL,
                            model           TEXT NOT NULL,
                            strategy        TEXT NOT NULL,
                            execution_order INTEGER NOT NULL,
                            assigned_at     TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (subtask_id) REFERENCES tasks(task_id),
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_subtask_assignments_subtask ON subtask_assignments(subtask_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_subtask_assignments_task ON subtask_assignments(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_subtask_assignments_agent ON subtask_assignments(agent_id)")

                    conn.execute("PRAGMA user_version = 19")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 20:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 19 -> 20: Execution checkpoints (M9.4.4)
                    # Additive table for durable, atomic checkpoints that
                    # preserve enough state to safely resume interrupted
                    # workflows. Preserves all existing records.
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS task_checkpoints (
                            checkpoint_id       TEXT PRIMARY KEY,
                            task_id             TEXT NOT NULL,
                            subtask_id          TEXT,
                            correlation_id      TEXT NOT NULL,
                            checkpoint_stage    TEXT NOT NULL,
                            task_state          TEXT NOT NULL,
                            subtask_state       TEXT,
                            completed_workstreams TEXT NOT NULL DEFAULT '[]',
                            dependency_completion_state TEXT NOT NULL DEFAULT '{}',
                            artifact_references TEXT NOT NULL DEFAULT '[]',
                            assigned_agent_id   TEXT,
                            recovery_attempt_count INTEGER NOT NULL DEFAULT 0,
                            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
                            valid_until         TEXT,
                            FOREIGN KEY (task_id) REFERENCES tasks(task_id),
                            FOREIGN KEY (subtask_id) REFERENCES tasks(task_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_checkpoints_task ON task_checkpoints(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_checkpoints_subtask ON task_checkpoints(subtask_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_checkpoints_correlation ON task_checkpoints(correlation_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_task_checkpoints_created_at ON task_checkpoints(created_at)")

                    conn.execute("PRAGMA user_version = 20")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

            if current_version < 21:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    # Migration 20 -> 21: Independent QA & artifact verification (M9.5)
                    # Additive tables for persistent QA runs, checks, and evidence.
                    # Preserves all existing records.
                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS qa_runs (
                            run_id               TEXT PRIMARY KEY,
                            task_id              TEXT NOT NULL,
                            subtask_id           TEXT,
                            builder_agent_id     TEXT NOT NULL,
                            reviewer_agent_id    TEXT NOT NULL,
                            correlation_id       TEXT NOT NULL,
                            overall_status       TEXT NOT NULL,
                            duration_ms          REAL,
                            evidence_lineage     TEXT NOT NULL DEFAULT 'measured',
                            artifact_revision_snapshot TEXT NOT NULL DEFAULT '{}',
                            created_at           TEXT NOT NULL DEFAULT (datetime('now'))
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_qa_runs_task ON qa_runs(task_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_qa_runs_subtask ON qa_runs(subtask_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_qa_runs_correlation ON qa_runs(correlation_id)")
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_qa_runs_created_at ON qa_runs(created_at)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS qa_checks (
                            check_id   TEXT PRIMARY KEY,
                            run_id     TEXT NOT NULL,
                            check_type TEXT NOT NULL,
                            check_name TEXT NOT NULL,
                            status     TEXT NOT NULL,
                            evidence   TEXT NOT NULL DEFAULT '{}',
                            explanation TEXT,
                            created_at TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (run_id) REFERENCES qa_runs(run_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_qa_checks_run ON qa_checks(run_id)")

                    conn.execute("""
                        CREATE TABLE IF NOT EXISTS qa_evidence (
                            evidence_id TEXT PRIMARY KEY,
                            run_id      TEXT NOT NULL,
                            evidence_type TEXT NOT NULL,
                            reference   TEXT NOT NULL,
                            content_hash TEXT,
                            created_at  TEXT NOT NULL DEFAULT (datetime('now')),
                            FOREIGN KEY (run_id) REFERENCES qa_runs(run_id)
                        )
                    """)
                    conn.execute("CREATE INDEX IF NOT EXISTS idx_qa_evidence_run ON qa_evidence(run_id)")

                    conn.execute("PRAGMA user_version = 21")
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise

        except Exception:
            if self._conn is not None:
                self._conn.rollback()
            raise
        finally:
            pass

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        conn = self.connect()
        return conn.execute(sql, params)

    def executemany(self, sql: str, params: list[tuple]) -> sqlite3.Cursor:
        conn = self.connect()
        return conn.executemany(sql, params)

    def commit(self) -> None:
        """Commit pending changes."""
        if self._conn is not None:
            self._conn.commit()

    def fetchone(self, sql: str, params: tuple = ()) -> sqlite3.Row | None:
        cur = self.execute(sql, params)
        return cur.fetchone()

    def fetchall(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        cur = self.execute(sql, params)
        return cur.fetchall()


_db: Database | None = None


def init_db(path: str | Path | None = None) -> Database:
    """Initialize the global database instance and apply schema."""
    global _db
    if path is None:
        from arrc.core.config import BASE_DIR

        path = BASE_DIR / "arrc.db"
    _db = Database(path)
    _db.connect()
    _db.migrate()
    return _db


def get_db() -> Database:
    """Return the global database instance, initializing if needed."""
    global _db
    if _db is None:
        _db = init_db()
    return _db


def close_db() -> None:
    """Close the global database connection."""
    global _db
    if _db is not None:
        _db.close()
        _db = None
