"""StatusBadge — NG6 reusable status indicator component.

Displays semantic status with colored dot and text label.
Does not communicate critical state using color alone — always
includes a text label.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from arrc.desktop.styles.design_tokens import (
    BADGE_BLOCKED,
    BADGE_CANCELLED,
    BADGE_COMPLETED,
    BADGE_CONNECTED,
    BADGE_DEGRADED,
    BADGE_DISCONNECTED,
    BADGE_FAILED,
    BADGE_IDLE,
    BADGE_PENDING,
    BADGE_RUNNING,
    BADGE_UNKNOWN,
    BADGE_AWAITING_REVIEW,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_SM,
    FONT_WEIGHT_MEDIUM,
    SPACE_SM_PX,
    SPACE_XS_PX,
)


class StatusBadge(QWidget):
    """A status badge with colored dot and text label.

    Status values map to semantic colors. The text label ensures
    critical state is never communicated using color alone.
    """

    _COLOR_MAP = {
        "connected": BADGE_CONNECTED,
        "healthy": BADGE_CONNECTED,
        "degraded": BADGE_DEGRADED,
        "disconnected": BADGE_DISCONNECTED,
        "error": BADGE_FAILED,
        "failed": BADGE_FAILED,
        "idle": BADGE_IDLE,
        "running": BADGE_RUNNING,
        "active": BADGE_RUNNING,
        "completed": BADGE_COMPLETED,
        "success": BADGE_COMPLETED,
        "blocked": BADGE_BLOCKED,
        "pending": BADGE_PENDING,
        "cancelled": BADGE_CANCELLED,
        "stopped": BADGE_CANCELLED,
        "awaiting_review": BADGE_AWAITING_REVIEW,
        "unknown": BADGE_UNKNOWN,
    }

    def __init__(
        self,
        status: str = "unknown",
        label: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._status = status
        self._label_text = label or status.replace("_", " ").title()
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_XS_PX)

        # Colored dot
        self._dot = QLabel()
        self._dot.setFixedSize(8, 8)
        self._dot.setStyleSheet(
            f"border-radius: 4px; background-color: {self._color_for(self._status)};"
        )
        layout.addWidget(self._dot)

        # Text label (ensures state is not color-only)
        self._label = QLabel(self._label_text)
        self._label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        layout.addWidget(self._label)

        layout.addStretch()

    def _color_for(self, status: str) -> str:
        return self._COLOR_MAP.get(status.lower(), BADGE_UNKNOWN)

    def set_status(self, status: str, label: Optional[str] = None) -> None:
        """Update the status and optional label."""
        self._status = status
        if label is not None:
            self._label_text = label
            self._label.setText(label)
        self._dot.setStyleSheet(
            f"border-radius: 4px; background-color: {self._color_for(status)};"
        )

    def status(self) -> str:
        return self._status
