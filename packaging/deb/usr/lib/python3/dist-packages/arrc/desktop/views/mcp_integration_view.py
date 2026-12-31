"""MCP Integration view for ARRC Desktop M7.8.

Provides a functional MCP integration interface that:
- Displays MCP server configuration from Kilo's agent-manager.json
- Runs real MCP protocol verification (initialization handshake, tool discovery)
- Shows connection status (NOT_CONFIGURED, CONFIGURED, VALIDATING, READY,
  CLIENT_NOT_CONNECTED, CONNECTED, DEGRADED, ERROR)
- Allows configure, verify, repair, and remove operations
- Runs all blocking operations on background threads

This view is read-only with respect to ARRC production configuration -
it only writes MCP client configuration (Kilo's agent-manager.json),
never modifying ARRC production configuration.
"""

from __future__ import annotations

import json
import shutil
from typing import Any, Optional

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.mcp_integration_manager import McpIntegrationManager
from arrc.desktop.runtime.mcp_verification import (
    McpVerificationEngine,
    VerificationResult,
)
from arrc.desktop.runtime.mcp_state import McpInfo, McpState
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
from arrc.desktop.runtime.setup_config import (
    KILO_AGENT_MANAGER_CONFIG,
    PROJECT_ROOT,
    read_kilo_config,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.empty_state import EmptyState
from arrc.desktop.widgets.metric_card import MetricCard


class McpVerificationWorker(QObject):
    """Worker that runs MCP verification in a background thread.

    Emits signals when verification starts, completes, or fails.
    """

    verification_started = Signal()
    verification_completed = Signal(object)  # VerificationResult
    verification_failed = Signal(str)  # error message

    def __init__(self, config: dict[str, Any]) -> None:
        super().__init__()
        self.config = config
        self._cancelled = False

    def cancel(self) -> None:
        """Cancel the verification (best-effort)."""
        self._cancelled = True

    def run(self) -> None:
        """Run the verification in this thread."""
        if self._cancelled:
            return

        self.verification_started.emit()

        if self._cancelled:
            return

        engine = McpVerificationEngine()
        try:
            result = engine.verify(self.config)
        except Exception as exc:  # noqa: BLE001
            result = VerificationResult(
                stage="unknown",
                success=False,
                error_code="unexpected_error",
                error_message=str(exc),
            )
        finally:
            engine.cleanup()

        if self._cancelled:
            return

        self.verification_completed.emit(result)


class McpIntegrationView(QWidget):
    """MCP Integration view - MCP server configuration and status.

    Displays real MCP server information from Kilo's agent-manager
    configuration and performs real MCP protocol verification
    (initialization handshake, tool discovery) through a temporary
    diagnostic subprocess.

    Read-only with respect to ARRC production configuration -
    it only writes MCP client configuration (Kilo's agent-manager.json),
    never modifying ARRC production configuration.
    """

    def __init__(
        self,
        backend_client=None,
        signals: Optional[Any] = None,
        runtime_supervisor: Optional[RuntimeSupervisor] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.runtime_supervisor = runtime_supervisor
        self._mcp_info = McpInfo(name="arrc")
        self._worker: Optional[McpVerificationWorker] = None
        self._worker_thread: Optional[QThread] = None
        self._setup_ui()
        self._refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("MCP Integration")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Description
        desc = QLabel(
            "ARRC exposes its tools through the ModularMCP protocol. "
            "Kilo can connect to ARRC as an MCP server to access agent "
            "orchestration capabilities. Configure and verify the MCP "
            "server connection below."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        # Status cards
        metrics_layout = QHBoxLayout()
        metrics_layout.setSpacing(int(SPACE_MD.replace("px", "")))

        self._mcp_status_metric = MetricCard("MCP Status", "Not configured", "")
        self._kilo_status_metric = MetricCard("Kilo CLI", "Unknown", "")
        self._mcp_endpoint_metric = MetricCard("MCP Endpoint", "Not configured", "")

        metrics_layout.addWidget(self._mcp_status_metric)
        metrics_layout.addWidget(self._kilo_status_metric)
        metrics_layout.addWidget(self._mcp_endpoint_metric)
        layout.addLayout(metrics_layout)

        # Configuration card
        config_card = QFrame()
        config_card.setObjectName("metric_card")
        config_card.setStyleSheet(Theme.table_stylesheet())
        config_layout = QVBoxLayout(config_card)
        config_layout.setContentsMargins(16, 14, 16, 14)
        config_layout.setSpacing(12)

        config_title = QLabel("MCP Server Configuration")
        config_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        config_layout.addWidget(config_title)

        config_note = QLabel(
            "The ARRC MCP server is configured in Kilo's agent-manager "
            "configuration. Changes here are written to "
            f"{KILO_AGENT_MANAGER_CONFIG}."
        )
        config_note.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        config_note.setWordWrap(True)
        config_layout.addWidget(config_note)

        # Config form
        config_form = QGridLayout()
        config_form.setSpacing(int(SPACE_MD.replace("px", "")))

        config_form.addWidget(QLabel("Server Name:"), 0, 0)
        self._mcp_name_input = QLineEdit("arrc")
        self._mcp_name_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        config_form.addWidget(self._mcp_name_input, 0, 1)

        config_form.addWidget(QLabel("Command:"), 1, 0)
        self._mcp_cmd_input = QLineEdit("python3")
        self._mcp_cmd_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        config_form.addWidget(self._mcp_cmd_input, 1, 1)

        config_form.addWidget(QLabel("Arguments:"), 2, 0)
        self._mcp_args_input = QLineEdit("-m arrc.mcp.modular_server")
        self._mcp_args_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        config_form.addWidget(self._mcp_args_input, 2, 1)

        config_layout.addLayout(config_form)

        # Buttons
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()

        self._configure_btn = QPushButton("Configure MCP Server")
        self._configure_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: #FFFFFF; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self._configure_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._configure_btn.clicked.connect(self._on_configure)
        btn_layout.addWidget(self._configure_btn)

        self._verify_btn = QPushButton("Verify Connection")
        self._verify_btn.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self._verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._verify_btn.clicked.connect(self._on_verify)
        btn_layout.addWidget(self._verify_btn)

        self._repair_btn = QPushButton("Repair Configuration")
        self._repair_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: #FFFFFF; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self._repair_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._repair_btn.clicked.connect(self._on_repair)
        btn_layout.addWidget(self._repair_btn)

        self._remove_btn = QPushButton("Remove Integration")
        self._remove_btn.setStyleSheet(
            f"background-color: {ACCENT_ERROR}; color: #FFFFFF; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        self._remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_btn.clicked.connect(self._on_remove)
        btn_layout.addWidget(self._remove_btn)

        config_layout.addLayout(btn_layout)
        layout.addWidget(config_card)

        # Discovered tools table
        table_card = QFrame()
        table_card.setObjectName("metric_card")
        table_card.setStyleSheet(Theme.table_stylesheet())
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(16, 14, 16, 14)
        table_layout.setSpacing(12)

        table_title = QLabel("Discovered MCP Tools")
        table_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        table_layout.addWidget(table_title)

        self._tools_table = QTableWidget()
        self._mcp_table.setColumnCount(4)
        self._mcp_table.setHorizontalHeaderLabels(["Tool Name", "Description", "Input Schema", "Status"])
        self._mcp_table.horizontalHeader().setStretchLastSection(True)
        self._mcp_table.setStyleSheet(Theme.table_stylesheet())
        self._mcp_table.setAlternatingRowColors(True)
        self._mcp_table.verticalHeader().setVisible(False)
        self._mcp_table.setShowGrid(False)
        table_layout.addWidget(self._mcp_table)

        self._mcp_table_empty = EmptyState(
            "No tools discovered",
            "Run verification to discover available MCP tools.",
        )
        self._mcp_table_empty.hide()
        table_layout.addWidget(self._mcp_table_empty)

        layout.addWidget(table_card)

        # Error label
        self._error_label = QLabel("")
        self._error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self._error_label.hide()
        layout.addWidget(self._error_label)

        # Stretch
        layout.addStretch()

    # ------------------------------------------------------------------
    # Signal connections
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        # No specific signals needed for MCP view - it reads config directly

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def _refresh(self) -> None:
        """Refresh MCP configuration display."""
        self._populate_config()
        self._populate_table()

    def _populate_config(self) -> None:
        """Populate configuration metrics and form."""
        import shutil

        kilo_installed = bool(shutil.which("kilo") or shutil.which("kilocode"))
        kilo_path = shutil.which("kilo") or shutil.which("kilocode") or ""

        self._kilo_status_metric.set_value("Installed" if kilo_installed else "Not found")
        self._kilo_status_metric.set_subtext(kilo_path if kilo_installed else "Not on PATH")

        configured = is_mcp_configured("arrc")
        self._mcp_configured = configured

        if configured:
            self._mcp_status_metric.set_value("Configured")
            self._mcp_status_metric.set_subtext("MCP server registered")
        else:
            self._mcp_status_metric.set_value("Not configured")
            self._mcp_status_metric.set_subtext("Run configuration below")

        # Read current config
        import json

        try:
            config = read_kilo_config()
            mcp_servers = config.get("mcpServers", {})
            if isinstance(mcp_servers, dict):
                arrc_cfg = mcp_servers.get("arrc", {})
                if isinstance(arrc_cfg, dict):
                    cmd = arrc_cfg.get("command", "python3")
                    args = arrc_cfg.get("args", [])
                    if isinstance(args, list):
                        args_str = " ".join(args)
                    else:
                        args_str = str(args)
                    self._mcp_name_input.setText("arrc")
                    self._mcp_cmd_input.setText(cmd)
                    self._mcp_args_input.setText(args_str)
                    endpoint = f"{cmd} {args_str}"
                    self._mcp_endpoint_metric.set_value(endpoint[:60] + ("..." if len(endpoint) > 60 else ""))
                    self._mcp_endpoint_metric.set_subtext("MCP server command")
        except Exception:
            pass

    def _populate_table(self) -> None:
        """Populate the MCP server table."""
        import json

        try:
            config = read_kilo_config()
            mcp_servers = config.get("mcpServers", {})
            if not isinstance(mcp_servers, dict):
                mcp_servers = {}
        except Exception:
            mcp_servers = {}

        self._mcp_table.setRowCount(len(mcp_servers))
        if len(mcp_servers) == 0:
            self._mcp_table.hide()
            self._mcp_table_empty.show()
            return

        self._mcp_table.show()
        self._mcp_table_empty.hide()

        for row, (name, info) in enumerate(mcp_servers.items()):
            if not isinstance(info, dict):
                continue
            self._mcp_table.setItem(row, 0, QTableWidgetItem(name))
            self._mcp_table.setItem(row, 1, QTableWidgetItem(str(info.get("command", ""))))
            args = info.get("args", [])
            if isinstance(args, list):
                args_str = " ".join(args)
            else:
                args_str = str(args)
            self._mcp_table.setItem(row, 2, QTableWidgetItem(args_str))
            status_item = QTableWidgetItem("Configured")
            status_item.setStyleSheet(f"color: {STATUS_CONNECTED};")
            self._mcp_table.setItem(row, 3, status_item)

        self._mcp_table.resizeColumnsToContents()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_configure(self) -> None:
        """Configure the MCP server in Kilo's config."""
        name = self._mcp_name_input.text().strip() or "arrc"
        command = self._mcp_cmd_input.text().strip() or "python3"
        args_text = self._mcp_args_input.text().strip()
        args = args_text.split() if args_text else []

        try:
            configure_mcp_server(
                mcp_name=name,
                mcp_command=command,
                mcp_args=args,
                mcp_env={"ARRC_WORKSPACE_ROOT": str(PROJECT_ROOT)},
            )
            self._mcp_configured = True
            self._error_label.hide()
            self._refresh()
        except Exception as exc:  # noqa: BLE001
            error_msg = extract_error_message(exc)
            self._error_label.setText(f"Configuration failed: {error_msg}")
            self._error_label.show()

    def _on_verify(self) -> None:
        """Verify MCP server connection through the verification engine."""
        name = self._mcp_name_input.text().strip() or "arrc"
        command = self._mcp_cmd_input.text().strip() or "python3"
        args_text = self._mcp_args_input.text().strip()
        args = args_text.split() if args_text else []

        config = {
            "command": command,
            "args": args,
            "env": {"ARRC_WORKSPACE_ROOT": str(PROJECT_ROOT)},
            "name": name,
        }

        self._start_verification(config)

    def _on_repair(self) -> None:
        """Repair MCP configuration."""
        try:
            # Use the manager to repair
            manager = McpIntegrationManager()
            result = manager.repair_config("arrc")
            self._mcp_configured = result.get("configured", False)
            self._error_label.hide()
            self._refresh()
        except Exception as exc:  # noqa: BLE001
            error_msg = extract_error_message(exc)
            self._error_label.setText(f"Repair failed: {error_msg}")
            self._error_label.show()

    def _on_remove(self) -> None:
        """Remove MCP configuration."""
        from PySide6.QtWidgets import QMessageBox

        reply = QMessageBox.question(
            self,
            "Remove MCP Configuration",
            "Are you sure you want to remove the ARRC MCP server configuration from Kilo?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        try:
            manager = McpIntegrationManager()
            manager.remove_mcp_server("arrc")
            self._mcp_configured = False
            self._error_label.hide()
            self._refresh()
        except Exception as exc:  # noqa: BLE001
            error_msg = extract_error_message(exc)
            self._error_label.setText(f"Removal failed: {error_msg}")
            self._error_label.show()

    # ------------------------------------------------------------------
    # Verification worker
    # ------------------------------------------------------------------

    def _start_verification(self, config: dict[str, Any]) -> None:
        """Start verification in a background thread."""
        # Cancel any existing worker
        self._stop_verification()

        self._worker = McpVerificationWorker(config)
        self._worker_thread = QThread()
        self._worker.moveToThread(self._worker_thread)

        self._worker.verification_started.connect(self._on_verification_started)
        self._worker.verification_completed.connect(self._on_verification_completed)
        self._worker.verification_failed.connect(self._on_verification_failed)
        self._worker_thread.started.connect(self._worker.run)

        self._worker_thread.start()

    def _stop_verification(self) -> None:
        """Stop any running verification worker."""
        if self._worker:
            self._worker.cancel()
        if self._worker_thread and self._worker_thread.isRunning():
            self._worker_thread.quit()
            self._worker_thread.wait(5000)
        self._worker = None
        self._worker_thread = None

    @Slot()
    def _on_verification_started(self) -> None:
        """Handle verification start."""
        self._verify_btn.setEnabled(False)
        self._mcp_status_metric.set_value("Validating...")
        self._mcp_status_metric.set_subtext("Verifying MCP connection...")
        self._error_label.hide()

    @Slot(object)
    def _on_verification_completed(self, result: VerificationResult) -> None:
        """Handle verification completion."""
        self._verify_btn.setEnabled(True)

        self._mcp_configured = result.configuration_valid

        # Update status based on result
        if result.success:
            self._mcp_status_metric.set_value("Ready")
            self._mcp_status_metric.set_subtext("MCP server verified")
            self._mcp_endpoint_metric.set_value(
                f"{config.get('command', '')} {' '.join(config.get('args', []))}"
            )
            self._mcp_endpoint_metric.set_subtext("MCP server command")
        else:
            self._mcp_status_metric.set_value("Error")
            self._mcp_status_metric.set_subtext(result.error_message or "Verification failed")

        # Update artifacts table with discovered tools
        self._populate_artifacts_table(result.tools_discovered)

        self._error_label.hide()

    @Slot(str)
    def _on_verification_failed(self, error_message: str) -> None:
        """Handle verification failure."""
        self._verify_btn.setEnabled(True)
        self._mcp_status_metric.set_value("Error")
        self._mcp_status_metric.set_subtext(error_message or "Verification failed")
        self._error_label.setText(f"Verification failed: {error_message}")
        self._error_label.show()

    def _populate_artifacts_table(self, tools: list[str]) -> None:
        """Populate the discovered tools table."""
        self._mcp_table.setRowCount(len(tools))
        if len(tools) == 0:
            self._mcp_table.hide()
            self._mcp_table_empty.show()
            return

        self._mcp_table.show()
        self._mcp_table_empty.hide()

        for row, tool_name in enumerate(tools):
            self._mcp_table.setItem(row, 0, QTableWidgetItem(tool_name))
            self._mcp_table.setItem(row, 1, QTableWidgetItem(""))
            self._mcp_table.setItem(row, 2, QTableWidgetItem(""))
            status_item = QTableWidgetItem("Discovered")
            status_item.setStyleSheet(f"color: {STATUS_CONNECTED};")
            self._mcp_table.setItem(row, 3, status_item)

        self._mcp_table.resizeColumnsToContents()