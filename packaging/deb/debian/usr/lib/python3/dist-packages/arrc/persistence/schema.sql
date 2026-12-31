-- ARRC 2.0 SQLite Schema
-- Durable source of truth. Redis is the fast coordination layer.
-- user_version tracks schema migrations.

PRAGMA foreign_keys = ON;

-- Agents registry and lifecycle state
CREATE TABLE IF NOT EXISTS agents (
    agent_id           TEXT PRIMARY KEY,
    role               TEXT NOT NULL,
    model              TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'idle',       -- idle, running, completed, failed, stopped
    task_id            TEXT,                                -- current task (nullable)
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
    started_at         TEXT,
    finished_at        TEXT,
    exit_code          INTEGER,
    error_message      TEXT,
    resource_allocation TEXT,                               -- JSON
    permission_boundary  TEXT,                               -- JSON
    execution_history  TEXT                                 -- JSON array of task_ids
);

-- Task definitions and lifecycle state
CREATE TABLE IF NOT EXISTS tasks (
    task_id            TEXT PRIMARY KEY,
    parent_task_id     TEXT,                                -- nullable, for decomposition
    title              TEXT NOT NULL,
    description        TEXT,
    status             TEXT NOT NULL DEFAULT 'pending',    -- pending, delegated, in_progress, reviewed, completed, failed, cancelled
    priority           INTEGER NOT NULL DEFAULT 0,         -- higher = more important
    role_required      TEXT,                                -- preferred agent role
    model_assigned     TEXT,                                -- model to use
    dependencies       TEXT,                                -- JSON array of task_ids this depends on
    assigned_agent_id  TEXT,                                -- nullable
    result             TEXT,                                -- JSON
    error_message      TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
    completed_at       TEXT,
    correlation_id     TEXT NOT NULL,
    FOREIGN KEY (assigned_agent_id) REFERENCES agents(agent_id)
);

-- Agent execution history
CREATE TABLE IF NOT EXISTS agent_history (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id           TEXT NOT NULL,
    task_id            TEXT NOT NULL,
    action             TEXT NOT NULL,                       -- spawned, started, completed, failed, reassigned, stopped
    timestamp          TEXT NOT NULL DEFAULT (datetime('now')),
    details            TEXT                                 -- JSON
);

-- Task state transitions
CREATE TABLE IF NOT EXISTS task_history (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id            TEXT NOT NULL,
    from_status        TEXT,
    to_status          TEXT NOT NULL,
    changed_by         TEXT NOT NULL,                       -- agent_id or 'system'
    timestamp          TEXT NOT NULL DEFAULT (datetime('now')),
    details            TEXT                                 -- JSON
);

-- Model routing and assignment configuration
CREATE TABLE IF NOT EXISTS model_config (
    role               TEXT PRIMARY KEY,
    model_alias        TEXT NOT NULL,
    provider           TEXT NOT NULL DEFAULT 'nim',
    endpoint           TEXT,
    timeout            REAL NOT NULL DEFAULT 60.0,
    max_retries        INTEGER NOT NULL DEFAULT 3,
    fallback_model     TEXT,                                -- nullable
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Resource accounting records
CREATE TABLE IF NOT EXISTS resource_accounting (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    resource_type      TEXT NOT NULL,                       -- agent, model_request, mcp_execution, rpm, token
    resource_id        TEXT NOT NULL,                       -- e.g. agent_id, model_alias, provider
    timestamp          TEXT NOT NULL DEFAULT (datetime('now')),
    usage              REAL NOT NULL DEFAULT 1.0,
    limit_value        REAL,
    remaining          REAL,
    metadata           TEXT                                 -- JSON
);

-- Modular MCP capability registry
CREATE TABLE IF NOT EXISTS capability_registry (
    module_id          TEXT PRIMARY KEY,
    version            TEXT NOT NULL,
    description        TEXT,
    capabilities       TEXT NOT NULL,                       -- JSON array
    tool_definitions   TEXT,                                -- JSON
    permissions        TEXT NOT NULL,                       -- JSON array
    dependencies       TEXT,                                -- JSON array
    resource_requirements TEXT,                             -- JSON
    compatibility      TEXT,                                -- JSON
    health_status      TEXT NOT NULL DEFAULT 'unknown',     -- healthy, degraded, unhealthy
    registered_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

-- PSE proposals
CREATE TABLE IF NOT EXISTS pse_proposals (
    proposal_id        TEXT PRIMARY KEY,
    problem_statement  TEXT NOT NULL,
    supporting_evidence TEXT,                                -- JSON
    root_cause_analysis TEXT,
    alternatives       TEXT NOT NULL,                       -- JSON array of approaches
    recommended_approach TEXT,
    implementation_plan TEXT,
    dependencies       TEXT,                                -- JSON array
    risks              TEXT,                                -- JSON array
    expected_benefits  TEXT,
    acceptance_criteria TEXT,
    status             TEXT NOT NULL DEFAULT 'discovered',  -- discovered, investigating, proposed, evaluated, approved, rejected, scheduled, implemented, verified
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at         TEXT NOT NULL DEFAULT (datetime('now')),
    approved_by        TEXT,                                -- nullable, user or system
    rejected_reason    TEXT,
    verified_at        TEXT
);

-- Approval decisions
CREATE TABLE IF NOT EXISTS approval_decisions (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id        TEXT NOT NULL,
    decision           TEXT NOT NULL,                       -- approved, rejected
    decided_by         TEXT NOT NULL,
    decided_at         TEXT NOT NULL DEFAULT (datetime('now')),
    reason             TEXT,
    FOREIGN KEY (proposal_id) REFERENCES pse_proposals(proposal_id)
);

-- Audit logs
CREATE TABLE IF NOT EXISTS audit_logs (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    correlation_id     TEXT NOT NULL,
    event_type         TEXT NOT NULL,                       -- agent_spawn, task_delegate, model_request, mcp_invoke, bash_exec, etc.
    actor              TEXT NOT NULL,                       -- agent_id or 'system' or 'user'
    target             TEXT,                                -- task_id, agent_id, etc.
    details            TEXT,                                -- JSON
    timestamp          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- System events
CREATE TABLE IF NOT EXISTS system_events (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type         TEXT NOT NULL,                       -- startup, shutdown, redis_restart, agent_failure, etc.
    source             TEXT NOT NULL,
    details            TEXT,                                -- JSON
    timestamp          TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Indexes for common queries
CREATE INDEX IF NOT EXISTS idx_agents_status ON agents(status);
CREATE INDEX IF NOT EXISTS idx_agents_role ON agents(role);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_parent ON tasks(parent_task_id);
CREATE INDEX IF NOT EXISTS idx_tasks_agent ON tasks(assigned_agent_id);
CREATE INDEX IF NOT EXISTS idx_agent_history_agent ON agent_history(agent_id);
CREATE INDEX IF NOT EXISTS idx_task_history_task ON task_history(task_id);
CREATE INDEX IF NOT EXISTS idx_resource_accounting_type ON resource_accounting(resource_type);
CREATE INDEX IF NOT EXISTS idx_resource_accounting_id ON resource_accounting(resource_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_correlation ON audit_logs(correlation_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_event ON audit_logs(event_type);
CREATE INDEX IF NOT EXISTS idx_system_events_type ON system_events(event_type);

-- Artifacts (files on disk; metadata + hash in SQLite)
-- No FK constraints: task_id is a reference, not a hard dependency
CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id         TEXT PRIMARY KEY,
    task_id             TEXT NOT NULL,
    producing_agent_id  TEXT NOT NULL,
    artifact_type       TEXT NOT NULL,
    storage_location    TEXT NOT NULL,
    integrity_hash      TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    metadata            TEXT                                 -- JSON
);

-- Execution traces (per-iteration observability + recovery)
-- No FK constraints: task_id is a reference, not a hard dependency
CREATE TABLE IF NOT EXISTS execution_traces (
    trace_id           TEXT PRIMARY KEY,
    execution_id       TEXT NOT NULL,
    iteration          INTEGER NOT NULL,
    agent_id           TEXT NOT NULL,
    task_id            TEXT NOT NULL,
    model_used         TEXT NOT NULL,
    request_metadata   TEXT,        -- JSON (redacted)
    action_requested   TEXT,        -- JSON (tool_invocation / final_response)
    tool_result        TEXT,        -- JSON (nullable, redacted)
    error_info         TEXT,        -- JSON (nullable)
    start_timestamp    TEXT NOT NULL,
    finish_timestamp   TEXT,
    final_status       TEXT NOT NULL -- running, success, failed, timed_out, cancelled, budget_exhausted
);

-- Indexes for new tables
CREATE INDEX IF NOT EXISTS idx_artifacts_task ON artifacts(task_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_agent ON artifacts(producing_agent_id);
CREATE INDEX IF NOT EXISTS idx_execution_traces_execution ON execution_traces(execution_id);
CREATE INDEX IF NOT EXISTS idx_execution_traces_task ON execution_traces(task_id);

-- Extend tasks table with new columns (additive only)
ALTER TABLE tasks ADD COLUMN acceptance_criteria TEXT;           -- JSON array
ALTER TABLE tasks ADD COLUMN deliverable_refs TEXT;              -- JSON array of artifact_ids
ALTER TABLE tasks ADD COLUMN execution_id TEXT;                  -- links to execution_traces

-- Task dependencies (parent-child relationships for decomposition)
CREATE TABLE IF NOT EXISTS task_dependencies (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_task_id     TEXT NOT NULL,
    child_task_id      TEXT NOT NULL,
    dependency_type    TEXT NOT NULL DEFAULT 'subtask',  -- subtask, depends_on
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (parent_task_id) REFERENCES tasks(task_id),
    FOREIGN KEY (child_task_id) REFERENCES tasks(task_id)
);
CREATE INDEX IF NOT EXISTS idx_task_dependencies_parent ON task_dependencies(parent_task_id);
CREATE INDEX IF NOT EXISTS idx_task_dependencies_child ON task_dependencies(child_task_id);

-- Communication (M3)
CREATE TABLE IF NOT EXISTS channels (
    channel_id         TEXT PRIMARY KEY,
    name               TEXT NOT NULL,
    channel_type       TEXT NOT NULL DEFAULT 'direct',  -- direct, task, group, broadcast
    associated_task_id TEXT,
    created_by         TEXT NOT NULL,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    metadata           TEXT                               -- JSON
);
CREATE INDEX IF NOT EXISTS idx_channels_type ON channels(channel_type);
CREATE INDEX IF NOT EXISTS idx_channels_task ON channels(associated_task_id);

CREATE TABLE IF NOT EXISTS channel_members (
    channel_id  TEXT NOT NULL,
    agent_id    TEXT NOT NULL,
    joined_at   TEXT NOT NULL DEFAULT (datetime('now')),
    role        TEXT NOT NULL DEFAULT 'member',  -- member, owner
    PRIMARY KEY (channel_id, agent_id),
    FOREIGN KEY (channel_id) REFERENCES channels(channel_id),
    FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
);
CREATE INDEX IF NOT EXISTS idx_channel_members_agent ON channel_members(agent_id);

CREATE TABLE IF NOT EXISTS messages (
    message_id         TEXT PRIMARY KEY,
    conversation_id    TEXT NOT NULL,
    channel_id         TEXT,
    sender_id          TEXT NOT NULL,
    sender_role        TEXT NOT NULL,
    recipient_id       TEXT,
    message_type       TEXT NOT NULL DEFAULT 'direct',  -- direct, channel, broadcast, system, human
    content            TEXT NOT NULL,
    task_id            TEXT,
    parent_message_id  TEXT,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    metadata           TEXT,                             -- JSON
    FOREIGN KEY (channel_id) REFERENCES channels(channel_id),
    FOREIGN KEY (sender_id) REFERENCES agents(agent_id),
    FOREIGN KEY (recipient_id) REFERENCES agents(agent_id),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id),
    FOREIGN KEY (parent_message_id) REFERENCES messages(message_id)
);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id);
CREATE INDEX IF NOT EXISTS idx_messages_channel ON messages(channel_id);
CREATE INDEX IF NOT EXISTS idx_messages_sender ON messages(sender_id);
CREATE INDEX IF NOT EXISTS idx_messages_recipient ON messages(recipient_id);
CREATE INDEX IF NOT EXISTS idx_messages_task ON messages(task_id);
CREATE INDEX IF NOT EXISTS idx_messages_created ON messages(created_at);

-- Communication governance (M3.1)
-- Process-restart-safe rate limiting, per-agent/per-conversation budgets,
-- broadcast limits, and message retention tracking.
CREATE TABLE IF NOT EXISTS communication_governance (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id           TEXT NOT NULL,
    scope              TEXT NOT NULL DEFAULT 'agent',  -- agent, conversation, broadcast
    scope_id           TEXT NOT NULL,
    window_start       TEXT NOT NULL,
    message_count      INTEGER NOT NULL DEFAULT 0,
    last_message_at    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (agent_id, scope, scope_id, window_start)
);
CREATE INDEX IF NOT EXISTS idx_comm_governance_agent ON communication_governance(agent_id);
CREATE INDEX IF NOT EXISTS idx_comm_governance_scope ON communication_governance(scope, scope_id);
CREATE INDEX IF NOT EXISTS idx_comm_governance_window ON communication_governance(window_start);

-- User version for migration tracking
PRAGMA user_version = 6;

-- Planning (M5)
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
);
CREATE INDEX IF NOT EXISTS idx_plans_status ON plans(status);
CREATE INDEX IF NOT EXISTS idx_plans_created_by ON plans(created_by);
CREATE INDEX IF NOT EXISTS idx_plans_parent ON plans(parent_plan_id);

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
);
CREATE INDEX IF NOT EXISTS idx_plan_steps_plan ON plan_steps(plan_id);
CREATE INDEX IF NOT EXISTS idx_plan_steps_status ON plan_steps(execution_status);
CREATE INDEX IF NOT EXISTS idx_plan_steps_linked_task ON plan_steps(linked_task_id);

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
);
CREATE INDEX IF NOT EXISTS idx_plan_reviews_plan ON plan_reviews(plan_id);
CREATE INDEX IF NOT EXISTS idx_plan_reviews_decision ON plan_reviews(decision);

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
);
CREATE INDEX IF NOT EXISTS idx_plan_versions_plan ON plan_versions(plan_id);

CREATE TABLE IF NOT EXISTS plan_events (
    event_id     TEXT PRIMARY KEY,
    plan_id      TEXT NOT NULL,
    event_type   TEXT NOT NULL,
    details      TEXT DEFAULT '{}',
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (plan_id) REFERENCES plans(plan_id)
);
CREATE INDEX IF NOT EXISTS idx_plan_events_plan ON plan_events(plan_id);
CREATE INDEX IF NOT EXISTS idx_plan_events_type ON plan_events(event_type);

-- Model registry (M4): centralized capability catalog for all configured models
CREATE TABLE IF NOT EXISTS model_registry (
    model_id             TEXT PRIMARY KEY,
    alias                TEXT NOT NULL UNIQUE,
    deployment_id        TEXT NOT NULL,
    provider             TEXT NOT NULL DEFAULT 'nim',
    context_window       INTEGER NOT NULL DEFAULT 8192,
    max_output_tokens    INTEGER NOT NULL DEFAULT 4096,
    supports_tools       INTEGER NOT NULL DEFAULT 0,           -- 0/1 boolean
    supports_structured_output INTEGER NOT NULL DEFAULT 0,     -- 0/1 boolean
    supports_vision      INTEGER NOT NULL DEFAULT 0,
    supports_streaming   INTEGER NOT NULL DEFAULT 0,
    availability         TEXT NOT NULL DEFAULT 'UNKNOWN',      -- AVAILABLE, UNAVAILABLE, DEGRADED, UNKNOWN, DISABLED
    priority             INTEGER NOT NULL DEFAULT 50,          -- higher = preferred
    fallback_eligible    INTEGER NOT NULL DEFAULT 1,           -- 0/1 boolean
    metadata             TEXT,                                 -- JSON
    created_at           TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at           TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_model_registry_alias ON model_registry(alias);
CREATE INDEX IF NOT EXISTS idx_model_registry_availability ON model_registry(availability);
CREATE INDEX IF NOT EXISTS idx_model_registry_deployment ON model_registry(deployment_id);

-- Routing decisions (M4): audit trail of model selection decisions
CREATE TABLE IF NOT EXISTS routing_decisions (
    routing_decision_id   TEXT PRIMARY KEY,
    task_id               TEXT,
    agent_id              TEXT,
    agent_role            TEXT NOT NULL,
    task_category         TEXT NOT NULL DEFAULT 'general_reasoning',
    complexity            TEXT NOT NULL DEFAULT 'MEDIUM',
    selected_model_alias  TEXT NOT NULL,
    selected_deployment   TEXT NOT NULL,
    required_capabilities TEXT NOT NULL,                        -- JSON array
    selection_reason      TEXT NOT NULL,
    fallback_used         INTEGER NOT NULL DEFAULT 0,           -- 0/1 boolean
    fallback_attempts     INTEGER NOT NULL DEFAULT 0,
    rejected_candidates   TEXT,                                 -- JSON array of {alias, reason}
    timestamp             TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);
CREATE INDEX IF NOT EXISTS idx_routing_decisions_task ON routing_decisions(task_id);
CREATE INDEX IF NOT EXISTS idx_routing_decisions_model ON routing_decisions(selected_model_alias);
CREATE INDEX IF NOT EXISTS idx_routing_decisions_timestamp ON routing_decisions(timestamp);

-- Resource governance (M6): unified resource-governance control plane.
-- Durable reservation records, admission-decision audit trail, token
-- accounting, adaptive-concurrency state, local-resource snapshots,
-- reservation leases, and queued/deferred work.
CREATE TABLE IF NOT EXISTS resource_reservations (
    reservation_id     TEXT PRIMARY KEY,
    resource_type      TEXT NOT NULL,     -- agent, model_request, tool_execution, provider_rpm, token
    owner_id           TEXT NOT NULL,     -- agent_id or task_id that owns the reservation
    task_id            TEXT,              -- nullable, associated task
    request_id         TEXT,              -- stable unique request identity (M6.5-R1.3-A)
    requested_capacity REAL NOT NULL DEFAULT 1,
    reserved_capacity  REAL NOT NULL DEFAULT 1,
    consumed_capacity  REAL NOT NULL DEFAULT 0,
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at         TEXT,              -- lease expiration (nullable = no expiry)
    heartbeat_at       TEXT,              -- last lease heartbeat
    status             TEXT NOT NULL DEFAULT 'active'
);
CREATE INDEX IF NOT EXISTS idx_resource_reservations_owner ON resource_reservations(owner_id);
CREATE INDEX IF NOT EXISTS idx_resource_reservations_type ON resource_reservations(resource_type);
CREATE INDEX IF NOT EXISTS idx_resource_reservations_status ON resource_reservations(status);
CREATE INDEX IF NOT EXISTS idx_resource_reservations_task ON resource_reservations(task_id);
CREATE INDEX IF NOT EXISTS idx_resource_reservations_request ON resource_reservations(request_id);

-- Token / usage accounting (M6): reconciles estimated reservations with
-- actual provider-reported usage. Distinguishes estimated vs actual.
CREATE TABLE IF NOT EXISTS token_accounting (
    accounting_id   TEXT PRIMARY KEY,
    resource_type   TEXT NOT NULL,     -- token, model_request, tool_execution
    owner_id        TEXT NOT NULL,     -- agent_id or task_id
    task_id         TEXT,              -- nullable
    request_id      TEXT,              -- stable unique request identity (M6.5-R1.3-A)
    model_alias     TEXT,              -- nullable, model for token usage
    role            TEXT,              -- nullable, agent role
    estimated       REAL NOT NULL DEFAULT 0,   -- estimated (reserved) amount
    actual          REAL NOT NULL DEFAULT 0,   -- actual provider-reported amount
    unit            TEXT NOT NULL DEFAULT 'count', -- count, tokens, seconds
    reserved        INTEGER NOT NULL DEFAULT 0,  -- 1=reservation, 0=reconciliation
    recorded_at     TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);
CREATE INDEX IF NOT EXISTS idx_token_accounting_owner ON token_accounting(owner_id);
CREATE INDEX IF NOT EXISTS idx_token_accounting_type ON token_accounting(resource_type);
CREATE INDEX IF NOT EXISTS idx_token_accounting_model ON token_accounting(model_alias);
CREATE INDEX IF NOT EXISTS idx_token_accounting_recorded ON token_accounting(recorded_at);
CREATE UNIQUE INDEX IF NOT EXISTS idx_token_accounting_request_id_consumed
    ON token_accounting(request_id)
    WHERE reserved = 0 AND request_id IS NOT NULL;

-- Admission decisions (M6): audit trail of ADMITTED/QUEUED/DEFERRED/REJECTED.
CREATE TABLE IF NOT EXISTS admission_decisions (
    decision_id     TEXT PRIMARY KEY,
    resource_type   TEXT NOT NULL,
    owner_id        TEXT NOT NULL,
    task_id         TEXT,
    decision        TEXT NOT NULL,     -- ADMITTED, QUEUED, DEFERRED, REJECTED
    reason          TEXT NOT NULL,
    requested_capacity REAL NOT NULL DEFAULT 1,
    current_usage   REAL NOT NULL DEFAULT 0,
    capacity        REAL NOT NULL DEFAULT 0,
    remaining       REAL NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);
CREATE INDEX IF NOT EXISTS idx_admission_decisions_owner ON admission_decisions(owner_id);
CREATE INDEX IF NOT EXISTS idx_admission_decisions_decision ON admission_decisions(decision);
CREATE INDEX IF NOT EXISTS idx_admission_decisions_created ON admission_decisions(created_at);

-- Adaptive concurrency state (M6): per-resource adaptive targets.
CREATE TABLE IF NOT EXISTS adaptive_concurrency_state (
    resource_type   TEXT PRIMARY KEY,   -- model_request, tool_execution, agent
    effective_max   INTEGER NOT NULL DEFAULT 1,
    hard_max        INTEGER NOT NULL DEFAULT 1,
    min_concurrency INTEGER NOT NULL DEFAULT 1,
    ema_latency_ms  REAL NOT NULL DEFAULT 0,
    error_rate      REAL NOT NULL DEFAULT 0,
    last_adjusted   TEXT NOT NULL DEFAULT (datetime('now')),
    adjustment_reason TEXT
);

-- Local resource snapshots (M6): lightweight Linux resource measurements.
CREATE TABLE IF NOT EXISTS local_resource_snapshots (
    snapshot_id   TEXT PRIMARY KEY,
    recorded_at   TEXT NOT NULL DEFAULT (datetime('now')),
    mem_total_kb  INTEGER,
    mem_available_kb INTEGER,
    mem_used_kb   INTEGER,
    mem_pressure  TEXT NOT NULL DEFAULT 'NORMAL',  -- NORMAL, ELEVATED, CRITICAL
    cpu_load_1m   REAL,
    cpu_percent   REAL,            -- estimate, 0-100
    load_1m       REAL,
    disk_total_bytes INTEGER,
    disk_used_bytes  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_local_resource_snapshots_recorded ON local_resource_snapshots(recorded_at);

-- Reservation leases (M6): leases with heartbeat for recovery.
CREATE TABLE IF NOT EXISTS reservation_leases (
    lease_id          TEXT PRIMARY KEY,
    reservation_id    TEXT NOT NULL,
    owner_id          TEXT NOT NULL,
    resource_type     TEXT NOT NULL,
    expires_at        TEXT NOT NULL,
    heartbeat_at      TEXT NOT NULL,
    ttl_seconds       REAL NOT NULL,
    status            TEXT NOT NULL DEFAULT 'active'
);
CREATE INDEX IF NOT EXISTS idx_reservation_leases_owner ON reservation_leases(owner_id);
CREATE INDEX IF NOT EXISTS idx_reservation_leases_expires ON reservation_leases(expires_at);
CREATE INDEX IF NOT EXISTS idx_reservation_leases_status ON reservation_leases(status);

-- Queue entries (M6): queued/deferred work for backpressure.
CREATE TABLE IF NOT EXISTS queue_entries (
    queue_id       TEXT PRIMARY KEY,
    resource_type  TEXT NOT NULL,
    owner_id       TEXT NOT NULL,
    task_id        TEXT,
    priority       INTEGER NOT NULL DEFAULT 0,   -- higher = more important
    enqueued_at    TEXT NOT NULL DEFAULT (datetime('now')),
    timeout_at     TEXT,                         -- nullable, when the wait expires
    status         TEXT NOT NULL DEFAULT 'queued', -- queued, drained, expired, rejected
    reason         TEXT,
    FOREIGN KEY (task_id) REFERENCES tasks(task_id)
);
CREATE INDEX IF NOT EXISTS idx_queue_entries_resource ON queue_entries(resource_type);
CREATE INDEX IF NOT EXISTS idx_queue_entries_status ON queue_entries(status);
CREATE INDEX IF NOT EXISTS idx_queue_entries_priority ON queue_entries(priority);

-- User version for migration tracking
PRAGMA user_version = 7;
