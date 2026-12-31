"""Artifacts view - read-only artifact browser.

Displays artifact metadata from the SQLite artifact store. Read-only -
no artifact creation, modification, or deletion in M7.5.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Real backend data integration
"""

from __future__ import annotations

import os
from typing import Any, Optional

from PySide6.QtCore import QUrl, Qt, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.status_badge import StatusBadge
from arrc.desktop.widgets.empty_state import EmptyState


class ArtifactsView(QWidget):
    """Artifacts view - read-only artifact browser.

    Displays artifact metadata from the SQLite artifact store.
    Supports safe open/reveal of artifact storage locations.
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
        self._artifacts: list[dict[str, Any]] = []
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
        title = QLabel("Artifacts")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Compact metric strip
        metrics_row = QHBoxLayout()
        self.metric_count = self._metric_item("Total Artifacts", "0", ACCENT_PRIMARY)
        metrics_row.addWidget(self.metric_count)
        metrics_row.addStretch()
        layout.addLayout(metrics_row)

        # Artifact table (single card)
        section = QFrame()
        section.setObjectName("artifacts_section")
        section.setStyleSheet(
            f"""
            QFrame#artifacts_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(16, 14, 16, 14)
        section_layout.setSpacing(SPACE_MD_PX)

        self.artifact_table = DataTable(
            columns=["Artifact ID", "Type", "Task ID", "Agent ID", "Storage Location", "Status"],
            row_height=36,
        )
        self.artifact_table.cellDoubleClicked.connect(self._on_artifact_double_clicked)
        section_layout.addWidget(self.artifact_table)

        self.artifact_table_empty = EmptyState(
            "No artifacts",
            "No artifacts have been created through the backend.",
        )
        self.artifact_table_empty.hide()
        section_layout.addWidget(self.artifact_table_empty)

        layout.addWidget(section)

        # Action bar (compact, no card)
        actions = QHBoxLayout()
        actions.addStretch()

        self.open_btn = QPushButton("Open Location")
        self.open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(self._on_open_location)
        actions.addWidget(self.open_btn)

        self.copy_btn = QPushButton("Copy Location")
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
        self.signals.artifacts_loaded.connect(self.on_artifacts_loaded)
        self.signals.artifacts_error.connect(self.on_artifacts_error)

    @Slot(list)
    def on_artifacts_loaded(self, artifacts: list[dict[str, Any]]) -> None:
        """Handle artifact list from backend."""
        self._artifacts = artifacts
        self.error_label.hide()
        self.metric_count._value_label.setText(str(len(artifacts)))  # type: ignore[attr-defined]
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
        rows = []
        for artifact in artifacts:
            rows.append([
                str(artifact.get("artifact_id", "unknown"))[:8] + "...",
                str(artifact.get("artifact_type", "unknown")),
                str(artifact.get("task_id") or "-")[:8],
                str(artifact.get("producing_agent_id") or "-")[:8],
                str(artifact.get("storage_location", "")),
                str(artifact.get("verification_status", "unknown")),
            ])
        self.artifact_table.set_rows(rows)

        count = len(artifacts)
        self.artifact_table_empty.setVisible(count == 0)
        self.artifact_table.setVisible(count > 0)
        self.open_btn.setEnabled(count > 0)
        self.copy_btn.setEnabled(count > 0)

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
        selected = self.artifact_table.selected_row_data()
        if not selected:
            return
        location = selected[4]
        if location:
            clipboard = QGuiApplication.clipboard()
            clipboard.setText(location)

    def _open_selected_location(self) -> None:
        """Open the selected artifact's storage location in file manager."""
        selected = self.artifact_table.selected_row_data()
        if not selected:
            return

        location = selected[4]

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
            location = os.path.dirname(location)

        QDesktopServices.openUrl(QUrl.fromLocalFile(location))

    def _is_safe_path(self, path: str) -> bool:
        """Validate that a path is safe to open (no path traversal)."""
        if not path:
            return False
        if ".." in path.split(os.sep):
            return False
        if path.startswith("/proc/") or path.startswith("/sys/") or path.startswith("/dev/"):
            return False
        return True
