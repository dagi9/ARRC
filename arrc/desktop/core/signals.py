"""Qt signals for cross-thread backend communication.

All backend results are delivered to the UI thread through these signals,
ensuring that Qt widgets are only touched from the GUI thread.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class BackendSignals(QObject):
    """Signals emitted by the backend client on the UI thread."""

    # Connection lifecycle
    connection_state_changed = Signal(str)  # status string
    connection_error = Signal(str)          # error message

    # System overview
    overview_loaded = Signal(dict)          # overview data dict
    overview_error = Signal(str)

    # Agents
    agents_loaded = Signal(list)            # list of agent dicts
    agents_error = Signal(str)
    agent_detail_loaded = Signal(dict)      # single agent detail dict
    agent_detail_error = Signal(str)
    agent_spawned = Signal(dict)            # spawned agent dict
    agent_spawn_error = Signal(str)
    agent_stopped = Signal(str)             # agent_id
    agent_stop_error = Signal(str)

    # Tasks
    tasks_loaded = Signal(list)             # list of task dicts
    tasks_error = Signal(str)
    task_detail_loaded = Signal(dict)       # single task detail dict
    task_detail_error = Signal(str)
    task_created = Signal(dict)             # created task dict
    task_create_error = Signal(str)

    # Resources
    resources_loaded = Signal(dict)         # resource data dict
    resources_error = Signal(str)

    # Artifacts
    artifacts_loaded = Signal(list)         # list of artifact dicts
    artifacts_error = Signal(str)

    # Audit / system events
    audit_loaded = Signal(list)             # list of audit event dicts
    audit_error = Signal(str)
    system_events_loaded = Signal(list)     # list of system event dicts
    system_events_error = Signal(str)

    # Observability metrics and task event history
    metrics_loaded = Signal(dict)           # aggregated metrics dict
    metrics_error = Signal(str)
    task_events_loaded = Signal(list)       # lifecycle events for a task
    task_events_error = Signal(str)
    task_history_loaded = Signal(list)      # task-level execution history
    task_history_error = Signal(str)

    # Configuration
    config_loaded = Signal(dict)            # safe config dict
    config_error = Signal(str)

    # Refresh lifecycle
    refresh_started = Signal()
    refresh_completed = Signal()

    # Application lifecycle
    backend_initialized = Signal(bool)      # success/failure
    backend_shutdown = Signal()

    # CEFS verification data
    cefs_plans_loaded = Signal(list)          # list of verification plan dicts
    cefs_plans_error = Signal(str)
    cefs_evidence_loaded = Signal(list)       # list of evidence dicts
    cefs_evidence_error = Signal(str)
    cefs_failures_loaded = Signal(list)       # list of failure dicts
    cefs_failures_error = Signal(str)

    # ELRS execution history
    elrs_timeline_loaded = Signal(list)       # list of event dicts
    elrs_timeline_error = Signal(str)
    elrs_checkpoints_loaded = Signal(list)    # list of checkpoint dicts
    elrs_checkpoints_error = Signal(str)

    # Authorization
    authorization_requests_loaded = Signal(list)  # list of pending auth requests
    authorization_requests_error = Signal(str)
    authorization_decided = Signal(dict)      # approval/rejection result
    authorization_decision_error = Signal(str)

