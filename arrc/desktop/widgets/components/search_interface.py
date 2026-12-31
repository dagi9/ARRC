"""SearchInterface — NG6 reusable search component.

Provides a search input with debounced search emission.
Respects permissions — results are filtered by the backend.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    BORDER_INPUT,
    BORDER_RADIUS_MD,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_SM,
    SPACE_SM_PX,
)


class SearchInterface(QWidget):
    """A search input with debounced search emission.

    Emits search_changed(str) after a debounce delay when the
    user stops typing. Also has an explicit search button.
    """

    search_changed = Signal(str)

    def __init__(
        self,
        placeholder: str = "Search...",
        debounce_ms: int = 300,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._debounce_ms = debounce_ms
        self._setup_ui(placeholder)

    def _setup_ui(self, placeholder: str) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_SM_PX)

        self._input = QLineEdit()
        self._input.setPlaceholderText(placeholder)
        self._input.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: #0E1628;
                color: {FG_TEXT};
                border: 1px solid {BORDER_INPUT};
                border-radius: {BORDER_RADIUS_MD};
                padding: 6px 12px;
                font-size: 12px;
                min-width: 200px;
            }}
            QLineEdit:focus {{
                border-color: {ACCENT_PRIMARY};
            }}
            """
        )
        self._input.textChanged.connect(self._on_text_changed)
        layout.addWidget(self._input)

        self._search_btn = QPushButton("Search")
        self._search_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {ACCENT_PRIMARY};
                color: #FFFFFF;
                border: none;
                border-radius: {BORDER_RADIUS_MD};
                padding: 6px 16px;
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton:hover {{
                background-color: #2563EB;
            }}
            """
        )
        self._search_btn.clicked.connect(self._on_search_clicked)
        layout.addWidget(self._search_btn)

        # Debounce timer
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._emit_search)

    def _on_text_changed(self, text: str) -> None:
        self._timer.start(self._debounce_ms)

    def _emit_search(self) -> None:
        self.search_changed.emit(self._input.text())

    def _on_search_clicked(self) -> None:
        self.search_changed.emit(self._input.text())

    def current_query(self) -> str:
        """Return the current search query."""
        return self._input.text()

    def set_query(self, query: str) -> None:
        """Set the search query programmatically."""
        self._input.setText(query)

    def clear(self) -> None:
        """Clear the search query."""
        self._input.clear()
