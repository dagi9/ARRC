"""ProgressIndicator — NG6 reusable progress display.

Shows a progress bar with percentage and optional status text.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    BORDER_RADIUS_SM,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_SM,
    FONT_WEIGHT_MEDIUM,
    PROGRESS_BAR_HEIGHT,
    PROGRESS_BAR_RADIUS,
    SPACE_SM_PX,
    SPACE_XS_PX,
)


class ProgressIndicator(QWidget):
    """A progress bar with percentage label and optional status text."""

    def __init__(
        self,
        value: float = 0.0,
        maximum: float = 100.0,
        label: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._value = value
        self._maximum = maximum
        self._label_text = label or ""
        self._setup_ui()
        self.set_value(value)

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_XS_PX)

        # Header row: label + percentage
        header = QHBoxLayout()
        header.setSpacing(SPACE_SM_PX)

        self._title = QLabel(self._label_text)
        self._title.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        header.addWidget(self._title)

        self._percentage = QLabel("0%")
        self._percentage.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        header.addWidget(self._percentage)
        header.addStretch()

        layout.addLayout(header)

        # Progress bar
        self._bar = QProgressBar()
        self._bar.setRange(0, int(self._maximum))
        self._bar.setValue(int(self._value))
        self._bar.setTextVisible(False)
        self._bar.setFixedHeight(int(PROGRESS_BAR_HEIGHT.replace("px", "")))
        self._bar.setStyleSheet(
            f"""
            QProgressBar {{
                border: none;
                background-color: #1E2A47;
                border-radius: {PROGRESS_BAR_RADIUS};
            }}
            QProgressBar::chunk {{
                background-color: {ACCENT_PRIMARY};
                border-radius: {PROGRESS_BAR_RADIUS};
            }}
            """
        )
        layout.addWidget(self._bar)

    def set_value(self, value: float) -> None:
        """Update the progress value (0 to maximum)."""
        self._value = max(0.0, min(value, self._maximum))
        self._bar.setValue(int(self._value))
        pct = int((self._value / self._maximum) * 100) if self._maximum > 0 else 0
        self._percentage.setText(f"{pct}%")

    def set_maximum(self, maximum: float) -> None:
        """Update the maximum value."""
        self._maximum = maximum
        self._bar.setRange(0, int(maximum))
        self.set_value(self._value)

    def set_label(self, label: str) -> None:
        """Update the label text."""
        self._label_text = label
        self._title.setText(label)
