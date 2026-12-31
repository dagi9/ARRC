"""Status indicator widget for backend connection status."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403

from arrc.desktop.styles.design_tokens import STATUS_CONNECTED, STATUS_ERROR

class StatusIndicator(QWidget):
    """Displays backend connection status with colored indicator."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._setup_ui()
        self.set_status("disconnected", "Disconnected")

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)

        self._dot = QLabel("")
        self._dot.setFixedSize(8, 8)
        self._dot.setStyleSheet("border-radius: 4px; background-color: #6B748C;")

        self._text = QLabel("Disconnected")
        self._text.setObjectName("status_label")
        self._text.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")

        layout.addWidget(self._dot)
        layout.addWidget(self._text)
        layout.addStretch()

    def set_status(self, status: str, message: str = "") -> None:
        """Update the status indicator."""
        color = Theme.status_color(status)
        self._dot.setStyleSheet(f"border-radius: 4px; background-color: {color};")

        self._text.setText(message or status.capitalize())
        self._text.setStyleSheet(f"color: {color}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")
