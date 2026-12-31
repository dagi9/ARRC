"""Command Center view - primary operational overview for ARRC Desktop.

Displays real-time system metrics, agent overview, task overview,
resource overview, and recent activity from the backend.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import (
    ACCENT_ERROR,
    ACCENT_INFO,
    ACCENT_PRIMARY,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BG_APP,
    BORDER_RADIUS_LG,
    BORDER_RADIUS_MD,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_DIM,
    FG_TEXT_MUTED,
    FONT_SIZE_BASE,
    FONT_SIZE_LG,
    FONT_SIZE_MD,
    FONT_SIZE_SM,
    FONT_WEIGHT_BOLD,
    FONT_WEIGHT_MEDIUM,
    FONT_WEIGHT_SEMIBOLD,
    SPACE_LG_PX,
    SPACE_MD_PX,
    SPACE_SM_PX,
    STATUS_CONNECTED,
    STATUS_ERROR,
    STATUS_IDLE,
    STATUS_RUNNING,
    STATUS_UNKNOWN,
    SPACE_XS_PX,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard
from arrc.desktop.widgets.status_indicator import StatusIndicator


class CommandCenter(QWidget):
    """Command Center - operational overview of the ARRC system.

    Displays real-time system metrics, agent overview, task overview,
    resource overview, and recent activity from the backend.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Scroll area for responsive resizing
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"QScrollArea {{ background-color: {BG_APP}; border: none; }}")

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(20)

        # Section: System Overview (readiness + core services)
        content_layout.addWidget(self._create_system_overview_section())

        # Section: Agent Overview
        content_layout.addWidget(self._create_agents_section())

        # Section: Task Overview
        content_layout.addWidget(self._create_tasks_section())

        # Section: Resource Overview
        content_layout.addWidget(self._create_resources_section())

        # Section: Recent Activity
        content_layout.addWidget(self._create_activity_section())

        content_layout.addStretch()
        scroll.setWidget(content)
        layout.addWidget(scroll)

    # ------------------------------------------------------------------
    # Section builders
    # ------------------------------------------------------------------

    def _create_system_overview_section(self) -> QWidget:
        """Create the system overview section with readiness indicator."""
        card = QFrame()
        card.setObjectName("metric_card")
        card.setStyleSheet(Theme.metric_card_stylesheet())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel("System Overview")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        # Readiness status row
        readiness_row = QHBoxLayout()
        readiness_row.setSpacing(SPACE_MD_PX)

        readiness_label = QLabel("System Readiness")
        readiness_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")
        readiness_row.addWidget(readiness_label)

        self.system_status = StatusIndicator()
        readiness_row.addWidget(self._status_indicator_container(self._status_indicator("not_configured", "Not Configured")))
        readiness_row.addStretch()
        layout.addLayout(readiness_row)

        # Metrics grid
        grid = QGridLayout()
        grid.setSpacing(12)

        self.metric_active_agents = MetricCard("Active Agents", "0", "/ 7 max")
        self.metric_running_agents = MetricCard("Running Agents", "0", "")
        self.metric_pending_tasks = MetricCard("Pending Tasks", "0", "")
        self.metric_completed_tasks = MetricCard("Completed Tasks", "0", "")
        self.metric_failed_tasks = MetricCard("Failed Tasks", "0", "")
        self.metric_redis = MetricCard("Redis", "Unknown", "")
        self.metric_litellm = MetricCard("LiteLLM", "Unknown", "")
        self.metric_backend = MetricCard("Orchestrator", "Unknown", "")

        # Observability metrics (M9.2)
        self.metric_task_success_rate = MetricCard("Task Success Rate", "0%", "")
        self.metric_qa_approval_rate = MetricCard("QA Approval Rate", "0%", "")
        self.metric_recovery_attempts = MetricCard("Recovery Attempts", "0", "")
        self.metric_qa_executions = MetricCard("QA Executions", "0", "")

        cards = [
            (self.metric_active_agents, 0, 0),
            (self.metric_running_agents, 0, 1),
            (self.metric_pending_tasks, 0, 2),
            (self.metric_completed_tasks, 0, 3),
            (self.metric_failed_tasks, 0, 4),
            (self.metric_redis, 0, 5),
            (self.metric_litellm, 0, 6),
            (self.metric_backend, 0, 7),
            (self.metric_task_success_rate, 1, 0),
            (self.metric_qa_approval_rate, 1, 1),
            (self.metric_recovery_attempts, 1, 2),
            (self.metric_qa_executions, 1, 3),
        ]
        for card_widget, row, col in cards:
            grid.addWidget(card_widget, row, col)

        layout.addLayout(grid)
        return card

    def _status_indicator_container(self, widget: QWidget) -> QWidget:
        """Wrap a status indicator in a container for layout alignment."""
        container = QWidget()
        container_layout = QHBoxLayout(container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(SPACE_SM_PX)
        container_layout.addWidget(widget)
        container_layout.addStretch()
        return container

    def _create_agents_section(self) -> QWidget:
        card = QFrame()
        card.setObjectName("metric_card")
        card.setStyleSheet(Theme.metric_card_stylesheet())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel("Agent Overview")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        self.agents_table = QTableWidget()
        self.agents_table.setColumnCount(5)
        self.agents_table.setHorizontalHeaderLabels(
            ["Agent ID", "Role", "Status", "Current Task", "Model"]
        )
        self.agents_table.horizontalHeader().setStretchLastSection(True)
        self.agents_table.setStyleSheet(Theme.table_stylesheet())
        self.agents_table.setAlternatingRowColors(True)
        self.agents_table.verticalHeader().setVisible(False)
        self.agents_table.setShowGrid(False)

        self.agents_empty = EmptyState(
            "No agents",
            "No agents are currently registered with the backend.",
        )
        self.agents_empty.hide()

        layout.addWidget(title)
        layout.addWidget(self.agents_table)
        layout.addWidget(self.agents_empty)
        return card

    def _create_tasks_section(self) -> QWidget:
        card = QFrame()
        card.setObjectName("metric_card")
        card.setStyleSheet(Theme.metric_card_stylesheet())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel("Task Overview")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        self.tasks_table = QTableWidget()
        self.tasks_table.setColumnCount(6)
        self.tasks_table.setHorizontalHeaderLabels(
            ["Task ID", "Title", "Status", "Priority", "Agent", "Dependencies"]
        )
        self.tasks_table.horizontalHeader().setStretchLastSection(True)
        self.tasks_table.setStyleSheet(Theme.table_stylesheet())
        self.tasks_table.setAlternatingRowColors(True)
        self.tasks_table.verticalHeader().setVisible(False)
        self.tasks_table.setShowGrid(False)

        self.tasks_empty = EmptyState(
            "No tasks",
            "No tasks have been created through the backend.",
        )
        self.tasks_empty.hide()

        layout.addWidget(title)
        layout.addWidget(self.tasks_table)
        layout.addWidget(self.tasks_empty)
        return card

    def _create_resources_section(self) -> QWidget:
        card = QFrame()
        card.setObjectName("metric_card")
        card.setStyleSheet(Theme.metric_card_stylesheet())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel("Resource Overview")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        grid = QGridLayout()
        grid.setSpacing(12)

        self.metric_provider = MetricCard("Provider", "Unavailable", "")
        self.metric_quota = MetricCard("Quota Status", "Unknown", "")
        self.metric_requests = MetricCard("Requests", "0", "")
        self.metric_tokens = MetricCard("Tokens", "0", "")

        cards = [
            (self.metric_provider, 0, 0),
            (self.metric_quota, 0, 1),
            (self.metric_requests, 0, 2),
            (self.metric_tokens, 0, 3),
        ]
        for card_widget, row, col in cards:
            grid.addWidget(card_widget, row, col)

        layout.addWidget(title)
        layout.addLayout(grid)
        return card

    def _create_activity_section(self) -> QWidget:
        card = QFrame()
        card.setObjectName("metric_card")
        card.setStyleSheet(Theme.metric_card_stylesheet())
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel("Recent Activity")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        self.activity_list = QLabel("No recent activity.")
        self.activity_list.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        self.activity_list.setWordWrap(True)
        layout.addWidget(self.activity_list)

        return card

    # ------------------------------------------------------------------
    # Data update slots
    # ------------------------------------------------------------------

    @Slot(dict)
    def on_overview_loaded(self, overview: dict[str, Any]) -> None:
        """Handle overview data from backend."""
        self.metric_active_agents.set_value(str(overview.get("active_agents", 0)))
        self.metric_active_agents.set_subtext(f"/ {overview.get('max_agents', 7)} max")

        self.metric_running_agents.set_value(str(overview.get("running_agents", 0)))
        self.metric_pending_tasks.set_value(str(overview.get("pending_tasks", 0)))
        self.metric_completed_tasks.set_value(str(overview.get("completed_tasks", 0)))
        self.metric_failed_tasks.set_value(str(overview.get("failed_tasks", 0)))

        redis_healthy = overview.get("redis_healthy", False)
        self.metric_redis.set_value("Connected" if redis_healthy else "Unavailable")
        self.metric_redis.set_subtext("Backend coordination")

        llm_healthy = overview.get("litellm_healthy", False)
        self.metric_litellm.set_value("Connected" if llm_healthy else "Unavailable")
        self.metric_litellm.set_subtext("Inference gateway")

        backend_healthy = overview.get("backend_healthy", False)
        self.metric_backend.set_value("Running" if backend_healthy else "Unavailable")
        self.metric_backend.set_subtext("Task execution")

        # Update system readiness state
        all_healthy = redis_healthy and llm_healthy and backend_healthy
        if all_healthy:
            self.system_status.set_status("connected", "System Ready")
        elif redis_healthy or llm_healthy or backend_healthy:
            self.system_status.set_status("connecting", "Degraded")
        else:
            self._status_indicator.set_status("disconnected", "Not Connected")

    @Slot(list)
    def on_agents_loaded(self, agents: list[dict[str, Any]]) -> None:
        """Handle agent data from backend."""
        self.agents_table.setRowCount(len(agents))
        if len(agents) == 0:
            self.agents_table.hide()
            self.agents_empty.show()
            return

        self.agents_table.show()
        self.agents_empty.hide()

        for row, agent in enumerate(agents):
            self.agents_table.setItem(row, 0, QTableWidgetItem(agent.get("agent_id", "unknown")))
            self.agents_table.setItem(row, 1, QTableWidgetItem(agent.get("role", "unknown")))
            status_item = QTableWidgetItem(agent.get("status", "unknown"))
            status_item.setForeground(self._status_color(agent.get("status", "unknown")))
            self.agents_table.setItem(row, 2, status_item)
            self.agents_table.setItem(row, 3, QTableWidgetItem(agent.get("task_id") or "-"))
            self.agents_table.setItem(row, 4, QTableWidgetItem(agent.get("model", "unknown")))

        self.agents_table.resizeColumnsToContents()

    @Slot(list)
    def on_tasks_loaded(self, tasks: list[dict[str, Any]]) -> None:
        """Handle task data from backend."""
        self.tasks_table.setRowCount(len(tasks))
        if len(tasks) == 0:
            self.tasks_table.hide()
            self.tasks_empty.show()
            return

        self.tasks_table.show()
        self.tasks_empty.hide()

        for row, task in enumerate(tasks):
            self.tasks_table.setItem(row, 0, QTableWidgetItem(task.get("task_id", "unknown")))
            self.tasks_table.setItem(row, 1, QTableWidgetItem(task.get("title", "Untitled")))
            status_item = QTableWidgetItem(task.get("status", "unknown"))
            status_item.setForeground(self._status_color(task.get("status", "unknown")))
            self.tasks_table.setItem(row, 2, status_item)
            self.tasks_table.setItem(row, 3, QTableWidgetItem(str(task.get("priority", 50))))
            self.tasks_table.setItem(row, 4, QTableWidgetItem(task.get("assigned_agent_id") or "-"))
            deps = task.get("dependencies") or []
            self.tasks_table.setItem(row, 5, QTableWidgetItem(f"{len(deps)}" if deps else "-"))

        self.tasks_table.resizeColumnsToContents()

    @Slot(dict)
    def on_resources_loaded(self, resources: dict[str, Any]) -> None:
        """Handle resource data from backend."""
        self.metric_provider.set_value("NVIDIA NIM (via LiteLLM)")
        self.metric_provider.set_subtext("GatewayClient → LiteLLM → provider")

        redis_healthy = resources.get("redis_healthy", False)
        self.metric_quota.set_value("Healthy" if redis_healthy else "Unknown")
        self.metric_quota.set_subtext("Resource governance")

        self.metric_requests.set_value(str(resources.get("model_request_concurrency", 0)))
        self.metric_requests.set_subtext("/ 7 max")

        # Token usage - show "Unavailable" if not retrievable
        tokens = resources.get("stats", {}).get("tokens_used", "Unavailable")
        self.metric_tokens.set_value(str(tokens) if tokens != "Unavailable" else "Unavailable")
        self.metric_tokens.set_subtext("Per budget window")

    @Slot(list)
    def on_artifacts_loaded(self, artifacts: list[dict[str, Any]]) -> None:
        """Handle artifacts data from backend."""
        # Artifacts section not yet rendered in UI - data captured for future use
        pass

    @Slot(dict)
    def on_metrics_loaded(self, metrics: dict[str, Any]) -> None:
        """Handle aggregated observability metrics from backend."""
        task = metrics.get("task", {})
        qa = metrics.get("qa", {})
        recovery = metrics.get("recovery", {})

        tsr = task.get("task_success_rate", {})
        if isinstance(tsr, dict):
            val = tsr.get("value")
            self.metric_task_success_rate.set_value(
                f"{round(float(val)*100, 1)}%" if isinstance(val, (int, float)) else str(val)
            )
            self.metric_task_success_rate.set_subtext(f"source: {tsr.get('source', 'measured')}")

        qar = qa.get("qa_approval_rate", {})
        if isinstance(qar, dict):
            val = qar.get("value")
            self.metric_qa_approval_rate.set_value(
                f"{round(float(val)*100, 1)}%" if isinstance(val, (int, float)) else str(val)
            )
            self.metric_qa_approval_rate.set_subtext(f"source: {qar.get('source', 'measured')}")

        ra = recovery.get("recovery_attempts", {})
        if isinstance(ra, dict):
            self.metric_recovery_attempts.set_value(str(ra.get("value", 0)))
            self.metric_recovery_attempts.set_subtext(f"source: {ra.get('source', 'measured')}")

        qe = qa.get("qa_executions", {})
        if isinstance(qe, dict):
            self.metric_qa_executions.set_value(str(qe.get("value", 0)))
            self.metric_qa_executions.set_subtext(f"source: {qe.get('source', 'measured')}")

    @Slot(str)
    def on_connection_state_changed(self, status: str) -> None:
        """Handle connection state changes."""
        self.metric_redis.set_value("Connected" if status == "connected" else "Disconnected")
        self.metric_redis.set_subtext("Backend coordination")

    def _status_color(self, status: str) -> str:
        """Return QColor-compatible string for a status."""
        mapping = {
            "idle": STATUS_CONNECTED,
            "running": ACCENT_INFO,
            "completed": STATUS_CONNECTED,
            "failed": STATUS_ERROR,
            "stopped": FG_TEXT_DIM,
        }
        return mapping.get(status.lower(), FG_TEXT_MUTED)

    # ------------------------------------------------------------------
    # Status indicator wrapper
    # ------------------------------------------------------------------

    def _status_indicator(self, status: str, message: str) -> StatusIndicator:
        """Create a status indicator widget."""
        indicator = StatusIndicator()
        indicator.set_status(status, message)
        return indicator
