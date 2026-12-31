"""MCP Integration view - MCP server configuration and status.

Displays real MCP server information from Kilo's agent-manager
configuration and performs real MCP protocol verification
(initialization handshake, tool discovery) through a temporary
diagnostic subprocess.

Read-only with respect to ARRC production configuration -
it only writes MCP client configuration (Kilo's agent-manager.json),
never modifying ARRC production configuration.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Real backend data integration
"""

from __future__ import annotations

import json
import shutil
from typing import Any, Optional

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.backend_client import BackendClient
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
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable
from arrc.desktop.widgets.components.status_badge import StatusBadge
from arrc.desktop.widgets.empty_state import EmptyState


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
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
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
        self._mcp_configured = False
        self._setup_ui()
        self._connect_signals()
        self._refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("MCP Integration")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # Compact metric strip
        metrics_row = QHBoxLayout()
        self._mcp_status_metric = self._metric_item("MCP Status", "Not configured", ACCENT_ERROR)
        self._kilo_status_metric = self._metric_item("Kilo CLI", "Unknown", ACCENT_INFO)
        self._mcp_endpoint_metric = self._metric_item("MCP Endpoint", "Not configured", FG_TEXT_MUTED)
        metrics_row.addWidget(self._mcp_status_metric)
        metrics_row.addWidget(self._kilo_status_metric)
        metrics_row.addWidget(self._mcp_endpoint_metric)
        metrics_row.addStretch()
        layout.addLayout(metrics_row)

        # Configuration section (single card)
        config_section = QFrame()
        config_section.setObjectName("config_section")
        config_section.setStyleSheet(
            f"""
            QFrame#config_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        config_layout = QVBoxLayout(config_section)
        config_layout.setContentsMargins(16, 14, 16, 14)
        config_layout.setSpacing(SPACE_MD_PX)

        config_title = QLabel("MCP Server Configuration")
        config_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        config_layout.addWidget(config_title)

        config_note = QLabel(
            "The ARRC MCP server is configured in Kilo's agent-manager "
            "configuration. Changes here are written to "
            f"{KILO_AGENT_MANAGER_CONFIG}."
        )
        config_note.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        config_note.setWordWrap(True)
        config_layout.addWidget(config_note)

        # Config form (compact)
        config_form = QGridLayout()
        config_form.setSpacing(SPACE_MD_PX)

        config_form.addWidget(QLabel("Server Name:"), 0, 0)
        self._mcp_name_input = QLineEdit("arrc")
        self._mcp_name_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        config_form.addWidget(self._mcp_name_input, 0, 1)

        config_form.addWidget(QLabel("Command:"), 1, 0)
        self._mcp_cmd_input = QLineEdit("python3")
        self._mcp_cmd_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        config_form.addWidget(self._mcp_cmd_input, 1, 1)

        config_form.addWidget(QLabel("Arguments:"), 2, 0)
        self._mcp_args_input = QLineEdit("-m arrc.mcp.modular_server")
        self._mcp_args_input.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        config_form.addWidget(self._mcp_args_input, 2, 1)

        config_layout.addLayout(config_form)

        # Action buttons (compact row)
        btn_layout = QHBoxLayout()
        self._configure_btn = QPushButton("Configure MCP Server")
        self._configure_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._configure_btn.clicked.connect(self._on_configure)
        self._configure_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        btn_layout.addWidget(self._configure_btn)

        self._verify_btn = QPushButton("Verify Connection")
        self._verify_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._verify_btn.clicked.connect(self._on_verify)
        self._verify_btn.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        btn_layout.addWidget(self._verify_btn)

        self._repair_btn = QPushButton("Repair Configuration")
        self._repair_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._repair_btn.clicked.connect(self._on_repair)
        self._repair_btn.setStyleSheet(
            f"background-color: {ACCENT_PRIMARY}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        btn_layout.addWidget(self._repair_btn)

        self._remove_btn = QPushButton("Remove Integration")
        self._remove_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._remove_btn.clicked.connect(self._on_remove)
        self._remove_btn.setStyleSheet(
            f"background-color: {ACCENT_ERROR}; color: {FG_INVERSE}; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_MD_PX}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        btn_layout.addWidget(self._remove_btn)
        btn_layout.addStretch()
        config_layout.addLayout(btn_layout)

        layout.addWidget(config_section)

        # Discovered tools table (single card)
        tools_section = QFrame()
        tools_section.setObjectName("tools_section")
        tools_section.setStyleSheet(
            f"""
            QFrame#tools_section {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        tools_layout = QVBoxLayout(tools_section)
        tools_layout.setContentsMargins(16, 14, 16, 14)
        tools_layout.setSpacing(SPACE_MD_PX)

        tools_title = QLabel("Discovered MCP Tools")
        tools_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        tools_layout.addWidget(tools_title)

        self._tools_table = DataTable(
            columns=["Tool Name", "Command", "Arguments", "Status"],
            row_height=36,
        )
        tools_layout.addWidget(self._tools_table)

        self._tools_table_empty = EmptyState(
            "No tools discovered",
            "Run verification to discover available MCP tools.",
        )
        self._tools_table_empty.hide()
        tools_layout.addWidget(self._tools_table_empty)

        layout.addWidget(tools_section)

        # Error label
        self._error_label = QLabel("")
        self._error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self._error_label.hide()
        layout.addWidget(self._error_label)

        # Stretch
        layout.addStretch()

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
        widget._sub_label = lab  # type: ignore[attr-defined]
        return widget

    # ------------------------------------------------------------------
    # Signals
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
        kilo_installed = bool(shutil.which("kilo") or shutil.which("kilocode"))
        kilo_path = shutil.which("kilo") or shutil.which("kilocode") or ""

        self._kilo_status_metric._value_label.setText("Installed" if kilo_installed else "Not found")  # type: ignore[attr-defined]
        self._kilo_status_metric._value_label.setStyleSheet(  # type: ignore[attr-defined]
            f"color: {STATUS_CONNECTED if kilo_installed else STATUS_DISCONNECTED}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
        )

        configured = is_mcp_configured("arrc")
        self._mcp_configured = configured

        if configured:
            self._mcp_status_metric._value_label.setText("Configured")  # type: ignore[attr-defined]
            self._mcp_status_metric._value_label.setStyleSheet(  # type: ignore[attr-defined]
                f"color: {STATUS_CONNECTED}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
            )
            self._mcp_status_metric._value_label.setText("Configured")
        else:
            self._mcp_status_metric._value_label.setText("Not configured")  # type: ignore[attr-defined]
            self._mcp_status_metric._value_label.setStyleSheet(  # type: ignore[attr-defined]
                f"color: {STATUS_DISCONNECTED}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
            )

        # Read current config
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
                    self._mcp_endpoint_metric._value_label.setText(endpoint[:60] + ("..." if len(endpoint) > 60 else ""))  # type: ignore[attr-defined]
                    self._mcp_endpoint_metric._sub_label.setText("MCP server command")  # type: ignore[attr-defined]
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

        rows = []
        for name, info in mcp_servers.items():
            if not isinstance(info, dict):
                continue
            cmd = str(info.get("command", ""))
            args = info.get("args", [])
            if isinstance(args, list):
                args_str = " ".join(args)
            else:
                args_str = str(args)
            rows.append([name, cmd, args_str, "Configured"])

        self._tools_table.set_rows(rows)

        count = len(rows)
        self._tools_table_empty.setVisible(count == 0)
        self._tools_table.setVisible(count > 0)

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
        self._mcp_status_metric._value_label.setText("Validating...")  # type: ignore[attr-defined]
        self._mcp_status_metric._value_label.setStyleSheet(  # type: ignore[attr-defined]
            f"color: {ACCENT_WARNING}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
        )
        self._error_label.hide()

    @Slot(object)
    def _on_verification_completed(self, result: VerificationResult) -> None:
        """Handle verification completion."""
        self._verify_btn.setEnabled(True)

        self._mcp_configured = result.configuration_valid

        # Update status based on result
        if result.success:
            self._mcp_status_metric._value_label.setText("Ready")  # type: ignore[attr-defined]
            self._mcp_status_metric._value_label.setStyleSheet(  # type: ignore[attr-defined]
                f"color: {STATUS_CONNECTED}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
            )
            # Read current config to display endpoint
            try:
                kilo_config = read_kilo_config()
                mcp_servers = kilo_config.get("mcpServers", {})
                if isinstance(mcp_servers, dict):
                    arrc_cfg = mcp_servers.get("arrc", {})
                    if isinstance(arrc_cfg, dict):
                        cmd = arrc_cfg.get("command", "python3")
                        args = arrc_cfg.get("args", [])
                        if isinstance(args, list):
                            args_str = " ".join(args)
                        else:
                            args_str = str(args)
                        self._mcp_endpoint_metric._value_label.setText(f"{cmd} {args_str}")  # type: ignore[attr-defined]
                        self._mcp_endpoint_metric._sub_label.setText("MCP server command")  # type: ignore[attr-defined]
            except Exception:
                self._mcp_endpoint_metric._value_label.setText("Configured")  # type: ignore[attr-defined]
                self._mcp_endpoint_metric._sub_label.setText("MCP server command")  # type: ignore[attr-defined]
        else:
            self._mcp_status_metric._value_label.setText("Error")  # type: ignore[attr-defined]
            self._mcp_status_metric._value_label.setStyleSheet(  # type: ignore[attr-defined]
                f"color: {STATUS_ERROR}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
            )

        # Update tools table with discovered tools
        self._populate_tools_table(result.tools_discovered)

        self._error_label.hide()

    @Slot(str)
    def _on_verification_failed(self, error_message: str) -> None:
        """Handle verification failure."""
        self._verify_btn.setEnabled(True)
        self._mcp_status_metric._value_label.setText("Error")  # type: ignore[attr-defined]
        self._mcp_status_metric._value_label.setStyleSheet(  # type: ignore[attr-defined]
            f"color: {STATUS_ERROR}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_BOLD};"
        )
        self._error_label.setText(f"Verification failed: {error_message}")
        self._error_label.show()

    def _populate_tools_table(self, tools: list[str]) -> None:
        """Populate the discovered tools table."""
        rows = []
        for tool_name in tools:
            rows.append([tool_name, "arrc", "—", "Discovered"])

        self._tools_table.set_rows(rows)

        count = len(rows)
        self._tools_table_empty.setVisible(count == 0)
        self._tools_table.setVisible(count > 0)
