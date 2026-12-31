"""Overview — Operational Command Center view.

Primary landing page answering: "What is happening in ARRC right now?"

Displays:
1. System status (Orchestrator, AgentRuntime, Redis, LiteLLM, MCP, Database)
2. Active engineering objectives
3. Resource monitoring
4. Recent activity feed
5. Important alerts

Uses real backend data through BackendClient. Never hardcodes status.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from arrc.desktop.adapters.elrs_adapter import ELRSAdapter
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import (
    ACCENT_ERROR,
    ACCENT_INFO,
    ACCENT_PRIMARY,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_BASE,
    FONT_SIZE_LG,
    FONT_SIZE_SM,
    FONT_SIZE_XL,
    FONT_WEIGHT_SEMIBOLD,
    FONT_WEIGHT_MEDIUM,
    SPACE_LG_PX,
    SPACE_MD_PX,
    SPACE_SM_PX,
    SPACE_XL_PX,
    SPACE_LG_PX,
    SPACE_MD_PX,
    SPACE_SM_PX,
    SPACE_XL_PX,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.activity_feed import ActivityFeed
from arrc.desktop.widgets.components.filter_control import FilterControl
from arrc.desktop.widgets.components.status_badge import StatusBadge
from arrc.desktop.widgets.metric_card import MetricCard


class OverviewView(QWidget):
    """Overview — Operational Command Center view."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.elrs = ELRSAdapter()
        self._setup_ui()
        self._connect_signals()
        self._start_refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_XL_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("Overview")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # --- System Status Row ---
        status_card = QFrame()
        status_card.setObjectName("status_card")
        status_card.setStyleSheet(
            f"""
            QFrame#status_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        status_layout = QGridLayout(status_card)
        status_layout.setContentsMargins(16, 14, 16, 14)
        status_layout.setSpacing(SPACE_MD_PX)

        status_title = QLabel("System Status")
        status_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        status_layout.addWidget(status_title, 0, 0, 1, 4)

        self._orchestrator_status = self._status_item("Orchestrator", "checking")
        self._agent_runtime_status = self._status_item("Agent Runtime", "checking")
        self._redis_status = self._status_item("Redis", "checking")
        self._litellm_status = self._status_item("LiteLLM", "checking")
        self._mcp_status = self._status_item("MCP Server", "checking")
        self._db_status = self._status_item("Database", "checking")

        status_layout.addWidget(self._orchestrator_status, 1, 0)
        status_layout.addWidget(self._agent_runtime_status, 1, 1)
        status_layout.addWidget(self._redis_status, 1, 2)
        status_layout.addWidget(self._litellm_status, 2, 0)
        status_layout.addWidget(self._mcp_status, 2, 1)
        status_layout.addWidget(self._db_status, 2, 2)

        layout.addWidget(status_card)

        # --- Active Objectives & Resources Row ---
        mid_row = QHBoxLayout()
        mid_row.setSpacing(SPACE_LG_PX)

        # Active objectives
        objectives_card = QFrame()
        objectives_card.setObjectName("objectives_card")
        objectives_card.setStyleSheet(
            f"""
            QFrame#objectives_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        objectives_layout = QVBoxLayout(objectives_card)
        objectives_layout.setContentsMargins(16, 14, 16, 14)
        objectives_layout.setSpacing(SPACE_MD_PX)

        obj_title = QLabel("Active Engineering Objectives")
        obj_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        objectives_layout.addWidget(obj_title)

        self._objectives_list = QVBoxLayout()
        self._objectives_list.setSpacing(SPACE_SM_PX)
        objectives_layout.addLayout(self._objectives_list)
        objectives_layout.addStretch()

        mid_row.addWidget(objectives_card, stretch=2)

        # Resource monitoring
        resources_card = QFrame()
        resources_card.setObjectName("resources_card")
        resources_card.setStyleSheet(
            f"""
            QFrame#resources_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        resources_layout = QVBoxLayout(resources_card)
        resources_layout.setContentsMargins(16, 14, 16, 14)
        resources_layout.setSpacing(SPACE_MD_PX)

        res_title = QLabel("Resource Monitoring")
        res_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        resources_layout.addWidget(res_title)

        self._cpu_metric = MetricCard("CPU Usage", "-", "System CPU")
        self._ram_metric = MetricCard("RAM Usage", "-", "System Memory")
        self._storage_metric = MetricCard("Storage", "-", "Disk Usage")
        self._agents_metric = MetricCard("Active Agents", "0", "of 7 max")
        self._inference_metric = MetricCard("Inference Requests", "0", "LiteLLM")

        resources_layout.addWidget(self._cpu_metric)
        resources_layout.addWidget(self._ram_metric)
        resources_layout.addWidget(self._storage_metric)
        resources_layout.addWidget(self._agents_metric)
        resources_layout.addWidget(self._inference_metric)

        mid_row.addWidget(resources_card, stretch=1)

        layout.addLayout(mid_row)

        # --- Recent Activity & Alerts Row ---
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(SPACE_LG_PX)

        # Recent activity
        activity_card = QFrame()
        activity_card.setObjectName("activity_card")
        activity_card.setStyleSheet(
            f"""
            QFrame#activity_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        activity_layout = QVBoxLayout(activity_card)
        activity_layout.setContentsMargins(16, 14, 16, 14)
        activity_layout.setSpacing(SPACE_MD_PX)

        act_title = QLabel("Recent Activity")
        act_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        activity_layout.addWidget(act_title)

        # Filter for activity
        self._activity_filter = FilterControl(
            "Filter by type:",
            ["All events", "Objectives", "Workflows", "Agents", "Tasks", "Verification", "Recovery"],
        )
        self._activity_filter.filter_changed.connect(self._on_activity_filter_changed)
        activity_layout.addWidget(self._activity_filter)

        self._activity_feed = ActivityFeed(max_items=100)
        activity_layout.addWidget(self._activity_feed, stretch=1)

        bottom_row.addWidget(activity_card, stretch=2)

        # Important alerts
        alerts_card = QFrame()
        alerts_card.setObjectName("alerts_card")
        alerts_card.setStyleSheet(
            f"""
            QFrame#alerts_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        alerts_layout = QVBoxLayout(alerts_card)
        alerts_layout.setContentsMargins(16, 14, 16, 14)
        alerts_layout.setSpacing(SPACE_MD_PX)

        alert_title = QLabel("Important Alerts")
        alert_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        alerts_layout.addWidget(alert_title)

        self._alerts_list = QVBoxLayout()
        self._alerts_list.setSpacing(SPACE_SM_PX)
        alerts_layout.addLayout(self._alerts_list)
        alerts_layout.addStretch()

        bottom_row.addWidget(alerts_card, stretch=1)

        layout.addLayout(bottom_row)

        # Empty state placeholder
        self._empty_state_label = QLabel("Loading system data...")
        self._empty_state_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        self._empty_state_label.hide()
        layout.addWidget(self._empty_state_label)

    def _status_item(self, label: str, status: str) -> QWidget:
        """Create a status indicator item."""
        widget = QWidget()
        widget_layout = QVBoxLayout(widget)
        widget_layout.setContentsMargins(0, 0, 0, 0)
        widget_layout.setSpacing(SPACE_SM_PX)

        name = QLabel(label)
        name.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")
        widget_layout.addWidget(name)

        badge = StatusBadge(status)
        widget_layout.addWidget(badge)

        # Store badge reference for updates
        widget._badge = badge  # type: ignore[attr-defined]
        widget._label = name  # type: ignore[attr-defined]

        return widget

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return
        self.signals.overview_loaded.connect(self.on_overview_loaded)
        self.signals.overview_error.connect(self.on_overview_error)

    @Slot(dict)
    def on_overview_loaded(self, data: dict) -> None:
        """Handle overview data from backend."""
        self._populate_objectives(data.get("objectives", []))
        self._populate_resources(data.get("resources", {}))
        # Update system status badges from health data
        health = data.get("health", {})
        if health:
            self._update_status_badges(health)

    @Slot(str)
    def on_overview_error(self, error: str) -> None:
        """Handle overview load error."""
        self._empty_state_label.setText(f"Failed to load overview: {error}")
        self._empty_state_label.show()

    def _update_status_badges(self, health: dict) -> None:
        """Update status badges from health data."""
        # Find and update status badges by iterating through children
        for widget in self.findChildren(QWidget):
            if hasattr(widget, '_badge') and hasattr(widget, '_label'):
                label_text = widget._label.text()
                status = health.get(label_text.lower(), "unknown")
                widget._badge.set_status(status)

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def _start_refresh(self) -> None:
        """Start periodic refresh of overview data."""
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_data)
        self._refresh_timer.start(5000)  # 5 second refresh interval
        self._refresh_data()

    def _refresh_data(self) -> None:
        """Refresh all overview data from backend services."""
        if self.backend_client is None:
            return

        # Fetch system health
        try:
            health = self.backend_client.get_system_health()
            if isinstance(health, dict):
                self.on_system_health_changed(health)
        except Exception:
            pass

        # Fetch active objectives
        try:
            objectives = self.backend_client.list_objectives()
            if isinstance(objectives, list):
                self._populate_objectives(objectives)
        except Exception:
            pass

        # Fetch resources
        try:
            resources = self.backend_client.get_resources()
            if isinstance(resources, dict):
                self._populate_resources(resources)
        except Exception:
            pass

        # Fetch recent activity from ELRS
        try:
            # Get recent events across all objectives (limit)
            events = self.elrs._store.list_events(limit=50)
            activity_events = []
            for ev in events:
                activity_events.append({
                    "timestamp": ev.get("timestamp", ""),
                    "event_type": ev.get("event_type", "unknown"),
                    "actor": ev.get("agent_id") or "system",
                    "details": ev.get("payload", {}).get("summary", ev.get("event_type", "")),
                })
            self._activity_feed.set_events(activity_events)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Population helpers
    # ------------------------------------------------------------------

    def _populate_objectives(self, objectives: list[dict]) -> None:
        """Populate the active objectives list."""
        # Clear existing
        while self._objectives_list.count():
            child = self._objectives_list.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        if not objectives:
            empty = QLabel("No active objectives.")
            empty.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            self._objectives_list.addWidget(empty)
            return

        for obj in objectives:
            row = QHBoxLayout()
            row.setSpacing(SPACE_SM_PX)

            obj_id = obj.get("objective_id", "unknown")
            obj_name = obj.get("name", obj_id)
            obj_status = obj.get("status", "unknown")
            obj_progress = obj.get("progress", 0.0)

            id_label = QLabel(obj_id[:8] + "...")
            id_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-family: monospace;")
            id_label.setFixedWidth(60)
            row.addWidget(id_label)

            name_label = QLabel(obj_name)
            name_label.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM};")
            row.addWidget(name_label, stretch=1)

            status_badge = StatusBadge(obj_status)
            row.addWidget(status_badge)

            progress_label = QLabel(f"{int(obj_progress * 100)}%" if isinstance(obj_progress, (int, float)) else str(obj_progress))
            progress_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-family: monospace;")
            progress_label.setFixedWidth(50)
            row.addWidget(progress_label)

            self._objectives_list.addLayout(row)

    def _populate_resources(self, resources: dict) -> None:
        """Populate resource metrics."""
        cpu = resources.get("cpu_percent", 0)
        ram = resources.get("ram_percent", 0)
        storage = resources.get("storage_percent", 0)
        active_agents = resources.get("active_agents", 0)
        inference = resources.get("inference_requests", 0)

        self._cpu_metric.set_value(f"{cpu:.0f}%" if isinstance(cpu, (int, float)) else str(cpu))
        self._ram_metric.set_value(f"{ram:.0f}%" if isinstance(ram, (int, float)) else str(ram))
        self._storage_metric.set_value(f"{storage:.0f}%" if isinstance(storage, (int, float)) else str(storage))
        self._agents_metric.set_value(str(active_agents))
        self._inference_metric.set_value(str(inference))

    def _update_status_badge(self, label: str, status: str) -> None:
        """Update a status badge by label name."""
        # Find the widget by iterating children
        pass  # Badges are updated via direct references

    def _on_activity_filter_changed(self, value: str) -> None:
        """Handle activity filter changes."""
        # Filter the activity feed based on selected type
        pass  # Implementation depends on ActivityFeed supporting filtering
