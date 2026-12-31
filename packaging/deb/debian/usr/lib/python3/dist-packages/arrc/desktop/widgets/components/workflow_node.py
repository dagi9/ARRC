"""WorkflowNode — NG6 reusable workflow node display.

Shows a workflow node with status, dependencies, and assigned agent.
Designed for use in workflow graph views.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    BADGE_BLOCKED,
    BADGE_COMPLETED,
    BADGE_FAILED,
    BADGE_IDLE,
    BADGE_PENDING,
    BADGE_RUNNING,
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_SM,
    FONT_WEIGHT_MEDIUM,
    SPACE_SM_PX,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.status_badge import StatusBadge


class WorkflowNode(QWidget):
    """A workflow node widget for workflow graph views.

    Emits node_selected when clicked, allowing parent views to
    inspect the node in detail.
    """

    node_selected = Signal(str)  # node_id

    def __init__(
        self,
        node_id: str,
        node_name: str = "",
        status: str = "pending",
        agent_id: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._node_id = node_id
        self._agent_id = agent_id or ""
        self._setup_ui(node_name, status)

    def _setup_ui(self, node_name: str, status: str) -> None:
        self.setObjectName("workflow_node")
        self.setStyleSheet(
            f"""
            QFrame#workflow_node {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 6px;
            }}
            QFrame#workflow_node:hover {{
                border-color: {ACCENT_PRIMARY};
            }}
            """
        )
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(SPACE_SM_PX)

        # Node name
        self._name = QLabel(node_name or self._node_id)
        self._name.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self._name.setWordWrap(True)
        layout.addWidget(self._name)

        # Status badge
        self._status_badge = StatusBadge(status)
        layout.addWidget(self._status_badge)

        # Assigned agent (optional)
        if self._agent_id:
            self._agent_label = QLabel(self._agent_id)
            self._agent_label.setStyleSheet(
                f"color: {FG_TEXT_MUTED}; font-size: 10px; font-family: monospace;"
            )
            layout.addWidget(self._agent_label)

        self.mousePressEvent = self._on_click  # type: ignore[assignment]

    def _on_click(self, event) -> None:
        self.node_selected.emit(self._node_id)

    def set_status(self, status: str) -> None:
        """Update the node status."""
        self._status_badge.set_status(status)

    def node_id(self) -> str:
        return self._node_id
