"""Resources view - resource and quota overview.

Displays real resource information from the ResourceGovernor and
agent registry. Read-only - no configuration mutation.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Real backend data integration
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QTimer, Qt, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.status_badge import StatusBadge
from arrc.desktop.widgets.empty_state import EmptyState


class ResourcesView(QWidget):
    """Resources view - resource and quota overview.

    Displays real resource information from the backend ResourceGovernor
    and agent registry. Read-only.
    """

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._resources: dict[str, Any] = {}
        self._agents: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()
        self._start_refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("Resources")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Compact metric strip
        metrics_row = QHBoxLayout()
        self.metric_agent_concurrency = self._metric_item("Agent Concurrency", "0", ACCENT_PRIMARY)
        self.metric_active_agents = self._metric_item("Active Agents", "0", ACCENT_SUCCESS)
        self.metric_model_requests = self._metric_item("Model Requests", "0", ACCENT_INFO)
        self.metric_available_slots = self._metric_item("Available Slots", "0", ACCENT_WARNING)
        self.metric_redis = self._metric_item("Redis", "Unknown", STATUS_CONNECTED)
        self.metric_provider = self._metric_item("Provider", "NVIDIA NIM", ACCENT_INFO)

        metrics_row.addWidget(self.metric_agent_concurrency)
        metrics_row.addWidget(self.metric_active_agents)
        metrics_row.addWidget(self.metric_model_requests)
        metrics_row.addWidget(self.metric_available_slots)
        metrics_row.addWidget(self.metric_redis)
        metrics_row.addWidget(self.metric_provider)
        metrics_row.addStretch()
        layout.addLayout(metrics_row)

        # Observability metrics (M9.2) - compact strip
        obs_row = QHBoxLayout()
        self.metric_qa_approval_rate = self._metric_item("QA Approval Rate", "0%", ACCENT_SUCCESS)
        self.metric_recovery_attempts = self._metric_item("Recovery Attempts", "0", ACCENT_WARNING)
        self.metric_defects_detected = self._metric_item("Defects Detected", "0", ACCENT_ERROR)

        obs_row.addWidget(self.metric_qa_approval_rate)
        obs_row.addWidget(self.metric_recovery_attempts)
        obs_row.addWidget(self.metric_defects_detected)
        obs_row.addStretch()
        layout.addLayout(obs_row)

        # Resource statistics table (single card)
        stats_section = QFrame()
        stats_section.setObjectName("stats_section")
        stats_section.setStyleSheet(
            f"""
            QFrame#stats_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        stats_layout = QVBoxLayout(stats_section)
        stats_layout.setContentsMargins(16, 14, 16, 14)
        stats_layout.setSpacing(SPACE_MD_PX)

        stats_title = QLabel("Resource Statistics")
        stats_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        stats_layout.addWidget(stats_title)

        self.stats_table = DataTable(
            columns=["Metric", "Value", "Status"],
            row_height=36,
        )
        stats_layout.addWidget(self.stats_table)

        self.stats_empty = EmptyState(
            "No resource statistics",
            "Resource statistics are not currently available.",
        )
        self.stats_empty.hide()
        stats_layout.addWidget(self.stats_empty)

        layout.addWidget(stats_section)

        # Agent list (single card)
        agent_section = QFrame()
        agent_section.setObjectName("agent_section")
        agent_section.setStyleSheet(
            f"""
            QFrame#agent_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        agent_layout = QVBoxLayout(agent_section)
        agent_layout.setContentsMargins(16, 14, 16, 14)
        agent_layout.setSpacing(SPACE_MD_PX)

        agent_title = QLabel("Agent Resource Assignments")
        agent_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        agent_layout.addWidget(agent_title)

        self.agent_table = DataTable(
            columns=["Agent ID", "Role", "Status", "Model"],
            row_height=36,
        )
        agent_layout.addWidget(self.agent_table)

        self.agent_table_empty = EmptyState(
            "No agent assignments",
            "No agents are currently tracked by the resource governor.",
        )
        self.agent_table_empty.hide()
        agent_layout.addWidget(self.agent_table_empty)

        layout.addWidget(agent_section)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

    def _metric_item(self, label: str, value: str, color: str) -> QWidget:
        """Create a compact metric item."""
        widget = QWidget()
        widget_layout = QVBoxLayout(widget)
        widget_layout.setContentsMargins(0, 0, 0, 0)
        widget_layout.setSpacing(SPACE_XS_PX)

        lab = QLabel(label)
        lab.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_XS}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        widget_layout.addWidget(lab)

        val = QLabel(value)
        val.setStyleSheet(f"color: {color}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};")
        val.setObjectName("metric_value")
        widget_layout.addWidget(val)

        widget._value_label = val  # type: ignore[attr-defined]
        widget._sub_label = lab  # type: ignore[attr-defined]
        return widget

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.resources_loaded.connect(self.on_resources_loaded)
        self.signals.resources_error.connect(self.on_resources_error)

    def _start_refresh(self) -> None:
        """Start periodic refresh of resources data."""
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_data)
        self._refresh_timer.start(5000)
        self._refresh_data()

    def _refresh_data(self) -> None:
        """Refresh resources data from backend."""
        if self.backend_client is None:
            return
        self.backend_client.refresh()

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(dict)
    def on_resources_loaded(self, resources: dict[str, Any]) -> None:
        """Handle resource data from backend."""
        self._resources = resources
        self._agents = resources.get("agents", [])
        self.error_label.hide()

        self.metric_agent_concurrency._value_label.setText(str(resources.get("agent_concurrency", 0)))  # type: ignore[attr-defined]
        self.metric_active_agents._value_label.setText(str(len([a for a in self._agents if a.get("status") in ("idle", "running")])))  # type: ignore[attr-defined]
        self.metric_model_requests._value_label.setText(str(resources.get("model_request_concurrency", 0)))  # type: ignore[attr-defined]
        self.metric_available_slots._value_label.setText(str(resources.get("available_agent_slots", 0)))  # type: ignore[attr-defined]

        redis_healthy = resources.get("redis_healthy", False)
        self.metric_redis._value_label.setText("Connected" if redis_healthy else "Unavailable")  # type: ignore[attr-defined]
        self.metric_redis._value_label.setStyleSheet(  # type: ignore[attr-defined]
            f"color: {STATUS_CONNECTED if redis_healthy else STATUS_DISCONNECTED}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
        )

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
            self.metric_qa_approval_rate._value_label.setText(f"{round(float(val)*100, 1)}%" if isinstance(val, (int, float)) else str(val))  # type: ignore[attr-defined]
            self.metric_qa_approval_rate._value_label.setStyleSheet(  # type: ignore[attr-defined]
                f"color: {STATUS_CONNECTED}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
            )

        ra = recovery.get("recovery_attempts", {})
        if isinstance(ra, dict):
            self.metric_recovery_attempts._value_label.setText(str(ra.get("value", 0)))  # type: ignore[attr-defined]
            self.metric_recovery_attempts._value_label.setStyleSheet(  # type: ignore[attr-defined]
                f"color: {ACCENT_WARNING}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
            )

        dd = qa.get("defects_detected", {})
        if isinstance(dd, dict):
            self.metric_defects_detected._value_label.setText(str(dd.get("value", 0)))  # type: ignore[attr-defined]
            self.metric_defects_detected._value_label.setStyleSheet(  # type: ignore[attr-defined]
                f"color: {STATUS_ERROR}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
            )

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
            rows.append([key.replace("_", " ").title(), str(value), "ok"])

        self.stats_table.set_rows(rows)

    def _populate_agent_table(self, agents: list[dict[str, Any]]) -> None:
        """Populate the agent resource table."""
        rows = []
        for agent in agents:
            status = agent.get("status", "unknown")
            rows.append([
                str(agent.get("agent_id", "unknown"))[:8] + "...",
                str(agent.get("role", "unknown")).replace("_", " ").title(),
                status,
                str(agent.get("model", "unknown")),
            ])
        self.agent_table.set_rows(rows)

        count = len(agents)
        self.agent_table_empty.setVisible(count == 0)
        self.agent_table.setVisible(count > 0)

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
