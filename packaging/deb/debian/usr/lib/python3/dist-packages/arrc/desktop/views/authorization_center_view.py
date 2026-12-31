"""Authorization Center — Human authorization interface.

ARRC is autonomous, but consequential actions require clear
authorization boundaries. This view displays pending authorization
requests and allows users to approve or reject them.

Every request explains:
- What action is proposed
- Why it is needed
- Which subsystem initiated it
- Which objective it belongs to
- What resources are affected
- Potential consequences
- Whether the action is reversible

A missing response is NOT treated as approval.

Linear-inspired layout:
- Compact spacing and typography
- Minimal card usage
- Restrained warning colors (not bright yellow)
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from arrc.desktop.core.backend_client import BackendClient
from arrc.desktop.core.signals import BackendSignals
from arrc.desktop.styles.design_tokens import *  # noqa: F401,F403
from arrc.desktop.styles.theme import Theme
from arrc.desktop.widgets.components.data_table import DataTable


class AuthorizationCenterView(QWidget):
    """Human authorization center view."""

    def __init__(
        self,
        backend_client: Optional[BackendClient] = None,
        signals: Optional[BackendSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.backend_client = backend_client
        self.signals = signals

        self._pending_requests: list[dict] = []
        self._setup_ui()
        self._connect_signals()
        self._start_refresh()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX, SPACE_LG_PX)
        layout.setSpacing(SPACE_MD_PX)

        # Header
        header = QHBoxLayout()
        title = QLabel("Authorization Center")
        title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_XL}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        subtitle = QLabel("Human authorization for consequential actions")
        subtitle.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        layout.addWidget(subtitle)

        # Notice (warning card)
        notice = QFrame()
        notice.setObjectName("notice")
        notice.setStyleSheet(
            f"""
            QFrame#notice {{
                background-color: {BG_HOVER};
                border: {BORDER_WIDTH} solid {ACCENT_WARNING};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        notice_layout = QVBoxLayout(notice)
        notice_layout.setContentsMargins(16, 14, 16, 14)
        notice_layout.setSpacing(SPACE_SM_PX)

        notice_title = QLabel("Authorization Policy")
        notice_title.setStyleSheet(
            f"color: {ACCENT_WARNING}; font-size: {FONT_SIZE_BASE}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        notice_layout.addWidget(notice_title)

        notice_text = QLabel(
            "A missing response is NOT treated as approval. "
            "You must explicitly approve or reject each request. "
            "Authorization decisions are recorded through ELRS audit mechanisms."
        )
        notice_text.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM};")
        notice_text.setWordWrap(True)
        notice_layout.addWidget(notice_text)

        layout.addWidget(notice)

        # Pending authorization requests (single card)
        requests_card = QFrame()
        requests_card.setObjectName("requests_card")
        requests_card.setStyleSheet(
            f"""
            QFrame#requests_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        req_layout = QVBoxLayout(requests_card)
        req_layout.setContentsMargins(16, 14, 16, 14)
        req_layout.setSpacing(SPACE_MD_PX)

        req_title = QLabel("Pending Authorization Requests")
        req_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        req_layout.addWidget(req_title)

        self._requests_table = DataTable(
            columns=["Request ID", "Action", "Subsystem", "Objective", "Resources", "Status"],
            row_height=40,
        )
        req_layout.addWidget(self._requests_table)

        # Action buttons (compact row, no card)
        btn_row = QHBoxLayout()
        self._approve_btn = QPushButton("Approve Selected")
        self._approve_btn.setEnabled(False)
        self._approve_btn.clicked.connect(self._on_approve)
        self._reject_btn = QPushButton("Reject Selected")
        self._reject_btn.setEnabled(False)
        self._reject_btn.clicked.connect(self._on_reject)
        self._refresh_btn = QPushButton("Refresh")
        self._refresh_btn.clicked.connect(self._refresh_data)
        btn_row.addWidget(self._approve_btn)
        btn_row.addWidget(self._reject_btn)
        btn_row.addStretch()
        btn_row.addWidget(self._refresh_btn)
        req_layout.addLayout(btn_row)

        layout.addWidget(requests_card)

        # Authorization history (compact card)
        history_card = QFrame()
        history_card.setObjectName("history_card")
        history_card.setStyleSheet(
            f"""
            QFrame#history_card {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: {BORDER_RADIUS_MD};
            }}
            """
        )
        hist_layout = QVBoxLayout(history_card)
        hist_layout.setContentsMargins(16, 14, 16, 14)
        hist_layout.setSpacing(SPACE_MD_PX)

        hist_title = QLabel("Authorization History")
        hist_title.setStyleSheet(
            f"color: {FG_TEXT}; font-size: {FONT_SIZE_LG}; font-weight: {FONT_WEIGHT_SEMIBOLD};"
        )
        hist_layout.addWidget(hist_title)

        self._history_table = DataTable(
            columns=["Request ID", "Action", "Decision", "Decided By", "Timestamp"],
            row_height=36,
        )
        hist_layout.addWidget(self._history_table)

        layout.addWidget(history_card)

    # ------------------------------------------------------------------
    # Signals
    # ------------------------------------------------------------------

    def _connect_signals(self) -> None:
        if self.signals is None:
            return
        self.signals.authorization_requests_loaded.connect(self.on_authorization_requests_loaded)
        self.signals.authorization_requests_error.connect(self.on_authorization_requests_error)
        self.signals.audit_loaded.connect(self.on_authorization_history_loaded)
        self.signals.audit_error.connect(self.on_authorization_history_error)

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def _start_refresh(self) -> None:
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_data)
        self._refresh_timer.start(5000)
        self._refresh_data()

    def _refresh_data(self) -> None:
        if self.backend_client is None:
            return

        # Trigger full backend refresh - auth requests and history arrive via signals
        self.backend_client.refresh()

    @Slot(list)
    def on_authorization_requests_loaded(self, requests: list) -> None:
        """Handle pending authorization requests from backend."""
        self._pending_requests = list(requests)
        rows = []
        for req in requests:
            rows.append([
                str(req.get("request_id", ""))[:8] + "...",
                str(req.get("action", "unknown")),
                str(req.get("subsystem", "unknown")),
                str(req.get("objective_id", ""))[:8] + "...",
                ", ".join(req.get("resources_affected", []))[:40],
                str(req.get("status", "pending")),
            ])
        self._requests_table.set_rows(rows)

        # Enable/disable action buttons
        has_selection = len(rows) > 0
        self._approve_btn.setEnabled(has_selection)
        self._reject_btn.setEnabled(has_selection)

    @Slot(str)
    def on_authorization_requests_error(self, error: str) -> None:
        """Handle authorization requests load error."""
        pass

    @Slot(list)
    def on_authorization_history_loaded(self, history: list) -> None:
        """Handle authorization history from backend."""
        rows = []
        for h in history:
            rows.append([
                str(h.get("request_id", ""))[:8] + "...",
                str(h.get("action", "unknown")),
                str(h.get("decision", "unknown")),
                str(h.get("decided_by", "unknown")),
                str(h.get("timestamp", ""))[:16],
            ])
        self._history_table.set_rows(rows)

    @Slot(str)
    def on_authorization_history_error(self, error: str) -> None:
        """Handle authorization history load error."""
        pass

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _on_approve(self) -> None:
        selected = self._requests_table.selected_row_data()
        if selected is None or self.backend_client is None:
            return

        request_id_prefix = selected[0]
        for req in self._pending_requests:
            rid = str(req.get("request_id", ""))
            if rid.startswith(request_id_prefix):
                self.backend_client.approve_authorization(rid)
                break

        self._refresh_data()

    def _on_reject(self) -> None:
        selected = self._requests_table.selected_row_data()
        if selected is None or self.backend_client is None:
            return

        request_id_prefix = selected[0]
        for req in self._pending_requests:
            rid = str(req.get("request_id", ""))
            if rid.startswith(request_id_prefix):
                self.backend_client.reject_authorization(rid)
                break

        self._refresh_data()
