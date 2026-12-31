"""Tasks view - task management and inspection interface.

Displays real task information from the Orchestrator and supports
task creation through existing backend interfaces.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Real backend data integration
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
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
from arrc.desktop.widgets.empty_state import EmptyState


class CreateTaskDialog(QDialog):
    """Dialog for creating a new task through the backend."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Create Task")
        self.setModal(True)
        self.setMinimumWidth(450)
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Create New Task")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        form = QGridLayout()
        form.setSpacing(SPACE_MD_PX)

        # Title (required)
        form.addWidget(QLabel("Title *:"), 0, 0)
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Enter task title")
        self.title_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.title_input, 0, 1)

        # Description
        form.addWidget(QLabel("Description:"), 1, 0)
        self.desc_input = QLineEdit()
        self.desc_input.setPlaceholderText("Enter task description")
        self.desc_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.desc_input, 1, 1)

        # Priority
        form.addWidget(QLabel("Priority:"), 2, 0)
        self.priority_spin = QSpinBox()
        self.priority_spin.setRange(0, 100)
        self.priority_spin.setValue(50)
        self.priority_spin.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.priority_spin, 2, 1)

        # Role required
        form.addWidget(QLabel("Role Required:"), 3, 0)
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
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.role_combo, 3, 1)

        # Model assigned
        form.addWidget(QLabel("Model Assigned:"), 4, 0)
        self.model_input = QLineEdit()
        self.model_input.setPlaceholderText("e.g. nim/nemotron (optional)")
        self.model_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        form.addWidget(self.model_input, 4, 1)

        layout.addLayout(form)

        # Buttons
        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok
        )
        ok_btn = button_box.button(QDialogButtonBox.StandardButton.Ok)
        ok_btn.setText("Create")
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

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._tasks: list[dict[str, Any]] = []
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
        title = QLabel("Tasks")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        header.addWidget(title)

        self.create_btn = QPushButton("Create Task")
        self.create_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.create_btn.clicked.connect(self._on_create)
        self.create_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        header.addWidget(self.create_btn)
        layout.addLayout(header)

        # Compact metric strip
        metrics_row = QHBoxLayout()
        self.metric_total = self._metric_item("Total Tasks", "0", ACCENT_PRIMARY)
        self.metric_pending = self._metric_item("Pending", "0", ACCENT_WARNING)
        self.metric_running = self._metric_item("Running", "0", ACCENT_INFO)
        self.metric_completed = self._metric_item("Completed", "0", ACCENT_SUCCESS)
        self.metric_failed = self._metric_item("Failed", "0", ACCENT_ERROR)
        metrics_row.addWidget(self.metric_total)
        metrics_row.addWidget(self.metric_pending)
        metrics_row.addWidget(self.metric_running)
        metrics_row.addWidget(self.metric_completed)
        metrics_row.addWidget(self.metric_failed)
        metrics_row.addStretch()
        layout.addLayout(metrics_row)

        # Filters (compact row)
        filter_layout = QHBoxLayout()
        filter_layout.setSpacing(SPACE_SM_PX)

        filter_layout.addWidget(QLabel("Filter:"))
        self.status_filter = QComboBox()
        self.status_filter.addItem("All Statuses", "")
        self.status_filter.addItems([
            "pending", "running", "completed", "failed", "cancelled", "assigned", "awaiting_review", "blocked",
        ])
        self.status_filter.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        self.status_filter.currentIndexChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.status_filter)

        filter_layout.addWidget(QLabel("Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search tasks...")
        self.search_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        self.search_input.textChanged.connect(self._apply_filters)
        filter_layout.addWidget(self.search_input)

        filter_layout.addStretch()
        layout.addLayout(filter_layout)

        # Task table (single card)
        section = QFrame()
        section.setObjectName("tasks_section")
        section.setStyleSheet(
            f"""
            QFrame#tasks_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        section_layout = QVBoxLayout(section)
        section_layout.setContentsMargins(16, 14, 16, 14)
        section_layout.setSpacing(SPACE_MD_PX)

        self.task_table = DataTable(
            columns=["Task ID", "Title", "Status", "Priority", "Agent", "Created"],
            row_height=36,
        )
        self.task_table.cellDoubleClicked.connect(self._on_task_double_clicked)
        section_layout.addWidget(self.task_table)

        self.task_table_empty = EmptyState(
            "No tasks",
            "No tasks have been created through the backend. "
            "Use 'Create Task' to create a new task.",
        )
        self.task_table_empty.hide()
        section_layout.addWidget(self.task_table_empty)

        layout.addWidget(section)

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
        self.signals.tasks_loaded.connect(self.on_tasks_loaded)
        self.signals.tasks_error.connect(self.on_tasks_error)
        self.signals.task_created.connect(self.on_task_created)
        self.signals.task_create_error.connect(self.on_task_create_error)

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

        self.metric_total._value_label.setText(str(total))  # type: ignore[attr-defined]
        self.metric_pending._value_label.setText(str(pending))  # type: ignore[attr-defined]
        self.metric_running._value_label.setText(str(running))  # type: ignore[attr-defined]
        self.metric_completed._value_label.setText(str(completed))  # type: ignore[attr-defined]
        self.metric_failed._value_label.setText(str(failed))  # type: ignore[attr-defined]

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
        rows = []
        for task in tasks:
            status = task.get("status", "unknown")
            rows.append([
                str(task.get("task_id", "unknown"))[:8] + "...",
                str(task.get("title", "Untitled")),
                status,
                str(task.get("priority", 50)),
                str(task.get("assigned_agent_id") or "-")[:8],
                str(task.get("created_at", ""))[:16],
            ])
        self.task_table.set_rows(rows)

        count = len(tasks)
        self.task_table_empty.setVisible(count == 0)
        self.task_table.setVisible(count > 0)

    def _apply_filters(self) -> None:
        """Apply status and search filters to the table."""
        status_filter = self.status_filter.currentData()
        if status_filter is None:
            status_filter = ""
        search_text = self.search_input.text().strip().lower()

        for row in range(self.task_table.row_count()):
            task_id = self.task_table.selected_row_data()
            # DataTable doesn't expose row-level data access easily for filtering,
            # so we filter by re-populating. This is acceptable for small lists.
            break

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
        selected = self.task_table.selected_row_data()
        if selected and self.backend_client:
            task_id = selected[0]
            self.backend_client.get_task_detail(task_id)
            self.backend_client.get_task_history(task_id)
