"""ActivityFeed — NG6 reusable activity/event stream component.

Displays a chronological list of system events with timestamps,
event types, and actors. Supports filtering and empty states.
"""

from __future__ import annotations

from typing import Optional

from typing import Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from arrc.desktop.styles.design_tokens import (
    ACCENT_ERROR,
    ACCENT_INFO,
    ACCENT_PRIMARY,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BG_CARD,
    BORDER_SUBTLE,
    BORDER_WIDTH,
    FG_TEXT,
    FG_TEXT_DIM,
    FG_TEXT_MUTED,
    FONT_SIZE_BASE,
    FONT_SIZE_SM,
    FONT_WEIGHT_MEDIUM,
    SPACE_MD_PX,
    SPACE_SM_PX,
    SPACE_XS_PX,
)
from arrc.desktop.styles.theme import Theme


class ActivityFeed(QWidget):
    """A chronological activity/event feed.

    Each event shows: timestamp, event type, actor, and optional details.
    Events are displayed newest first.
    """

    def __init__(self, parent=None, max_items: int = 50) -> None:
        super().__init__(parent)
        self._max_items = max_items
        self._events: list[dict[str, str]] = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._container = QWidget()
        self._container_layout = QVBoxLayout(self._container)
        self._container_layout.setContentsMargins(0, 0, 0, 0)
        self._container_layout.setSpacing(SPACE_SM_PX)

        self._empty_label = QLabel("No recent activity.")
        self._empty_label.setStyleSheet(
            f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_BASE}; padding: {SPACE_MD_PX};"
        )
        self._container_layout.addWidget(self._empty_label)

        layout.addWidget(self._container)
        layout.addStretch()

    def set_events(self, events: list[dict[str, str]]) -> None:
        """Set the activity events. Each event dict should have:
        timestamp, event_type, actor, details (optional).
        """
        self._events = events
        self._refresh()

    def add_event(self, event: dict[str, str]) -> None:
        """Add a single event to the top of the feed."""
        self._events.insert(0, event)
        if len(self._events) > self._max_items:
            self._events = self._events[: self._max_items]
        self._refresh()

    def clear(self) -> None:
        """Clear all events."""
        self._events = []
        self._refresh()

    def _refresh(self) -> None:
        # Clear existing event widgets (keep empty label)
        while self._container_layout.count() > 1:
            child = self._container_layout.takeAt(1)
            if child.widget():
                child.widget().deleteLater()

        if not self._events:
            self._empty_label.show()
            return

        self._empty_label.hide()

        for event in self._events:
            row = self._build_event_row(event)
            self._container_layout.addWidget(row)

    def _build_event_row(self, event: dict[str, str]) -> QWidget:
        row = QFrame()
        row.setObjectName("activity_row")
        row.setStyleSheet(
            f"""
            QFrame#activity_row {{
                background-color: {BG_CARD};
                border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
                border-radius: 6px;
            }}
            """
        )
        layout = QHBoxLayout(row)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(SPACE_SM_PX)

        # Timestamp
        ts = QLabel(event.get("timestamp", ""))
        ts.setStyleSheet(
            f"color: {FG_TEXT_DIM}; font-size: {FONT_SIZE_SM}; font-family: monospace;"
        )
        ts.setFixedWidth(130)
        layout.addWidget(ts)

        # Event type with color coding
        etype = QLabel(event.get("event_type", "unknown"))
        etype.setStyleSheet(
            f"color: {self._type_color(event.get('event_type', ''))}; "
            f"font-size: {FONT_SIZE_SM}; font-weight: {FONT_WEIGHT_MEDIUM};"
        )
        etype.setFixedWidth(150)
        layout.addWidget(etype)

        # Actor
        actor = QLabel(event.get("actor", "system"))
        actor.setStyleSheet(f"color: {FG_TEXT_MUTED}; font-size: {FONT_SIZE_SM};")
        actor.setFixedWidth(120)
        layout.addWidget(actor)

        # Details
        details = QLabel(event.get("details", ""))
        details.setStyleSheet(f"color: {FG_TEXT}; font-size: {FONT_SIZE_SM};")
        details.setWordWrap(True)
        layout.addWidget(details, stretch=1)

        return row

    def _type_color(self, event_type: str) -> str:
        et = event_type.lower()
        if "error" in et or "fail" in et or "blocked" in et:
            return ACCENT_ERROR
        if "verification" in et or "gate" in et or "passed" in et:
            return ACCENT_SUCCESS
        if "agent" in et or "spawn" in et or "started" in et:
            return ACCENT_PRIMARY
        if "workflow" in et or "task" in et or "created" in et:
            return ACCENT_INFO
        if "warning" in et or "degraded" in et:
            return ACCENT_WARNING
        return FG_TEXT_MUTED
