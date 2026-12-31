"""Deliverables & QA — Change sets and verification view.

Integrates with NG4 EWIS (Engineering Workspace Integration System)
and NG5 CEFS (Continuous Engineering Feedback System).

Displays:
1. Change-set inspection (files changed, conflicts, integration status)
2. Verification center (plans, gates, evidence, remediation)
3. Deliverable acceptance (created, integrated, verified, accepted)
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QTabWidget, QVBoxLayout, QWidget

from arrc.desktop.adapters.cefs_adapter import CEFSAdapter
from arrc.desktop.adapters.ewis_adapter import EWISAdapter
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import (
    ACCENT_ERROR,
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
    FONT_WEIGHT_BOLD,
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
from arrc.desktop.widgets.components.evidence_reference import EvidenceReference


class DeliverablesQAView(QWidget):
    """Deliverables & QA interface view."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.ewis = EWISAdapter()
        self.cefs = CEFSAdapter()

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
        title = QLabel("Deliverables & QA")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        subtitle = QLabel("Change sets and verification — integrates with EWIS and CEFS")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Tab widget for sub-sections
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(
            f"""
            QTabWidget::pane {{
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                background-color: {BG_CARD};
                border-radius: 8px;
            }}
            QTabBar::tab {{
                background-color: #1E2A47;
                color: {FG_TEXT_MUTED};
                padding: {SPACE_SM_PX} {SPACE_MD_PX};
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background-color: {ACCENT_PRIMARY};
                color: #FFFFFF;
            }}
            """
        )

        # Change sets tab
        self._changesets_tab = self._build_changesets_tab()
        self._tabs.addTab(self._changesets_tab, "Change Sets")

        # Verification tab
        self._verification_tab = self._build_verification_tab()
        self._tabs.addTab(self._verification_tab, "Verification Center")

        # Deliverables tab
        self._deliverables_tab = self._build_deliverables_tab()
        self._tabs.addTab(self._deliverables_tab, "Deliverables")

        layout.addWidget(self._tabs)

    def _build_changesets_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Change Sets")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        self._changesets_table = DataTable(
            columns=["ID", "Workspace", "Status", "Files", "Conflict", "Created"],
            row_height=36,
        )
        layout.addWidget(self._changesets_table)

        return widget

    def _build_verification_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Verification Center")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        # Evidence references grid
        self._evidence_grid = QFrame()
        self._evidence_grid.setObjectName("evidence_grid")
        self._evidence_grid.setStyleSheet(
            f"""
            QFrame#evidence_grid {{
                background-color: #1E2A47;
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 8px;
            }}
            """
        )
        ev_layout = QVBoxLayout(self._evidence_grid)
        ev_layout.setContentsMargins(16, 14, 16, 14)
        ev_layout.setSpacing(SPACE_MD_PX)

        ev_title = QLabel("Verification Evidence")
        ev_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        ev_layout.addWidget(ev_title)

        self._evidence_table = DataTable(
            columns=["Evidence ID", "Tool", "Status", "Revision", "Linked"],
            row_height=36,
        )
        ev_layout.addWidget(self._evidence_table)

        layout.addWidget(self._evidence_grid)

        return widget

    def _build_deliverables_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Deliverables")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        self._deliverables_table = DataTable(
            columns=["ID", "Type", "Created", "Integrated", "Verified", "Accepted"],
            row_height=36,
        )
        layout.addWidget(self._deliverables_table)

        return widget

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

        # Change sets
        try:
            change_sets = self.ewis.list_change_sets()
            if isinstance(change_sets, list):
                rows = []
                for cs in change_sets:
                    rows.append([
                        str(cs.get("change_set_id", ""))[:8] + "...",
                        str(cs.get("workspace_id", "unknown")),
                        str(cs.get("status", "unknown")),
                        str(len(cs.get("files", []))),
                        str(cs.get("conflict_status", "none")),
                        str(cs.get("created_at", ""))[:16],
                    ])
                self._changesets_table.set_rows(rows)
        except Exception:
            pass

        # Verification evidence
        try:
            evidence = self.cefs.list_evidence()
            if isinstance(evidence, list):
                rows = []
                for ev in evidence:
                    rows.append([
                        str(ev.get("evidence_id", ""))[:8] + "...",
                        str(ev.get("tool_name", "unknown")),
                        str(ev.get("normalized_result", "unknown")),
                        str(ev.get("relevant_output", ""))[:40],
                        "Yes" if ev.get("is_real_execution") else "No",
                    ])
                self._evidence_table.set_rows(rows)
        except Exception:
            pass

        # Deliverables
        try:
            artifacts = self.backend_client.list_artifacts()
            if isinstance(artifacts, list):
                rows = []
                for a in artifacts:
                    rows.append([
                        str(a.get("artifact_id", ""))[:8] + "...",
                        str(a.get("artifact_type", "unknown")),
                        str(a.get("created_at", ""))[:16],
                        "Yes" if a.get("integrated") else "No",
                        "Yes" if a.get("verified") else "No",
                        "Yes" if a.get("accepted") else "No",
                    ])
                self._deliverables_table.set_rows(rows)
        except Exception:
            pass
