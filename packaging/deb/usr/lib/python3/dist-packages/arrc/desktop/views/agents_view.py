"""Agents view - agent management and inspection interface.

Displays real agent information from the AgentRegistry and supports
controlled lifecycle operations (spawn, stop) through existing
backend interfaces.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Real backend data integration
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.status_badge import StatusBadge
from arrc.desktop.widgets.confirm_dialog import ConfirmDialog
from arrc.desktop.widgets.empty_state import EmptyState


class SpawnAgentDialog(QDialog):
    """Dialog for spawning a new agent through the backend."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Spawn Agent")
        self.setModal(True)
        self.setMinimumWidth(420)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Spawn New Agent")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        form = QGridLayout()
        form.setSpacing(SPACE_MD_PX)

        # Agent ID
        form.addWidget(QLabel("Agent ID:"), 0, 0)
        self.agent_id_input = QLineEdit()
        self.agent_id_input.setPlaceholderText("e.g. agent-builder-001")
        self.agent_id_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.agent_id_input, 0, 1)

        # Role
        form.addWidget(QLabel("Role:"), 1, 0)
        self.role_combo = QComboBox()
        self.role_combo.addItems([
            "backend_builder",
            "frontend_builder",
            "qa_reviewer",
            "researcher",
            "planner",
            "specialized_builder",
            "auditor",
            "innovation_analyst",
        ])
        self.role_combo.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.role_combo, 1, 1)

        # Model
        form.addWidget(QLabel("Model:"), 2, 0)
        self.model_input = QLineEdit()
        self.model_input.setPlaceholderText("e.g. nim/nemotron")
        self.model_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.model_input, 2, 1)

        layout.addLayout(form)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        ok_btn = button_box.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Spawn")
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        cancel_btn = button_box.button(QDialogButtonBox.StandardButton.Cancel)
        cancel_btn.setText("Cancel")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX};"
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def get_values(self) -> dict[str, str]:
        """Return the form values."""
        return {
            "agent_id": self.agent_id_input.text().strip(),
            "role": self.role_combo.currentText(),
            "model": self.model_input.text().strip(),
        }


class AgentsView(QWidget):
    """Agents view - agent management and inspection.

    Displays real agent information from the AgentRegistry and supports
    controlled lifecycle operations (spawn, stop) through existing
    backend interfaces.
    """

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._agents: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("Agents")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        header.addWidget(title)

        self.spawn_btn = QPushButton("Spawn Agent")
        self.spawn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.spawn_btn.clicked.connect(self._on_spawn)
        self.spawn_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        header.addWidget(self.spawn_btn)
        layout.addLayout(header)

        # Compact metric strip
        metrics_row = QHBoxLayout()
        self.metric_total = self._metric_item("Total Agents", "0", ACCENT_PRIMARY)
        self.metric_active = self._metric_item("Active", "0", ACCENT_SUCCESS)
        self.metric_running = self._metric_item("Running", "0", ACCENT_INFO)
        self.metric_failed = self._metric_item("Failed", "0", ACCENT_ERROR)
        metrics_row.addWidget(self.metric_total)
        metrics_row.addWidget(self.metric_active)
        metrics_row.addWidget(self.metric_running)
        metrics_row.addWidget(self.metric_failed)
        metrics_row.addStretch()
        layout.addLayout(metrics_row)

        # Agent table (single card)
        section = QFrame()
        section.setObjectName("agents_section")
        section.setStyleSheet(
            f"""
            QFrame#agents_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(16, 14, 16, 14)
        section_layout.setSpacing(SPACE_MD_PX)

        self.agent_table = DataTable(
            columns=["Agent ID", "Role", "Status", "Model", "Current Task", "Created"],
            row_height=36,
        )
        self.agent_table.cellDoubleClicked.connect(self._on_agent_double_clicked)
        section_layout.addWidget(self.agent_table)

        self.agent_table_empty = EmptyState(
            "No agents registered",
            "No agents are currently registered with the backend. "
            "Use 'Spawn Agent' to create a new agent.",
        )
        self.agent_table_empty.hide()
        section_layout.addWidget(self.agent_table_empty)

        layout.addWidget(section)

        # Action bar (compact)
        actions = QHBoxLayout()
        actions.addStretch()
        self.stop_btn = QPushButton("Stop Selected Agent")
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop_selected)
        self.stop_btn.setStyleSheet(
            f"background-color: {ACCENT_ERROR}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        actions.addWidget(self.stop_btn)
        layout.addLayout(actions)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

    def _metric_item(self, label: str, value: str, color: str) -> QWidget:
        """Create a compact metric item."""
        widget = QWidget()
        widget_layout = QVBoxLayout(widget)
        widget_layout.setContentsMargins(0, 0, 0, 0)
        widget_layout.setSpacing(SPACE_XS_PX)

        lab = QLabel(label)
        lab.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_XS}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        widget_layout.addWidget(lab)

        val = QLabel(value)
        val.setStyleSheet(f"color: {color}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};")
        val.setObjectName("metric_value")
        widget_layout.addWidget(val)

        widget._value_label = val  # type: ignore[attr-defined]
        return widget

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.agents_loaded.connect(self.on_agents_loaded)
        self.signals.agents_error.connect(self.on_agents_error)
        self.signals.agent_spawned.connect(self.on_agent_spawned)
        self.signals.agent_spawn_error.connect(self.on_agent_spawn_error)
        self.signals.agent_stopped.connect(self.on_agent_stopped)
        self.signals.agent_stop_error.connect(self.on_agent_stop_error)

    @Slot(list)
    def on_agents_loaded(self, agents: list[dict[str, Any]]) -> None:
        """Handle agent list from backend."""
        self._agents = agents
        self.error_label.hide()
        self._populate_table(agents)

        total = len(agents)
        active = len([a for a in agents if a.get("status") in ("idle", "running")])
        running = len([a for a in agents if a.get("status") == "running"])
        failed = len([a for a in agents if a.get("status") == "failed"])

        self.metric_total._value_label.setText(str(total))  # type: ignore[attr-defined]
        self.metric_active._value_label.setText(str(active))  # type: ignore[attr-defined]
        self.metric_running._value_label.setText(str(running))  # type: ignore[attr-defined]
        self.metric_failed._value_label.setText(str(failed))  # type: ignore[attr-defined]

    @Slot(str)
    def on_agents_error(self, error: str) -> None:
        """Handle agent load error."""
        self.error_label.setText(f"Failed to load agents: {error}")
        self.error_label.show()
        self.agent_table.hide()
        self.agent_table_empty.show()

    @Slot(dict)
    def on_agent_spawned(self, agent: dict[str, Any]) -> None:
        """Handle successful agent spawn."""
        self.spawn_btn.setEnabled(True)
        self._agents.append(agent)
        self._populate_table(self._agents)

    @Slot(str)
    def on_agent_spawn_error(self, error: str) -> None:
        """Handle agent spawn error."""
        self.spawn_btn.setEnabled(True)
        QMessageBox.warning(self, "Spawn Failed", error)

    @Slot(str)
    def on_agent_stopped(self, agent_id: str) -> None:
        """Handle successful agent stop."""
        self.stop_btn.setEnabled(False)
        self._agents = [a for a in self._agents if a.get("agent_id") != agent_id]
        self._populate_table(self._agents)

    @Slot(str)
    def on_agent_stop_error(self, error: str) -> None:
        """Handle agent stop error."""
        self.stop_btn.setEnabled(True)
        QMessageBox.warning(self, "Stop Failed", error)

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------

    def _populate_table(self, agents: list[dict[str, Any]]) -> None:
        """Populate the agent table."""
        rows = []
        for agent in agents:
            status = agent.get("status", "unknown")
            rows.append([
                str(agent.get("agent_id", "unknown"))[:8] + "...",
                str(agent.get("role", "unknown")).replace("_", " ").title(),
                status,
                str(agent.get("model", "unknown")),
                str(agent.get("task_id") or "-"),
                str(agent.get("created_at", ""))[:16],
            ])
        self.agent_table.set_rows(rows)

        count = len(agents)
        self.agent_table_empty.setVisible(count == 0)
        self.agent_table.setVisible(count > 0)
        self.stop_btn.setEnabled(False)

    def _update_stop_button(self) -> None:
        """Update stop button state based on selection."""
        selected = self.agent_table.selected_row_data()
        self.stop_btn.setEnabled(selected is not None)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_spawn(self) -> None:
        """Handle spawn button click."""
        if not self.backend_client:
            QMessageBox.warning(self, "Not Connected", "Backend is not connected.")
            return

        dialog = SpawnAgentDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        values = dialog.get_values()
        if not values["agent_id"]:
            QMessageBox.warning(self, "Validation Error", "Agent ID is required.")
            return
        if not values["model"]:
            QMessageBox.warning(self, "Validation Error", "Model is required.")
            return

        self.spawn_btn.setEnabled(False)
        self.backend_client.spawn_agent(
            agent_id=values["agent_id"],
            role=values["role"],
            model=values["model"],
        )

    def _on_stop_selected(self) -> None:
        """Handle stop button click."""
        selected = self.agent_table.selected_row_data()
        if not selected:
            return

        agent_id = selected[0]
        agent_status = selected[2]

        if agent_status.lower() in ("stopped", "failed", "completed"):
            QMessageBox.information(
                self, "Cannot Stop",
                f"Agent {agent_id} is already {agent_status}."
            )
            return

        dialog = ConfirmDialog(
            title="Stop Agent",
            message=f"Are you sure you want to stop agent '{agent_id}'?",
            detail="This will mark the agent as stopped and clear its current task assignment.",
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        self.stop_btn.setEnabled(False)
        self.backend_client.stop_agent(agent_id)

    def _on_agent_double_clicked(self, row: int, column: int) -> None:
        """Handle agent row double-click - show detail."""
        selected = self.agent_table.selected_row_data()
        if selected and self.backend_client:
            agent_id = selected[0]
            self.backend_client.get_agent_detail(agent_id)
