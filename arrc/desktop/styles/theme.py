"""Theme application for ARRC Desktop Command Center.

Applies design tokens to QApplication stylesheets and provides
reusable style helpers for custom widgets.
"""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from arrc.desktop.styles.tokens import (
    ACCENT_ERROR,
    ACCENT_INFO,
    ACCENT_PRIMARY,
    ACCENT_PRIMARY_HOVER,
    ACCENT_SUCCESS,
    ACCENT_WARNING,
    BG_ACTIVE,
    BG_APP,
    BG_CARD,
    BG_HOVER,
    BG_INPUT,
    BG_PANEL,
    BORDER_FOCUS,
    BORDER_INPUT,
    BORDER_SUBTLE,
    BORDER_RADIUS_LG,
    BORDER_RADIUS_MD,
    BORDER_RADIUS_SM,
    BORDER_WIDTH,
    FG_INVERSE,
    FG_TEXT,
    FG_TEXT_DIM,
    FG_TEXT_MUTED,
    FONT_FAMILY,
    FONT_SIZE_BASE,
    FONT_SIZE_LG,
    FONT_SIZE_MD,
    FONT_SIZE_SM,
    FONT_SIZE_XL,
    FONT_SIZE_XL2,
    FONT_SIZE_XS,
    FONT_WEIGHT_BOLD,
    FONT_WEIGHT_MEDIUM,
    FONT_WEIGHT_NORMAL,
    FONT_WEIGHT_SEMIBOLD,
    SHADOW_LG,
    SHADOW_MD,
    SHADOW_SM,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    SPACE_XL,
    SPACE_XS,
    STATUS_CONNECTED,
    STATUS_CONNECTING,
    STATUS_DISCONNECTED,
    STATUS_DEGRADED,
    STATUS_ERROR,
    STATE_DISABLED_OPACITY,
)


class Theme:
    """Design system helper for ARRC Desktop.

    Provides class methods to generate Qt stylesheets from design tokens.
    """

    # ------------------------------------------------------------------
    # Application stylesheet
    # ------------------------------------------------------------------

    @classmethod
    def application_stylesheet(cls) -> str:
        """Return the base application stylesheet."""
        return f"""
        QApplication {{
            background-color: {BG_APP};
            color: {FG_TEXT};
            font-family: '{FONT_FAMILY}';
            font-size: {FONT_SIZE_BASE};
            font-weight: {FONT_WEIGHT_NORMAL};
        }}

        QWidget {{
            background-color: transparent;
            color: {FG_TEXT};
            border: none;
        }}

        QMainWindow {{
            background-color: {BG_APP};
        }}

        QFrame {{
            background-color: transparent;
            border: none;
        }}

        QScrollBar:vertical {{
            background-color: {BG_APP};
            width: 10px;
            border: none;
            margin: 0px;
        }}

        QScrollBar::handle:vertical {{
            background-color: {BORDER_INPUT};
            border-radius: {BORDER_RADIUS_SM};
            min-height: 20px;
        }}

        QScrollBar::handle:vertical:hover {{
            background-color: {FG_TEXT_MUTED};
        }}

        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}

        QScrollBar:horizontal {{
            background-color: {BG_APP};
            height: 10px;
            border: none;
            margin: 0px;
        }}

        QScrollBar::handle:horizontal {{
            background-color: {BORDER_INPUT};
            border-radius: {BORDER_RADIUS_SM};
            min-width: 20px;
        }}

        QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
            width: 0px;
        }}
        """

    # ------------------------------------------------------------------
    # Sidebar
    # ------------------------------------------------------------------

    @classmethod
    def sidebar_stylesheet(cls) -> str:
        return f"""
        QFrame#sidebar {{
            background-color: {BG_PANEL};
            border-right: {BORDER_WIDTH} solid {BORDER_SUBTLE};
        }}

        QLabel#sidebar_app_name {{
            color: {ACCENT_PRIMARY};
            font-size: 18px;
            font-weight: {FONT_WEIGHT_BOLD};
        }}

        QLabel#sidebar_app_subtitle {{
            color: {FG_TEXT_MUTED};
            font-size: {FONT_SIZE_XS};
            font-weight: {FONT_WEIGHT_MEDIUM};
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}

        QLabel#sidebar_group_label {{
            color: {FG_TEXT_DIM};
            font-size: {FONT_SIZE_XS};
            font-weight: {FONT_WEIGHT_SEMIBOLD};
            text-transform: uppercase;
            letter-spacing: 0.05em;
        }}

        QPushButton#nav_item {{
            background-color: transparent;
            color: {FG_TEXT_MUTED};
            text-align: left;
            padding: {SPACE_SM} {SPACE_MD};
            font-size: {FONT_SIZE_BASE};
            font-weight: {FONT_WEIGHT_MEDIUM};
            border: none;
            border-radius: {BORDER_RADIUS_MD};
            margin: 0 {SPACE_XS};
        }}

        QPushButton#nav_item:hover {{
            background-color: {BG_HOVER};
            color: {FG_TEXT};
        }}

        QPushButton#nav_item:checked {{
            background-color: {BG_ACTIVE};
            color: {FG_TEXT};
        }}

        QLabel#nav_label {{
            color: {FG_TEXT_MUTED};
            font-size: {FONT_SIZE_XS};
            font-weight: {FONT_WEIGHT_SEMIBOLD};
            text-transform: uppercase;
            letter-spacing: 0.05em;
            padding-top: {SPACE_LG};
            padding-left: {SPACE_LG};
            padding-bottom: {SPACE_SM};
        }}
        """

    # ------------------------------------------------------------------
    # Top bar
    # ------------------------------------------------------------------

    @classmethod
    def topbar_stylesheet(cls) -> str:
        return f"""
        QFrame#topbar {{
            background-color: {BG_PANEL};
            border-bottom: {BORDER_WIDTH} solid {BORDER_SUBTLE};
        }}

        QLabel#page_title {{
            color: {FG_TEXT};
            font-size: {FONT_SIZE_LG};
            font-weight: {FONT_WEIGHT_SEMIBOLD};
        }}

        QLabel#status_label {{
            color: {FG_TEXT_MUTED};
            font-size: {FONT_SIZE_SM};
            font-weight: {FONT_WEIGHT_MEDIUM};
        }}

        QPushButton#topbar_action {{
            background-color: transparent;
            color: {FG_TEXT_MUTED};
            border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
            border-radius: {BORDER_RADIUS_MD};
            padding: {SPACE_XS} {SPACE_MD};
            font-size: {FONT_SIZE_SM};
        }}

        QPushButton#topbar_action:hover {{
            background-color: {BG_HOVER};
            border-color: {BORDER_FOCUS};
            color: {FG_TEXT};
        }}

        QPushButton#topbar_action:pressed {{
            background-color: {BG_ACTIVE};
        }}
        """

    # ------------------------------------------------------------------
    # Metric card
    # ------------------------------------------------------------------

    @classmethod
    def metric_card_stylesheet(cls) -> str:
        return f"""
        QFrame#metric_card {{
            background-color: {BG_CARD};
            border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
            border-radius: {BORDER_RADIUS_LG};
        }}

        QLabel#metric_value {{
            color: {FG_TEXT};
            font-size: {FONT_SIZE_XL2};
            font-weight: {FONT_WEIGHT_BOLD};
        }}

        QLabel#metric_label {{
            color: {FG_TEXT_MUTED};
            font-size: {FONT_SIZE_SM};
            font-weight: {FONT_WEIGHT_MEDIUM};
        }}

        QLabel#metric_subtext {{
            color: {FG_TEXT_DIM};
            font-size: {FONT_SIZE_XS};
        }}
        """

    # ------------------------------------------------------------------
    # Status indicator
    # ------------------------------------------------------------------

    @classmethod
    def status_indicator_stylesheet(cls) -> str:
        return f"""
        QLabel#status_indicator {{
            font-size: {FONT_SIZE_SM};
            font-weight: {FONT_WEIGHT_MEDIUM};
            padding: {SPACE_XS} {SPACE_MD};
            border-radius: {BORDER_RADIUS_SM};
        }}

        QLabel#status_connected {{
            background-color: rgba(16, 185, 129, 0.15);
            color: {STATUS_CONNECTED};
            border: {BORDER_WIDTH} solid {STATUS_CONNECTED};
        }}

        QLabel#status_connecting {{
            background-color: rgba(245, 158, 11, 0.15);
            color: {STATUS_CONNECTING};
            border: {BORDER_WIDTH} solid {STATUS_CONNECTING};
        }}

        QLabel#status_disconnected,
        QLabel#status_error {{
            background-color: rgba(239, 68, 68, 0.15);
            color: {STATUS_ERROR};
            border: {BORDER_WIDTH} solid {STATUS_ERROR};
        }}

        QLabel#status_degraded {{
            background-color: rgba(245, 158, 11, 0.15);
            color: {STATUS_DEGRADED};
            border: {BORDER_WIDTH} solid {STATUS_DEGRADED};
        }}
        """

    # ------------------------------------------------------------------
    # Empty state
    # ------------------------------------------------------------------

    @classmethod
    def empty_state_stylesheet(cls) -> str:
        return f"""
        QFrame#empty_state {{
            background-color: {BG_CARD};
            border: 2px dashed {BORDER_SUBTLE};
            border-radius: {BORDER_RADIUS_LG};
        }}

        QLabel#empty_title {{
            color: {FG_TEXT};
            font-size: {FONT_SIZE_LG};
            font-weight: {FONT_WEIGHT_SEMIBOLD};
        }}

        QLabel#empty_description {{
            color: {FG_TEXT_MUTED};
            font-size: {FONT_SIZE_BASE};
        }}
        """

    # ------------------------------------------------------------------
    # Agent card
    # ------------------------------------------------------------------

    @classmethod
    def agent_card_stylesheet(cls) -> str:
        return f"""
        QFrame#agent_card {{
            background-color: {BG_CARD};
            border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
            border-radius: {BORDER_RADIUS_MD};
        }}

        QLabel#agent_name {{
            color: {FG_TEXT};
            font-size: {FONT_SIZE_BASE};
            font-weight: {FONT_WEIGHT_SEMIBOLD};
        }}

        QLabel#agent_role {{
            color: {FG_TEXT_MUTED};
            font-size: {FONT_SIZE_SM};
        }}

        QLabel#agent_status {{
            font-size: {FONT_SIZE_XS};
            font-weight: {FONT_WEIGHT_MEDIUM};
            padding: 2px 8px;
            border-radius: {BORDER_RADIUS_SM};
        }}

        QLabel#agent_status_idle {{ background-color: rgba(16, 185, 129, 0.15); color: {STATUS_CONNECTED}; }}
        QLabel#agent_status_running {{ background-color: rgba(6, 182, 212, 0.15); color: {ACCENT_INFO}; }}
        QLabel#agent_status_completed {{ background-color: rgba(16, 185, 129, 0.15); color: {STATUS_CONNECTED}; }}
        QLabel#agent_status_failed {{ background-color: rgba(239, 68, 68, 0.15); color: {STATUS_ERROR}; }}
        QLabel#agent_status_stopped {{ background-color: rgba(107, 116, 140, 0.15); color: {FG_TEXT_DIM}; }}
        """

    # ------------------------------------------------------------------
    # Table
    # ------------------------------------------------------------------

    @classmethod
    def table_stylesheet(cls) -> str:
        return f"""
        QTableView {{
            background-color: {BG_CARD};
            border: {BORDER_WIDTH} solid {BORDER_SUBTLE};
            border-radius: {BORDER_RADIUS_LG};
            gridline-color: {BORDER_SUBTLE};
            selection-background-color: {BG_ACTIVE};
            selection-color: {FG_TEXT};
            alternate-background-color: {BG_PANEL};
        }}

        QHeaderView::section {{
            background-color: {BG_PANEL};
            color: {FG_TEXT_MUTED};
            font-size: {FONT_SIZE_SM};
            font-weight: {FONT_WEIGHT_SEMIBOLD};
            border: none;
            border-bottom: {BORDER_WIDTH} solid {BORDER_SUBTLE};
            padding: {SPACE_SM} {SPACE_MD};
            text-align: left;
        }}

        QTableView::item {{
            padding: {SPACE_SM} {SPACE_MD};
            border-bottom: {BORDER_WIDTH} solid {BORDER_SUBTLE};
        }}
        """

    # ------------------------------------------------------------------
    # Status colors lookup
    # ------------------------------------------------------------------

    @classmethod
    def status_color(cls, status: str) -> str:
        """Return the accent color for a given status string."""
        mapping = {
            "connected": STATUS_CONNECTED,
            "connecting": STATUS_CONNECTING,
            "disconnected": STATUS_DISCONNECTED,
            "degraded": STATUS_DEGRADED,
            "error": STATUS_ERROR,
            "idle": STATUS_CONNECTED,
            "running": ACCENT_INFO,
            "completed": STATUS_CONNECTED,
            "failed": STATUS_ERROR,
            "stopped": FG_TEXT_DIM,
            "healthy": STATUS_CONNECTED,
            "unhealthy": STATUS_ERROR,
        }
        return mapping.get(status.lower(), FG_TEXT_MUTED)
