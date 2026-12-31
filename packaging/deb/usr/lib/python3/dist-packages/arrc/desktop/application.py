"""Desktop application wrapper for ARRC Desktop Command Center.

Manages the QApplication lifecycle, Runtime Supervisor, backend client,
setup wizard, and main window creation.

Startup order:
    1. Create QApplication and MainWindow immediately
    2. Show the main window so UI is responsive right away
    3. Initialize Runtime Supervisor and start services in background
    4. Create BackendClient and connect to orchestrator
    5. Run setup wizard if needed (non-blocking after window is shown)

Shutdown order (reverse):
    1. Main window closes
    2. Backend Client shuts down (stops orchestrator)
    3. Runtime Supervisor stops all services
"""

from __future__ import annotations

import sys
from typing import Any, Optional

from PySide6.QtCore import QTimer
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
    setup wizard, and main window. The UI is shown immediately so the
    user is never left waiting on backend initialization.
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
        """Create the QApplication and MainWindow, show them immediately,
        then schedule backend initialization.

        Returns True on success, False on failure.
        """
        try:
            self.app = create_application()
            self.signals = BackendSignals()

            # Create the main window with a backend client placeholder
            # (will be wired up after backend initialization)
            self.window = MainWindow(
                backend_client=None,
                signals=self.signals,
                runtime_supervisor=None,
            )

            # Show the window before doing any backend work
            self.window.show()

            # Schedule backend initialization after the event loop starts
            QTimer.singleShot(100, self._initialize_backend)

            self._initialized = True
            return True

        except Exception as exc:  # noqa: BLE001
            print(f"Desktop application initialization failed: {exc}", file=sys.stderr)
            return False

    def _initialize_backend(self) -> None:
        """Initialize backend services after the UI is already shown.

        Runs on the GUI thread via QTimer, so the window is responsive
        while services start up.
        """
        try:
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
            self.backend_client.initialize()

            # Wire the backend client into all existing views
            if self.window is not None:
                for view in self.window._views.values():
                    view.backend_client = self.backend_client
                    view.runtime_supervisor = self.runtime_supervisor
                    try:
                        view._refresh_data()
                    except Exception:
                        pass

            # Check if setup wizard needs to run
            state = build_setup_state()
            if not state.setup_complete:
                wizard = SetupWizard(
                    backend_client=self.backend_client,
                    signals=self.signals,
                    runtime_supervisor=self.runtime_supervisor,
                    parent=self.window,
                )
                wizard.setup_completed.connect(self._on_setup_completed)
                wizard.show()
            else:
                self._setup_complete = True

        except Exception as exc:  # noqa: BLE001
            print(f"Backend initialization failed: {exc}", file=sys.stderr)

    def _on_setup_completed(self, success: bool) -> None:
        """Handle setup wizard completion."""
        if success:
            wizard = self.sender()
            self._setup_state = wizard.get_setup_state()
            self._setup_complete = True
        else:
            self._setup_complete = False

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
        if self.signals:
            self.signals.connection_state_changed.emit(service_name)

    def _on_service_healthy(self, service_name: str) -> None:
        """Handle service becoming healthy."""
        pass

    def _on_service_unhealthy(self, service_name: str) -> None:
        """Handle service becoming unhealthy."""
        pass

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
