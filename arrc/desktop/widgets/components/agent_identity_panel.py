"""AgentIdentityPanel — NG6 reusable agent identity card.

Displays agent identity, role, model, status, capabilities, and
configuration snapshot reference. Read-only presentation.
"""

from __future__ import annotations

from typing import Optional

from typing import Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_PRIMARY,
    BADGE_CONNECTED,
    BADGE_FAILED,
    BADGE_IDLE,
    BADGE_RUNNING,
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_MUTED,
    FONT_SIZE_BASE,
    FONT_SIZE_SM,
    FONT_SIZE_XS,
    FONT_WEIGHT_MEDIUM,
    FONT_WEIGHT_SEMIBOLD,
    SPACE_MD_PX,
    SPACE_SM_PX,
    SPACE_XS_PX,
    STATUS_CONNECTED,
    STATUS_ERROR,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.status_badge import StatusBadge


class AgentIdentityPanel(QWidget):
    """A read-only agent identity card.

    Displays:
    - Agent ID and role
    - Model and status badge
    - Configuration snapshot reference
    - Capabilities summary
    - Current task assignment
    """

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._agent_data: dict[str, str] = {}
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("agent_panel")
        self.setStyleSheet(
            f"""
            QFrame#agent_panel {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 8px;
            }}
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        # Header: Agent ID + status
        header = QHBoxLayout()
        header.setSpacing(SPACE_MD_PX)

        self._agent_id = QLabel("unknown")
        self._agent_id.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD}; font-family: monospace;"
        )
        header.addWidget(self._agent_id)

        self._status_badge = StatusBadge("unknown")
        header.addWidget(self._status_badge)
        header.addStretch()

        layout.addLayout(header)

        # Role + Model
        info_row = QHBoxLayout()
        info_row.setSpacing(SPACE_MD_PX)

        self._role = QLabel("unknown")
        self._role.setStyleSheet(
            f"color: {ACCENT_PRIMARY}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        info_row.addWidget(self._role)

        info_row.addSpacing(SPACE_SM_PX)

        self._model = QLabel("unknown")
        self._model.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-family: monospace;"
        )
        info_row.addWidget(self._model)

        info_row.addStretch()
        layout.addLayout(info_row)

        # Details grid
        self._detail_layout = QVBoxLayout()
        self._detail_layout.setSpacing(SPACE_XS_PX)
        layout.addLayout(self._detail_layout)

        layout.addStretch()

    def set_agent(self, agent: dict[str, str]) -> None:
        """Set the agent data to display."""
        self._agent_data = agent

        agent_id = agent.get("agent_id", "unknown")
        role = agent.get("role", "unknown")
        model = agent.get("model", "unknown")
        status = agent.get("status", "unknown")

        self._agent_id.setText(agent_id)
        self._role.setText(role.replace("_", " ").title())
        self._model.setText(model)
        self._status_badge.set_status(status)

        # Rebuild details
        self._build_details(agent)

    def _build_details(self, agent: dict[str, str]) -> None:
        # Clear existing detail rows
        while self._detail_layout.count():
            child = self._detail_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        # Configuration snapshot
        config_snap = agent.get("agent_configuration_snapshot_id") or agent.get("config_snapshot", "")
        if config_snap:
            self._add_detail_row("Configuration", config_snap)

        # Current task
        task_id = agent.get("task_id") or ""
        if task_id:
            self._add_detail_row("Current Task", task_id)

        # Workspace
        workspace = agent.get("workspace_id") or ""
        if workspace:
            self._add_detail_row("Workspace", workspace)

        # Capabilities
        caps = agent.get("capabilities") or ""
        if caps:
            self._add_detail_row("Capabilities", caps)

        # Permissions
        perms = agent.get("permission_boundary") or ""
        if perms:
            self._add_detail_row("Permission Boundary", perms)

        # Created / Updated
        created = agent.get("created_at") or ""
        if created:
            self._add_detail_row("Created", created)

        updated = agent.get("updated_at") or ""
        if updated:
            self._add_detail_row("Updated", updated)

    def _add_detail_row(self, label: str, value: str) -> None:
        row = QHBoxLayout()
        row.setSpacing(SPACE_SM_PX)

        lbl = QLabel(label)
        lbl.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_XS}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        lbl.setFixedWidth(100)
        row.addWidget(lbl)

        val = QLabel(value)
        val.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XS}; font-family: monospace;")
        val.setWordWrap(True)
        val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(val, stretch=1)

        self._detail_layout.addLayout(row)
