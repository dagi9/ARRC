"""TaskCard — NG6 reusable task display card.

Shows task status, assigned agent, progress, and key metadata.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    BADGE_BLOCKED,
    BADGE_COMPLETED,
    BADGE_FAILED,
    BADGE_IDLE,
    BADGE_RUNNING,
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_BASE,
    FONT_SIZE_SM,
    FONT_SIZE_XS,
    FONT_WEIGHT_MEDIUM,
    SPACE_MD_PX,
    SPACE_SM_PX,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.status_badge import StatusBadge


class TaskCard(QWidget):
    """A task card showing status, agent, progress, and metadata."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("task_card")
        self.setStyleSheet(
            f"""
            QFrame#task_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 8px;
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        # Header: task ID + status
        header = QHBoxLayout()
        header.setSpacing(SPACE_MD_PX)

        self._task_id = QLabel("unknown")
        self._task_id.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM}; font-family: monospace;"
        )
        header.addWidget(self._task_id)

        self._status_badge = StatusBadge("unknown")
        header.addWidget(self._status_badge)
        header.addStretch()

        layout.addLayout(header)

        # Assigned agent
        self._agent = QLabel("unassigned")
        self._agent.setStyleSheet(
            f"color: {ACCENT_PRIMARY}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        layout.addWidget(self._agent)

        # Progress
        self._progress_label = QLabel("0%")
        self._progress_label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_XS}; font-family: monospace;"
        )
        layout.addWidget(self._progress_label)

        # Details
        self._details = QLabel("")
        self._details.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        self._details.setWordWrap(True)
        layout.addWidget(self._details)

    def set_task(
        self,
        task_id: str,
        status: str = "unknown",
        agent_id: str = "unassigned",
        progress: float = 0.0,
        details: str = "",
    ) -> None:
        """Set the task data to display."""
        self._task_id.setText(task_id)
        self._status_badge.set_status(status)
        self._agent.setText(f"Agent: {agent_id}")
        self._progress_label.setText(f"Progress: {int(progress)}%")
        self._details.setText(details)

    def clear(self) -> None:
        """Clear the task card."""
        self.set_task("unknown", "unknown", "unassigned", 0.0, "")
