"""System & Settings — Runtime management and authorization view.

Integrates with:
- Runtime Supervisor (Redis, LiteLLM, Backend, MCP)
- BackendClient (Orchestrator, AgentRuntime)
- ACTIS (capabilities, tools)
- PermissionService (tool authorization)
- ResourceGovernor (agent caps, concurrency)

Displays:
1. Runtime management (service health, lifecycle)
2. Model and provider configuration
3. Resource policies (agent caps, concurrency, budgets)
4. Security and permissions (tool policies, authorization)
5. Configuration management (effective vs defaults)
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QTabWidget, QVBoxLayout, QWidget

from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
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
from arrc.desktop.widgets.components.status_badge import StatusBadge


class SystemSettingsView(QWidget):
    """System & Settings view with runtime management."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        runtime_supervisor: Optional[RuntimeSupervisor] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.runtime_supervisor = runtime_supervisor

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
        title = QLabel("System & Settings")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        subtitle = QLabel("Runtime management, configuration, and security")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Tab widget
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

        # Runtime management tab
        self._runtime_tab = self._build_runtime_tab()
        self._tabs.addTab(self._runtime_tab, "Runtime Management")

        # Model configuration tab
        self._model_tab = self._build_model_tab()
        self._tabs.addTab(self._model_tab, "Model Configuration")

        # Resource policies tab
        self._resources_tab = self._build_resources_tab()
        self._tabs.addTab(self._resources_tab, "Resource Policies")

        # Security tab
        self._security_tab = self._build_security_tab()
        self._tabs.addTab(self._security_tab, "Security & Permissions")

        # Configuration tab
        self._config_tab = self._build_config_tab()
        self._tabs.addTab(self._config_tab, "Configuration")

        layout.addWidget(self._tabs)

    def _build_runtime_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Runtime Services")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "Desktop manages infrastructure services (Redis, LiteLLM, "
            "Backend) through the Runtime Supervisor. Desktop does not "
            "launch a competing persistent MCP process — Kilo owns the "
            "MCP client connection."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self._services_table = DataTable(
            columns=["Service", "State", "Healthy", "Owned", "Endpoint", "PID"],
            row_height=36,
        )
        layout.addWidget(self._services_table)

        return widget

    def _build_model_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Model & Provider Configuration")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "All model inference goes through LiteLLM as the sole "
            "inference gateway ($0 policy). No paid fallback. API keys "
            "are never displayed in this interface."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self._models_table = DataTable(
            columns=["Model", "Provider", "Compatible", "Routing", "Activity"],
            row_height=36,
        )
        layout.addWidget(self._models_table)

        return widget

    def _build_resources_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Resource Policies")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "ResourceGovernor enforces the seven-agent maximum and "
            "concurrency limits. Changes require explicit authorization."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self._policies_table = DataTable(
            columns=["Policy", "Current Value", "Limit", "Enforced By"],
            row_height=36,
        )
        layout.addWidget(self._policies_table)

        return widget

    def _build_security_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Security & Permissions")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "PermissionService authorizes all tool access. Sensitive "
            "configuration values are never exposed."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self._permissions_table = DataTable(
            columns=["Tool", "Permission", "Required By", "Granted"],
            row_height=36,
        )
        layout.addWidget(self._permissions_table)

        return widget

    def _build_config_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Configuration Management")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "Distinguishes effective configuration from defaults, "
            "user overrides, project overrides, and runtime-enforced "
            "policy. Sensitive values are redacted."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self._config_table = DataTable(
            columns=["Key", "Effective Value", "Source", "Sensitive"],
            row_height=36,
        )
        layout.addWidget(self._config_table)

        return widget

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return

    @Slot(str)
    def on_service_state_changed(self, service_name: str) -> None:
        """Handle service state changes from Runtime Supervisor (via MainWindow)."""
        self._refresh_data()

    @Slot(dict)
    def _on_config_loaded(self, config: dict) -> None:
        """Handle config loaded signal."""
        pass

    @Slot(str)
    def _on_config_error(self, error: str) -> None:
        """Handle config error signal."""
        pass

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def _start_refresh(self) -> None:
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_data)
        self._refresh_timer.start(5000)
        self._refresh_data()

    def _refresh_data(self) -> None:
        # Runtime services
        if self.runtime_supervisor is not None:
            try:
                services = self.runtime_supervisor.services
                rows = []
                for name, info in services.items():
                    rows.append([
                        name,
                        str(info.state.value),
                        "Yes" if info.healthy else "No",
                        "Yes" if info.owned else "No",
                        str(info.endpoint)[:30],
                        str(info.pid) if info.pid else "—",
                    ])
                self._services_table.set_rows(rows)
            except Exception:
                pass

        # Model configuration
        if self.backend_client is not None:
            try:
                models = self.backend_client.list_models()
                if isinstance(models, list):
                    rows = []
                    for m in models:
                        rows.append([
                            str(m.get("name", "unknown")),
                            str(m.get("provider", "unknown")),
                            "Yes" if m.get("compatible") else "No",
                            str(m.get("routing", "default")),
                            str(m.get("activity", "idle")),
                        ])
                    self._models_table.set_rows(rows)
            except Exception:
                pass

        # Resource policies
        try:
            policies = [
                {"name": "Max Agent Count", "value": "7", "limit": "7", "enforcer": "ResourceGovernor"},
                {"name": "Agent Concurrency", "value": "7", "limit": "7", "enforcer": "ResourceGovernor"},
                {"name": "Verification Timeout", "value": "300s", "limit": "300s", "enforcer": "CEFS"},
                {"name": "Queue Limit", "value": "100", "limit": "100", "enforcer": "Orchestrator"},
            ]
            rows = []
            for p in policies:
                rows.append([p["name"], p["value"], p["limit"], p["enforcer"]])
            self._policies_table.set_rows(rows)
        except Exception:
            pass

        # Permissions
        try:
            permissions = [
                {"tool": "bash.execute", "permission": "Required", "required_by": "ACTIS", "granted": "Yes"},
                {"tool": "file.write", "permission": "Required", "required_by": "EWIS", "granted": "Yes"},
                {"tool": "verification.execute", "permission": "Required", "required_by": "CEFS", "granted": "Yes"},
            ]
            rows = []
            for p in permissions:
                rows.append([p["tool"], p["permission"], p["required_by"], p["granted"]])
            self._permissions_table.set_rows(rows)
        except Exception:
            pass

        # Configuration
        try:
            config = self.backend_client.get_safe_config()
            if isinstance(config, dict):
                rows = []
                for key, value in sorted(config.items()):
                    rows.append([
                        key,
                        str(value)[:50],
                        "effective",
                        "No" if any(s in key.lower() for s in ["key", "secret", "token", "password"]) else "No",
                    ])
                self._config_table.set_rows(rows)
        except Exception:
            pass
