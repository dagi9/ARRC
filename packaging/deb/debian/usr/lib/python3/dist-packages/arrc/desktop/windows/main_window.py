"""Main application window for ARRC Desktop NG6 Engineering Command Center.

Provides sidebar navigation with six primary areas (Overview, Workflows,
Engineering Team, Projects, Deliverables & QA, System & Settings) plus
two secondary areas (Execution History, Authorization Center).

All views connect to real backend data through BackendClient and subsystem
adapters. No hardcoded operational data.
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QTimer, Qt, Slot
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from arrc.desktop.adapters.cefs_adapter import CEFSAdapter
from arrc.desktop.adapters.elrs_adapter import ELRSAdapter
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
from arrc.desktop.styles.design_tokens import BG_APP  # noqa: F401
from arrc.desktop.styles.theme import Theme
from arrc.desktop.views.authorization_center_view import AuthorizationCenterView
from arrc.desktop.views.deliverables_qa_view import DeliverablesQAView
from arrc.desktop.views.engineering_team_view import EngineeringTeamView
from arrc.desktop.views.execution_history_view import ExecutionHistoryView
from arrc.desktop.views.overview_view import OverviewView
from arrc.desktop.views.projects_view import ProjectsView
from arrc.desktop.views.setup_wizard import SetupWizard
from arrc.desktop.views.system_settings_view import SystemSettingsView
from arrc.desktop.views.workflows_view import WorkflowsView
from arrc.desktop.widgets.sidebar import Sidebar
from arrc.desktop.widgets.topbar import TopBar


class MainWindow(QMainWindow):
    """Main application window.

    Provides sidebar navigation, top bar with connection status,
    and a stacked widget for view switching.
    """

    # View ID -> View class mapping (NG6 spec section 5: six primary areas)
    VIEW_MAP = {
        "overview": OverviewView,
        "workflows": WorkflowsView,
        "engineering_team": EngineeringTeamView,
        "projects": ProjectsView,
        "deliverables_qa": DeliverablesQAView,
        "system_settings": SystemSettingsView,
        "execution_history": ExecutionHistoryView,
        "authorization_center": AuthorizationCenterView,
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
        self.topbar.settings_requested.connect(self._on_system_settings)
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

        # Create views lazily on first access for faster startup
        self._views: dict[str, QWidget] = {}
        self._view_classes: dict[str, Any] = dict(self.VIEW_MAP)

        content_layout.addWidget(self.stack, stretch=1)
        layout.addWidget(content, stretch=1)

        # Show Overview by default (creates the view on first access)
        self._switch_view("overview")

    def _connect_signals(self) -> None:
        """Connect backend signals to UI update slots."""
        self.signals.connection_state_changed.connect(self.topbar.set_connection_status)
        self.signals.connection_state_changed.connect(self._on_connection_state_changed)

        # Connect Runtime Supervisor service state changes
        if self.runtime_supervisor:
            self.runtime_supervisor.service_state_changed.connect(
                self._on_service_state_changed
            )
            self.runtime_supervisor.service_state_changed.connect(
                self._views["system_settings"].on_service_state_changed
            )

        # Connect view-level signals
        self.signals.refresh_started.connect(self._on_refresh_started)
        self.signals.refresh_completed.connect(self._on_refresh_completed)
        self.signals.backend_shutdown.connect(self._on_backend_shutdown)

        # Overview signals
        self.signals.overview_loaded.connect(self._views["overview"].on_overview_loaded)
        self.signals.overview_error.connect(self._views["overview"].on_overview_error)

        # Resources signals
        self.signals.resources_loaded.connect(self._views["overview"].on_resources_loaded)
        self.signals.resources_error.connect(self._views["overview"].on_resources_error)

        # Agents signals
        if "engineering_team" in self._views:
            self.signals.agents_loaded.connect(self._views["engineering_team"].on_agents_loaded)
            self.signals.agents_error.connect(self._views["engineering_team"].on_agents_error)

        # System settings signals
        if "system_settings" in self._views:
            self.signals.config_loaded.connect(self._views["system_settings"]._on_config_loaded)
            self.signals.config_error.connect(self._views["system_settings"]._on_config_error)

        # Authorization signals
        if "authorization_center" in self._views:
            self.signals.authorization_requests_loaded.connect(
                self._views["authorization_center"].on_authorization_requests_loaded
            )
            self.signals.authorization_requests_error.connect(
                self._views["authorization_center"].on_authorization_requests_error
            )
            self.signals.audit_loaded.connect(
                self._views["authorization_center"].on_authorization_history_loaded
            )
            self.signals.audit_error.connect(
                self._views["authorization_center"].on_authorization_history_error
            )

    def _connect_view_signals(self, view_id: str, view: QWidget) -> None:
        """Connect backend signals to a newly created view."""
        if self.signals is None:
            return

        view = self._views.get(view_id)
        if view is None:
            return

        if view_id == "engineering_team":
            self.signals.agents_loaded.connect(view.on_agents_loaded)
            self.signals.agents_error.connect(view.on_agents_error)

        if view_id == "system_settings":
            self.signals.config_loaded.connect(view._on_config_loaded)
            self.signals.config_error.connect(view._on_config_error)
            view.run_setup_wizard_requested.connect(self._on_run_setup_wizard)

        if view_id == "authorization_center":
            self.signals.authorization_requests_loaded.connect(
                view.on_authorization_requests_loaded
            )
            self.signals.authorization_requests_error.connect(
                view.on_authorization_requests_error
            )
            self.signals.audit_loaded.connect(
                view.on_authorization_history_loaded
            )
            self.signals.audit_error.connect(
                view.on_authorization_history_error
            )

    # ------------------------------------------------------------------
    # View switching
    # ------------------------------------------------------------------

    def _switch_view(self, view_id: str) -> None:
        """Switch to the requested view, creating it lazily on first access."""
        if view_id not in self._views:
            view_class = self._view_classes.get(view_id)
            if view_class is None:
                return

            if view_id == "overview":
                view = view_class(backend_client=self.backend_client, signals=self.signals)
            elif view_id in ("workflows", "engineering_team", "projects", "deliverables_qa", "execution_history"):
                view = view_class(backend_client=self.backend_client, signals=self.signals)
            elif view_id == "system_settings":
                view = view_class(
                    backend_client=self.backend_client,
                    signals=self.signals,
                    runtime_supervisor=self.runtime_supervisor,
                )
            elif view_id == "authorization_center":
                view = view_class(backend_client=self.backend_client, signals=self.signals)
            else:
                view = view_class()

            self._views[view_id] = view
            self.stack.addWidget(view)

            # Connect signals for the newly created view
            self._connect_view_signals(view_id, view)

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
        all_nav_ids = list(self.VIEW_MAP.keys())
        if status == "connected":
            for nav_id in all_nav_ids:
                self.sidebar.set_enabled(nav_id, True)
        else:
            for nav_id in all_nav_ids:
                self.sidebar.set_enabled(nav_id, False)

    def _on_service_state_changed(self, service_name: str) -> None:
        """Handle service state change from Runtime Supervisor."""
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

    def _on_system_settings(self) -> None:
        """Switch to System & Settings view."""
        self._switch_view("system_settings")

    def _on_run_setup_wizard(self) -> None:
        """Open the setup wizard on demand."""
        wizard = SetupWizard(
            backend_client=self.backend_client,
            signals=self.signals,
            runtime_supervisor=self.runtime_supervisor,
            parent=self,
        )
        wizard.show()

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
    app.setApplicationVersion("2.3.5")
    app.setOrganizationName("ARRC")
    app.setStyleSheet(Theme.application_stylesheet())
    return app
