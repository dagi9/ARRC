"""DataTable — NG6 reusable data table component.

Provides consistent table styling, row selection, empty states,
and column resizing. Read-only presentation component.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import QFrame, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_DIM,
    FG_TEXT_MUTED,
    FONT_SIZE_SM,
    FONT_WEIGHT_MEDIUM,
    SPACE_MD_PX,
    SPACE_SM_PX,
    TABLE_CELL_PADDING,
    TABLE_HEADER_HEIGHT,
    TABLE_ROW_HEIGHT,
)
from arrc.desktop.styles.theme import Theme


class DataTable(QWidget):
    """A reusable data table with consistent NG6 styling.

    Features:
    - Consistent header and row styling
    - Row selection (single select)
    - Empty state integration
    - Column auto-resize
    - Alternating row colors
    """

    # Emitted when the selection changes
    itemSelectionChanged = Signal()

    def __init__(
        self,
        columns: list[str],
        parent=None,
        row_height: int = 40,
        show_header: bool = True,
    ) -> None:
        super().__init__(parent)
        self._columns = columns
        self._row_height = row_height
        self._show_header = show_header
        self._rows: list[list[str]] = []
        self._selected_row: Optional[int] = None
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._table = QTableWidget()
        self._table.setColumnCount(len(self._columns))
        self._table.setHorizontalHeaderLabels(self._columns)
        self._table.horizontalHeader().setStretchLastSection(True)
        self._table.setStyleSheet(Theme.table_stylesheet())
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setShowGrid(False)
        self._table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)

        if not self._show_header:
            self._table.horizontalHeader().hide()

        header = self._table.horizontalHeader()
        if header is not None:
            header.setDefaultSectionSize(150)
            header.setMinimumSectionSize(80)

        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self._table)

    def _on_selection_changed(self) -> None:
        selected = self._table.selectedItems()
        if selected:
            self._selected_row = selected[0].row()
        else:
            self._selected_row = None
        self.itemSelectionChanged.emit()

    def set_rows(self, rows: list[list[str]]) -> None:
        """Set the table rows. Each row is a list of cell strings."""
        self._rows = rows
        self._table.setRowCount(len(rows))
        self._selected_row = None

        if len(rows) == 0:
            self._table.clearSelection()
            return

        for row_idx, row_data in enumerate(rows):
            for col_idx, cell_value in enumerate(row_data):
                if col_idx < len(self._columns):
                    item = QTableWidgetItem(str(cell_value))
                    item.setFlags(
                        Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled
                    )
                    self._table.setItem(row_idx, col_idx, item)

        self._table.resizeColumnsToContents()
        self._table.horizontalHeader().setStretchLastSection(True)

    def append_row(self, row: list[str]) -> None:
        """Append a single row to the table."""
        self._rows.append(row)
        self.set_rows(self._rows)

    def clear(self) -> None:
        """Clear all rows."""
        self.set_rows([])

    def selected_row(self) -> Optional[int]:
        """Return the currently selected row index, or None."""
        return self._selected_row

    def selected_row_data(self) -> Optional[list[str]]:
        """Return the data for the selected row, or None."""
        if self._selected_row is None or self._selected_row >= len(self._rows):
            return None
        return self._rows[self._selected_row]

    def set_column_width(self, column: int, width: int) -> None:
        """Set a fixed width for a column."""
        self._table.setColumnWidth(column, width)

    def set_row_height(self, height: int) -> None:
        """Set the default row height."""
        self._row_height = height
        self._table.verticalHeader().setDefaultSectionSize(height)

    def row_count(self) -> int:
        """Return the number of rows."""
        return len(self._rows)
