"""Workflows — Execution Visibility view.

Integrates with NG3 AWE (Agent Workflow Engine) to display workflow
graphs, node status, dependencies, and authorized controls.

Desktop does not implement a second workflow engine — all controls
route through the Orchestrator via AWEAdapter.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.adapters.awe_adapter import AWEAdapter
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


class WorkflowsView(QWidget):
    """Workflow inspection and management view."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.awe = AWEAdapter()

        self._selected_workflow_id: Optional[str] = None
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
        title = QLabel("Workflows")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        subtitle = QLabel("Workflow execution visibility — integrates with AWE")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Workflows list
        workflows_card = QFrame()
        workflows_card.setObjectName("workflows_card")
        workflows_card.setStyleSheet(
            f"""
            QFrame#workflows_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        wf_layout = QVBoxLayout(workflows_card)
        wf_layout.setContentsMargins(16, 14, 16, 14)
        wf_layout.setSpacing(SPACE_MD_PX)

        wf_title = QLabel("Workflows")
        wf_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        wf_layout.addWidget(wf_title)

        self._workflows_table = DataTable(
            columns=["ID", "Objective", "Type", "Status", "Nodes", "Created"],
            row_height=40,
        )
        self._workflows_table.selected_row_data = self._on_workflow_selected  # type: ignore[assignment]
        wf_layout.addWidget(self._workflows_table)

        # Workflow controls
        controls = QHBoxLayout()
        self._pause_btn = QPushButton("Pause")
        self._pause_btn.setEnabled(False)
        self._pause_btn.clicked.connect(self._on_pause)
        self._resume_btn = QPushButton("Resume")
        self._resume_btn.setEnabled(False)
        self._resume_btn.clicked.connect(self._on_resume)
        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setEnabled(False)
        self._cancel_btn.clicked.connect(self._on_cancel)
        controls.addWidget(self._pause_btn)
        controls.addWidget(self._resume_btn)
        controls.addWidget(self._cancel_btn)
        controls.addStretch()
        wf_layout.addLayout(controls)

        layout.addWidget(workflows_card)

        # Workflow detail (right side - expanded below list)
        detail_card = QFrame()
        detail_card.setObjectName("workflow_detail")
        detail_card.setStyleSheet(
            f"""
            QFrame#workflow_detail {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 12px;
            }}
            """
        )
        detail_layout = QVBoxLayout(detail_card)
        detail_layout.setContentsMargins(16, 14, 16, 14)
        detail_layout.setSpacing(SPACE_MD_PX)

        detail_title = QLabel("Workflow Details")
        detail_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        detail_layout.addWidget(detail_title)

        self._detail_content = QVBoxLayout()
        self._detail_content.setSpacing(SPACE_MD_PX)
        detail_layout.addLayout(self._detail_content)
        detail_layout.addStretch()

        self._detail_empty = QLabel("Select a workflow to inspect its details.")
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
            workflows = self.awe.list_workflows()
            if isinstance(workflows, list):
                rows = []
                for wf in workflows:
                    rows.append([
                        str(wf.get("workflow_id", ""))[:8] + "...",
                        str(wf.get("objective_id", ""))[:8] + "...",
                        str(wf.get("workflow_type", "unknown")),
                        str(wf.get("status", "unknown")),
                        str(wf.get("node_count", 0)),
                        str(wf.get("created_at", ""))[:16],
                    ])
                self._workflows_table.set_rows(rows)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Workflow selection
    # ------------------------------------------------------------------

    def _on_workflow_selected(self, row_data: Optional[list[str]]) -> None:
        if row_data is None:
            return

        # Find the full workflow by ID prefix
        workflow_id_prefix = row_data[0]
        workflows = self.awe.list_workflows()
        for wf in workflows:
            wid = str(wf.get("workflow_id", ""))
            if wid.startswith(workflow_id_prefix):
                self._selected_workflow_id = wid
                self._show_workflow_detail(wf)
                break

    def _show_workflow_detail(self, workflow: dict) -> None:
        # Clear existing detail
        while self._detail_content.count():
            child = self._detail_content.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        self._detail_empty.hide()

        wid = workflow.get("workflow_id", "unknown")
        wf_type = workflow.get("workflow_type", "unknown")
        status = workflow.get("status", "unknown")
        obj_id = workflow.get("objective_id", "unknown")

        # Workflow ID
        id_row = QHBoxLayout()
        id_row.addWidget(QLabel("Workflow ID:"))
        id_val = QLabel(wid)
        id_val.setStyleSheet(f"color: {FG_TEXT}; font-family: monospace; font-size: {FONT_SIZE_SM};")
        id_val.setTextInteractionFlags(
            id_val.textInteractionFlags() | 0x00000001  # TextSelectableByMouse
        )
        id_row.addWidget(id_val)
        id_row.addStretch()
        self._detail_content.addLayout(id_row)

        # Type and status
        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Type:"))
        type_val = QLabel(wf_type)
        type_val.setStyleSheet(f"color: {ACCENT_PRIMARY}; font-size: {FONT_SIZE_SM};")
        type_row.addWidget(type_val)
        type_row.addSpacing(SPACE_LG_PX)
        type_row.addWidget(QLabel("Status:"))
        status_badge = StatusBadge(status)
        type_row.addWidget(status_badge)
        type_row.addStretch()
        self._detail_content.addLayout(type_row)

        # Objective
        obj_row = QHBoxLayout()
        obj_row.addWidget(QLabel("Objective:"))
        obj_val = QLabel(obj_id)
        obj_val.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-family: monospace;")
        obj_row.addWidget(obj_val)
        obj_row.addStretch()
        self._detail_content.addLayout(obj_row)

        # Nodes
        nodes = self.awe.get_workflow_nodes(wid)
        nodes_title = QLabel(f"Nodes ({len(nodes)})")
        nodes_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        self._detail_content.addWidget(nodes_title)

        nodes_table = DataTable(
            columns=["Node ID", "Name", "Status", "Agent", "Dependencies"],
            row_height=32,
        )
        node_rows = []
        for node in nodes:
            node_rows.append([
                str(node.get("node_id", ""))[:8] + "...",
                str(node.get("node_name", "unknown")),
                str(node.get("status", "unknown")),
                str(node.get("assigned_agent_id", "unassigned")),
                str(node.get("dependencies", "")),
            ])
        nodes_table.set_rows(node_rows)
        self._detail_content.addWidget(nodes_table)

        # Controls enabled state
        has_selection = self._selected_workflow_id is not None
        self._pause_btn.setEnabled(has_selection)
        self._resume_btn.setEnabled(has_selection)
        self._cancel_btn.setEnabled(has_selection)

    # ------------------------------------------------------------------
    # Authorized controls (route through Orchestrator)
    # ------------------------------------------------------------------

    def _on_pause(self) -> None:
        if not self._selected_workflow_id:
            return
        result = self.awe.pause_workflow(self._selected_workflow_id)
        self._show_control_result("Pause", result)

    def _on_resume(self) -> None:
        if not self._selected_workflow_id:
            return
        result = self.awe.resume_workflow(self._selected_workflow_id)
        self._show_control_result("Resume", result)

    def _on_cancel(self) -> None:
        if not self._selected_workflow_id:
            return
        result = self.awe.cancel_workflow(self._selected_workflow_id)
        self._show_control_result("Cancel", result)

    def _show_control_result(self, action: str, result: dict) -> None:
        status = result.get("status", "unknown")
        note = result.get("note", "")
        self._detail_content.addWidget(
            QLabel(f"{action}: {status} — {note}")
        )
