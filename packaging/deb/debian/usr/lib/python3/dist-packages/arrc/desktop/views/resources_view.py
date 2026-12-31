"""Resources view - resource and quota overview.

Displays real resource information from the ResourceGovernor and
agent registry. Read-only - no configuration mutation.
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard


class ResourcesView(QWidget):
    """Resources view - resource and quota overview.

    Displays real resource information from the backend ResourceGovernor
    and agent registry. Read-only.
    """

    def __init__(self, backend_client=None, signals: Optional[Any] = None, parent=None) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._resources: dict[str, Any] = {}
        self._agents: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Resources")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Metric cards
        metrics_layout = QHBoxLayout()
        metrics_layout.setSpacing(12)

        self.metric_agent_concurrency = MetricCard("Agent Concurrency", "0", "/ 7 max")
        self.metric_active_agents = MetricCard("Active Agents", "0", "")
        self.metric_model_requests = MetricCard("Model Requests", "0", "/ 7 max")
        self.metric_available_slots = MetricCard("Available Slots", "0", "")
        self.metric_redis = MetricCard("Redis", "Unknown", "")
        self.metric_provider = MetricCard("Provider", "NVIDIA NIM", "via LiteLLM")

        # Observability metrics (M9.2)
        self.metric_qa_approval_rate = MetricCard("QA Approval Rate", "0%", "")
        self.metric_recovery_attempts = MetricCard("Recovery Attempts", "0", "")
        self.metric_defects_detected = MetricCard("Defects Detected", "0", "")

        metrics_layout.addWidget(self.metric_agent_concurrency)
        metrics_layout.addWidget(self.metric_active_agents)
        metrics_layout.addWidget(self.metric_model_requests)
        metrics_layout.addWidget(self.metric_available_slots)
        metrics_layout.addWidget(self.metric_redis)
        metrics_layout.addWidget(self.metric_provider)
        metrics_layout.addWidget(self.metric_qa_approval_rate)
        metrics_layout.addWidget(self.metric_recovery_attempts)
        metrics_layout.addWidget(self.metric_defects_detected)
        layout.addLayout(metrics_layout)

        # Resource detail table
        detail_card = QFrame()
        detail_card.setObjectName("metric_card")
        detail_card.setStyleSheet(Theme.table_stylesheet())
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(12)

        detail_title = QLabel("Resource Statistics")
        detail_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        detail_layout.addWidget(detail_title)

        self.stats_table = QTableWidget()
        self.stats_table.setColumnCount(3)
        self.stats_table.setHorizontalHeaderLabels(["Metric", "Value", "Status"])
        self.stats_table.horizontalHeader().setStretchLastSection(True)
        self.stats_table.setStyleSheet(Theme.table_stylesheet())
        self.stats_table.setAlternatingRowColors(True)
        self.stats_table.verticalHeader().setVisible(False)
        self.stats_table.setShowGrid(False)
        detail_layout.addWidget(self.stats_table)

        self.stats_empty = EmptyState(
            "No resource statistics",
            "Resource statistics are not currently available.",
        )
        self.stats_empty.hide()
        detail_layout.addWidget(self.stats_empty)

        layout.addWidget(detail_card)

        # Agent list
        agent_card = QFrame()
        agent_card.setObjectName("metric_card")
        agent_card.setStyleSheet(Theme.table_stylesheet())
        agent_layout = QVBoxLayout(agent_card)
        agent_layout.setContentsMargins(16, 14, 16, 14)
        agent_layout.setSpacing(12)

        agent_title = QLabel("Agent Resource Assignments")
        agent_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        agent_layout.addWidget(agent_title)

        self.agent_table = QTableWidget()
        self.agent_table.setColumnCount(4)
        self.agent_table.setHorizontalHeaderLabels(["Agent ID", "Role", "Status", "Model"])
        self.agent_table.horizontalHeader().setStretchLastSection(True)
        self.agent_table.setStyleSheet(Theme.table_stylesheet())
        self.agent_table.setAlternatingRowColors(True)
        self.agent_table.verticalHeader().setVisible(False)
        self.agent_table.setShowGrid(False)
        agent_layout.addWidget(self.agent_table)

        self.agent_table_empty = EmptyState(
            "No agent assignments",
            "No agents are currently tracked by the resource governor.",
        )
        self.agent_table_empty.hide()
        agent_layout.addWidget(self.agent_table_empty)

        layout.addWidget(agent_card)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.resources_loaded.connect(self.on_resources_loaded)
        self.signals.resources_error.connect(self.on_resources_error)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(dict)
    def on_resources_loaded(self, resources: dict[str, Any]) -> None:
        """Handle resource data from backend."""
        self._resources = resources
        self._agents = resources.get("agents", [])
        self.error_label.hide()

        self.metric_agent_concurrency.set_value(str(resources.get("agent_concurrency", 0)))
        self.metric_agent_concurrency.set_subtext(f"/ {resources.get('max_agents', 7)} max")

        self.metric_active_agents.set_value(str(len([a for a in self._agents if a.get("status") in ("idle", "running")])))
        self.metric_active_agents.set_subtext("agents tracked")

        self.metric_model_requests.set_value(str(resources.get("model_request_concurrency", 0)))
        self.metric_model_requests.set_subtext(f"/ {resources.get('max_model_requests', 7)} max")

        self.metric_available_slots.set_value(str(resources.get("available_agent_slots", 0)))
        self.metric_available_slots.set_subtext("for new agents")

        redis_healthy = resources.get("redis_healthy", False)
        self.metric_redis.set_value("Connected" if redis_healthy else "Unavailable")
        self.metric_redis.set_subtext("Backend coordination")

        self._populate_stats_table(resources.get("stats", {}))
        self._populate_agent_table(self._agents)

    @Slot(str)
    def on_resources_error(self, error: str) -> None:
        """Handle resource load error."""
        self.error_label.setText(f"Failed to load resources: {error}")
        self.error_label.show()

    @Slot(dict)
    def on_metrics_loaded(self, metrics: dict[str, Any]) -> None:
        """Handle aggregated observability metrics from backend."""
        qa = metrics.get("qa", {})
        recovery = metrics.get("recovery", {})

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

        dd = qa.get("defects_detected", {})
        if isinstance(dd, dict):
            self.metric_defects_detected.set_value(str(dd.get("value", 0)))
            self.metric_defects_detected.set_subtext(f"source: {dd.get('source', 'measured')}")

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------

    def _populate_stats_table(self, stats: dict[str, Any]) -> None:
        """Populate the resource statistics table."""
        if not stats:
            self.stats_table.hide()
            self.stats_empty.show()
            return

        self.stats_table.show()
        self.stats_empty.hide()

        # Build rows from stats dict
        rows = []
        for key, value in stats.items():
            if isinstance(value, (dict, list)):
                continue
            rows.append((key.replace("_", " ").title(), str(value), ""))

        self.stats_table.setRowCount(len(rows))
        for row, (metric, value, status) in enumerate(rows):
            self.stats_table.setItem(row, 0, QTableWidgetItem(metric))
            self.stats_table.setItem(row, 1, QTableWidgetItem(value))
            status_item = QTableWidgetItem(status if status else "ok")
            self.stats_table.setItem(row, 2, status_item)

        self.stats_table.resizeColumnsToContents()

    def _populate_agent_table(self, agents: list[dict[str, Any]]) -> None:
        """Populate the agent resource table."""
        self.agent_table.setRowCount(len(agents))
        if len(agents) == 0:
            self.agent_table.hide()
            self.agent_table_empty.show()
            return

        self.agent_table.show()
        self.agent_table_empty.hide()

        for row, agent in enumerate(agents):
            self.agent_table.setItem(row, 0, QTableWidgetItem(agent.get("agent_id", "unknown")))
            self.agent_table.setItem(row, 1, QTableWidgetItem(agent.get("role", "unknown")))
            status_item = QTableWidgetItem(agent.get("status", "unknown"))
            status_item.setForeground(self._status_color(agent.get("status", "unknown")))
            self.agent_table.setItem(row, 2, status_item)
            self.agent_table.setItem(row, 3, QTableWidgetItem(agent.get("model", "unknown")))

        self.agent_table.resizeColumnsToContents()

    def _status_color(self, status: str) -> str:
        """Return color string for a status."""
        mapping = {
            "idle": STATUS_CONNECTED,
            "running": ACCENT_PRIMARY,
            "completed": STATUS_CONNECTED,
            "failed": STATUS_ERROR,
            "stopped": FG_TEXT_DIM,
        }
        return mapping.get(status.lower(), FG_TEXT_MUTED)
