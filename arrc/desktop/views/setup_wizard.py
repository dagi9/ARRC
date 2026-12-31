"""First-run setup wizard for ARRC Desktop M7.7.

Guides the user through initial configuration:
1. Welcome and environment check
2. NVIDIA NIM credentials
3. LiteLLM configuration validation
4. Runtime dependency verification
5. Kilo installation detection
6. Automatic ARRC MCP configuration
7. MCP connection verification
8. Final readiness confirmation

The wizard is modal and blocks the main window until complete or
cancelled. If cancelled before completion, the application should
not consider itself fully configured.
"""

from __future__ import annotations

import shutil
import sys
from typing import Any

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.runtime.runtime_supervisor import RuntimeSupervisor
from arrc.desktop.runtime.dependency_manager import DependencyCategory
from arrc.desktop.runtime.setup_config import (
    PROJECT_ROOT,
    SECRETS_ENV_PATH,
    SetupState,
    build_setup_state,
    check_kilo_config_dir,
    check_kilo_installation,
    check_litellm,
    check_redis,
    configure_mcp_server,
    is_mcp_configured,
    mask_secret,
    read_secret_env,
    save_setup_state,
    set_litellm_master_key,
    set_nvidia_api_key,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403


class _RevealingLineEdit(QLineEdit):
    """QLineEdit with an optional reveal toggle for sensitive input."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setEchoMode(QLineEdit.EchoMode.Password)
        self._revealed = False

        # Reveal button
        self._reveal_btn = QPushButton("Show", self)
        self._reveal_btn.setObjectName("topbar_action")
        self._reveal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reveal_btn.setMaximumWidth(60)
        self._reveal_btn.clicked.connect(self._toggle_reveal)
        self._update_button_text()

        # Add button to the line edit's trailing position
        self.addAction(self._reveal_btn, QLineEdit.ActionPosition.TrailingPosition)

    def _toggle_reveal(self) -> None:
        self._revealed = not self._revealed
        if self._revealed:
            self.setEchoMode(QLineEdit.EchoMode.Normal)
        else:
            self.setEchoMode(QLineEdit.EchoMode.Password)
        self._update_button_text()

    def _update_button_text(self) -> None:
        self._reveal_btn.setText("Hide" if self._revealed else "Show")

    def secret_text(self) -> str:
        """Return the current text value."""
        return self.text()


class SetupWizard(QDialog):
    """First-run setup wizard dialog.

    Walks the user through configuring ARRC Desktop for first use.
    The wizard is modal and must be completed (or explicitly cancelled)
    before the main window becomes fully interactive.
    """

    def __init__(
        self,
        backend_client=None,
        signals: BackendSignals | None = None,
        runtime_supervisor: RuntimeSupervisor | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self.runtime_supervisor = runtime_supervisor

        self.setWindowTitle("ARRC Setup Wizard")
        self.setModal(True)
        self.setMinimumSize(700, 500)
        self.resize(800, 600)

        self._state = build_setup_state()
        self._current_stage = 0
        self._stages: list[tuple[str, str]] = [
            ("welcome", "Welcome & Environment Check"),
            ("credentials", "NVIDIA NIM Credentials"),
            ("bootstrap", "Automated Bootstrap"),
            ("lite_llm", "LiteLLM Configuration"),
            ("runtime", "Runtime Dependencies"),
            ("kilo", "Kilo Installation"),
            ("mcp", "MCP Configuration"),
            ("verify", "Verify Connections"),
            ("complete", "Setup Complete"),
        ]

        self._setup_ui()
        self._refresh_stage()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header area
        self._header = QWidget()
        self._header.setObjectName("wizard_header")
        self._header.setStyleSheet(f"background-color: {BG_APP}; border-bottom: {BORDER_WIDTH} solid {BORDER_SUBTLE};")
        self._header.setFixedHeight(90)
        header_layout = QVBoxLayout(self._header)
        header_layout.setContentsMargins(24, 16, 24, 16)
        header_layout.setSpacing(4)

        self._stage_title = QLabel("Welcome")
        self._stage_title.setObjectName("wizard_stage_title")
        self._stage_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};")

        self._stage_subtitle = QLabel("")
        self._stage_subtitle.setObjectName("wizard_stage_subtitle")
        self._stage_subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")

        header_layout.addWidget(self._stage_title)
        header_layout.addWidget(self._stage_subtitle)
        layout.addWidget(self._header)

        # Progress bar
        self._progress = QProgressBar()
        self._progress.setObjectName("wizard_progress")
        self._progress.setRange(0, len(self._stages))
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(f"QProgressBar::chunk {{ background-color: {ACCENT_PRIMARY}; }}")
        layout.addWidget(self._progress)

        # Content area
        self._content = QWidget()
        self._content.setObjectName("wizard_content")
        self._content.setStyleSheet(f"QWidget#wizard_content {{ background-color: {BG_APP}; }}")
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(40, 32, 40, 32)
        self._content_layout.setSpacing(20)
        layout.addWidget(self._content, stretch=1)

        # Button area
        self._button_bar = QWidget()
        self._button_bar.setObjectName("wizard_button_bar")
        self._button_bar.setStyleSheet(f"QWidget#wizard_button_bar {{ background-color: {BG_PANEL}; border-top: {BORDER_WIDTH} solid {BORDER_SUBTLE}; }}")
        self._button_bar.setFixedHeight(70)
        button_layout = QHBoxLayout(self._button_bar)
        button_layout.setContentsMargins(24, 16, 24, 16)
        button_layout.setSpacing(12)

        self._back_btn = QPushButton("Back")
        self._back_btn.setObjectName("wizard_back")
        self._back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_btn.clicked.connect(self._on_back)
        button_layout.addWidget(self._back_btn)

        button_layout.addStretch()

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.setObjectName("wizard_cancel")
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self._on_cancel)
        button_layout.addWidget(self._cancel_btn)

        self._next_btn = QPushButton("Next")
        self._next_btn.setObjectName("wizard_next")
        self._next_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._next_btn.setStyleSheet(f"background-color: {ACCENT_PRIMARY}; color: #FFFFFF; border: none; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD}; font-weight: {FONT_WEIGHT_MEDIUM};")
        self._next_btn.clicked.connect(self._on_next)
        button_layout.addWidget(self._next_btn)

        layout.addWidget(self._button_bar)

    # ------------------------------------------------------------------
    # Stage rendering
    # ------------------------------------------------------------------

    def _refresh_stage(self) -> None:
        """Render the current stage."""
        # Clear content
        while self._content_layout.count():
            child = self._content_layout.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        stage_id, stage_title = self._stages[self._current_stage]
        self._stage_title.setText(stage_title)
        self._progress.setValue(self._current_stage)

        # Update navigation buttons
        self._back_btn.setEnabled(self._current_stage > 0)
        is_last = self._current_stage == len(self._stages) - 1
        self._next_btn.setText("Finish" if is_last else "Next")
        self._cancel_btn.setEnabled(not self._state.setup_complete)

        # Render stage content
        if stage_id == "welcome":
            self._render_welcome()
        elif stage_id == "credentials":
            self._render_credentials()
        elif stage_id == "bootstrap":
            self._render_bootstrap()
        elif stage_id == "lite_llm":
            self._render_lite_llm()
        elif stage_id == "runtime":
            self._render_runtime()
        elif stage_id == "kilo":
            self._render_kilo()
        elif stage_id == "mcp":
            self._render_mcp()
        elif stage_id == "verify":
            self._render_verify()
        elif stage_id == "complete":
            self._render_complete()

    def _render_welcome(self) -> None:
        """Render the welcome and environment check stage."""
        layout = self._content_layout

        intro = QLabel(
            "Welcome to ARRC Desktop Command Center"
        )
        intro.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_BOLD};")
        layout.addWidget(intro)

        sub = QLabel(
            "Let's set up ARRC to connect with your tools and services. "
            "We'll check your environment, configure credentials, and "
            "connect to Kilo for agent orchestration."
        )
        sub.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        sub.setWordWrap(True)
        layout.addWidget(sub)
        layout.addSpacing(24)

        # Environment check list
        checks_label = QLabel("Environment Checks")
        checks_label.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(checks_label)

        checks = [
            ("Python", "Python 3.10+ required", True),
            ("Redis", "Coordination service", True),
            ("LiteLLM", "Local inference gateway", True),
            ("Kilo CLI", "Coding assistant integration", False),
            ("ARRC Config", "Project configuration", False),
        ]

        from arrc.desktop.runtime.setup_config import run_all_environment_checks
        results = run_all_environment_checks()

        for check in results:
            row = QHBoxLayout()
            row.setSpacing(12)

            status_dot = QLabel("●")
            if check.available:
                status_dot.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-weight: bold;")
            else:
                status_dot.setStyleSheet(f"color: {ACCENT_ERROR}; font-weight: bold;")

            name_label = QLabel(check.name)
            name_label.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};")
            detail_label = QLabel(check.detail)
            detail_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")

            row.addWidget(status_dot)
            row.addWidget(name_label)
            row.addStretch()
            row.addWidget(detail_label)
            layout.addLayout(row)

        layout.addStretch()

    def _render_credentials(self) -> None:
        """Render the NVIDIA NIM credentials stage."""
        layout = self._content_layout

        title = QLabel("NVIDIA NIM API Key")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "ARRC uses NVIDIA NIM for model inference through LiteLLM. "
            "Please enter your NVIDIA NIM API key. It will be stored "
            "securely in your user config directory and never exposed "
            "in logs or error messages."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        self._api_key_input = _RevealingLineEdit()
        self._api_key_input.setPlaceholderText("nvapi-...")
        self._api_key_input.setText(self._state.nvidia_api_key_value)
        self._api_key_input.textChanged.connect(self._on_api_key_changed)
        layout.addWidget(self._api_key_input)

        masked = mask_secret(self._state.nvidia_api_key_value)
        self._key_status = QLabel(
            f"No API key configured" if not masked else f"Key configured: {masked}"
        )
        self._key_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._key_status)

        layout.addStretch()

    def _render_bootstrap(self) -> None:
        """Render the automated bootstrap stage."""
        layout = self._content_layout

        title = QLabel("Automated Dependency Bootstrap")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "ARRC will automatically detect and install mandatory runtime "
            "dependencies (Redis, LiteLLM) on Debian-based systems. For other "
            "distributions, manual installation instructions will be provided."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        # Progress bar for bootstrap
        self._bootstrap_progress = QProgressBar()
        self._bootstrap_progress.setRange(0, 100)
        self._bootstrap_progress.setValue(0)
        self._bootstrap_progress.setTextVisible(True)
        self._bootstrap_progress.setStyleSheet(f"QProgressBar::chunk {{ background-color: {ACCENT_PRIMARY}; }}")
        layout.addWidget(self._bootstrap_progress)

        self._bootstrap_status = QLabel("Ready to start bootstrap...")
        self._bootstrap_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._bootstrap_status)

        self._bootstrap_details = QVBoxLayout()
        layout.addLayout(self._bootstrap_details)
        layout.addStretch()

        # Start bootstrap automatically
        QTimer.singleShot(100, self._start_bootstrap)

    def _start_bootstrap(self) -> None:
        """Start the automated bootstrap process."""
        if self.runtime_supervisor is None:
            self._bootstrap_status.setText("Runtime Supervisor not available")
            self._bootstrap_status.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
            return

        self._bootstrap_status.setText("Starting bootstrap...")
        self._bootstrap_progress.setValue(0)

        # Clear details
        while self._bootstrap_details.count():
            child = self._bootstrap_details.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        def progress_callback(step: str, progress: int):
            self._bootstrap_progress.setValue(progress)
            self._bootstrap_status.setText(step)

            # Add to details
            row = QHBoxLayout()
            dot = QLabel("●")
            dot.setStyleSheet(f"color: {ACCENT_PRIMARY}; font-weight: bold;")
            row.addWidget(dot)

            name = QLabel(step)
            name.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM};")
            row.addWidget(name)

            prog = QLabel(f"{progress}%")
            prog.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            row.addWidget(prog)
            row.addStretch()
            self._bootstrap_details.addLayout(row)

        def completed_callback(success: bool, report: dict):
            if success:
                self._bootstrap_status.setText("Bootstrap completed successfully!")
                self._bootstrap_status.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_SM};")
                self._bootstrap_progress.setValue(100)

                # Update state
                self._state.redis_available = report.get("final_health", {}).get("details", {}).get("redis-server", {}).get("status") in ("healthy", "installed")
                self._state.litellm_available = report.get("final_health", {}).get("details", {}).get("litellm", {}).get("status") in ("healthy", "installed")

                # Auto-advance after delay
                QTimer.singleShot(1500, self._on_next)
            else:
                self._bootstrap_status.setText(f"Bootstrap failed: {report.get('error', 'Unknown error')}")
                self._bootstrap_status.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")

                # Show errors
                for error in report.get("errors", []):
                    row = QHBoxLayout()
                    dot = QLabel("●")
                    dot.setStyleSheet(f"color: {ACCENT_ERROR}; font-weight: bold;")
                    row.addWidget(dot)

                    name = QLabel(error)
                    name.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
                    row.addWidget(name)
                    row.addStretch()
                    self._bootstrap_details.addLayout(row)

        self.runtime_supervisor.run_bootstrap(
            interactive=True,
            progress_callback=progress_callback
        )

    def _render_lite_llm(self) -> None:
        """Render the LiteLLM configuration stage."""
        layout = self._content_layout

        title = QLabel("LiteLLM Configuration")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "ARRC routes all model inference through LiteLLM, which "
            "acts as a local gateway to NVIDIA NIM. LiteLLM must be "
            "running for agents to execute tasks."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("LiteLLM URL:"))
        self._litellm_url = QLineEdit(self._state.litellm_base_url)
        self._litellm_url.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        url_row.addWidget(self._litellm_url)
        layout.addLayout(url_row)

        self._litellm_status = QLabel("Checking LiteLLM availability...")
        self._litellm_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._litellm_status)

        layout.addStretch()

        # Trigger async check
        QTimer.singleShot(100, self._check_litellm_availability)

    def _render_runtime(self) -> None:
        """Render the runtime dependency verification stage."""
        layout = self._content_layout

        title = QLabel("Runtime Dependencies")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "ARRC requires Redis for coordination and a running LiteLLM "
            "proxy for model inference. Verify the status below."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        self._runtime_results = QVBoxLayout()
        layout.addLayout(self._runtime_results)
        layout.addStretch()

        QTimer.singleShot(100, self._refresh_runtime_checks)

    def _render_kilo(self) -> None:
        """Render the Kilo installation stage."""
        layout = self._content_layout

        title = QLabel("Kilo Installation")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "Kilo is the external coding client that connects to ARRC "
            "through the ModularMCP interface. If Kilo is installed, "
            "ARRC will configure MCP integration automatically."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        self._kilo_status = QLabel("Checking Kilo installation...")
        self._kilo_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        layout.addWidget(self._kilo_status)

        layout.addStretch()

        QTimer.singleShot(100, self._refresh_kilo_status)

    def _render_mcp(self) -> None:
        """Render the MCP configuration stage."""
        layout = self._content_layout

        title = QLabel("MCP Configuration")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "ARRC exposes its tools through the ModularMCP protocol. "
            "Kilo can connect to ARRC as an MCP server to access agent "
            "orchestration capabilities."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        self._mcp_status = QLabel("Checking MCP configuration...")
        self._mcp_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        layout.addWidget(self._mcp_status)

        layout.addStretch()

        QTimer.singleShot(100, self._refresh_mcp_status)

    def _render_verify(self) -> None:
        """Render the verification stage."""
        layout = self._content_layout

        title = QLabel("Connection Verification")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(title)

        desc = QLabel(
            "Running final checks to confirm everything is connected "
            "and ready to use."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(16)

        self._verify_results = QVBoxLayout()
        layout.addLayout(self._verify_results)
        layout.addStretch()

        QTimer.singleShot(100, self._run_verification)

    def _render_complete(self) -> None:
        """Render the completion stage."""
        layout = self._content_layout

        title = QLabel("Setup Complete")
        title.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_BOLD};")
        layout.addWidget(title)

        sub = QLabel(
            "ARRC Desktop is now configured and ready to use. "
            "You can connect Kilo to ARRC through the ModularMCP "
            "interface and begin orchestrating agents."
        )
        sub.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE};")
        sub.setWordWrap(True)
        layout.addWidget(sub)
        layout.addSpacing(24)

        summary_label = QLabel("Summary")
        summary_label.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        layout.addWidget(summary_label)

        summary_items = [
            ("NVIDIA NIM API Key", "Configured" if self._state.nvidia_api_key_configured else "Not configured"),
            ("LiteLLM", self._state.litellm_base_url),
            ("Redis", f"{self._state.redis_host}:{self._state.redis_port}"),
            ("Kilo CLI", "Detected" if self._state.kilo_installed else "Not detected"),
            ("MCP Integration", "Configured" if self._state.arrc_mcp_configured else "Not configured"),
        ]

        for label_text, value_text in summary_items:
            row = QHBoxLayout()
            name = QLabel(label_text)
            name.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")
            value = QLabel(value_text)
            value.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE};")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.addWidget(name)
            row.addStretch()
            row.addWidget(value)
            layout.addLayout(row)

        layout.addStretch()

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def _on_back(self) -> None:
        if self._current_stage > 0:
            self._current_stage -= 1
            self._refresh_stage()

    def _on_next(self) -> None:
        stage_id = self._stages[self._current_stage][0]

        # Validate current stage before proceeding
        if stage_id == "credentials":
            if not self._state.nvidia_api_key_configured:
                QMessageBox.warning(
                    self,
                    "Missing Credentials",
                    "Please enter your NVIDIA NIM API key before continuing.",
                )
                return

        if self._current_stage < len(self._stages) - 1:
            self._current_stage += 1
            self._refresh_stage()
        else:
            # Finish
            self._finish_setup()

    def _on_cancel(self) -> None:
        reply = QMessageBox.question(
            self,
            "Cancel Setup?",
            "Are you sure you want to cancel setup? ARRC Desktop may not "
            "function correctly without completing configuration.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.reject()

    # ------------------------------------------------------------------
    # Stage-specific logic
    # ------------------------------------------------------------------

    def _on_api_key_changed(self) -> None:
        text = self._api_key_input.secret_text()
        self._state.nvidia_api_key_value = text
        self._state.nvidia_api_key_configured = bool(text)

        if text:
            masked = mask_secret(text)
            self._key_status.setText(f"Key configured: {masked}")
            self._key_status.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_SM};")
        else:
            self._key_status.setText("No API key configured")
            self._key_status.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")

    def _check_litellm_availability(self) -> None:
        import urllib.error
        import urllib.request

        url = self._litellm_url.text() or "http://localhost:4000"
        self._state.litellm_base_url = url

        try:
            req = urllib.request.Request(url.rstrip("/") + "/health", method="GET")
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                if resp.status == 200:
                    self._litellm_status.setText(f"LiteLLM reachable at {url}")
                    self._litellm_status.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_SM};")
                    self._state.litellm_available = True
                    return
        except (OSError, urllib.error.URLError, urllib.error.HTTPError, TimeoutError):
            pass

        self._litellm_status.setText(f"LiteLLM not reachable at {url}")
        self._litellm_status.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self._state.litellm_available = False

    def _refresh_runtime_checks(self) -> None:
        # Clear existing
        while self._runtime_results.count():
            child = self._runtime_results.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        # Use dependency manager for comprehensive checks
        if self.runtime_supervisor is not None:
            deps = self.runtime_supervisor.check_all_dependencies()
            mandatory = [
                "python3", "python3-yaml", "redis-server", "python3-pip",
                "pyyaml", "litellm", "pyside6"
            ]

            for dep_name in mandatory:
                health = deps.get(dep_name)
                if health is None:
                    continue

                # Determine if this dependency is critical for current distribution
                is_critical = health.spec.category in (
                    DependencyCategory.MANDATORY_SYSTEM,
                    DependencyCategory.MANDATORY_APP,
                    DependencyCategory.OPTIONAL_INTEGRATION if health.spec.name in ("litellm", "pyside6") else None
                )

                status = health.status.value
                is_ok = health.is_satisfied

                row = QHBoxLayout()
                row.setSpacing(12)

                dot = QLabel("●")
                if is_ok:
                    dot.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-weight: bold;")
                elif status == "missing":
                    dot.setStyleSheet(f"color: {ACCENT_ERROR}; font-weight: bold;")
                else:
                    dot.setStyleSheet(f"color: {ACCENT_WARNING}; font-weight: bold;")
                row.addWidget(dot)

                name = QLabel(health.spec.display_name)
                name.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};")
                row.addWidget(name)

                version = health.installed_version or health.detected_version or "—"
                detail_text = f"{status.replace('_', ' ').title()} • v{version}" if version != "—" else status.replace('_', ' ').title()
                if health.error_message:
                    detail_text += f" • {health.error_message[:50]}"

                detail = QLabel(detail_text)
                detail.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
                row.addWidget(detail)
                row.addStretch()
                self._runtime_results.addLayout(row)

                # Update state
                if health.spec.name == "redis-server":
                    self._state.redis_available = is_ok
                elif health.spec.name == "litellm":
                    self._state.litellm_available = is_ok
        else:
            # Fallback to old checks
            redis_check = check_redis(self._state.redis_host, self._state.redis_port)
            self._state.redis_available = redis_check.available

            row = QHBoxLayout()
            row.setSpacing(12)

            dot = QLabel("●")
            dot.setStyleSheet(f"color: {ACCENT_SUCCESS if redis_check.available else ACCENT_ERROR}; font-weight: bold;")
            row.addWidget(dot)

            name = QLabel("Redis")
            name.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};")
            row.addWidget(name)

            detail = QLabel(redis_check.detail)
            detail.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            row.addWidget(detail)
            row.addStretch()
            self._runtime_results.addLayout(row)

            # LiteLLM check
            row2 = QHBoxLayout()
            row2.setSpacing(12)

            dot2 = QLabel("●")
            dot2.setStyleSheet(f"color: {ACCENT_SUCCESS if self._state.litellm_available else ACCENT_ERROR}; font-weight: bold;")
            row2.addWidget(dot2)

            name2 = QLabel("LiteLLM")
            name2.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};")
            row2.addWidget(name2)

            detail2 = QLabel(
                f"Reachable at {self._state.litellm_base_url}"
                if self._state.litellm_available
                else f"Not reachable at {self._state.litellm_base_url}"
            )
            detail2.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
            row2.addWidget(detail2)
            row2.addStretch()
            self._runtime_results.addLayout(row2)

    def _refresh_kilo_status(self) -> None:
        kilo_installed = check_kilo_installation().available
        self._state.kilo_installed = kilo_installed
        self._state.kilo_binary_path = shutil.which("kilo") or shutil.which("kilocode") or ""

        if kilo_installed:
            self._kilo_status.setText(f"Kilo CLI detected: {self._state.kilo_binary_path}")
            self._kilo_status.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_BASE};")
        else:
            self._kilo_status.setText("Kilo CLI not found on PATH")
            self._kilo_status.setStyleSheet(f"color: {ACCENT_WARNING}; font-size: {FONT_SIZE_BASE};")

    def _refresh_mcp_status(self) -> None:
        configured = is_mcp_configured("arrc")
        self._state.arrc_mcp_configured = configured

        if configured:
            self._mcp_status.setText("MCP server configured for Kilo")
            self._mcp_status.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_BASE};")
        else:
            self._mcp_status.setText("MCP server not yet configured")
            self._mcp_status.setStyleSheet(f"color: {ACCENT_WARNING}; font-size: {FONT_SIZE_BASE};")

    def _run_verification(self) -> None:
        # Clear existing
        while self._verify_results.count():
            child = self._verify_results.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        # Use dependency manager for comprehensive final verification
        mandatory_ok = True
        optional_items = []

        if self.runtime_supervisor is not None:
            summary = self.runtime_supervisor.get_dependency_health_summary()
            mandatory_ok = summary.get("overall_ready", False)

            # Build detailed checks from dependency health
            for dep_name, detail in summary.get("details", {}).items():
                status = detail.get("status", "unknown")
                is_ok = status in ("healthy", "installed", "version_supported", "version_detected", "running")
                display_name = detail.get("display_name", dep_name)
                category = detail.get("category", "unknown")
                version = detail.get("installed_version") or detail.get("detected_version") or "—"
                error = detail.get("error_message", "")

                detail_text = f"{status.replace('_', ' ').title()} • v{version}"
                if error:
                    detail_text += f" • {error[:50]}"

                # Only mandatory deps affect overall pass
                is_mandatory = category in ("mandatory_system", "mandatory_app")

                checks = [
                    (display_name, is_ok, detail_text, is_mandatory)
                ]

                for check_name, passed, check_detail, is_critical in checks:
                    row = QHBoxLayout()
                    row.setSpacing(12)

                    dot = QLabel("●")
                    if passed:
                        dot.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-weight: bold;")
                    elif is_critical:
                        dot.setStyleSheet(f"color: {ACCENT_ERROR}; font-weight: bold;")
                    else:
                        dot.setStyleSheet(f"color: {ACCENT_WARNING}; font-weight: bold;")
                    row.addWidget(dot)

                    name_lbl = QLabel(f"{check_name} ({category.replace('_', ' ').title()})")
                    name_lbl.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};")
                    row.addWidget(name_lbl)

                    detail_lbl = QLabel(check_detail)
                    detail_lbl.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
                    row.addWidget(detail_lbl)
                    row.addStretch()
                    self._verify_results.addLayout(row)

        else:
            # Fallback to basic checks
            checks = [
                ("NVIDIA NIM API Key", self._state.nvidia_api_key_configured, "Configured" if self._state.nvidia_api_key_configured else "Missing", True),
                ("LiteLLM", self._state.litellm_available, "Available" if self._state.litellm_available else "Unavailable", True),
                ("Redis", self._state.redis_available, "Available" if self._state.redis_available else "Unavailable", True),
                ("Kilo CLI", self._state.kilo_installed, "Detected" if self._state.kilo_installed else "Not detected", False),
                ("MCP Integration", self._state.arrc_mcp_configured, "Configured" if self._state.arrc_mcp_configured else "Not configured", False),
            ]

            all_pass = all(c[1] for c in checks if c[3])  # Only mandatory

            for name, passed, detail, is_mandatory in checks:
                row = QHBoxLayout()
                row.setSpacing(12)

                dot = QLabel("●")
                if passed:
                    dot.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-weight: bold;")
                elif is_mandatory:
                    dot.setStyleSheet(f"color: {ACCENT_ERROR}; font-weight: bold;")
                else:
                    dot.setStyleSheet(f"color: {ACCENT_WARNING}; font-weight: bold;")
                row.addWidget(dot)

                name_lbl = QLabel(name)
                name_lbl.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};")
                row.addWidget(name_lbl)

                detail_lbl = QLabel(detail)
                detail_lbl.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
                row.addWidget(detail_lbl)
                row.addStretch()
                self._verify_results.addLayout(row)

            mandatory_ok = all_pass

        self._state.setup_complete = mandatory_ok

    def _finish_setup(self) -> None:
        """Save configuration and accept the dialog."""
        # Persist API key
        if self._state.nvidia_api_key_value:
            set_nvidia_api_key(self._state.nvidia_api_key_value)

        # Configure MCP if Kilo is installed
        if self._state.kilo_installed and self._state.kilo_binary_path:
            # The MCP server is a stdio Python module launched by Kilo.
            # The command must be a Python interpreter (sys.executable),
            # not the Kilo binary itself. Use the stdio server entry point.
            mcp_args = ["-m", "arrc.mcp.stdio_server"]
            mcp_env = {
                "ARRC_WORKSPACE_ROOT": str(PROJECT_ROOT),
            }
            configure_mcp_server(
                mcp_name="arrc",
                mcp_command=sys.executable,
                mcp_args=mcp_args,
                mcp_env=mcp_env,
            )
            self._state.arrc_mcp_configured = True

        save_setup_state(self._state)
        self.accept()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_setup_state(self) -> SetupState:
        """Return the final setup state after completion."""
        return self._state

    def is_complete(self) -> bool:
        """Return True if setup was completed successfully."""
        return self._state.setup_complete
