"""Desktop application wrapper for ARRC Desktop Command Center.

Manages the QApplication lifecycle, Runtime Supervisor, backend client,
setup wizard, and main window creation. Ensures services are started in
dependency order and shut down cleanly.

Startup order:
    1. Runtime Supervisor initializes (detects services)
    2. Runtime Supervisor starts Redis, LiteLLM, ARRC Backend, MCP
    3. Backend Client connects to the running orchestrator
    4. First-run Setup Wizard (if not already completed)
    5. Main window is created and shown

Shutdown order (reverse):
    1. Main window closes
    2. Backend Client shuts down (stops orchestrator)
    3. Runtime Supervisor stops all services
"""

from __future__ import annotations

import sys
from typing import Optional

from PySide6.QtWidgets import QApplication

from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
from arrc.desktop.runtime.setup_config import build_setup_state
from arrc.desktop.styles.theme import Theme
from arrc.desktop.views.setup_wizard import SetupWizard
from arrc.desktop.windows.main_window import MainWindow, create_application


class DesktopApplication:
    """ARRC Desktop Command Center application.

    Coordinates QApplication, Runtime Supervisor, backend client,
    setup wizard, and main window. Ensures services are started in
    dependency order and shut down cleanly.
    """

    def __init__(self) -> None:
        self.app: Optional[QApplication] = None
        self.signals: Optional[BackendSignals] = None
        self.runtime_supervisor: Optional[RuntimeSupervisor] = None
        self.backend_client: Optional[BackendClient] = None
        self.window: Optional[MainWindow] = None
        self._initialized = False
        self._setup_complete = False
        self._setup_state: Optional[Any] = None

    def initialize(self) -> bool:
        """Initialize the application, runtime supervisor, backend,
        setup wizard, and main window.

        Returns True on success, False on failure.
        """
        try:
            self.app = create_application()
            self.signals = BackendSignals()

            # Create and initialize Runtime Supervisor
            self.runtime_supervisor = RuntimeSupervisor()
            self.runtime_supervisor.initialize()

            # Connect supervisor signals to UI
            self._connect_supervisor_signals()

            # Start infrastructure services
            self.runtime_supervisor.start_all()
            self.runtime_supervisor.start_health_monitoring()

            # Create backend client (connects to the now-running orchestrator)
            self.backend_client = BackendClient(signals=self.signals)
            backend_ok = self.backend_client.initialize()

            # Create main window
            self.window = MainWindow(
                backend_client=self.backend_client,
                signals=self.signals,
                runtime_supervisor=self.runtime_supervisor,
            )

            # Check if setup wizard needs to run
            state = build_setup_state()
            if not state.setup_complete:
                wizard = SetupWizard(
                    backend_client=self.backend_client,
                    signals=self.signals,
                    runtime_supervisor=self.runtime_supervisor,
                    parent=self.window,
                )
                result = wizard.exec()
                if result == SetupWizard.DialogCode.Rejected:
                    # User cancelled setup; still show main window
                    # but mark as not fully configured
                    self._setup_complete = False
                else:
                    # Setup completed
                    self._setup_state = wizard.get_setup_state()
                    self._setup_complete = wizard.is_complete()
            else:
                self._setup_complete = True

            self._initialized = True
            return True

        except Exception as exc:  # noqa: BLE001
            print(f"Desktop application initialization failed: {exc}", file=sys.stderr)
            return False

    def _connect_supervisor_signals(self) -> None:
        """Connect Runtime Supervisor signals to UI updates."""
        if self.runtime_supervisor is None or self.signals is None:
            return

        self.runtime_supervisor.service_state_changed.connect(
            self._on_service_state_changed
        )
        self.runtime_supervisor.service_healthy.connect(
            self._on_service_healthy
        )
        self.runtime_supervisor.service_unhealthy.connect(
            self._on_service_unhealthy
        )
        self.runtime_supervisor.supervisor_error.connect(
            self._on_supervisor_error
        )

    def _on_service_state_changed(self, service_name: str) -> None:
        """Handle service state change from Runtime Supervisor."""
        # Emit through backend signals so UI can react
        if self.signals:
            self.signals.connection_state_changed.emit(service_name)

    def _on_service_healthy(self, service_name: str) -> None:
        """Handle service becoming healthy."""
        pass  # UI can subscribe to this

    def _on_service_unhealthy(self, service_name: str) -> None:
        """Handle service becoming unhealthy."""
        pass  # UI can subscribe to this

    def _on_supervisor_error(self, error_msg: str) -> None:
        """Handle supervisor error."""
        print(f"Runtime Supervisor error: {error_msg}", file=sys.stderr)

    def run(self) -> int:
        """Run the application event loop.

        Returns the application exit code.
        """
        if not self._initialized or self.app is None or self.window is None:
            return 1

        self.window.show()
        return self.app.exec()

    def shutdown(self) -> None:
        """Shut down the application cleanly."""
        if self.backend_client:
            self.backend_client.shutdown()
        if self.runtime_supervisor:
            self.runtime_supervisor.shutdown()
