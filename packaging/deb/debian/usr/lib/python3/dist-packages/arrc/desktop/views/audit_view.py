"""Audit Center view - read-only audit event inspection.

Displays system events and audit log entries from SQLite.
Read-only - no audit log modification in M7.5.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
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
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard


class AuditView(QWidget):
    """Audit Center view - read-only audit event inspection.

    Displays system events and audit log entries from SQLite.
    Read-only - no audit log modification in M7.5.
    """

    def __init__(self, backend_client=None, signals: Optional[Any] = None, parent=None) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._audit_events: list[dict[str, Any]] = []
        self._system_events: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Audit Center")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Metrics
        metrics_layout = QHBoxLayout()
        metrics_layout.setSpacing(12)

        self.metric_audit_count = MetricCard("Audit Events", "0", "")
        self.metric_system_count = MetricCard("System Events", "0", "")

        metrics_layout.addWidget(self.metric_audit_count)
        metrics_layout.addWidget(self.metric_system_count)
        layout.addLayout(metrics_layout)

        # Filters
        filter_layout = QHBoxLayout()
        filter_layout.setSpacing(12)

        filter_layout.addWidget(QLabel("Filter:"))
        self.event_filter = QComboBox()
        self.event_filter.addItem("All Events", "")
        self.event_filter.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        self.event_filter.currentIndexChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.event_filter)

        filter_layout.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search events...")
        self.search_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        self.search_input.textChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.search_input)

        filter_layout.addStretch()
        layout.addLayout(filter_layout)

        # Event table
        self.event_table = QTableWidget()
        self.event_table.setColumnCount(6)
        self.event_table.setHorizontalHeaderLabels(
            ["Timestamp", "Event Type", "Actor", "Target", "Type", "Details"]
        )
        self.event_table.horizontalHeader().setStretchLastSection(True)
        self.event_table.setStyleSheet(Theme.table_stylesheet())
        self.event_table.setAlternatingRowColors(True)
        self.event_table.verticalHeader().setVisible(False)
        self.event_table.setShowGrid(False)
        self.event_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.event_table.cellDoubleClicked.connect(self._on_event_double_clicked)

        self.event_table_empty = EmptyState(
            "No events",
            "No audit or system events are currently recorded.",
        )
        self.event_table_empty.hide()

        layout.addWidget(self.event_table)
        layout.addWidget(self.event_table_empty)

        # Detail panel
        detail_card = QFrame()
        detail_card.setObjectName("metric_card")
        detail_card.setStyleSheet(Theme.table_stylesheet())
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(12)

        detail_title = QLabel("Event Details")
        detail_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        detail_layout.addWidget(detail_title)

        self.detail_text = QLabel("Select an event to view details.")
        self.detail_text.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        self.detail_text.setWordWrap(True)
        detail_layout.addWidget(self.detail_text)

        layout.addWidget(detail_card)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.audit_loaded.connect(self.on_audit_loaded)
        self.signals.audit_error.connect(self.on_audit_error)
        self.signals.system_events_loaded.connect(self.on_system_events_loaded)
        self.signals.system_events_error.connect(self.on_system_events_error)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(list)
    def on_audit_loaded(self, events: list[dict[str, Any]]) -> None:
        """Handle audit events from backend."""
        self._audit_events = events
        self.metric_audit_count.set_value(str(len(events)))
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
        self.metric_system_count.set_value(str(len(events)))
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

        self.event_table.setRowCount(len(filtered))
        if len(filtered) == 0:
            self.event_table.hide()
            self.event_table_empty.show()
            self.detail_text.setText("Select an event to view details.")
            return

        self.event_table.show()
        self.event_table_empty.hide()

        for row, event in enumerate(filtered):
            self.event_table.setItem(row, 0, QTableWidgetItem(event.get("timestamp", "")))
            self.event_table.setItem(row, 1, QTableWidgetItem(event.get("event_type", "unknown")))
            self.event_table.setItem(row, 2, QTableWidgetItem(event.get("actor", "unknown")))
            self.event_table.setItem(row, 3, QTableWidgetItem(event.get("target", "")))
            self.event_table.setItem(row, 4, QTableWidgetItem(event.get("type", "unknown")))
            self.event_table.setItem(row, 5, QTableWidgetItem(event.get("details", "")[:100] + "..." if len(event.get("details", "")) > 100 else event.get("details", "")))
            # Store raw data in item for double-click
            self.event_table.item(row, 5).setData(Qt.ItemDataRole.UserRole, event)

        self.event_table.resizeColumnsToContents()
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

        # Restore selection if still valid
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
        item = self.event_table.item(row, 5)
        if item:
            event_data = item.data(Qt.ItemDataRole.UserRole)
            if event_data:
                details = event_data.get("details", "")
                self.detail_text.setText(details if details else "No details available.")
