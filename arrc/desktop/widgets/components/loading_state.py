"""LoadingState — NG6 reusable loading state component.

Shows a spinner and loading message. Used when data is being
fetched from backend services.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_BASE,
    FONT_SIZE_SM,
    SPACE_MD_PX,
    SPACE_XS_PX,
)


class LoadingState(QWidget):
    """A loading state with animated spinner and message."""

    def __init__(self, message: str = "Loading...", parent=None) -> None:
        super().__init__(parent)
        self._message = message
        self._angle = 0
        self._timer: QTimer | None = None
        self._setup_ui()
        self._start_animation()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_MD_PX)
        layout.addStretch()

        # Spinner (animated dot ring)
        self._spinner = QLabel("●")
        self._spinner.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._spinner.setStyleSheet(
            f"color: {ACCENT_PRIMARY}; font-size: {FONT_SIZE_BASE};"
        )
        layout.addWidget(self._spinner)

        # Message
        self._message_label = QLabel(self._message)
        self._message_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._message_label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};"
        )
        layout.addWidget(self._message_label)

        layout.addStretch()

    def _start_animation(self) -> None:
        """Start the spinner animation."""
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._rotate)
        self._timer.start(100)

    def _rotate(self) -> None:
        """Rotate the spinner character."""
        chars = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
        self._spinner.setText(chars[self._angle % len(chars)])
        self._angle += 1

    def set_message(self, message: str) -> None:
        """Update the loading message."""
        self._message = message
        self._message_label.setText(message)

    def stop(self) -> None:
        """Stop the animation."""
        if self._timer:
            self._timer.stop()
            self._timer = None

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self.stop()
        super().hideEvent(event)
