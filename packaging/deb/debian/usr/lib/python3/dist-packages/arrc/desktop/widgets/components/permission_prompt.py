"""PermissionPrompt — NG6 reusable authorization request dialog.

Displays a human authorization request with action details, risks,
and approve/reject controls. Does not treat missing response as approval.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.styles.design_tokens import (
    ACCENT_ERROR,
    ACCENT_PRIMARY,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_BASE,
    FONT_SIZE_SM,
    FONT_WEIGHT_MEDIUM,
    SPACE_MD_PX,
    SPACE_SM_PX,
)
from arrc.desktop.styles.theme import Theme


class PermissionPrompt(QDialog):
    """A human authorization request dialog.

    Shows the proposed action, rationale, risks, and consequences.
    Returns True if approved, False if rejected.
    """

    approved = Signal(dict)  # Emitted with authorization details
    rejected = Signal(dict)

    def __init__(
        self,
        request_id: str,
        action: str,
        reason: str,
        subsystem: str,
        objective_id: str,
        resources_affected: list[str] | None = None,
        consequences: str = "",
        reversible: bool = True,
        requires_confirmation: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._request_id = request_id
        self._action = action
        self._reason = reason
        self._subsystem = subsystem
        self._objective_id = objective_id
        self._resources = resources_affected or []
        self._consequences = consequences
        self._reversible = reversible
        self._requires_confirmation = requires_confirmation

        self.setWindowTitle("Authorization Required")
        self.setModal(True)
        self.setMinimumWidth(500)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_MD_PX, SPACE_LG_PX, SPACE_MD_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QFrame()
        header.setObjectName("prompt_header")
        header.setStyleSheet(
            f"""
            QFrame#prompt_header {{
                background-color: #1E2A47;
                border: {BORDER_WIDTH} solid {BORDER_WIDTH};
                border-radius: 8px;
            }}
            """
        )
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(16, 14, 16, 14)
        header_layout.setSpacing(SPACE_SM_PX)

        title = QLabel("Authorization Required")
        title.setStyleSheet(
            f"color: {ACCENT_PRIMARY}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        header_layout.addWidget(title)

        subtitle = QLabel("A consequential action requires your explicit approval.")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header_layout.addWidget(subtitle)

        layout.addWidget(header)

        # Action details card
        details_card = QFrame()
        details_card.setObjectName("prompt_details")
        details_card.setStyleSheet(
            f"""
            QFrame#prompt_details {{
                background-color: #17223A;
                border: {BORDER_WIDTH} solid #2A3B5C;
                border-radius: 8px;
            }}
            """
        )
        details_layout = QVBoxLayout(details_card)
        details_layout.setContentsMargins(16, 14, 16, 14)
        details_layout.setSpacing(SPACE_SM_PX)

        self._add_detail_row(details_layout, "Action", self._action)
        self._add_detail_row(details_layout, "Subsystem", self._subsystem)
        self._add_detail_row(details_layout, "Objective", self._objective_id)
        self._add_detail_row(details_layout, "Request ID", self._request_id)

        if self._resources:
            resources_text = ", ".join(self._resources)
            self._add_detail_row(details_layout, "Resources Affected", resources_text)

        if self._consequences:
            self._add_detail_row(details_layout, "Consequences", self._consequences)

        reversible_text = "Yes" if self._reversible else "No"
        self._add_detail_row(details_layout, "Reversible", reversible_text)

        layout.addWidget(details_card)

        # Reason
        reason_label = QLabel("Why this action is needed:")
        reason_label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        layout.addWidget(reason_label)

        reason_text = QLabel(self._reason)
        reason_text.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM};")
        reason_text.setWordWrap(True)
        layout.addWidget(reason_text)

        # Warning about missing response
        warning = QLabel(
            "A missing response is NOT treated as approval. "
            "You must explicitly approve or reject this request."
        )
        warning.setStyleSheet(f"color: {ACCENT_WARNING}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")
        warning.setWordWrap(True)
        layout.addSpacing(SPACE_SM_PX)
        layout.addWidget(warning)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        ok_btn = button_box.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Approve")
        ok_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: #FFFFFF; border: none; border-radius: 6px; padding: 8px 16px; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        cancel_btn = button_box.button(QDialogButtonBox.StandardButton.Cancel)
        cancel_btn.setText("Reject")
        cancel_btn.setStyleSheet(
            f"background-color: transparent; color: {FG_TEXT}; border: {BORDER_WIDTH} solid #33466B; border-radius: 6px; padding: 8px 16px;"
        )

        button_box.accepted.connect(self._on_approve)
        button_box.rejected.connect(self._on_reject)
        layout.addWidget(button_box)

    def _add_detail_row(self, layout: QVBoxLayout, label: str, value: str) -> None:
        row = QHBoxLayout()
        row.setSpacing(SPACE_SM_PX)

        lbl = QLabel(label)
        lbl.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        lbl.setFixedWidth(130)
        row.addWidget(lbl)

        val = QLabel(value)
        val.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM}; font-family: monospace;")
        val.setWordWrap(True)
        row.addWidget(val, stretch=1)

        layout.addLayout(row)

    def _on_approve(self) -> None:
        self.approved.emit(
            {
                "request_id": self._request_id,
                "action": self._action,
                "decision": "approved",
            }
        )
        self.accept()

    def _on_reject(self) -> None:
        self.rejected.emit(
            {
                "request_id": self._request_id,
                "action": self._action,
                "decision": "rejected",
            }
        )
        self.reject()
