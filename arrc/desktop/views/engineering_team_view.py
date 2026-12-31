"""Engineering Team — Agent Operations view.

Integrates with NG3 ACS (Agent Configuration System), ACTIS
(Capability/Tool system), and NG4 M-Ma'ed (Collective Engineering).

Displays:
1. Agent overview (active, idle, blocked, failed, completed)
2. Agent configuration inspector
3. Agent reasoning and activity
4. Collaboration view (M-Ma'ed integration)
5. Agent controls (backend-authorized only)

Linear-inspired layout:
- Compact status row instead of oversized metric cards
- Minimal card usage
- Tight spacing
- Clean typography
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.adapters.awe_adapter import AWEAdapter
from arrc.desktop.adapters.mmaed_adapter import MMaedAdapter
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.agent_identity_panel import AgentIdentityPanel
from arrc.desktop.widgets.components.data_table import DataTable


class EngineeringTeamView(QWidget):
    """Engineering Team — Agent Operations view."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.awe = AWEAdapter()
        self.mmaed = MMaedAdapter()

        self._selected_agent_id: Optional[str] = None
        self._agents: list[dict] = []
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
        title = QLabel("Engineering Team")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        subtitle = QLabel("Agent operations — integrates with ACS, ACTIS, and M-Ma'ed")
        subtitle.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};"
        )
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Agent overview row (compact status strip, not a card)
        overview_row = QHBoxLayout()
        overview_row.setSpacing(SPACE_MD_PX)

        self._active_agents = self._status_item("Active", "0", ACCENT_PRIMARY)
        self._idle_agents = self._status_item("Idle", "0", "#6B7280")
        self._blocked_agents = self._status_item("Blocked", "0", ACCENT_WARNING)
        self._failed_agents = self._status_item("Failed", "0", ACCENT_ERROR)
        self._completed_agents = self._status_item("Completed", "0", ACCENT_SUCCESS)

        overview_row.addWidget(self._active_agents)
        overview_row.addWidget(self._idle_agents)
        overview_row.addWidget(self._blocked_agents)
        overview_row.addWidget(self._failed_agents)
        overview_row.addWidget(self._completed_agents)
        overview_row.addStretch()

        layout.addLayout(overview_row)

        # Agent cap notice
        cap_label = QLabel("Seven-agent maximum (including Orchestrator) — enforced by ResourceGovernor")
        cap_label.setStyleSheet(
            f"color: {FG_TEXT_DIM}; font-size: {FONT_SIZE_SM};"
        )
        layout.addWidget(cap_label)

        # Agents list + detail
        split = QHBoxLayout()
        split.setSpacing(SPACE_LG_PX)

        # Agents list
        agents_card = QFrame()
        agents_card.setObjectName("agents_card")
        agents_card.setStyleSheet(
            f"""
            QFrame#agents_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        agents_layout = QVBoxLayout(agents_card)
        agents_layout.setContentsMargins(16, 14, 16, 14)
        agents_layout.setSpacing(SPACE_MD_PX)

        agents_title = QLabel("Agents")
        agents_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        agents_layout.addWidget(agents_title)

        self._agents_table = DataTable(
            columns=["ID", "Role", "Model", "Status", "Task"],
            row_height=36,
        )
        self._agents_table.itemSelectionChanged.connect(self._on_agents_table_selection)
        agents_layout.addWidget(self._agents_table)

        # Agent controls
        ctrl_row = QHBoxLayout()
        self._pause_agent_btn = QPushButton("Pause Agent")
        self._pause_agent_btn.setEnabled(False)
        self._pause_agent_btn.clicked.connect(self._on_pause_agent)
        self._resume_agent_btn = QPushButton("Resume Agent")
        self._resume_agent_btn.setEnabled(False)
        self._resume_agent_btn.clicked.connect(self._on_resume_agent)
        self._cancel_agent_btn = QPushButton("Cancel Task")
        self._cancel_agent_btn.setEnabled(False)
        self._cancel_agent_btn.clicked.connect(self._on_cancel_agent)
        ctrl_row.addWidget(self._pause_agent_btn)
        ctrl_row.addWidget(self._resume_agent_btn)
        ctrl_row.addWidget(self._cancel_agent_btn)
        ctrl_row.addStretch()
        agents_layout.addLayout(ctrl_row)

        split.addWidget(agents_card, stretch=1)

        # Agent detail panel
        detail_card = QFrame()
        detail_card.setObjectName("agent_detail_card")
        detail_card.setStyleSheet(
            f"""
            QFrame#agent_detail_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(SPACE_MD_PX)

        detail_title = QLabel("Agent Details")
        detail_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        detail_layout.addWidget(detail_title)

        self._identity_panel = AgentIdentityPanel()
        detail_layout.addWidget(self._identity_panel)

        # Activity section
        act_title = QLabel("Recent Activity")
        act_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        detail_layout.addWidget(act_title)

        self._activity_table = DataTable(
            columns=["Time", "Event", "Details"],
            row_height=32,
        )
        detail_layout.addWidget(self._activity_table)

        self._detail_empty = QLabel("Select an agent to view its configuration and activity.")
        self._detail_empty.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};"
        )
        detail_layout.addWidget(self._detail_empty)

        split.addWidget(detail_card, stretch=1)

        layout.addLayout(split)

    def _status_item(self, label: str, value: str, color: str) -> QWidget:
        """Create a compact status metric item."""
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
        val.setStyleSheet(
            f"color: {color}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
        )
        val.setObjectName("metric_value")
        widget_layout.addWidget(val)

        widget._value_label = val  # type: ignore[attr-defined]
        return widget

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return
        self.signals.agents_loaded.connect(self.on_agents_loaded)
        self.signals.agents_error.connect(self.on_agents_error)

    @Slot(list)
    def on_agents_loaded(self, agents: list) -> None:
        """Handle agents data from backend."""
        self._agents = list(agents)
        self._populate_agents(agents)

    @Slot(str)
    def on_agents_error(self, error: str) -> None:
        """Handle agents load error."""
        pass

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

        # Trigger full backend refresh - agents arrive via signals
        self.backend_client.refresh()

    def _populate_agents(self, agents: list[dict]) -> None:
        """Populate the agents table and status metrics."""
        # Count statuses
        counts = {"active": 0, "idle": 0, "blocked": 0, "failed": 0, "completed": 0}

        rows = []
        for agent in agents:
            status = str(agent.get("status", "unknown")).lower()
            if status in counts:
                counts[status] += 1

            agent_id = str(agent.get("agent_id", ""))
            rows.append([
                agent_id[:8] + "...",
                str(agent.get("role", "unknown")).replace("_", " ").title(),
                str(agent.get("model", "unknown")),
                status,
                str(agent.get("task_id", "unassigned")),
            ])

        self._agents_table.set_rows(rows)

        # Update metrics
        self._active_agents._value_label.setText(str(counts["active"]))  # type: ignore[attr-defined]
        self._idle_agents._value_label.setText(str(counts["idle"]))  # type: ignore[attr-defined]
        self._blocked_agents._value_label.setText(str(counts["blocked"]))  # type: ignore[attr-defined]
        self._failed_agents._value_label.setText(str(counts["failed"]))  # type: ignore[attr-defined]
        self._completed_agents._value_label.setText(str(counts["completed"]))  # type: ignore[attr-defined]

    def _on_agents_table_selection(self) -> None:
        """Handle agent table row selection."""
        selected = self._agents_table.selected_row_data()
        self._on_agent_selected(selected)

    # ------------------------------------------------------------------
    # Agent selection
    # ------------------------------------------------------------------

    def _on_agent_selected(self, row_data: Optional[list[str]]) -> None:
        if row_data is None:
            return

        agent_id_prefix = row_data[0]
        # Find the full agent from locally cached agents
        for agent in self._agents:
            aid = str(agent.get("agent_id", ""))
            if aid.startswith(agent_id_prefix):
                self._selected_agent_id = aid
                self._show_agent_detail(agent)
                break

    def _show_agent_detail(self, agent: dict) -> None:
        self._detail_empty.hide()
        self._identity_panel.set_agent(agent)

        # Activity from M-Ma'ed
        aid = str(agent.get("agent_id", ""))
        try:
            contributions = self.mmaed.get_contributions(agent_id=aid)
            rows = []
            for c in contributions[:10]:
                rows.append([
                    str(c.get("created_at", ""))[:16],
                    str(c.get("action_type", "unknown")),
                    str(c.get("details", ""))[:60],
                ])
            self._activity_table.set_rows(rows)
        except Exception:
            self._activity_table.clear()

        # Enable controls
        self._pause_agent_btn.setEnabled(True)
        self._resume_agent_btn.setEnabled(True)
        self._cancel_agent_btn.setEnabled(True)

    # ------------------------------------------------------------------
    # Agent controls (backend-authorized)
    # ------------------------------------------------------------------

    def _on_pause_agent(self) -> None:
        if not self._selected_agent_id or self.backend_client is None:
            return
        try:
            self.backend_client.pause_agent(self._selected_agent_id)
        except Exception:
            pass

    def _on_resume_agent(self) -> None:
        if not self._selected_agent_id or self.backend_client is None:
            return
        try:
            self.backend_client.resume_agent(self._selected_agent_id)
        except Exception:
            pass

    def _on_cancel_agent(self) -> None:
        if not self._selected_agent_id or self.backend_client is None:
            return
        try:
            self.backend_client.cancel_agent_task(self._selected_agent_id)
        except Exception:
            pass
