"""Metric card widget for displaying key system metrics."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403
from arrc.desktop.styles.tokens import FONT_SIZE_XL2


class MetricCard(QFrame):
    """A card displaying a single metric with value, label, and optional subtext."""

    def __init__(self, title: str, value: str = "-", subtext: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("metric_card")
        self.setStyleSheet(Theme.metric_card_stylesheet())
        self._setup_ui(title, value, subtext)

    def _setup_ui(self, title: str, value: str, subtext: str) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(4)

        self._label = QLabel(title)
        self._label.setObjectName("metric_label")
        self._label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")

        self._value = QLabel(value)
        self._value.setObjectName("metric_value")
        self._value.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")

        self._subtext = QLabel(subtext)
        self._subtext.setObjectName("metric_subtext")
        self._subtext.setStyleSheet(f"color: {FG_TEXT_DIM}; font-size: {FONT_SIZE_XS};")

        layout.addWidget(self._label)
        layout.addWidget(self._value)
        layout.addWidget(self._subtext)

    def set_value(self, value: str) -> None:
        """Update the metric value."""
        self._value.setText(value)

    def set_subtext(self, subtext: str) -> None:
        """Update the subtext."""
        self._subtext.setText(subtext)
