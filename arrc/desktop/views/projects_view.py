"""Projects — Project Intelligence view.

Integrates with NG2 PIS (Project Intelligence System) to display
project overview, codebase model, architecture, tests, and
engineering knowledge.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from arrc.desktop.adapters.pis_adapter import PISAdapter
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FG_TEXT_DIM,
    FONT_SIZE_BASE,
    FONT_SIZE_LG,
    FONT_SIZE_SM,
    FONT_SIZE_XL,
    FONT_WEIGHT_SEMIBOLD,
    FONT_WEIGHT_MEDIUM,
    SPACE_LG_PX,
    SPACE_MD_PX,
    SPACE_SM_PX,
    SPACE_XL_PX,
    SPACE_LG_PX,
    SPACE_MD_PX,
    SPACE_SM_PX,
    SPACE_XL_PX,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.status_badge import StatusBadge


class ProjectsView(QWidget):
    """Project Intelligence interface view."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.pis = PISAdapter()

        self._selected_project_id: Optional[str] = None
        self._setup_ui()
        self._connect_signals()
        self._start_refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_XL_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("Projects")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        subtitle = QLabel("Project intelligence — integrates with PIS")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Projects list
        projects_card = QFrame()
        projects_card.setObjectName("projects_card")
        projects_card.setStyleSheet(
            f"""
            QFrame#projects_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        p_layout = QVBoxLayout(projects_card)
        p_layout.setContentsMargins(16, 14, 16, 14)
        p_layout.setSpacing(SPACE_MD_PX)

        p_title = QLabel("Projects")
        p_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        p_layout.addWidget(p_title)

        self._projects_table = DataTable(
            columns=["ID", "Name", "Language", "Status", "Last Indexed"],
            row_height=36,
        )
        self._projects_table.itemSelectionChanged.connect(self._on_projects_table_selection)
        p_layout.addWidget(self._projects_table)

        layout.addWidget(projects_card)

        # Project detail
        detail_card = QFrame()
        detail_card.setObjectName("project_detail_card")
        detail_card.setStyleSheet(
            f"""
            QFrame#project_detail_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(SPACE_MD_PX)

        detail_title = QLabel("Project Details")
        detail_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        detail_layout.addWidget(detail_title)

        self._detail_content = QVBoxLayout()
        self._detail_content.setSpacing(SPACE_MD_PX)
        detail_layout.addLayout(self._detail_content)
        detail_layout.addStretch()

        self._detail_empty = QLabel("Select a project to inspect its intelligence data.")
        self._detail_empty.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        self._detail_content.addWidget(self._detail_empty)

        layout.addWidget(detail_card)

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def _start_refresh(self) -> None:
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_data)
        self._refresh_timer.start(5000)
        self._refresh_data()

    def _refresh_data(self) -> None:
        if self.backend_client is None:
            return

        try:
            projects = self.pis.list_projects()
            if isinstance(projects, list):
                rows = []
                for p in projects:
                    rows.append([
                        str(p.get("project_id", ""))[:8] + "...",
                        str(p.get("name", "unknown")),
                        str(p.get("language", "unknown")),
                        str(p.get("status", "unknown")),
                        str(p.get("last_indexed", "never"))[:16],
                    ])
                self._projects_table.set_rows(rows)
        except Exception:
            pass

    def _on_projects_table_selection(self) -> None:
        """Handle project table row selection."""
        selected = self._projects_table.selected_row_data()
        self._on_project_selected(selected)

    # ------------------------------------------------------------------
    # Project selection
    # ------------------------------------------------------------------

    def _on_project_selected(self, row_data: Optional[list[str]]) -> None:
        if row_data is None:
            return

        project_id_prefix = row_data[0]
        projects = self.pis.list_projects()
        for p in projects:
            pid = str(p.get("project_id", ""))
            if pid.startswith(project_id_prefix):
                self._selected_project_id = pid
                self._show_project_detail(p)
                break

    def _show_project_detail(self, project: dict) -> None:
        # Clear existing detail
        while self._detail_content.count():
            child = self._detail_content.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        self._detail_empty.hide()

        pid = project.get("project_id", "unknown")
        name = project.get("name", "unknown")
        language = project.get("language", "unknown")
        status = project.get("status", "unknown")

        # Project ID
        id_row = QHBoxLayout()
        id_row.addWidget(QLabel("Project ID:"))
        id_val = QLabel(pid)
        id_val.setStyleSheet(f"color: {FG_TEXT}; font-family: monospace; font-size: {FONT_SIZE_SM};")
        id_val.setTextInteractionFlags(
            id_val.textInteractionFlags() | 0x00000001
        )
        id_row.addWidget(id_val)
        id_row.addStretch()
        self._detail_content.addLayout(id_row)

        # Name
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Name:"))
        name_val = QLabel(name)
        name_val.setStyleSheet(f"color: {ACCENT_PRIMARY}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        name_row.addWidget(name_val)
        name_row.addStretch()
        self._detail_content.addLayout(name_row)

        # Language and status
        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel("Language:"))
        lang_val = QLabel(language)
        lang_val.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-family: monospace;")
        lang_row.addWidget(lang_val)
        lang_row.addSpacing(SPACE_LG_PX)
        lang_row.addWidget(QLabel("Status:"))
        status_badge = StatusBadge(status)
        lang_row.addWidget(status_badge)
        lang_row.addStretch()
        self._detail_content.addLayout(lang_row)

        # Codebase model
        cb_title = QLabel("Codebase Model")
        cb_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        self._detail_content.addWidget(cb_title)

        cb_data = self.pis.get_codebase_model(pid)
        modules = cb_data.get("modules", [])
        deps = cb_data.get("dependencies", [])
        symbols = cb_data.get("symbols", [])

        cb_row = QHBoxLayout()
        cb_row.addWidget(QLabel(f"Modules: {len(modules)}"))
        cb_row.addSpacing(SPACE_LG_PX)
        cb_row.addWidget(QLabel(f"Dependencies: {len(deps)}"))
        cb_row.addSpacing(SPACE_LG_PX)
        cb_row.addWidget(QLabel(f"Symbols: {len(symbols)}"))
        cb_row.addStretch()
        self._detail_content.addLayout(cb_row)

        # Intelligence health
        health_title = QLabel("Intelligence Health")
        health_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        self._detail_content.addWidget(health_title)

        health = self.pis.get_intelligence_health(pid)
        freshness = health.get("freshness", "unknown")
        last_indexed = health.get("last_indexed", "never")

        health_row = QHBoxLayout()
        health_row.addWidget(QLabel("Freshness:"))
        freshness_badge = StatusBadge(freshness)
        health_row.addWidget(freshness_badge)
        health_row.addSpacing(SPACE_LG_PX)
        health_row.addWidget(QLabel("Last Indexed:"))
        health_row.addWidget(QLabel(str(last_indexed)[:16]))
        health_row.addStretch()
        self._detail_content.addLayout(health_row)

        # Engineering decisions
        dec_title = QLabel("Engineering Decisions")
        dec_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        self._detail_content.addWidget(dec_title)

        decisions = self.pis.get_engineering_decisions(pid)
        if decisions:
            dec_table = DataTable(
                columns=["ID", "Title", "Status", "Date"],
                row_height=32,
            )
            dec_rows = []
            for d in decisions:
                dec_rows.append([
                    str(d.get("decision_id", ""))[:8] + "...",
                    str(d.get("title", "unknown")),
                    str(d.get("status", "unknown")),
                    str(d.get("created_at", ""))[:16],
                ])
            dec_table.set_rows(dec_rows)
            self._detail_content.addWidget(dec_table)
        else:
            empty = QLabel("No engineering decisions recorded.")
            empty.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            self._detail_content.addWidget(empty)
