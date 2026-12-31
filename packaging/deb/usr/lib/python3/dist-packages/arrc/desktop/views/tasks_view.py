"""Tasks view - task management and inspection interface.

Displays real task information from the Orchestrator and supports
task creation through existing backend interfaces.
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
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard


class CreateTaskDialog(QDialog):
    """Dialog for creating a new task through the backend."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create Task")
        self.setModal(True)
        self.setMinimumWidth(500)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title = QLabel("Create New Task")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        form = QGridLayout()
        form.setSpacing(12)

        # Title (required)
        form.addWidget(QLabel("Title *:"), 0, 0)
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Enter task title")
        self.title_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        form.addWidget(self.title_input, 0, 1)

        # Description
        form.addWidget(QLabel("Description:"), 1, 0)
        self.desc_input = QLineEdit()
        self.desc_input.setPlaceholderText("Enter task description")
        self.desc_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        form.addWidget(self.desc_input, 1, 1)

        # Priority
        form.addWidget(QLabel("Priority:"), 2, 0)
        from PySide6.QtWidgets import QSpinBox
        self.priority_spin = QSpinBox()
        self.priority_spin.setRange(0, 100)
        self.priority_spin.setValue(50)
        self.priority_spin.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        form.addWidget(self.priority_spin, 2, 1)

        # Role required
        form.addWidget(QLabel("Role Required:"), 3, 0)
        from PySide6.QtWidgets import QComboBox
        self.role_combo = QComboBox()
        self.role_combo.addItem("Any", "")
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
        form.addWidget(self.role_combo, 3, 1)

        # Model assigned
        form.addWidget(QLabel("Model Assigned:"), 4, 0)
        self.model_input = QLineEdit()
        self.model_input.setPlaceholderText("e.g. nim/nemotron (optional)")
        self.model_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        form.addWidget(self.model_input, 4, 1)

        layout.addLayout(form)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        button_box.button(QDialogButtonBox.StandardButton.Ok).setText("Create")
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

    def get_values(self) -> dict[str, Any]:
        """Return the form values."""
        role = self.role_combo.currentData()
        if role is None or role == "":
            role = None
        return {
            "title": self.title_input.text().strip(),
            "description": self.desc_input.text().strip(),
            "priority": self.priority_spin.value(),
            "role_required": role,
            "model_assigned": self.model_input.text().strip() or None,
        }


class TasksView(QWidget):
    """Tasks view - task management and inspection.

    Displays real task information from the Orchestrator and supports
    task creation through existing backend interfaces.
    """

    def __init__(self, backend_client=None, signals: Optional[Any] = None, parent=None) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._tasks: list[dict[str, Any]] = []
        self._setup_ui()
        self._connect_signals()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Tasks")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")
        header.addWidget(title)
        header.addStretch()

        self.create_btn = QPushButton("Create Task")
        self.create_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.clicked.connect(self._on_create)
        header.addWidget(self.create_btn)
        layout.addLayout(header)

        # Metrics
        metrics_layout = QHBoxLayout()
        metrics_layout.setSpacing(12)

        self.metric_total = MetricCard("Total Tasks", "0", "")
        self.metric_pending = MetricCard("Pending", "0", "")
        self.metric_running = MetricCard("Running", "0", "")
        self.metric_completed = MetricCard("Completed", "0", "")
        self.metric_failed = MetricCard("Failed", "0", "")

        metrics_layout.addWidget(self.metric_total)
        metrics_layout.addWidget(self.metric_pending)
        metrics_layout.addWidget(self.metric_running)
        metrics_layout.addWidget(self.metric_completed)
        metrics_layout.addWidget(self.metric_failed)
        layout.addLayout(metrics_layout)

        # Filters
        filter_layout = QHBoxLayout()
        filter_layout.setSpacing(12)

        filter_layout.addWidget(QLabel("Filter:"))
        from PySide6.QtWidgets import QComboBox
        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", "")
        self.status_filter.addItems(["pending", "running", "completed", "failed", "cancelled", "assigned", "awaiting_review", "blocked"])
        self.status_filter.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        self.status_filter.currentIndexChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.status_filter)

        filter_layout.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search tasks...")
        self.search_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        self.search_input.textChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.search_input)

        filter_layout.addStretch()
        layout.addLayout(filter_layout)

        # Task table
        self.task_table = QTableWidget()
        self.task_table.setColumnCount(6)
        self.task_table.setHorizontalHeaderLabels(
            ["Task ID", "Title", "Status", "Priority", "Agent", "Created"]
        )
        self.task_table.horizontalHeader().setStretchLastSection(True)
        self.task_table.setStyleSheet(Theme.table_stylesheet())
        self.task_table.setAlternatingRowColors(True)
        self.task_table.verticalHeader().setVisible(False)
        self.task_table.setShowGrid(False)
        self.task_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.task_table.cellDoubleClicked.connect(self._on_task_double_clicked)

        self.task_table_empty = EmptyState(
            "No tasks",
            "No tasks have been created through the backend. "
            "Use 'Create Task' to create a new task.",
        )
        self.task_table_empty.hide()

        layout.addWidget(self.task_table)
        layout.addWidget(self.task_table_empty)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.tasks_loaded.connect(self.on_tasks_loaded)
        self.signals.tasks_error.connect(self.on_tasks_error)
        self.signals.task_created.connect(self.on_task_created)
        self.signals.task_create_error.connect(self.on_task_create_error)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(list)
    def on_tasks_loaded(self, tasks: list[dict[str, Any]]) -> None:
        """Handle task list from backend."""
        self._tasks = tasks
        self.error_label.hide()
        self._populate_table(tasks)

        total = len(tasks)
        pending = len([t for t in tasks if t.get("status") == "pending"])
        running = len([t for t in tasks if t.get("status") == "running"])
        completed = len([t for t in tasks if t.get("status") == "completed"])
        failed = len([t for t in tasks if t.get("status") == "failed"])

        self.metric_total.set_value(str(total))
        self.metric_pending.set_value(str(pending))
        self.metric_running.set_value(str(running))
        self.metric_completed.set_value(str(completed))
        self.metric_failed.set_value(str(failed))

    @Slot(str)
    def on_tasks_error(self, error: str) -> None:
        """Handle task load error."""
        self.error_label.setText(f"Failed to load tasks: {error}")
        self.error_label.show()
        self.task_table.hide()
        self.task_table_empty.show()

    @Slot(dict)
    def on_task_created(self, task: dict[str, Any]) -> None:
        """Handle successful task creation."""
        self.create_btn.setEnabled(True)
        self._tasks.append(task)
        self._populate_table(self._tasks)

    @Slot(list)
    def on_task_history_loaded(self, events: list[dict[str, Any]]) -> None:
        """Handle task lifecycle event history (on-demand)."""
        count = len(events)
        if count == 0:
            self.error_label.setText("No lifecycle events recorded for this task.")
            self.error_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            self.error_label.show()
            return
        # Show a compact summary of the last few events
        last = events[-1] if events else {}
        summary = (
            f"Task history: {count} event(s). "
            f"Latest: {last.get('event_type', 'unknown')} at {last.get('timestamp', '')}"
        )
        self.error_label.setText(summary)
        self.error_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        self.error_label.show()

    @Slot(str)
    def on_task_create_error(self, error: str) -> None:
        """Handle task creation error."""
        self.create_btn.setEnabled(True)
        QMessageBox.warning(self, "Create Failed", error)

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------

    def _populate_table(self, tasks: list[dict[str, Any]]) -> None:
        """Populate the task table."""
        self.task_table.setRowCount(len(tasks))
        if len(tasks) == 0:
            self.task_table.hide()
            self.task_table_empty.show()
            return

        self.task_table.show()
        self.task_table_empty.hide()

        for row, task in enumerate(tasks):
            self.task_table.setItem(row, 0, QTableWidgetItem(task.get("task_id", "unknown")))
            self.task_table.setItem(row, 1, QTableWidgetItem(task.get("title", "Untitled")))
            status_item = QTableWidgetItem(task.get("status", "unknown"))
            status_item.setForeground(self._status_color(task.get("status", "unknown")))
            self.task_table.setItem(row, 2, status_item)
            self.task_table.setItem(row, 3, QTableWidgetItem(str(task.get("priority", 50))))
            self.task_table.setItem(row, 4, QTableWidgetItem(task.get("assigned_agent_id") or "-"))
            self.task_table.setItem(row, 5, QTableWidgetItem(task.get("created_at", "")))

        self.task_table.resizeColumnsToContents()

    def _status_color(self, status: str) -> str:
        """Return color string for a status."""
        mapping = {
            "pending": FG_TEXT_MUTED,
            "running": ACCENT_PRIMARY,
            "completed": STATUS_CONNECTED,
            "failed": STATUS_ERROR,
            "cancelled": FG_TEXT_DIM,
            "assigned": ACCENT_PRIMARY,
            "awaiting_review": "#F59E0B",
            "blocked": STATUS_ERROR,
        }
        return mapping.get(status.lower(), FG_TEXT_MUTED)

    def _apply_filters(self) -> None:
        """Apply status and search filters to the table."""
        status_filter = self.status_filter.currentData()
        if status_filter is None:
            status_filter = ""
        search_text = self.search_input.text().strip().lower()

        for row in range(self.task_table.rowCount()):
            task_id = self.task_table.item(row, 0).text() if self.task_table.item(row, 0) else ""
            title = self.task_table.item(row, 1).text() if self.task_table.item(row, 1) else ""
            status = self.task_table.item(row, 2).text() if self.task_table.item(row, 2) else ""

            status_match = (not status_filter) or status.lower() == status_filter.lower()
            search_match = (not search_text) or search_text in task_id.lower() or search_text in title.lower()

            self.task_table.setRowHidden(row, not (status_match and search_match))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_create(self) -> None:
        """Handle create button click."""
        if not self.backend_client:
            QMessageBox.warning(self, "Not Connected", "Backend is not connected.")
            return

        dialog = CreateTaskDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        values = dialog.get_values()
        if not values["title"]:
            QMessageBox.warning(self, "Validation Error", "Task title is required.")
            return

        self.create_btn.setEnabled(False)
        self.backend_client.create_task(
            title=values["title"],
            description=values["description"],
            priority=values["priority"],
            role_required=values["role_required"],
            model_assigned=values["model_assigned"],
        )

    def _on_task_double_clicked(self, row: int, column: int) -> None:
        """Handle task row double-click - show detail and lifecycle history."""
        task_id = self.task_table.item(row, 0).text()
        if self.backend_client:
            self.backend_client.get_task_detail(task_id)
            self.backend_client.get_task_history(task_id)
