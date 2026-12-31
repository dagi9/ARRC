"""Setup wizard for ARRC Desktop Command Center.

Guides the user through initial configuration:
1. Welcome and environment check
2. NVIDIA NIM credentials
3. LiteLLM configuration validation
4. Runtime dependency verification
5. Kilo installation detection
6. Automatic ARRC MCP configuration
7. MCP connection verification
8. Final readiness confirmation

The wizard is non-modal and emits setup_completed signal when done.
"""

from __future__ import annotations

import shutil
import sys
from typing import Any

from PySide6.QtCore import Qt, QTimer, Slot, Signal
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
    EnvironmentCheck,
    build_setup_state,
    check_kilo_config_dir,
    check_kilo_installation,
    check_litellm,
    check_redis,
    configure_mcp_server,
    ensure_kilo_agent_config,
    ensure_kilo_mcp_configured,
    ensure_kilo_provider_configured,
    is_mcp_configured,
    resolve_kilo_config_path,
    mask_secret,
    read_secret_env,
    save_setup_state,
    set_litellm_master_key,
    set_nvidia_api_key,
)
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403


class _RevealingLineEdit(QWidget):
    """Secret input field with a reveal toggle."""

    textChanged = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._revealed = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_SM_PX)

        self._edit = QLineEdit(self)
        self._edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._edit.textChanged.connect(self.textChanged)
        layout.addWidget(self._edit, stretch=1)

        self._reveal_btn = QPushButton("Show", self)
        self._reveal_btn.setObjectName("secondary_btn")
        self._reveal_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reveal_btn.setMaximumWidth(64)
        self._reveal_btn.setFixedHeight(32)
        self._reveal_btn.clicked.connect(self._toggle_reveal)
        layout.addWidget(self._reveal_btn)

        self.setMinimumWidth(420)

    def _toggle_reveal(self) -> None:
        self._revealed = not self._revealed
        self._edit.setEchoMode(
            QLineEdit.EchoMode.Normal if self._revealed else QLineEdit.EchoMode.Password
        )
        self._reveal_btn.setText("Hide" if self._revealed else "Show")

    def text(self) -> str:
        return self._edit.text()

    def setText(self, value: str) -> None:  # noqa: N802 - Qt naming
        self._edit.setText(value)

    def setPlaceholderText(self, text: str) -> None:  # noqa: N802 - Qt naming
        self._edit.setPlaceholderText(text)

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._edit.setFocus()
        super().focusInEvent(event)

    def secret_text(self) -> str:
        """Return the current text value."""
        return self._edit.text()


class SetupWizard(QDialog):
    """First-run setup wizard dialog.

    Walks the user through configuring ARRC Desktop for first use.
    The wizard is non-modal and emits setup_completed signal when done.
    """

    setup_completed = Signal(bool)  # True if completed successfully, False if cancelled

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
        self.setModal(False)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.setMinimumSize(800, 560)
        self.resize(900, 620)

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {BG_APP};
                color: {FG_TEXT};
                font-family: '{FONT_FAMILY}';
                font-size: {FONT_SIZE_BASE};
            }}
            QWidget#wizard_header {{
                background-color: {BG_PANEL};
                border-bottom: {BORDER_WIDTH} solid {BORDER_SUBTLE};
            }}
            QWidget#wizard_content {{
                background-color: {BG_CARD};
            }}
            QWidget#wizard_button_bar {{
                background-color: {BG_PANEL};
                border-top: {BORDER_WIDTH} solid {BORDER_SUBTLE};
            }}
            QLabel#wizard_stage_title {{
                color: {FG_TEXT};
                font-size: {FONT_SIZE_XL};
                font-weight: {FONT_WEIGHT_SEMIBOLD};
            }}
            QLabel#wizard_stage_subtitle {{
                color: {FG_TEXT_MUTED};
                font-size: {FONT_SIZE_SM};
            }}
            QPushButton#wizard_back {{
                background-color: {BG_INPUT};
                color: {FG_TEXT};
                border: {BORDER_WIDTH} solid {BORDER_INPUT};
                border-radius: {BORDER_RADIUS_MD};
                padding: {SPACE_SM} {SPACE_MD};
                font-size: {FONT_SIZE_BASE};
                font-weight: {FONT_WEIGHT_MEDIUM};
            }}
            QPushButton#wizard_back:hover {{
                background-color: {BG_HOVER};
            }}
            QPushButton#wizard_next {{
                background-color: {ACCENT_PRIMARY};
                color: #FFFFFF;
                border: none;
                border-radius: {BORDER_RADIUS_MD};
                padding: {SPACE_SM} {SPACE_MD};
                font-size: {FONT_SIZE_BASE};
                font-weight: {FONT_WEIGHT_MEDIUM};
            }}
            QPushButton#wizard_next:hover {{
                background-color: {ACCENT_PRIMARY_HOVER};
            }}
            QPushButton#wizard_next:disabled {{
                background-color: {BG_HOVER};
                color: {FG_TEXT_MUTED};
            }}
            """
        )

        self._state = build_setup_state()
        self._current_stage = 0
        self._setup_complete = False
        self._api_key_input: _RevealingLineEdit | None = None
        self._litellm_api_key_input: _RevealingLineEdit | None = None
        self._bootstrap_running = False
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
        if self.runtime_supervisor is not None:
            self.runtime_supervisor.bootstrap_progress.connect(self._on_bootstrap_progress)
            self.runtime_supervisor.bootstrap_completed.connect(self._on_bootstrap_completed)
            if hasattr(self.runtime_supervisor, "service_started"):
                self.runtime_supervisor.service_started.connect(self._on_service_event)
                self.runtime_supervisor.service_failed.connect(self._on_service_event)
        QTimer.singleShot(3000, self._refresh_live_stage)
        self._refresh_stage()

    @Slot(str, bool)
    def _on_service_event(self, *_args) -> None:
        """Refresh live status stages when services change state."""
        QTimer.singleShot(500, self._refresh_live_stage)

    def _refresh_live_stage(self) -> None:
        """Re-render status pages that depend on live service checks."""
        if not self.isVisible():
            return
        stage_id = self._stages[self._current_stage][0]
        if stage_id in ("welcome", "runtime", "verify"):
            self._refresh_stage()
            QTimer.singleShot(3000, self._refresh_live_stage)

    def _stage_subtitle_text(self, stage_id: str) -> str:
        """Return the subtitle text for a given stage ID."""
        subtitles = {
            "welcome": "Welcome to ARRC Desktop Command Center",
            "credentials": "Provide your NVIDIA NIM API key",
            "bootstrap": "Install required runtime dependencies automatically",
            "lite_llm": "Configure the LiteLLM gateway",
            "runtime": "Verify runtime dependencies",
            "kilo": "Detect Kilo CLI installation",
            "mcp": "Configure ARRC MCP server in Kilo",
            "verify": "Check connectivity before finishing",
            "complete": "Setup is complete",
        }
        return subtitles.get(stage_id, "")


    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Header area
        header = QWidget()
        header.setObjectName("wizard_header")
        header.setStyleSheet(
            f"QWidget#wizard_header {{ background-color: {BG_PANEL}; border-bottom: {BORDER_WIDTH} solid {BORDER_SUBTLE}; }}"
        )
        header.setFixedHeight(90)
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(SPACE_LG_PX, SPACE_MD_PX, SPACE_LG_PX, SPACE_MD_PX)
        header_layout.setSpacing(4)

        self._stage_title = QLabel("Welcome")
        self._stage_title.setObjectName("wizard_stage_title")
        self._stage_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )

        self._stage_subtitle = QLabel("")
        self._stage_subtitle.setObjectName("wizard_stage_subtitle")
        self._stage_subtitle.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};"
        )

        header_layout.addWidget(self._stage_title)
        header_layout.addWidget(self._stage_subtitle)
        layout.addWidget(header)

        # Progress bar
        self._progress = QProgressBar()
        self._progress.setObjectName("wizard_progress")
        self._progress.setRange(0, len(self._stages))
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setStyleSheet(
            f"QProgressBar {{ border: {BORDER_WIDTH} solid {BORDER_SUBTLE}; border-radius: {BORDER_RADIUS_MD}; background-color: {BG_INPUT}; }} "
            f"QProgressBar::chunk {{ background-color: {ACCENT_PRIMARY}; border-radius: {BORDER_RADIUS_MD}; }}"
        )
        layout.addWidget(self._progress)

        # Content area
        self._content = QWidget()
        self._content.setObjectName("wizard_content")
        self._content.setStyleSheet(f"QWidget#wizard_content {{ background-color: {BG_CARD}; }}")
        self._content_layout = QVBoxLayout(self._content)
        self._content_layout.setContentsMargins(SPACE_LG_PX, SPACE_MD_PX, SPACE_LG_PX, SPACE_LG_PX)
        self._content_layout.setSpacing(SPACE_MD_PX)
        layout.addWidget(self._content, stretch=1)

        # Button area
        self._button_bar = QWidget()
        self._button_bar.setObjectName("wizard_button_bar")
        self._button_bar.setStyleSheet(
            f"QWidget#wizard_button_bar {{ background-color: {BG_PANEL}; border-top: {BORDER_WIDTH} solid {BORDER_SUBTLE}; }}"
        )
        self._button_bar.setFixedHeight(70)
        button_layout = QHBoxLayout(self._button_bar)
        button_layout.setContentsMargins(SPACE_LG_PX, SPACE_MD_PX, SPACE_LG_PX, SPACE_MD_PX)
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
        self._next_btn.clicked.connect(self._on_next)
        button_layout.addWidget(self._next_btn)

        layout.addWidget(self._button_bar)

    # ------------------------------------------------------------------
    # UI construction - View construction
    # ------------------------------------------------------------------

    def _clear_layout(self, layout) -> None:
        """Remove and delete all widgets and nested layouts."""
        while layout.count():
            child = layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
            sub_layout = child.layout()
            if sub_layout is not None:
                self._clear_layout(sub_layout)
                sub_layout.deleteLater()

    def _refresh_stage(self) -> None:
        """Render the current stage."""
        self._clear_layout(self._content_layout)
        self._api_key_input = None
        self._litellm_api_key_input = None

        stage_id, stage_title = self._stages[self._current_stage]
        self._stage_title.setText(stage_title)
        self._stage_subtitle.setText(self._stage_subtitle_text(stage_id))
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

        title = QLabel("Welcome to ARRC Desktop Command Center")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_BOLD};"
        )
        layout.addWidget(title)

        sub = QLabel(
            "Welcome to ARRC Desktop Command Center. We'll set up ARRC to connect with your tools and services. "
            "We'll check your environment, configure credentials, and connect to Kilo for agent orchestration."
        )
        sub.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        sub.setWordWrap(True)
        layout.addWidget(sub)
        layout.addSpacing(SPACE_XL_PX)

        # Environment check list
        checks_label = QLabel("Environment Checks")
        checks_label.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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
            row.setSpacing(SPACE_MD_PX)

            status_dot = QLabel("●")
            if check.available:
                status_dot.setStyleSheet(f"color: {ACCENT_SUCCESS}; font-weight: bold;")
            else:
                status_dot.setStyleSheet(f"color: {ACCENT_ERROR}; font-weight: bold;")

            name_label = QLabel(check.name)
            name_label.setStyleSheet(
                f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};"
            )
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
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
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
        layout.addSpacing(SPACE_MD_PX)

        self._api_key_input = _RevealingLineEdit()
        self._api_key_input.setPlaceholderText("nvapi-...")
        self._api_key_input.setText(self._state.nvidia_api_key_value)
        self._api_key_input.setMinimumWidth(400)
        self._api_key_input.textChanged.connect(self._on_api_key_changed)
        layout.addWidget(self._api_key_input)

        masked = mask_secret(self._state.nvidia_api_key_value)
        self._key_status = QLabel(
            "No API key configured" if not masked else f"Key configured: {masked}"
        )
        self._key_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._key_status)

        layout.addStretch()

    def _render_bootstrap(self) -> None:
        """Render the automated bootstrap stage."""
        layout = self._content_layout

        title = QLabel("Automated Dependency Bootstrap")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "ARRC will automatically detect and install mandatory runtime "
            "dependencies (Redis, LiteLLM) on Debian-based systems. For other "
            "distributions, manual installation instructions will be provided."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(SPACE_LG_PX)

        # Progress bar for bootstrap
        self._bootstrap_progress = QProgressBar()
        self._bootstrap_progress.setRange(0, 100)
        self._bootstrap_progress.setValue(0)
        self._bootstrap_progress.setTextVisible(True)
        self._bootstrap_progress.setStyleSheet(
            f"QProgressBar {{ border: {BORDER_WIDTH} solid {BORDER_SUBTLE}; border-radius: {BORDER_RADIUS_MD}; background-color: {BG_INPUT}; }}"
            f"QProgressBar::chunk {{ background-color: {ACCENT_PRIMARY}; border-radius: {BORDER_RADIUS_MD}; }}"
        )
        layout.addWidget(self._bootstrap_progress)

        self._bootstrap_status = QLabel("Ready to start bootstrap...")
        self._bootstrap_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._bootstrap_status)

        self._bootstrap_details = QVBoxLayout()
        layout.addLayout(self._bootstrap_details)
        layout.addStretch()

        if self.runtime_supervisor is not None:
            QTimer.singleShot(100, self._start_bootstrap)

    def _start_bootstrap(self) -> None:
        """Start the bootstrap process."""
        if self.runtime_supervisor is None:
            self._bootstrap_status.setText("Runtime Supervisor not available")
            self._bootstrap_status.setStyleSheet(
                f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};"
            )
            return

        if self._bootstrap_running:
            return
        self._bootstrap_running = True
        self._bootstrap_status.setText("Starting bootstrap...")
        self._bootstrap_progress.setValue(0)
        self.runtime_supervisor.run_bootstrap(interactive=False)

    @Slot(str, int)
    def _on_bootstrap_progress(self, step: str, progress: int) -> None:
        """Handle bootstrap progress from the supervisor worker thread."""
        if not hasattr(self, "_bootstrap_progress"):
            return
        self._bootstrap_progress.setValue(progress)
        self._bootstrap_status.setText(step)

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

    @Slot(bool, dict)
    def _on_bootstrap_completed(self, success: bool, result: dict) -> None:
        """Handle bootstrap completion without ending the wizard."""
        self._bootstrap_running = False
        if not hasattr(self, "_bootstrap_status"):
            return
        if success:
            self._bootstrap_status.setText("Bootstrap completed successfully!")
            self._bootstrap_status.setStyleSheet(
                f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_SM};"
            )
            self._bootstrap_progress.setValue(100)
            if hasattr(self._state, "restore_state"):
                self._state.restore_state(result.get("state", {}))
        else:
            self._bootstrap_status.setText(
                f"Bootstrap failed: {result.get('error', 'Unknown error')}"
            )
            self._bootstrap_status.setStyleSheet(
                f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};"
            )

    def _render_lite_llm(self) -> None:
        """Render the LiteLLM configuration stage."""
        layout = self._content_layout

        title = QLabel("LiteLLM Configuration")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "ARRC uses LiteLLM as its LLM gateway. Please configure your "
            "API key and model settings below."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(SPACE_LG_PX)

        # API Key input
        self._litellm_api_key_input = _RevealingLineEdit()
        self._litellm_api_key_input.setPlaceholderText("sk-...")
        self._litellm_api_key_input.setText(self._state.litellm_api_key_value)
        self._litellm_api_key_input.setMinimumWidth(400)
        self._litellm_api_key_input.textChanged.connect(self._on_litellm_key_changed)
        layout.addWidget(self._litellm_api_key_input)

        masked = mask_secret(self._state.litellm_api_key_value)
        self._litellm_status = QLabel(
            f"No API key configured" if not masked else f"Key configured: {masked}"
        )
        self._litellm_status.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        layout.addWidget(self._litellm_status)

        layout.addStretch()

    def _on_litellm_key_changed(self, text: str) -> None:
        """Handle LiteLLM key input change."""
        self._state.litellm_api_key_value = text
        if self._litellm_api_key_input is not None:
            masked = mask_secret(text)
            self._litellm_status.setText(
                "No API key configured" if not masked else f"Key configured: {masked}"
            )

    def _render_runtime(self) -> None:
        """Render the runtime dependencies stage."""
        layout = self._content_layout

        title = QLabel("Runtime Dependencies")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "ARRC requires the following runtime dependencies to be installed:"
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # Dependency list
        checks = [
            check_redis(self._state.redis_host, self._state.redis_port),
            check_litellm(self._state.litellm_base_url),
            check_kilo_installation(),
            check_kilo_config_dir(),
        ]

        for check in checks:
            row = QHBoxLayout()
            row.setSpacing(SPACE_MD_PX)

            dot = QLabel("●")
            dot.setStyleSheet(
                f"color: {ACCENT_SUCCESS if check.available else ACCENT_ERROR}; font-weight: bold;"
            )
            row.addWidget(dot)

            name_label = QLabel(check.name)
            name_label.setStyleSheet(
                f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};"
            )
            row.addWidget(name_label)

            desc_label = QLabel(check.detail)
            desc_label.setStyleSheet(
                f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};"
            )
            row.addWidget(desc_label)
            row.addStretch()
            layout.addLayout(row)

        layout.addStretch()

    def _render_kilo(self) -> None:
        """Render the Kilo installation stage."""
        layout = self._content_layout

        title = QLabel("Kilo CLI Installation")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "Kilo CLI is used for agent orchestration. It can be installed "
            "via pip or downloaded from the official website."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(SPACE_LG_PX)

        kilo_check = check_kilo_installation()
        self._state.kilo_installed = kilo_check.available
        self._state.kilo_binary_path = kilo_check.detail if kilo_check.available else ""
        config_check = check_kilo_config_dir()

        self._kilo_status = QLabel(
            f"● {kilo_check.detail}" if kilo_check.available else f"● {kilo_check.detail}"
        )
        self._kilo_status.setStyleSheet(
            f"color: {ACCENT_SUCCESS if kilo_check.available else ACCENT_ERROR}; "
            f"font-size: {FONT_SIZE_SM};"
        )
        layout.addWidget(self._kilo_status)

        config_status = QLabel(
            f"● Kilo config directory: {config_check.detail}"
        )
        config_status.setStyleSheet(
            f"color: {ACCENT_SUCCESS if config_check.available else FG_TEXT_MUTED}; "
            f"font-size: {FONT_SIZE_SM};"
        )
        layout.addWidget(config_status)

        layout.addStretch()

    def _render_mcp(self) -> None:
        """Render the MCP configuration stage."""
        layout = self._content_layout

        title = QLabel("MCP Configuration")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "ARRC connects to Kilo via the MCP (Model Context Protocol) "
            "for agent orchestration. Please verify the MCP configuration."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(SPACE_LG_PX)

        configured = is_mcp_configured()
        if not configured:
            configured, _, _ = ensure_kilo_mcp_configured()
        ensure_kilo_provider_configured()
        ensure_kilo_agent_config()
        self._state.arrc_mcp_configured = configured
        self._mcp_status = QLabel(
            "● ARRC MCP server is configured in Kilo"
            if configured
            else "● ARRC MCP server is not configured"
        )
        self._mcp_status.setStyleSheet(
            f"color: {ACCENT_SUCCESS if configured else ACCENT_WARNING}; "
            f"font-size: {FONT_SIZE_SM};"
        )
        layout.addWidget(self._mcp_status)

        config_path_label = QLabel(
            f"Kilo config: {resolve_kilo_config_path()}"
            " — restart Kilo after changing this configuration."
        )
        config_path_label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};"
        )
        config_path_label.setWordWrap(True)
        layout.addWidget(config_path_label)

        configure_btn = QPushButton("Reconfigure ARRC MCP Server")
        configure_btn.setObjectName("secondary_btn")
        configure_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        configure_btn.clicked.connect(self._on_configure_mcp)
        layout.addWidget(configure_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        layout.addStretch()

    def _on_configure_mcp(self) -> None:
        """Register the ARRC MCP server in Kilo configuration."""
        configured, changed, message = ensure_kilo_mcp_configured()
        ensure_kilo_provider_configured()
        ensure_kilo_agent_config()
        if not configured:
            self._mcp_status.setText(f"● Failed to configure MCP: {message}")
            self._mcp_status.setStyleSheet(
                f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};"
            )
            return
        self._state.arrc_mcp_configured = True
        self._mcp_status.setText("● ARRC MCP server is configured in Kilo")
        self._mcp_status.setStyleSheet(
            f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_SM};"
        )

    def _render_verify(self) -> None:
        """Render the verification stage."""
        layout = self._content_layout

        title = QLabel("Verification")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "All configuration has been validated. Click 'Finish' to complete setup."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addSpacing(SPACE_LG_PX)

        # Status table with live checks
        verify_rows = [
            ("System Health", check_redis(self._state.redis_host, self._state.redis_port)),
            ("Backend Connection", check_litellm(self._state.litellm_base_url)),
            (
                "MCP Connection",
                EnvironmentCheck(
                    name="MCP Connection",
                    available=is_mcp_configured(),
                    detail="ARRC MCP configured" if is_mcp_configured() else "ARRC MCP not configured",
                ),
            ),
        ]
        for label_text, check in verify_rows:
            row = QHBoxLayout()
            row.setSpacing(SPACE_MD_PX)

            label = QLabel(label_text)
            label.setStyleSheet(
                f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_MEDIUM};"
            )
            row.addWidget(label)

            status = QLabel(
                f"● {check.detail}" if check.available else f"● {check.detail}"
            )
            status.setStyleSheet(
                f"color: {ACCENT_SUCCESS if check.available else ACCENT_ERROR}; "
                f"font-size: {FONT_SIZE_SM};"
            )
            row.addWidget(status)
            row.addStretch()
            layout.addLayout(row)

        layout.addStretch()

    def _render_complete(self) -> None:
        """Render the completion stage."""
        layout = self._content_layout

        title = QLabel("Setup Complete")
        title.setStyleSheet(
            f"color: {ACCENT_SUCCESS}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_BOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "ARRC Desktop Command Center is now configured and ready to use."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE};")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        layout.addStretch()

    # ------------------------------------------------------------------
    # Stage navigation
    # ------------------------------------------------------------------

    def _on_back(self) -> None:
        """Handle back button click."""
        if self._current_stage > 0:
            self._current_stage -= 1
            self._refresh_stage()

    def _on_next(self) -> None:
        """Handle next/finish button click."""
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
            self._finish_setup()

    def _finish_setup(self) -> None:
        """Save configuration and accept the dialog."""
        configured, _, _ = ensure_kilo_mcp_configured()
        self._state.arrc_mcp_configured = configured
        self._state.setup_complete = True
        save_setup_state(self._state)
        self._setup_complete = True
        self.setup_completed.emit(True)
        self.accept()

    def _on_cancel(self) -> None:
        """Handle cancel button click."""
        self.setup_completed.emit(False)
        self.reject()


    def _on_api_key_changed(self, text: str) -> None:
        """Handle API key input change."""
        self._state.nvidia_api_key_value = text
        self._state.nvidia_api_key_configured = bool(text.strip())
        if self._api_key_input is not None and hasattr(self, "_key_status"):
            masked = mask_secret(text)
            self._key_status.setText(
                "No API key configured" if not masked else f"Key configured: {masked}"
            )

    def get_setup_state(self) -> SetupState:
        """Return the final setup state after completion."""
        return self._state

    def is_complete(self) -> bool:
        """Return True if setup was completed successfully."""
        return self._state.setup_complete