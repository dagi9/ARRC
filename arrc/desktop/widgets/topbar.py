"""Top bar widget with page title, connection status, and actions.

Linear-inspired:
- Compact height (48px)
- Clean typography
- Subtle connection status indicator
- Minimal action buttons
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.status_indicator import StatusIndicator


class TopBar(QWidget):
    """Top bar with page title, connection status, and actions."""

    refresh_requested = Signal()
    settings_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("topbar")
        self.setStyleSheet(Theme.topbar_stylesheet())
        self.setFixedHeight(48)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(16)

        # Page title
        self._title = QLabel("Command Center")
        self._title.setObjectName("page_title")
        self._title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )

        layout.addWidget(self._title)
        layout.addStretch()

        # Connection status
        self._status = StatusIndicator()
        layout.addWidget(self._status)

        # Actions
        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.setObjectName("topbar_action")
        self._refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_btn.clicked.connect(lambda _checked=False: self.refresh_requested.emit())
        layout.addWidget(self._refresh_btn)

        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setObjectName("topbar_action")
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.clicked.connect(lambda _checked=False: self.settings_requested.emit())
        layout.addWidget(self._settings_btn)

    def set_title(self, title: str) -> None:
        """Update the page title."""
        self._title.setText(title)

    def set_connection_status(self, status: str, message: str = "") -> None:
        """Update the connection status indicator."""
        self._status.set_status(status, message)

    def set_refresh_enabled(self, enabled: bool) -> None:
        """Enable or disable the refresh button."""
        self._refresh_btn.setEnabled(enabled)
