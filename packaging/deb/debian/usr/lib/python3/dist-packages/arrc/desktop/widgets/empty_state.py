"""Empty state widget for views with no data."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403


class EmptyState(QFrame):
    """Displays an empty state with title and description."""

    def __init__(self, title: str, description: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("empty_state")
        self.setStyleSheet(Theme.empty_state_stylesheet())
        self._setup_ui(title, description)

    def _setup_ui(self, title: str, description: str) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(12)
        layout.addStretch()

        self._title = QLabel(title)
        self._title.setObjectName("empty_title")
        self._title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")

        self._description = QLabel(description)
        self._description.setObjectName("empty_description")
        self._description.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        self._description.setWordWrap(True)

        layout.addWidget(self._title, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._description, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch()

    def set_message(self, title: str, description: str) -> None:
        """Update the empty state message."""
        self._title.setText(title)
        self._description.setText(description)
