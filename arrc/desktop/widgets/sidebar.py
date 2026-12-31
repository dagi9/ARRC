"""Sidebar navigation widget for ARRC Desktop NG6 Engineering Command Center.

Six primary navigation areas per NG6 spec section 5:

1. Overview — Operational command center
2. Workflows — Execution visibility
3. Engineering Team — Agent operations
4. Projects — Project intelligence
5. Deliverables & QA — Change sets and verification
6. System & Settings — Runtime management and authorization
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403


class Sidebar(QWidget):
    """Left sidebar navigation with view switching.

    Navigation items map to the six primary NG6 areas plus
    Execution History (ELRS) and Authorization Center as secondary areas.
    """

    # Emitted when a navigation item is selected
    nav_selected = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setStyleSheet(Theme.sidebar_stylesheet())
        self.setFixedWidth(220)
        self._setup_ui()
        self._current_item: str | None = None

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # App title
        title = QWidget()
        title_layout = QVBoxLayout(title)
        title_layout.setContentsMargins(16, 24, 16, 16)
        title_layout.setSpacing(4)

        app_name = QLabel("ARRC")
        app_name.setStyleSheet(f"color: {ACCENT_PRIMARY}; font-size: 18px; font-weight: {FONT_WEIGHT_BOLD};")
        app_subtitle = QLabel("Command Center")
        app_subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_XS}; font-weight: {FONT_WEIGHT_MEDIUM}; text-transform: uppercase; letter-spacing: 0.05em;")

        title_layout.addWidget(app_name)
        title_layout.addWidget(app_subtitle)
        layout.addWidget(title)

        # Primary navigation items (NG6 spec section 5)
        self._nav_items: dict[str, QPushButton] = {}
        nav_defs = [
            ("overview", "Overview"),
            ("workflows", "Workflows"),
            ("engineering_team", "Engineering Team"),
            ("projects", "Projects"),
            ("deliverables_qa", "Deliverables & QA"),
            ("system_settings", "System & Settings"),
        ]

        for nav_id, label in nav_defs:
            btn = QPushButton(label)
            btn.setObjectName("nav_item")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked, nid=nav_id: self._select(nid))
            self._nav_items[nav_id] = btn
            layout.addWidget(btn)

        # Divider
        divider = QLabel("")
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background-color: {BORDER_SUBTLE}; margin: {SPACE_SM} {SPACE_MD};")
        layout.addWidget(divider)

        # Secondary navigation
        secondary_defs = [
            ("execution_history", "Execution History"),
            ("authorization_center", "Authorization Center"),
        ]

        for nav_id, label in secondary_defs:
            btn = QPushButton(label)
            btn.setObjectName("nav_item_secondary")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked, nid=nav_id: self._select(nid))
            self._nav_items[nav_id] = btn
            layout.addWidget(btn)

        layout.addStretch()

    def _select(self, nav_id: str) -> None:
        """Select a navigation item."""
        # Deselect previous
        if self._current_item and self._current_item in self._nav_items:
            self._nav_items[self._current_item].setChecked(False)

        # Select new
        self._current_item = nav_id
        if nav_id in self._nav_items:
            self._nav_items[nav_id].setChecked(True)
            self.nav_selected.emit(nav_id)

    def select(self, nav_id: str) -> None:
        """Programmatically select a navigation item."""
        self._select(nav_id)

    def set_enabled(self, nav_id: str, enabled: bool) -> None:
        """Enable or disable a navigation item."""
        if nav_id in self._nav_items:
            self._nav_items[nav_id].setEnabled(enabled)
