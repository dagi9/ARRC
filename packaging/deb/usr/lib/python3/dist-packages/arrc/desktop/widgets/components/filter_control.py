"""FilterControl — NG6 reusable filter component.

Provides dropdown-based filtering for data tables and activity feeds.
Emits filter_changed when the selection changes.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QWidget

from arrc.desktop.styles.design_tokens import (
    BG_INPUT,
    BORDER_INPUT,
    BORDER_RADIUS_MD,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_SM,
    SPACE_SM_PX,
)


class FilterControl(QWidget):
    """A dropdown filter control with label.

    Emits filter_changed(str) when the selected value changes.
    """

    filter_changed = Signal(str)

    def __init__(
        self,
        label: str,
        options: list[str],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._label_text = label
        self._options = options
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_SM_PX)

        self._label = QLabel(self._label_text)
        self._label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: 500;"
        )
        layout.addWidget(self._label)

        self._combo = QComboBox()
        self._combo.addItems(self._options)
        self._combo.setStyleSheet(
            f"""
            QComboBox {{
                background-color: {BG_INPUT};
                color: {FG_TEXT};
                border: 1px solid {BORDER_INPUT};
                border-radius: {BORDER_RADIUS_MD};
                padding: 4px 12px;
                font-size: 12px;
                min-width: 120px;
            }}
            QComboBox::drop-down {{
                border: none;
                width: 20px;
            }}
            QComboBox::down-arrow {{
                image: none;
                border: none;
            }}
            QComboBox QAbstractItemView {{
                background-color: {BG_INPUT};
                color: {FG_TEXT};
                border: 1px solid {BORDER_INPUT};
                selection-background-color: #253357;
            }}
            """
        )
        self._combo.currentTextChanged.connect(self.filter_changed.emit)
        layout.addWidget(self._combo)

    def set_options(self, options: list[str]) -> None:
        """Update the filter options."""
        self._combo.clear()
        self._combo.addItems(options)

    def current_value(self) -> str:
        """Return the currently selected filter value."""
        return self._combo.currentText()

    def set_value(self, value: str) -> None:
        """Set the filter value programmatically."""
        index = self._combo.findText(value)
        if index >= 0:
            self._combo.setCurrentIndex(index)
