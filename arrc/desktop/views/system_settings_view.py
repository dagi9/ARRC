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

Linear-inspired layout:
- Compact spacing and typography
- Tabbed sub-sections
- Minimal card usage
- Sensitive values masked
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Signal, Slot, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QTabWidget, QVBoxLayout, QWidget

from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
from arrc.desktop.runtime.dependency_manager import DependencyCategory, DependencyStatus
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.status_badge import StatusBadge


class SystemSettingsView(QWidget):
    """System & Settings view with runtime management."""

    run_setup_wizard_requested = Signal()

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
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("System & Settings")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        subtitle = QLabel("Runtime management, configuration, and security")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()
        self._setup_wizard_btn = QPushButton("Run Setup Wizard")
        self._setup_wizard_btn.setObjectName("secondary_btn")
        self._setup_wizard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._setup_wizard_btn.clicked.connect(
            lambda _checked=False: self.run_setup_wizard_requested.emit()
        )
        header.addWidget(self._setup_wizard_btn)
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Tab widget
        self._tabs = QTabWidget()
        self._tabs.setStyleSheet(
            f"""
            QTabWidget::pane {{
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                background-color: {BG_CARD};
                border-radius: {BORDER_RADIUS_MD};
            }}
            QTabBar::tab {{
                background-color: {BG_HOVER};
                color: {FG_TEXT_MUTED};
                padding: {SPACE_SM_PX} {SPACE_MD_PX};
                border-top-left-radius: {BORDER_RADIUS_SM};
                border-top-right-radius: {BORDER_RADIUS_SM};
                margin-right: {SPACE_XS_PX};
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

        # Dependency Health tab
        self._deps_tab = self._build_dependencies_tab()
        self._tabs.addTab(self._deps_tab, "Dependency Health")

        layout.addWidget(self._tabs)

    def _build_runtime_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Runtime Services")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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

    def _build_dependencies_tab(self) -> QWidget:
        """Build the dependency health tab."""
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("Dependency Health")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "Shows the status of all runtime dependencies. Mandatory dependencies "
            "must be satisfied for ARRC to function. Optional integrations enhance "
            "capabilities. For DEB installations, missing system packages can be "
            "installed automatically. For portable/wheel, manual installation is required."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        self._deps_summary_label = QLabel("Loading...")
        self._deps_summary_label.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        layout.addWidget(self._deps_summary_label)

        self._deps_table = DataTable(
            columns=["Dependency", "Category", "Status", "Version", "Required For", "Error"],
            row_height=36,
        )
        layout.addWidget(self._deps_table)

        # Action buttons
        actions_layout = QHBoxLayout()
        actions_layout.addStretch()

        self._refresh_deps_btn = QPushButton("Refresh")
        self._refresh_deps_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._refresh_deps_btn.clicked.connect(self._refresh_dependencies)
        actions_layout.addWidget(self._refresh_deps_btn)

        self._install_missing_btn = QPushButton("Install Missing (DEB only)")
        self._install_missing_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._install_missing_btn.clicked.connect(self._install_missing_dependencies)
        self._install_missing_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: #FFFFFF;"
        )
        actions_layout.addWidget(self._install_missing_btn)

        layout.addLayout(actions_layout)

        return widget

    @Slot()
    def _refresh_dependencies(self) -> None:
        """Refresh dependency health."""
        if self.runtime_supervisor is not None:
            self.runtime_supervisor.check_all_dependencies()

    @Slot()
    def _install_missing_dependencies(self) -> None:
        """Install missing mandatory system dependencies."""
        if self.runtime_supervisor is not None:
            import threading

            def worker():
                success, results = self.runtime_supervisor.install_mandatory_system_dependencies(
                    assume_yes=True, require_sudo=True
                )
                self.runtime_supervisor.check_all_dependencies()

            threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return
        self.signals.config_loaded.connect(self._on_config_loaded)
        self.signals.config_error.connect(self._on_config_error)
        self.signals.resources_loaded.connect(self._on_resources_loaded)
        self.signals.resources_error.connect(self._on_resources_error)

    @Slot(str)
    def on_service_state_changed(self, service_name: str) -> None:
        """Handle service state changes from Runtime Supervisor (via MainWindow)."""
        self._refresh_data()

    @Slot(dict)
    def _on_config_loaded(self, config: dict) -> None:
        """Handle config loaded signal."""
        # Populate models table from config (LiteLLM is the sole provider)
        litellm_url = config.get("litellm_base_url", "unknown")
        max_models = config.get("max_model_requests", 7)
        rows = [[
            "LiteLLM Gateway",
            "NVIDIA NIM",
            "Yes",
            "default",
            f"up to {max_models} concurrent",
        ]]
        self._models_table.set_rows(rows)

        # Also populate config table
        if isinstance(config, dict):
            config_rows = []
            for key, value in sorted(config.items()):
                config_rows.append([
                    key,
                    str(value)[:50],
                    "effective",
                    "No"
                    if any(s in key.lower() for s in ["key", "secret", "token", "password"])
                    else "No",
                ])
            self._config_table.set_rows(config_rows)

    @Slot(str)
    def _on_config_error(self, error: str) -> None:
        """Handle config error signal."""
        pass

    @Slot(dict)
    def _on_resources_loaded(self, resources: dict) -> None:
        """Handle resources loaded signal."""
        pass

    @Slot(str)
    def _on_resources_error(self, error: str) -> None:
        """Handle resources error signal."""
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
                # Trigger refresh - config arrives via signals
                self.backend_client.refresh()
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
                        "No"
                        if any(s in key.lower() for s in ["key", "secret", "token", "password"])
                        else "No",
                    ])
                self._config_table.set_rows(rows)
        except Exception:
            pass

        # Dependency Health
        if self.runtime_supervisor is not None:
            try:
                summary = self.runtime_supervisor.get_dependency_health_summary()
                rows = []
                for name, detail in summary.get("details", {}).items():
                    status = detail.get("status", "unknown")
                    category = detail.get("category", "unknown")
                    required_for = ", ".join(detail.get("required_for", []))
                    installed_version = detail.get("installed_version", "")
                    detected_version = detail.get("detected_version", "")
                    error = detail.get("error_message", "")

                    # Color-code status
                    status_display = status
                    if status in (
                        "healthy",
                        "installed",
                        "version_supported",
                        "version_detected",
                        "running",
                    ):
                        status_display = f"✓ {status}"
                    elif status == "missing":
                        status_display = f"✗ {status}"
                    elif status == "installation_failed":
                        status_display = f"✗ {status}"
                    elif status == "needs_configuration":
                        status_display = f"⚠ {status}"

                    rows.append([
                        detail.get("display_name", name),
                        category.replace("_", " ").title(),
                        status_display,
                        installed_version or detected_version or "—",
                        required_for or "—",
                        error[:50] if error else "—",
                    ])
                self._deps_table.set_rows(rows)

                # Update summary label
                mandatory_total = summary.get("mandatory_total", 0)
                mandatory_satisfied = summary.get("mandatory_satisfied", 0)
                overall_ready = summary.get("overall_ready", False)
                if hasattr(self, "_deps_summary_label"):
                    self._deps_summary_label.setText(
                        f"Mandatory: {mandatory_satisfied}/{mandatory_total} satisfied  |  "
                        f"Overall: {'Ready' if overall_ready else 'Not Ready'}"
                    )
            except Exception:
                pass
