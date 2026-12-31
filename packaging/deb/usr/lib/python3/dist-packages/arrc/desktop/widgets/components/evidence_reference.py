"""EvidenceReference — NG6 reusable evidence reference display.

Shows CEFS verification evidence with status, tool name, and
revision reference. Links evidence to the exact code revision it verifies.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    BADGE_COMPLETED,
    BADGE_FAILED,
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


class EvidenceReference(QWidget):
    """A verification evidence reference card.

    Displays evidence ID, tool, status, and revision reference.
    Used in the Verification Center and Execution History views.
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("evidence_ref")
        self.setStyleSheet(
            f"""
            QFrame#evidence_ref {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 6px;
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(SPACE_MD_PX)

        # Header: evidence ID + status
        header = QHBoxLayout()
        header.setSpacing(SPACE_MD_PX)

        self._evidence_id = QLabel("unknown")
        self._evidence_id.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM}; font-family: monospace;"
        )
        header.addWidget(self._evidence_id)

        self._status_badge = StatusBadge("unknown")
        header.addWidget(self._status_badge)
        header.addStretch()

        layout.addLayout(header)

        # Tool name
        self._tool = QLabel("unknown")
        self._tool.setStyleSheet(
            f"color: {ACCENT_PRIMARY}; font-size: {FONT_SIZE_XS}; font-family: monospace;"
        )
        layout.addWidget(self._tool)

        # Revision reference
        self._revision = QLabel("")
        self._revision.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_XS}; font-family: monospace;")
        self._revision.setWordWrap(True)
        layout.addWidget(self._revision)

    def set_evidence(
        self,
        evidence_id: str,
        tool_name: str,
        status: str = "unknown",
        revision: str = "",
    ) -> None:
        """Set the evidence data to display."""
        self._evidence_id.setText(evidence_id)
        self._tool.setText(f"Tool: {tool_name}")
        self._status_badge.set_status(status)
        if revision:
            self._revision.setText(f"Revision: {revision}")
        else:
            self._revision.setText("")

    def clear(self) -> None:
        """Clear the evidence reference."""
        self.set_evidence("unknown", "unknown", "unknown", "")
