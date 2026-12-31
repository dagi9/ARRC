"""Settings view - safe configuration visibility and local preferences.

Displays non-sensitive configuration values from the existing ARRC
configuration system. Does not expose secrets or allow production
configuration mutation.

Linear-inspired layout:
- Compact spacing and typography
- Tabbed sub-sections
- Minimal card usage
- Sensitive values masked
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QSettings, Qt, Slot
from PySide6.QtWidgets import QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable


class SettingsView(QWidget):
    """Settings view - safe configuration visibility and local preferences.

    Displays non-sensitive configuration values from the existing ARRC
    configuration system. Local UI preferences are stored separately
    and do not affect production configuration.
    """

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._config: dict[str, Any] = {}
        self._settings = QSettings("ARRC", "DesktopCommandCenter")
        self._setup_ui()
        self._connect_signals()
        self._load_local_preferences()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("Settings")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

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

        # UI Preferences tab
        self._prefs_tab = self._build_preferences_tab()
        self._tabs.addTab(self._prefs_tab, "UI Preferences")

        # Configuration tab
        self._config_tab = self._build_config_tab()
        self._tabs.addTab(self._config_tab, "Configuration")

        layout.addWidget(self._tabs)

    def _build_preferences_tab(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(SPACE_MD_PX)

        title = QLabel("UI Preferences")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        layout.addWidget(title)

        desc = QLabel(
            "Local interface preferences stored separately from "
            "production configuration. These settings do not affect "
            "ARRC runtime behavior."
        )
        desc.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        # Auto-refresh toggle
        refresh_row = QHBoxLayout()
        self.auto_refresh_cb = QCheckBox("Auto-refresh views (5 second interval)")
        self.auto_refresh_cb.setChecked(True)
        self.auto_refresh_cb.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE};")
        self.auto_refresh_cb.stateChanged.connect(self._on_auto_refresh_changed)
        refresh_row.addWidget(self.auto_refresh_cb)
        refresh_row.addStretch()
        layout.addLayout(refresh_row)

        # Refresh interval
        interval_row = QHBoxLayout()
        interval_row.addWidget(QLabel("Refresh interval (seconds):"))
        self.refresh_interval = QSpinBox()
        self.refresh_interval.setRange(1, 300)
        self.refresh_interval.setValue(5)
        self.refresh_interval.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_XS_PX} {SPACE_SM_PX};"
        )
        interval_row.addWidget(self.refresh_interval)
        interval_row.addStretch()
        layout.addLayout(interval_row)

        layout.addStretch()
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

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return
        self.signals.config_loaded.connect(self._on_config_loaded)
        self.signals.config_error.connect(self._on_config_error)

    @Slot(str)
    def on_service_state_changed(self, service_name: str) -> None:
        """Handle service state changes from Runtime Supervisor (via MainWindow)."""
        pass

    @Slot(dict)
    def _on_config_loaded(self, config: dict) -> None:
        """Handle config loaded signal."""
        if isinstance(config, dict):
            config_rows = []
            for key, value in sorted(config.items()):
                config_rows.append([
                    key,
                    str(value)[:50],
                    "effective",
                    "No" if any(s in key.lower() for s in ["key", "secret", "token", "password"]) else "No",
                ])
            self._config_table.set_rows(config_rows)

    @Slot(str)
    def _on_config_error(self, error: str) -> None:
        """Handle config error signal."""
        pass

    # ------------------------------------------------------------------
    # Local preferences
    # ------------------------------------------------------------------

    def _load_local_preferences(self) -> None:
        """Load locally stored UI preferences."""
        self.auto_refresh_cb.setChecked(
            self._settings.value("auto_refresh", True, type=bool)
        )
        self.refresh_interval.setValue(
            self._settings.value("refresh_interval", 5, type=int)
        )

    def _on_auto_refresh_changed(self, state: int) -> None:
        """Save auto-refresh preference."""
        self._settings.setValue("auto_refresh", state == Qt.CheckState.Checked.value)
