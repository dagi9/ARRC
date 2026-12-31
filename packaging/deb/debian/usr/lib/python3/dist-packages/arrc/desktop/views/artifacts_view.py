"""Artifacts view - read-only artifact browser.

Displays artifact metadata from the SQLite artifact store. Read-only -
no artifact creation, modification, or deletion in M7.5.
"""

from __future__ import annotations

import os
from typing import Any, Optional

from PySide6.QtCore import QUrl, Qt, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard


class ArtifactsView(QWidget):
    """Artifacts view - read-only artifact browser.

    Displays artifact metadata from the SQLite artifact store.
    Supports safe open/reveal of artifact storage locations.
    """

    def __init__(self, backend_client=None, signals: Optional[Any] = None, parent=None) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._artifacts: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Artifacts")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Metric
        self.metric_count = MetricCard("Total Artifacts", "0", "")
        layout.addWidget(self.metric_count)

        # Artifact table
        self.artifact_table = QTableWidget()
        self.artifact_table.setColumnCount(6)
        self.artifact_table.setHorizontalHeaderLabels(
            ["Artifact ID", "Type", "Task ID", "Agent ID", "Storage Location", "Status"]
        )
        self.artifact_table.horizontalHeader().setStretchLastSection(True)
        self.artifact_table.setStyleSheet(Theme.table_stylesheet())
        self.artifact_table.setAlternatingRowColors(True)
        self.artifact_table.verticalHeader().setVisible(False)
        self.artifact_table.setShowGrid(False)
        self.artifact_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.artifact_table.cellDoubleClicked.connect(self._on_artifact_double_clicked)

        self.artifact_table_empty = EmptyState(
            "No artifacts",
            "No artifacts have been created through the backend.",
        )
        self.artifact_table_empty.hide()

        layout.addWidget(self.artifact_table)
        layout.addWidget(self.artifact_table_empty)

        # Action bar
        actions = QHBoxLayout()
        actions.addStretch()

        self.open_btn = QPushButton("Open Location")
        self.open_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._on_open_location)
        actions.addWidget(self.open_btn)

        self.copy_btn = QPushButton("Copy Location")
        self.copy_btn.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._on_copy_location)
        actions.addWidget(self.copy_btn)

        layout.addLayout(actions)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.artifacts_loaded.connect(self.on_artifacts_loaded)
        self.signals.artifacts_error.connect(self.on_artifacts_error)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(list)
    def on_artifacts_loaded(self, artifacts: list[dict[str, Any]]) -> None:
        """Handle artifact list from backend."""
        self._artifacts = artifacts
        self.error_label.hide()
        self.metric_count.set_value(str(len(artifacts)))
        self._populate_table(artifacts)

    @Slot(str)
    def on_artifacts_error(self, error: str) -> None:
        """Handle artifact load error."""
        self.error_label.setText(f"Failed to load artifacts: {error}")
        self.error_label.show()
        self.artifact_table.hide()
        self.artifact_table_empty.show()

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------

    def _populate_table(self, artifacts: list[dict[str, Any]]) -> None:
        """Populate the artifact table."""
        self.artifact_table.setRowCount(len(artifacts))
        if len(artifacts) == 0:
            self.artifact_table.hide()
            self.artifact_table_empty.show()
            self.open_btn.setEnabled(False)
            self.copy_btn.setEnabled(False)
            return

        self.artifact_table.show()
        self.artifact_table_empty.hide()

        for row, artifact in enumerate(artifacts):
            self.artifact_table.setItem(row, 0, QTableWidgetItem(artifact.get("artifact_id", "unknown")))
            self.artifact_table.setItem(row, 1, QTableWidgetItem(artifact.get("artifact_type", "unknown")))
            self.artifact_table.setItem(row, 2, QTableWidgetItem(artifact.get("task_id") or "-"))
            self.artifact_table.setItem(row, 3, QTableWidgetItem(artifact.get("producing_agent_id") or "-"))
            self.artifact_table.setItem(row, 4, QTableWidgetItem(artifact.get("storage_location", "")))
            status_item = QTableWidgetItem(artifact.get("verification_status", "unknown"))
            self.artifact_table.setItem(row, 5, status_item)

        self.artifact_table.resizeColumnsToContents()
        self._update_action_buttons()

    def _update_action_buttons(self) -> None:
        """Update action buttons based on selection."""
        selected = self.artifact_table.selectedItems()
        has_selection = len(selected) > 0
        self.open_btn.setEnabled(has_selection)
        self.copy_btn.setEnabled(has_selection)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_artifact_double_clicked(self, row: int, column: int) -> None:
        """Handle artifact row double-click - open location."""
        self._open_selected_location()

    def _on_open_location(self) -> None:
        """Open the selected artifact's storage location."""
        self._open_selected_location()

    def _on_copy_location(self) -> None:
        """Copy the selected artifact's storage location to clipboard."""
        from PySide6.QtGui import QGuiApplication
        selected = self.artifact_table.selectedItems()
        if not selected:
            return
        row = selected[0].row()
        location = self.artifact_table.item(row, 4).text()
        if location:
            clipboard = QGuiApplication.clipboard()
            clipboard.setText(location)

    def _open_selected_location(self) -> None:
        """Open the selected artifact's storage location in file manager."""
        selected = self.artifact_table.selectedItems()
        if not selected:
            return

        row = selected[0].row()
        location = self.artifact_table.item(row, 4).text()

        if not location:
            QMessageBox.warning(self, "No Location", "This artifact has no storage location recorded.")
            return

        # Validate path - prevent path traversal
        if not self._is_safe_path(location):
            QMessageBox.warning(self, "Unsafe Path", "The storage location cannot be opened safely.")
            return

        if not os.path.exists(location):
            QMessageBox.warning(self, "Not Found", f"The artifact location does not exist:\n{location}")
            return

        if os.path.isfile(location):
            # Open the containing folder
            location = os.path.dirname(location)

        QDesktopServices.openUrl(QUrl.fromLocalFile(location))

    def _is_safe_path(self, path: str) -> bool:
        """Validate that a path is safe to open (no path traversal)."""
        if not path:
            return False
        # Reject paths with traversal patterns
        if ".." in path.split(os.sep):
            return False
        if path.startswith("/proc/") or path.startswith("/sys/") or path.startswith("/dev/"):
            return False
        return True
