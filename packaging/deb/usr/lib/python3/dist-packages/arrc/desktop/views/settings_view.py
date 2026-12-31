"""Settings view - safe configuration visibility and local preferences.

Displays non-sensitive configuration values from the existing ARRC
configuration system. Does not expose secrets or allow production
configuration mutation.
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QSettings, Qt, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from arrc.desktop.core.backend_adapter import extract_error_message
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.theme import Theme
from arrc.desktop.styles.tokens import *  # noqa: F401,F403
from arrc.desktop.widgets.empty_state import EmptyState


class SettingsView(QWidget):
    """Settings view - safe configuration visibility and local preferences.

    Displays non-sensitive configuration values from the existing ARRC
    configuration system. Local UI preferences are stored separately
    and do not affect production configuration.
    """

    def __init__(self, backend_client=None, signals: Optional[Any] = None, parent=None) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals
        self._config: dict[str, Any] = {}
        self._settings = QSettings("ARRC", "DesktopCommandCenter")
        self._setup_ui()
        self._connect_signals()
        self._load_local_preferences()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(20)

        # Header
        header = QHBoxLayout()
        title = QLabel("Settings")
        title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL2}; font-weight: {FONT_WEIGHT_BOLD};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)

        # Scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"QScrollArea {{ background-color: {BG_APP}; border: none; }}")

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(20)

        # Configuration section
        config_card = QFrame()
        config_card.setObjectName("metric_card")
        config_card.setStyleSheet(Theme.table_stylesheet())
        config_layout = QVBoxLayout(config_card)
        config_layout.setContentsMargins(16, 14, 16, 14)
        config_layout.setSpacing(12)

        config_title = QLabel("Configuration (Read-Only)")
        config_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        config_layout.addWidget(config_title)

        config_note = QLabel("Values shown below are read from the existing ARRC configuration. "
                            "Sensitive values (API keys, tokens, passwords) are never displayed.")
        config_note.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        config_note.setWordWrap(True)
        config_layout.addWidget(config_note)

        self.config_grid = QGridLayout()
        self.config_grid.setSpacing(12)
        config_layout.addLayout(self.config_grid)

        self.config_empty = EmptyState(
            "No configuration data",
            "Configuration data is not currently available.",
        )
        self.config_empty.hide()
        config_layout.addWidget(self.config_empty)

        layout.addWidget(config_card)

        # Local preferences section
        pref_card = QFrame()
        pref_card.setObjectName("metric_card")
        pref_card.setStyleSheet(Theme.table_stylesheet())
        pref_layout = QVBoxLayout(pref_card)
        pref_layout.setContentsMargins(16, 14, 16, 14)
        pref_layout.setSpacing(12)

        pref_title = QLabel("Desktop Preferences")
        pref_title.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};")
        pref_layout.addWidget(pref_title)

        # Refresh interval
        refresh_layout = QHBoxLayout()
        refresh_layout.addWidget(QLabel("Refresh interval (seconds):"))
        self.refresh_spin = QSpinBox()
        self.refresh_spin.setRange(5, 300)
        self.refresh_spin.setValue(5)
        self.refresh_spin.setStyleSheet(
            f"background-color: {BG_INPUT}; color: {FG_TEXT}; border: {BORDER_WIDTH} solid {BORDER_INPUT}; border-radius: {BORDER_RADIUS_MD}; padding: {SPACE_SM} {SPACE_MD};"
        )
        self.refresh_spin.valueChanged.connect(self._save_local_preferences)
        refresh_layout.addWidget(self.refresh_spin)
        refresh_layout.addStretch()
        pref_layout.addLayout(refresh_layout)

        # Auto-refresh toggle
        self.auto_refresh_cb = QCheckBox("Enable automatic refresh")
        self.auto_refresh_cb.setChecked(True)
        self.auto_refresh_cb.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE};")
        self.auto_refresh_cb.stateChanged.connect(self._save_local_preferences)
        pref_layout.addWidget(self.auto_refresh_cb)

        layout.addWidget(pref_card)
        layout.addWidget(scroll)

        # Error label
        self.error_label = QLabel("")
        self.error_label.setStyleSheet(f"color: {ACCENT_ERROR}; font-size: {FONT_SIZE_SM};")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        # Add scroll area to content
        scroll.setWidget(content)

    def _connect_signals(self) -> None:
        """Connect backend signals to view slots."""
        if self.signals is None:
            return
        self.signals.config_loaded.connect(self.on_config_loaded)
        self.signals.config_error.connect(self.on_config_error)

    # ------------------------------------------------------------------
    # Slots
    # ------------------------------------------------------------------

    @Slot(dict)
    def on_config_loaded(self, config: dict[str, Any]) -> None:
        """Handle configuration values from backend."""
        self._config = config
        self.error_label.hide()
        self._populate_config_grid(config)

    @Slot(str)
    def on_config_error(self, error: str) -> None:
        """Handle config load error."""
        self.error_label.setText(f"Failed to load configuration: {error}")
        self.error_label.show()

    # ------------------------------------------------------------------
    # UI helpers
    # ------------------------------------------------------------------

    def _populate_config_grid(self, config: dict[str, Any]) -> None:
        """Populate the configuration grid."""
        # Clear existing
        while self.config_grid.count():
            child = self.config_grid.takeAt(0)
            if child.widget():
                child.widget().deleteLater()

        if not config:
            self.config_empty.show()
            return

        self.config_empty.hide()

        row = 0
        for key, value in sorted(config.items()):
            key_label = QLabel(key.replace("_", " ").title())
            key_label.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};")
            key_label.setWordWrap(True)

            value_label = QLabel(str(value))
            value_label.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_BASE}; font-family: monospace;")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
            )

            self.config_grid.addWidget(key_label, row, 0)
            self.config_grid.addWidget(value_label, row, 1)
            row += 1

        self.config_grid.setColumnStretch(1, 1)

    # ------------------------------------------------------------------
    # Local preferences
    # ------------------------------------------------------------------

    def _load_local_preferences(self) -> None:
        """Load local desktop preferences."""
        refresh = self._settings.value("refresh_interval", 5, type=int)
        auto_refresh = self._settings.value("auto_refresh", True, type=bool)
        self.refresh_spin.setValue(refresh)
        self.auto_refresh_cb.setChecked(auto_refresh)

    def _save_local_preferences(self) -> None:
        """Save local desktop preferences."""
        self._settings.setValue("refresh_interval", self.refresh_spin.value())
        self._settings.setValue("auto_refresh", self.auto_refresh_cb.isChecked())

    def get_refresh_interval(self) -> int:
        """Return the configured refresh interval in seconds."""
        return self.refresh_spin.value()

    def is_auto_refresh_enabled(self) -> bool:
        """Return whether automatic refresh is enabled."""
        return self.auto_refresh_cb.isChecked()
