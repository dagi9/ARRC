"""Execution History — ELRS integration view.

Integrates with NG5 Prompt 2 ELRS (Execution Ledger & Replay System)
to display execution timelines, checkpoints, provenance, and replay
safety assessments.

Desktop does not execute replay directly — it submits authorized
replay requests through ELRS service interfaces.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QTabWidget, QVBoxLayout, QWidget

from arrc.desktop.adapters.elrs_adapter import ELRSAdapter
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import (
    ACCENT_ERROR,
    ACCENT_PRIMARY,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FG_TEXT_DIM,
    FONT_SIZE_BASE,
    FONT_SIZE_LG,
    FONT_SIZE_SM,
    FONT_SIZE_XL,
    FONT_WEIGHT_SEMIBOLD,
    FONT_WEIGHT_MEDIUM,
    FONT_WEIGHT_BOLD,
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
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.filter_control import FilterControl
from arrc.desktop.widgets.components.status_badge import StatusBadge


class ExecutionHistoryView(QWidget):
    """Execution History — ELRS integration view."""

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

        self._selected_objective_id: Optional[str] = None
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
        title = QLabel("Execution History")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        subtitle = QLabel("Durable execution history — integrates with ELRS")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Tab widget
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(
            f"""
            QTabWidget::pane {{
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                background-color: {BG_CARD};
                border-radius: 8px;
            }}
            QTabBar::tab {{
                background-color: #1E2A47;
                color: {FG_TEXT_MUTED};
                padding: {SPACE_SM_PX} {SPACE_MD_PX};
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background-color: {ACCENT_PRIMARY};
                color: #FFFFFF;
            }}
            """
        )

        # Objectives timeline tab
        self._timeline_tab = self._build_timeline_tab()
        self._tabs.addTab(self._timeline_tab, "Objectives Timeline")

        # Checkpoints tab
        self._checkpoints_tab = self._build_checkpoints_tab()
        self._tabs.addTab(self._checkpoints_tab, "Checkpoints")

        # Replay safety tab
        self._replay_tab = self._build_replay_tab()
        self._tabs.addTab(self._replay_tab, "Replay Safety")

        layout.addWidget(self._tabs)

    def _build_timeline_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Execution Timelines")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        # Objective filter
        self._objective_filter = FilterControl(
            "Filter by objective:",
            ["All objectives"],
        )
        self._objective_filter.filter_changed.connect(self._on_objective_filter_changed)
        layout.addWidget(self._objective_filter)

        # Timeline table
        self._timeline_table = DataTable(
            columns=["Event ID", "Type", "Subsystem", "Task", "Agent", "Timestamp", "Provenance"],
            row_height=34,
        )
        layout.addWidget(self._timeline_table)

        # Quality info
        self._quality_label = QLabel("")
        self._quality_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._quality_label)

        return widget

    def _build_checkpoints_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Checkpoints")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        self._checkpoints_table = DataTable(
            columns=["Checkpoint ID", "Type", "Objective", "Classification", "Valid", "Created"],
            row_height=36,
        )
        layout.addWidget(self._checkpoints_table)

        return widget

    def _build_replay_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Replay Safety Assessment")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "Assess whether an operation can safely be replayed. "
            "Desktop does not execute replay directly — authorized "
            "requests are submitted to ELRS through the service interface."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # Operation type input
        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Operation Type:"))
        self._op_type_input = QLabel("")
        self._op_type_input.setStyleSheet(f"color: {FG_TEXT}; font-family: monospace; font-size: {FONT_SIZE_SM};")
        op_row.addWidget(self._op_type_input)
        op_row.addStretch()
        layout.addLayout(op_row)

        # Safety result
        self._safety_result = QLabel("")
        self._safety_result.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE};")
        layout.addWidget(self._safety_result)

        self._safety_reason = QLabel("")
        self._safety_reason.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        self._safety_reason.setWordWrap(True)
        layout.addWidget(self._safety_reason)

        return widget

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return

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

        # Fetch recent events from ELRS
        try:
            events = self.elrs._store.list_events(limit=100)
            if isinstance(events, list):
                rows = []
                for ev in events:
                    rows.append([
                        str(ev.get("event_id", ""))[:8] + "...",
                        str(ev.get("event_type", "unknown")),
                        str(ev.get("source_subsystem", "unknown")),
                        str(ev.get("task_id", ""))[:8] if ev.get("task_id") else "—",
                        str(ev.get("agent_id", ""))[:8] if ev.get("agent_id") else "—",
                        str(ev.get("timestamp", ""))[:16],
                        str(ev.get("provenance", "inferred")),
                    ])
                self._timeline_table.set_rows(rows)

                # Update objective filter options
                objective_ids = set()
                for ev in events:
                    oid = ev.get("objective_id")
                    if oid:
                        objective_ids.add(str(oid)[:8] + "...")
                current = self._objective_filter.current_value()
                options = ["All objectives"] + sorted(objective_ids)
                self._objective_filter.set_options(options)
                if current in options:
                    self._objective_filter.set_value(current)
        except Exception:
            pass

        # Checkpoints
        try:
            checkpoints = self.elrs._store.list_checkpoints(limit=50)
            if isinstance(checkpoints, list):
                rows = []
                for cp in checkpoints:
                    rows.append([
                        str(cp.get("checkpoint_id", ""))[:8] + "...",
                        str(cp.get("checkpoint_type", "unknown")),
                        str(cp.get("objective_id", ""))[:8] + "...",
                        str(cp.get("recovery_eligibility", "UNKNOWN")),
                        "Yes" if cp.get("recovery_eligibility") == "ELIGIBLE" else "No",
                        str(cp.get("creation_timestamp", ""))[:16],
                    ])
                self._checkpoints_table.set_rows(rows)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Filter handlers
    # ------------------------------------------------------------------

    def _on_objective_filter_changed(self, value: str) -> None:
        """Handle objective filter changes."""
        if value == "All objectives":
            self._selected_objective_id = None
        else:
            self._selected_objective_id = value

        # Re-fetch filtered events
        try:
            if self._selected_objective_id:
                events = self.elrs._store.list_events(
                    objective_id=self._selected_objective_id,
                    limit=100,
                )
            else:
                events = self.elrs._store.list_events(limit=100)

            rows = []
            for ev in events:
                rows.append([
                    str(ev.get("event_id", ""))[:8] + "...",
                    str(ev.get("event_type", "unknown")),
                    str(ev.get("source_subsystem", "unknown")),
                    str(ev.get("task_id", ""))[:8] if ev.get("task_id") else "—",
                    str(ev.get("agent_id", ""))[:8] if ev.get("agent_id") else "—",
                    str(ev.get("timestamp", ""))[:16],
                    str(ev.get("provenance", "inferred")),
                ])
            self._timeline_table.set_rows(rows)
        except Exception:
            pass
