"""Main application window for ARRC Desktop Command Center."""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QTimer, Qt, Slot
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import BG_APP, FG_TEXT_MUTED, FONT_SIZE_BASE, FONT_SIZE_XL2
from arrc.desktop.views.agents_view import AgentsView
from arrc.desktop.views.artifacts_view import ArtifactsView
from arrc.desktop.views.audit_view import AuditView
from arrc.desktop.views.command_center import CommandCenter
from arrc.desktop.views.mcp_integration_view import McpIntegrationView
from arrc.desktop.views.resources_view import ResourcesView
from arrc.desktop.views.settings_view import SettingsView
from arrc.desktop.views.tasks_view import TasksView
from arrc.desktop.widgets.sidebar import Sidebar
from arrc.desktop.widgets.topbar import TopBar


class MainWindow(QMainWindow):
    """Main application window.

    Provides sidebar navigation, top bar with connection status,
    and a stacked widget for view switching.
    """

    VIEW_MAP = {
        "command_center": CommandCenter,
        "agents": AgentsView,
        "tasks": TasksView,
        "resources": ResourcesView,
        "artifacts": ArtifactsView,
        "audit": AuditView,
        "mcp": McpIntegrationView,
        "settings": SettingsView,
    }

    def __init__(
        self,
        backend_client: BackendClient,
        signals: BackendSignals,
        runtime_supervisor: Optional[RuntimeSupervisor] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.runtime_supervisor = runtime_supervisor

        self.setWindowTitle("ARRC Desktop Command Center")
        self.setMinimumSize(1000, 700)
        self.resize(1200, 800)

        self._setup_ui()
        self._connect_signals()

        # Auto-refresh timer
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(5000)  # 5 seconds
        self._refresh_timer.timeout.connect(self._refresh_backend)
        self._refresh_timer.start()

    def _setup_ui(self) -> None:
        central = QWidget()
        central.setStyleSheet(f"QWidget {{ background-color: {BG_APP}; }}")
        self.setCentralWidget(central)

        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Top bar
        self.topbar = TopBar()
        self.topbar.refresh_requested.connect(self._refresh_backend)
        self.topbar.settings_requested.connect(self._on_settings)
        layout.addWidget(self.topbar)

        # Content area: sidebar + stacked views
        content = QWidget()
        content_layout = QHBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        # Sidebar
        self.sidebar = Sidebar()
        self.sidebar.nav_selected.connect(self._switch_view)
        content_layout.addWidget(self.sidebar)

        # Stacked views
        self.stack = QStackedWidget()
        self.stack.setStyleSheet(f"QStackedWidget {{ background-color: {BG_APP}; }}")

        # Create all views
        self._views: dict[str, QWidget] = {}
        for view_id, view_class in self.VIEW_MAP.items():
            if view_class is None:
                # Placeholder view for unimplemented sections
                view = QWidget()
                view.setStyleSheet(f"background-color: {BG_APP};")
                layout_v = QVBoxLayout(view)
                label = QLabel(f"{view_id.replace('_', ' ').title()} coming soon")
                label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
                layout_v.addWidget(label, alignment=Qt.AlignmentFlag.AlignCenter)
            elif view_id == "command_center":
                view = view_class()
            elif view_id in ("agents", "tasks", "resources", "artifacts", "audit", "settings"):
                view = view_class(backend_client=self.backend_client, signals=self.signals)
            elif view_id == "mcp":
                view = view_class(
                    backend_client=self.backend_client,
                    signals=self.signals,
                    runtime_supervisor=self.runtime_supervisor,
                )
            else:
                view = view_class()
            self._views[view_id] = view
            self.stack.addWidget(view)

        content_layout.addWidget(self.stack, stretch=1)
        layout.addWidget(content, stretch=1)

        # Show Command Center by default
        self._switch_view("command_center")

    def _connect_signals(self) -> None:
        """Connect backend signals to UI update slots."""
        self.signals.connection_state_changed.connect(self.topbar.set_connection_status)
        self.signals.connection_state_changed.connect(self._on_connection_state_changed)

        # Command Center signals
        self.signals.overview_loaded.connect(self._views["command_center"].on_overview_loaded)
        self.signals.agents_loaded.connect(self._views["command_center"].on_agents_loaded)
        self.signals.tasks_loaded.connect(self._views["command_center"].on_tasks_loaded)
        self.signals.resources_loaded.connect(self._views["command_center"].on_resources_loaded)
        self.signals.artifacts_loaded.connect(self._views["command_center"].on_artifacts_loaded)

        # Agents view signals
        self.signals.agents_loaded.connect(self._views["agents"].on_agents_loaded)
        self.signals.agents_error.connect(self._views["agents"].on_agents_error)
        self.signals.agent_spawned.connect(self._views["agents"].on_agent_spawned)
        self.signals.agent_spawn_error.connect(self._views["agents"].on_agent_spawn_error)
        self.signals.agent_stopped.connect(self._views["agents"].on_agent_stopped)
        self.signals.agent_stop_error.connect(self._views["agents"].on_agent_stop_error)

        # Tasks view signals
        self.signals.tasks_loaded.connect(self._views["tasks"].on_tasks_loaded)
        self.signals.tasks_error.connect(self._views["tasks"].on_tasks_error)
        self.signals.task_created.connect(self._views["tasks"].on_task_created)
        self.signals.task_create_error.connect(self._views["tasks"].on_task_create_error)

        # Resources view signals
        self.signals.resources_loaded.connect(self._views["resources"].on_resources_loaded)
        self.signals.resources_error.connect(self._views["resources"].on_resources_error)

        # Artifacts view signals
        self.signals.artifacts_loaded.connect(self._views["artifacts"].on_artifacts_loaded)
        self.signals.artifacts_error.connect(self._views["artifacts"].on_artifacts_error)

        # Audit view signals
        self.signals.audit_loaded.connect(self._views["audit"].on_audit_loaded)
        self.signals.audit_error.connect(self._views["audit"].on_audit_error)
        self.signals.system_events_loaded.connect(self._views["audit"].on_system_events_loaded)
        self.signals.system_events_error.connect(self._views["audit"].on_system_events_error)

        # Settings view signals
        self.signals.config_loaded.connect(self._views["settings"].on_config_loaded)
        self.signals.config_error.connect(self._views["settings"].on_config_error)

        # Refresh lifecycle
        self.signals.refresh_started.connect(self._on_refresh_started)
        self.signals.refresh_completed.connect(self._on_refresh_completed)
        self.signals.backend_shutdown.connect(self._on_backend_shutdown)

        # Connect Runtime Supervisor service state changes
        if self.runtime_supervisor:
            self.runtime_supervisor.service_state_changed.connect(
                self._on_service_state_changed
            )
            self.runtime_supervisor.service_healthy.connect(
                self._on_service_healthy
            )
            self.runtime_supervisor.service_unhealthy.connect(
                self._on_service_unhealthy
            )

    # ------------------------------------------------------------------
    # View switching
    # ------------------------------------------------------------------

    def _switch_view(self, view_id: str) -> None:
        """Switch to the requested view."""
        if view_id not in self._views:
            return
        self.stack.setCurrentWidget(self._views[view_id])
        self.topbar.set_title(view_id.replace("_", " ").title())

    # ------------------------------------------------------------------
    # Backend refresh
    # ------------------------------------------------------------------

    def _refresh_backend(self) -> None:
        """Trigger a backend data refresh."""
        if self.backend_client:
            self.backend_client.refresh()

    def _on_refresh_started(self) -> None:
        self.topbar.set_refresh_enabled(False)

    def _on_refresh_completed(self) -> None:
        self.topbar.set_refresh_enabled(True)

    # ------------------------------------------------------------------
    # Connection state handling
    # ------------------------------------------------------------------

    def _on_connection_state_changed(self, status: str) -> None:
        """Update UI based on connection state."""
        if status == "connected":
            self.sidebar.set_enabled("agents", True)
            self.sidebar.set_enabled("tasks", True)
            self.sidebar.set_enabled("resources", True)
            self.sidebar.set_enabled("artifacts", True)
            self.sidebar.set_enabled("audit", True)
            self.sidebar.set_enabled("settings", True)
        else:
            self.sidebar.set_enabled("agents", False)
            self.sidebar.set_enabled("tasks", False)
            self.sidebar.set_enabled("resources", False)
            self.sidebar.set_enabled("artifacts", False)
            self.sidebar.set_enabled("audit", False)
            self.sidebar.set_enabled("settings", False)

    def _on_service_state_changed(self, service_name: str) -> None:
        """Handle service state change from Runtime Supervisor."""
        # Update top bar connection status based on critical services
        if self.runtime_supervisor:
            redis_info = self.runtime_supervisor.service_info("redis")
            litellm_info = self.runtime_supervisor.service_info("litellm")
            backend_info = self.runtime_supervisor.service_info("arrc-backend")

            all_ready = (
                redis_info and redis_info.state.is_active
                and litellm_info and litellm_info.state.is_active
                and backend_info and backend_info.state.is_active
            )

            if all_ready:
                self.topbar.set_connection_status("connected", "All services running")
            elif any(
                info and info.state.is_terminal_failure
                for info in (redis_info, litellm_info, backend_info)
                if info
            ):
                self.topbar.set_connection_status("error", "Service failure")
            else:
                self.topbar.set_connection_status("connecting", "Starting services")

    def _on_service_healthy(self, service_name: str) -> None:
        """Handle service becoming healthy."""
        pass

    def _on_service_unhealthy(self, service_name: str) -> None:
        """Handle service becoming unhealthy."""
        pass

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def _on_settings(self) -> None:
        """Open settings view."""
        self._switch_view("settings")

    def _on_backend_shutdown(self) -> None:
        """Handle backend shutdown."""
        self.topbar.set_connection_status("disconnected", "Backend stopped")
        self._refresh_timer.stop()

    def closeEvent(self, event) -> None:
        """Handle window close event."""
        self._refresh_timer.stop()
        if self.backend_client:
            self.backend_client.shutdown()
        event.accept()


def create_application() -> QApplication:
    """Create the QApplication instance."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    app.setApplicationName("ARRC Desktop Command Center")
    app.setApplicationVersion("0.1.0")
    app.setOrganizationName("ARRC")
    app.setStyleSheet(Theme.application_stylesheet())
    return app
