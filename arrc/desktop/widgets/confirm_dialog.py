"""Confirmation dialog for destructive operations."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403


class ConfirmDialog(QDialog):
    """Modal confirmation dialog for destructive operations.

    Shows a title, message, and optional detail text. Returns True
    if the user confirms, False if they cancel.
    """

    confirmed = Signal()

    def __init__(
        self,
        title: str,
        message: str,
        detail: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(400)
        self._setup_ui(message, detail)

    def _setup_ui(self, message: str, detail: str) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_MD_PX, SPACE_LG_PX, SPACE_MD_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Message
        msg_label = QLabel(message)
        msg_label.setWordWrap(True)
        msg_label.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};")
        layout.addWidget(msg_label)

        # Detail (optional)
        if detail:
            detail_label = QLabel(detail)
            detail_label.setWordWrap(True)
            detail_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            layout.addWidget(detail_label)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        button_box.button(QDialogButtonBox.StandardButton.Ok).setText("Confirm")
        button_box.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancel")
        button_box.button(QDialogButtonBox.StandardButton.Ok).setStyleSheet(
            f"background-color: {ACCENT_ERROR}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        button_box.button(QDialogButtonBox.StandardButton.Cancel).setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        button_box.accepted.connect(self._on_confirm)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _on_confirm(self) -> None:
        self.confirmed.emit()
        self.accept()


from typing import Optional  # noqa: E402
