"""Audit Center view - read-only audit event inspection.

Displays system events and audit log entries from SQLite.
Read-only - no audit log modification in M7.5.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Real backend data integration
"""

from __future__ import annotations

import json
from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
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


class AuditView(QWidget):
    """Audit Center view - read-only audit event inspection.

    Displays system events and audit log entries from SQLite.
    Read-only - no audit log modification in M7.5.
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
        self._audit_events: list[dict[str, Any]] = []
        self._system_events: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("Audit Center")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Compact metric strip
        metrics_row = QHBoxLayout()
        self.metric_audit_count = self._metric_item("Audit Events", "0", ACCENT_PRIMARY)
        self.metric_system_count = self._metric_item("System Events", "0", ACCENT_INFO)
        metrics_row.addWidget(self.metric_audit_count)
        metrics_row.addWidget(self.metric_system_count)
        metrics_row.addStretch()
        layout.addLayout(metrics_row)

        # Filters (compact row)
        filter_layout = QHBoxLayout()
        filter_layout.setSpacing(SPACE_SM_PX)

        filter_layout.addWidget(QLabel("Filter:"))
        self.event_filter = QComboBox()
        self.event_filter.addItem("All Events", "")
        self.event_filter.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        self.event_filter.currentIndexChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.event_filter)

        filter_layout.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search events...")
        self.search_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        self.search_input.textChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.search_input)

        filter_layout.addStretch()
        layout.addLayout(filter_layout)

        # Event table (single card)
        section = QFrame()
        section.setObjectName("audit_section")
        section.setStyleSheet(
            f"""
            QFrame#audit_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(16, 14, 16, 14)
        section_layout.setSpacing(SPACE_MD_PX)

        self.event_table = DataTable(
            columns=["Timestamp", "Event Type", "Actor", "Target", "Type", "Details"],
            row_height=32,
        )
        self.event_table.cellDoubleClicked.connect(self._on_event_double_clicked)
        section_layout.addWidget(self.event_table)

        self.event_table_empty = EmptyState(
            "No events",
            "No audit or system events are currently recorded.",
        )
        self.event_table_empty.hide()
        section_layout.addWidget(self.event_table_empty)

        layout.addWidget(section)

        # Detail panel (compact card)
        detail_section = QFrame()
        detail_section.setObjectName("detail_section")
        detail_section.setStyleSheet(
            f"""
            QFrame#detail_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        detail_layout = QVBoxLayout(detail_section)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(SPACE_MD_PX)

        detail_title = QLabel("Event Details")
        detail_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        detail_layout.addWidget(detail_title)

        self.detail_text = QLabel("Select an event to view details.")
        self.detail_text.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        self.detail_text.setWordWrap(True)
        detail_layout.addWidget(self.detail_text)

        layout.addWidget(detail_section)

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
        return widget

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.audit_loaded.connect(self.on_audit_loaded)
        self.signals.audit_error.connect(self.on_audit_error)
        self.signals.system_events_loaded.connect(self.on_system_events_loaded)
        self.signals.system_events_error.connect(self.on_system_events_error)

    @Slot(list)
    def on_audit_loaded(self, events: list[dict[str, Any]]) -> None:
        """Handle audit events from backend."""
        self._audit_events = events
        self.metric_audit_count._value_label.setText(str(len(events)))  # type: ignore[attr-defined]
        self._refresh_event_table()

    @Slot(str)
    def on_audit_error(self, error: str) -> None:
        """Handle audit load error."""
        self.error_label.setText(f"Failed to load audit events: {error}")
        self.error_label.show()

    @Slot(list)
    def on_system_events_loaded(self, events: list[dict[str, Any]]) -> None:
        """Handle system events from backend."""
        self._system_events = events
        self.metric_system_count._value_label.setText(str(len(events)))  # type: ignore[attr-defined]
        self._refresh_event_table()

    @Slot(str)
    def on_system_events_error(self, error: str) -> None:
        """Handle system event load error."""
        self.error_label.setText(f"Failed to load system events: {error}")
        self.error_label.show()

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------

    def _refresh_event_table(self) -> None:
        """Refresh the event table from current filter state."""
        all_events = []

        for event in self._audit_events:
            all_events.append({
                "timestamp": event.get("timestamp", ""),
                "event_type": event.get("event_type", "unknown"),
                "actor": event.get("actor", "unknown"),
                "target": event.get("target", "") or "",
                "type": "audit",
                "details": event.get("details_str", ""),
                "raw": event,
            })

        for event in self._system_events:
            all_events.append({
                "timestamp": event.get("timestamp", ""),
                "event_type": event.get("event_type", "unknown"),
                "actor": event.get("source", "unknown"),
                "target": "",
                "type": "system",
                "details": event.get("details_str", ""),
                "raw": event,
            })

        # Sort by timestamp descending
        all_events.sort(key=lambda e: e.get("timestamp", ""), reverse=True)

        # Apply filters
        event_filter = self.event_filter.currentData()
        if event_filter is None:
            event_filter = ""
        search_text = self.search_input.text().strip().lower()

        filtered = []
        for event in all_events:
            type_match = (not event_filter) or event.get("event_type", "").lower() == event_filter.lower()
            search_match = (not search_text) or (
                search_text in event.get("timestamp", "").lower()
                or search_text in event.get("event_type", "").lower()
                or search_text in event.get("actor", "").lower()
                or search_text in event.get("target", "").lower()
            )
            if type_match and search_match:
                filtered.append(event)

        rows = []
        for event in filtered:
            details = event.get("details", "")
            if len(details) > 100:
                details = details[:100] + "..."
            rows.append([
                str(event.get("timestamp", "")),
                str(event.get("event_type", "unknown")),
                str(event.get("actor", "unknown")),
                str(event.get("target", "")),
                str(event.get("type", "unknown")),
                details,
            ])
        self.event_table.set_rows(rows)

        count = len(filtered)
        self.event_table_empty.setVisible(count == 0)
        self.event_table.setVisible(count > 0)

        self._update_event_filter_options(all_events)

    def _update_event_filter_options(self, all_events: list[dict[str, Any]]) -> None:
        """Update the event type filter dropdown with available types."""
        current = self.event_filter.currentData()
        types = set()
        for event in all_events:
            et = event.get("event_type", "unknown")
            if et:
                types.add(et)

        self.event_filter.blockSignals(True)
        self.event_filter.clear()
        self.event_filter.addItem("All Events", "")
        for et in sorted(types):
            self.event_filter.addItem(et.replace("_", " ").title(), et)
        self.event_filter.blockSignals(False)

        if current:
            index = self.event_filter.findData(current)
            if index >= 0:
                self.event_filter.setCurrentIndex(index)

    def _apply_filters(self) -> None:
        """Re-apply filters to the displayed events."""
        self._refresh_event_table()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_event_double_clicked(self, row: int, column: int) -> None:
        """Handle event row double-click - show details."""
        row_data = self.event_table.selected_row_data()
        if row_data:
            self.detail_text.setText(row_data[5] if row_data[5] else "No details available.")
