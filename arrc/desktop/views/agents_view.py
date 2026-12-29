"""Agents view - agent management and inspection interface.

Displays real agent information from the AgentRegistry and supports
controlled lifecycle operations (spawn, stop) through existing
backend interfaces.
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
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.confirm_dialog import ConfirmDialog
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard


class SpawnAgentDialog(QDialog):
    """Dialog for spawning a new agent through the backend."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Spawn Agent")
        self.setModal(True)
        self.setMinimumWidth(450)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title = QLabel("Spawn New Agent")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        form = QGridLayout()
        form.setSpacing(12)

        # Agent ID
        form.addWidget(QLabel("Agent ID:"), 0, 0)
        self.agent_id_input = QLineEdit()
        self.agent_id_input.setPlaceholderText("e.g. agent-builder-001")
        self.agent_id_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        form.addWidget(self.agent_id_input, 0, 1)

        # Role
        form.addWidget(QLabel("Role:"), 1, 0)
        from PySide6.QtWidgets import QComboBox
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
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        form.addWidget(self.role_combo, 1, 1)

        # Model
        form.addWidget(QLabel("Model:"), 2, 0)
        self.model_input = QLineEdit()
        self.model_input.setPlaceholderText("e.g. nim/nemotron")
        self.model_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        form.addWidget(self.model_input, 2, 1)

        layout.addLayout(form)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        button_box.button(QDialogButtonBox.StandardButton.Ok).setText("Spawn")
        button_box.button(QDialogButtonBox.StandardButton.Ok).setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        button_box.button(QDialogButtonBox.StandardButton.Cancel).setText("Cancel")
        button_box.button(QDialogButtonBox.StandardButton.Cancel).setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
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

    def __init__(self, backend_client=None, signals: Optional[Any] = None, parent=None) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._agents: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Agents")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")
        header.addWidget(title)
        header.addStretch()

        self.spawn_btn = QPushButton("Spawn Agent")
        self.spawn_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self.spawn_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.spawn_btn.clicked.connect(self._on_spawn)
        header.addWidget(self.spawn_btn)
        layout.addLayout(header)

        # Metrics
        metrics_layout = QHBoxLayout()
        metrics_layout.setSpacing(12)

        self.metric_total = MetricCard("Total Agents", "0", "")
        self.metric_active = MetricCard("Active", "0", "")
        self.metric_running = MetricCard("Running", "0", "")
        self.metric_failed = MetricCard("Failed", "0", "")

        metrics_layout.addWidget(self.metric_total)
        metrics_layout.addWidget(self.metric_active)
        metrics_layout.addWidget(self.metric_running)
        metrics_layout.addWidget(self.metric_failed)
        layout.addLayout(metrics_layout)

        # Agent table
        self.agent_table = QTableWidget()
        self.agent_table.setColumnCount(6)
        self.agent_table.setHorizontalHeaderLabels(
            ["Agent ID", "Role", "Status", "Model", "Current Task", "Created"]
        )
        self.agent_table.horizontalHeader().setStretchLastSection(True)
        self.agent_table.setStyleSheet(Theme.table_stylesheet())
        self.agent_table.setAlternatingRowColors(True)
        self.agent_table.verticalHeader().setVisible(False)
        self.agent_table.setShowGrid(False)
        self.agent_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.agent_table.cellDoubleClicked.connect(self._on_agent_double_clicked)

        self.agent_table_empty = EmptyState(
            "No agents registered",
            "No agents are currently registered with the backend. "
            "Use 'Spawn Agent' to create a new agent.",
        )
        self.agent_table_empty.hide()

        layout.addWidget(self.agent_table)
        layout.addWidget(self.agent_table_empty)

        # Action bar (stop selected)
        actions = QHBoxLayout()
        actions.addStretch()
        self.stop_btn = QPushButton("Stop Selected Agent")
        self.stop_btn.setStyleSheet(
            f"background-color: {ACCENT_ERROR}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self.stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._on_stop_selected)
        actions.addWidget(self.stop_btn)
        layout.addLayout(actions)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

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

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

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

        self.metric_total.set_value(str(total))
        self.metric_active.set_value(str(active))
        self.metric_running.set_value(str(running))
        self.metric_failed.set_value(str(failed))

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
        # Refresh will be triggered by the main window timer; update locally too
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
        self.agent_table.setRowCount(len(agents))
        if len(agents) == 0:
            self.agent_table.hide()
            self.agent_table_empty.show()
            self.stop_btn.setEnabled(False)
            return

        self.agent_table.show()
        self.agent_table_empty.hide()

        for row, agent in enumerate(agents):
            self.agent_table.setItem(row, 0, QTableWidgetItem(agent.get("agent_id", "unknown")))
            self.agent_table.setItem(row, 1, QTableWidgetItem(agent.get("role", "unknown")))
            status_item = QTableWidgetItem(agent.get("status", "unknown"))
            status_item.setForeground(self._status_color(agent.get("status", "unknown")))
            self.agent_table.setItem(row, 2, status_item)
            self.agent_table.setItem(row, 3, QTableWidgetItem(agent.get("model", "unknown")))
            self.agent_table.setItem(row, 4, QTableWidgetItem(agent.get("task_id") or "-"))
            self.agent_table.setItem(row, 5, QTableWidgetItem(agent.get("created_at", "")))

        self.agent_table.resizeColumnsToContents()
        self._update_stop_button()

    def _status_color(self, status: str) -> str:
        """Return color string for a status."""
        mapping = {
            "idle": STATUS_CONNECTED,
            "running": ACCENT_PRIMARY,
            "completed": STATUS_CONNECTED,
            "failed": STATUS_ERROR,
            "stopped": FG_TEXT_DIM,
        }
        return mapping.get(status.lower(), FG_TEXT_MUTED)

    def _update_stop_button(self) -> None:
        """Update stop button state based on selection."""
        selected = self.agent_table.selectedItems()
        self.stop_btn.setEnabled(len(selected) > 0)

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
        selected = self.agent_table.selectedItems()
        if not selected:
            return

        row = selected[0].row()
        agent_id = self.agent_table.item(row, 0).text()
        agent_status = self.agent_table.item(row, 2).text()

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
        agent_id = self.agent_table.item(row, 0).text()
        if self.backend_client:
            self.backend_client.get_agent_detail(agent_id)
