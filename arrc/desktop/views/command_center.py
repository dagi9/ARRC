"""Command Center view - primary operational overview for ARRC Desktop.

Displays real-time system metrics, agent overview, task overview,
resource overview, and recent activity from the backend.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Restrained accent colors
- Real backend data integration
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QTimer, Qt, Slot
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
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.status_badge import StatusBadge
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.status_indicator import StatusIndicator


class CommandCenter(QWidget):
    """Command Center - operational overview of the ARRC system.

    Displays real-time system metrics, agent overview, task overview,
    resource overview, and recent activity from the backend.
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

        # Scroll area for responsive resizing
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"QScrollArea {{ background-color: {BG_APP}; border: none; }}")

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(SPACE_MD_PX)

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
        section = QFrame()
        section.setObjectName("overview_section")
        section.setStyleSheet(
            f"""
            QFrame#overview_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        layout = QVBoxLayout(section)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("System Overview")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        # Readiness status row
        readiness_row = QHBoxLayout()
        readiness_row.setSpacing(SPACE_MD_PX)

        readiness_label = QLabel("System Readiness")
        readiness_label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        readiness_row.addWidget(readiness_label)

        self.system_status = StatusIndicator()
        readiness_row.addWidget(self.system_status)
        readiness_row.addStretch()
        layout.addLayout(readiness_row)

        # Compact metrics row (no oversized cards)
        metrics_row = QHBoxLayout()
        metrics_row.setSpacing(SPACE_SM_PX)

        self.metric_active_agents = self._metric_item("Active Agents", "0", ACCENT_PRIMARY)
        self.metric_running_agents = self._metric_item("Running Agents", "0", ACCENT_SUCCESS)
        self.metric_pending_tasks = self._metric_item("Pending Tasks", "0", ACCENT_WARNING)
        self.metric_completed_tasks = self._metric_item("Completed Tasks", "0", ACCENT_SUCCESS)
        self.metric_failed_tasks = self._metric_item("Failed Tasks", "0", ACCENT_ERROR)
        self.metric_redis = self._metric_item("Redis", "Unknown", STATUS_CONNECTED)
        self.metric_litellm = self._metric_item("LiteLLM", "Unknown", STATUS_CONNECTED)
        self.metric_backend = self._metric_item("Orchestrator", "Unknown", STATUS_CONNECTED)

        metrics_row.addWidget(self.metric_active_agents)
        metrics_row.addWidget(self.metric_running_agents)
        metrics_row.addWidget(self.metric_pending_tasks)
        metrics_row.addWidget(self.metric_completed_tasks)
        metrics_row.addWidget(self.metric_failed_tasks)
        metrics_row.addWidget(self.metric_redis)
        metrics_row.addWidget(self.metric_litellm)
        metrics_row.addWidget(self.metric_backend)
        metrics_row.addStretch()

        layout.addLayout(metrics_row)
        return section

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
        return widget

    def _create_agents_section(self) -> QWidget:
        section = QFrame()
        section.setObjectName("agents_section")
        section.setStyleSheet(
            f"""
            QFrame#agents_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        layout = QVBoxLayout(section)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Agent Overview")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        self.agents_table = DataTable(
            columns=["Agent ID", "Role", "Status", "Current Task", "Model"],
            row_height=36,
        )
        layout.addWidget(self.agents_table)

        self.agents_empty = EmptyState(
            "No agents",
            "No agents are currently registered with the backend.",
        )
        self.agents_empty.hide()
        layout.addWidget(self.agents_empty)

        return section

    def _create_tasks_section(self) -> QWidget:
        section = QFrame()
        section.setObjectName("tasks_section")
        section.setStyleSheet(
            f"""
            QFrame#tasks_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        layout = QVBoxLayout(section)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Task Overview")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        self.tasks_table = DataTable(
            columns=["Task ID", "Title", "Status", "Priority", "Agent", "Dependencies"],
            row_height=36,
        )
        layout.addWidget(self.tasks_table)

        self.tasks_empty = EmptyState(
            "No tasks",
            "No tasks have been created through the backend.",
        )
        self.tasks_empty.hide()
        layout.addWidget(self.tasks_empty)

        return section

    def _create_resources_section(self) -> QWidget:
        section = QFrame()
        section.setObjectName("resources_section")
        section.setStyleSheet(
            f"""
            QFrame#resources_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        layout = QVBoxLayout(section)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Resource Overview")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        self.resources_table = DataTable(
            columns=["Resource", "Usage", "Limit", "Status"],
            row_height=36,
        )
        layout.addWidget(self.resources_table)

        return section

    def _create_activity_section(self) -> QWidget:
        section = QFrame()
        section.setObjectName("activity_section")
        section.setStyleSheet(
            f"""
            QFrame#activity_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        layout = QVBoxLayout(section)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Recent Activity")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        self.activity_table = DataTable(
            columns=["Time", "Event", "Actor", "Details"],
            row_height=32,
        )
        layout.addWidget(self.activity_table)

        return section

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return
        self.signals.overview_loaded.connect(self.on_overview_loaded)
        self.signals.overview_error.connect(self.on_overview_error)
        self.signals.resources_loaded.connect(self.on_resources_loaded)

    @Slot(dict)
    def on_overview_loaded(self, data: dict) -> None:
        """Handle overview data from backend."""
        self._update_status_indicators(data)
        self._populate_agents(data.get("agents", []))
        self._populate_tasks(data.get("tasks", []))
        self._populate_activity(data.get("events", []))

    @Slot(str)
    def on_overview_error(self, error: str) -> None:
        """Handle overview load error."""
        self.system_status.set_status("error", "Error")

    @Slot(dict)
    def on_resources_loaded(self, resources: dict) -> None:
        """Handle resources data from backend."""
        self._populate_resources(resources)

    def _update_status_indicators(self, data: dict) -> None:
        """Update status indicators from health data."""
        health = data.get("health", {})
        for key, widget in [
            ("redis", self.metric_redis),
            ("litellm", self.metric_litellm),
            ("orchestrator", self.metric_backend),
        ]:
            if hasattr(widget, "_value_label"):
                status = health.get(key, "unknown")
                color_map = {
                    "healthy": STATUS_CONNECTED,
                    "running": STATUS_RUNNING,
                    "connected": STATUS_CONNECTED,
                    "degraded": "#F59E0B",
                    "error": STATUS_ERROR,
                    "unknown": STATUS_UNKNOWN,
                }
                color = color_map.get(str(status).lower(), STATUS_UNKNOWN)
                widget._value_label.setText(str(status).title())  # type: ignore[attr-defined]
                widget._value_label.setStyleSheet(  # type: ignore[attr-defined]
                    f"color: {color}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
                )

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def _start_refresh(self) -> None:
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_data)
        self._refresh_timer.start(5000)
        self._refresh_data()

    def _refresh_data(self) -> None:
        if self.backend_client is None:
            return

        self.backend_client.refresh()

    # ------------------------------------------------------------------
    # Population helpers
    # ------------------------------------------------------------------

    def _populate_resources(self, resources: dict) -> None:
        """Populate resource metrics."""
        cpu = resources.get("cpu_percent", 0)
        ram = resources.get("ram_percent", 0)
        active_agents = resources.get("active_agents", 0)
        inference = resources.get("inference_requests", 0)

        self.metric_active_agents._value_label.setText(str(active_agents))  # type: ignore[attr-defined]
        self.metric_running_agents._value_label.setText(str(active_agents))  # type: ignore[attr-defined]
        self.metric_pending_tasks._value_label.setText(
            f"{cpu:.0f}%" if isinstance(cpu, (int, float)) else str(cpu)
        )
        self.metric_completed_tasks._value_label.setText(str(inference))

    def _populate_agents(self, agents: list[dict]) -> None:
        """Populate the agents table."""
        rows = []
        for agent in agents:
            rows.append([
                str(agent.get("agent_id", ""))[:8] + "...",
                str(agent.get("role", "unknown")).replace("_", " ").title(),
                str(agent.get("status", "unknown")),
                str(agent.get("task_id", "unassigned")),
                str(agent.get("model", "unknown")),
            ])
        self.agents_table.set_rows(rows)

        count = len(agents)
        self.agents_empty.setVisible(count == 0)
        self.agents_table.setVisible(count > 0)

    def _populate_tasks(self, tasks: list[dict]) -> None:
        """Populate the tasks table."""
        rows = []
        for task in tasks:
            rows.append([
                str(task.get("task_id", ""))[:8] + "...",
                str(task.get("title", "unknown")),
                str(task.get("status", "unknown")),
                str(task.get("priority", "normal")),
                str(task.get("agent_id", "unassigned"))[:8],
                str(task.get("dependencies", "")),
            ])
        self.tasks_table.set_rows(rows)

        count = len(tasks)
        self.tasks_empty.setVisible(count == 0)
        self.tasks_table.setVisible(count > 0)

    def _populate_activity(self, events: list[dict]) -> None:
        """Populate the activity table."""
        rows = []
        for ev in events[:20]:
            rows.append([
                str(ev.get("timestamp", ""))[:16],
                str(ev.get("event_type", "unknown")),
                str(ev.get("agent_id", "system"))[:8],
                str(ev.get("payload", {}).get("summary", ev.get("event_type", ""))),
            ])
        self.activity_table.set_rows(rows)
