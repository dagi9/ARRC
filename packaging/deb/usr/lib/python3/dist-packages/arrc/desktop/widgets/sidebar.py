"""Sidebar navigation widget for ARRC Desktop Engineering Command Center.

Linear-inspired navigation:
- Section grouping with subtle labels
- Compact navigation items (36px height)
- Subtle active state (background fill, no heavy border-left)
- App branding at top
- Divider between primary and secondary sections
- Six primary areas + two secondary areas per NG6 spec

Navigation groups:
  WORKSPACE: Overview, Projects, Workflows
  ENGINEERING: Engineering Team, Deliverables & QA
  SYSTEM: System & Settings
  TOOLS: Execution History, Authorization Center
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403


class Sidebar(QWidget):
    """Left sidebar navigation with view switching.

    Navigation items map to the NG6 spec areas:
    1. Overview — Operational command center
    2. Workflows — Execution visibility
    3. Engineering Team — Agent operations
    4. Projects — Project intelligence
    5. Deliverables & QA — Change sets and verification
    6. System & Settings — Runtime management and authorization
    7. Execution History — ELRS audit timeline
    8. Authorization Center — Human authorization
    """

    # Emitted when a navigation item is selected
    nav_selected = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setStyleSheet(Theme.sidebar_stylesheet())
        self.setFixedWidth(240)
        self._setup_ui()
        self._current_item: str | None = None

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # App branding
        branding = QWidget()
        branding_layout = QVBoxLayout(branding)
        branding_layout.setContentsMargins(20, 20, 20, 16)
        branding_layout.setSpacing(4)

        app_name = QLabel("ARRC")
        app_name.setObjectName("sidebar_app_name")
        app_name.setStyleSheet(
            f"color: {ACCENT_PRIMARY}; font-size: 18px; font-weight: {FONT_WEIGHT_BOLD};"
        )
        app_subtitle = QLabel("Command Center")
        app_subtitle.setObjectName("sidebar_app_subtitle")
        app_subtitle.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_XS}; "
            f"font-weight: {FONT_WEIGHT_MEDIUM}; text-transform: uppercase; letter-spacing: 0.05em;"
        )

        branding_layout.addWidget(app_name)
        branding_layout.addWidget(app_subtitle)
        layout.addWidget(branding)

        # Primary navigation group
        self._add_nav_group(layout, "WORKSPACE", [
            ("overview", "Overview"),
            ("projects", "Projects"),
            ("workflows", "Workflows"),
        ])

        # Engineering navigation group
        self._add_nav_group(layout, "ENGINEERING", [
            ("engineering_team", "Engineering Team"),
            ("deliverables_qa", "Deliverables & QA"),
        ])

        # System navigation group
        self._add_nav_group(layout, "SYSTEM", [
            ("system_settings", "System & Settings"),
        ])

        # Divider
        divider = QFrame()
        divider.setObjectName("sidebar_divider")
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background-color: {BORDER_SUBTLE};")
        layout.addWidget(divider)

        # Secondary navigation group
        self._add_nav_group(layout, "TOOLS", [
            ("execution_history", "Execution History"),
            ("authorization_center", "Authorization Center"),
        ])

        layout.addStretch()

    def _add_nav_group(self, layout: QVBoxLayout, group_label: str, items: list) -> None:
        """Add a navigation group with a section label and items."""
        group_widget = QWidget()
        group_layout = QVBoxLayout(group_widget)
        group_layout.setContentsMargins(20, 12, 20, 8)
        group_layout.setSpacing(0)

        # Section label
        label = QLabel(group_label)
        label.setObjectName("sidebar_group_label")
        label.setStyleSheet(
            f"color: {FG_TEXT_DIM}; font-size: {FONT_SIZE_XS}; "
            f"font-weight: {FONT_WEIGHT_SEMIBOLD}; text-transform: uppercase; "
            f"letter-spacing: 0.05em; margin-bottom: 4px;"
        )
        group_layout.addWidget(label)

        # Navigation items
        self._nav_items: dict[str, QPushButton] = getattr(self, "_nav_items", {})
        for nav_id, nav_label in items:
            btn = QPushButton(nav_label)
            btn.setObjectName("nav_item")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked, nid=nav_id: self._select(nid))
            self._nav_items[nav_id] = btn
            group_layout.addWidget(btn)

        layout.addWidget(group_widget)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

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
