"""Refined design tokens for ARRC Desktop Command Center.

Linear-inspired visual system:
- Neutral graphite surfaces
- Restrained accent color (slate indigo, not bright blue)
- Precise typography discipline
- Consistent 4px-based spacing
- Minimal border radius (4-6px, not 12px)
- Subtle borders, no glassmorphism, no excessive rounding
- Dark theme primary; light theme tokens included

Surface hierarchy (dark):
  BG_APP      #0B1120  - deep app background
  BG_PANEL    #121A2E  - sidebar, topbar, secondary surfaces
  BG_SURFACE  #17223A  - elevated surface, cards
  BG_INPUT    #0E1628  - input fields
  BG_HOVER    #1E2A47  - hover states
  BG_ACTIVE   #253357  - active/selected states

Surface hierarchy (light):
  BG_APP      #FAFAF9
  BG_PANEL    #F3F4F6
  BG_SURFACE  #FFFFFF
  BG_INPUT    #F9FAFB
  BG_HOVER    #E5E7EB
  BG_ACTIVE   #D1D5DB

Accent (restrained):
  ACCENT_PRIMARY   #6366F1  - indigo (not bright blue)
  ACCENT_SUCCESS   #10B981
  ACCENT_WARNING   #F59E0B
  ACCENT_ERROR     #EF4444
  ACCENT_INFO      #06B6D4

Typography:
  Inter / system-ui, 4px-based spacing scale
  Border radius: 4px (SM), 6px (MD), 8px (LG) max
"""

from __future__ import annotations

# ------------------------------------------------------------------
# Color palette (dark theme)
# ------------------------------------------------------------------

# Backgrounds (dark)
BG_APP = "#0B1120"          # Deep app background
BG_PANEL = "#121A2E"        # Sidebar, topbar, secondary surfaces
BG_SURFACE = "#17223A"      # Elevated surface
BG_CARD = BG_SURFACE        # Card background (alias for backward compatibility)
BG_INPUT = "#0E1628"        # Input field background
BG_HOVER = "#1E2A47"        # Hover state
BG_ACTIVE = "#253357"       # Active/selected state

# Backgrounds (light theme)
BG_APP_LIGHT = "#FAFAF9"
BG_PANEL_LIGHT = "#F3F4F6"
BG_SURFACE_LIGHT = "#FFFFFF"
BG_INPUT_LIGHT = "#F9FAFB"
BG_HOVER_LIGHT = "#E5E7EB"
BG_ACTIVE_LIGHT = "#D1D5DB"

# Foregrounds (dark)
FG_TEXT = "#E8EDF5"         # Primary text
FG_TEXT_MUTED = "#9AA5B8"   # Secondary/muted text
FG_TEXT_DIM = "#6B748C"     # Dimmed text
FG_INVERSE = "#0B1120"      # Inverse text (on accent)

# Foregrounds (light)
FG_TEXT_LIGHT = "#111827"
FG_TEXT_MUTED_LIGHT = "#6B7280"
FG_TEXT_DIM_LIGHT = "#9CA3AF"
FG_INVERSE_LIGHT = "#FAFAF9"

# Accents (restrained - slate indigo, not bright blue)
ACCENT_PRIMARY = "#6366F1"     # Indigo accent (restrained)
ACCENT_PRIMARY_HOVER = "#4F46E5"
ACCENT_PRIMARY_LIGHT = "#4F46E5"

ACCENT_SUCCESS = "#10B981"     # Green (healthy)
ACCENT_WARNING = "#F59E0B"     # Amber (warning)
ACCENT_ERROR = "#EF4444"       # Red (error)
ACCENT_INFO = "#06B6D4"        # Cyan (info)

# ------------------------------------------------------------------
# Border styles
# ------------------------------------------------------------------

BORDER_SUBTLE = "#2A3B5C"      # Subtle borders
BORDER_FOCUS = "#6366F1"       # Focus ring (accent)
BORDER_INPUT = "#33466B"       # Input borders
BORDER_ERROR = "#EF4444"       # Error borders

# ------------------------------------------------------------------
# Status badge colors (semantic)
# ------------------------------------------------------------------

BADGE_CONNECTED = "#10B981"
BADGE_DEGRADED = "#F59E0B"
BADGE_DISCONNECTED = "#EF4444"
BADGE_UNKNOWN = "#9CA3AF"
BADGE_IDLE = "#6B7280"
BADGE_RUNNING = "#6366F1"
BADGE_COMPLETED = "#10B981"
BADGE_FAILED = "#EF4444"
BADGE_BLOCKED = "#EF4444"
BADGE_PENDING = "#F59E0B"
BADGE_CANCELLED = "#6B7280"
BADGE_AWAITING_REVIEW = "#F59E0B"

# ------------------------------------------------------------------
# Foreground colors (semantic)
# ------------------------------------------------------------------

FG_SUCCESS = "#10B981"
FG_WARNING = "#F59E0B"
FG_ERROR = "#EF4444"
FG_INFO = "#06B6D4"

# ------------------------------------------------------------------
# Typography scale
# ------------------------------------------------------------------

FONT_FAMILY = "Inter, 'Segoe UI', system-ui, sans-serif"
FONT_FAMILY_MONO = "ui-monospace, 'SF Mono', 'Consolas', 'Liberation Mono', monospace"

FONT_SIZE_XS = "11px"
FONT_SIZE_SM = "12px"
FONT_SIZE_BASE = "13px"
FONT_SIZE_MD = "14px"
FONT_SIZE_LG = "16px"
FONT_SIZE_XL = "20px"
FONT_SIZE_XL2 = "24px"
FONT_SIZE_XL3 = "32px"

FONT_WEIGHT_NORMAL = "400"
FONT_WEIGHT_MEDIUM = "500"
FONT_WEIGHT_SEMIBOLD = "600"
FONT_WEIGHT_BOLD = "700"

# ------------------------------------------------------------------
# Spacing scale (4px-based)
# ------------------------------------------------------------------

SPACE_XS = "4px"
SPACE_SM = "8px"
SPACE_MD = "12px"
SPACE_LG = "16px"
SPACE_XL = "24px"
SPACE_XL2 = "32px"

SPACE_XS_PX = 4
SPACE_SM_PX = 8
SPACE_MD_PX = 12
SPACE_LG_PX = 16
SPACE_XL_PX = 24
SPACE_XL2_PX = 32

# ------------------------------------------------------------------
# Layout dimensions
# ------------------------------------------------------------------

SIDEBAR_WIDTH = "240px"
SIDEBAR_WIDTH_COLLAPSED = "64px"
HEADER_HEIGHT = "48px"
CONTENT_MAX_WIDTH = "1400px"

# ------------------------------------------------------------------
# Border radius (minimal - Linear uses 4-6px, not 12px)
# ------------------------------------------------------------------

BORDER_RADIUS_SM = "4px"
BORDER_RADIUS_MD = "6px"
BORDER_RADIUS_LG = "8px"
BORDER_RADIUS_FULL = "9999px"

# ------------------------------------------------------------------
# Border width
# ------------------------------------------------------------------

BORDER_WIDTH = "1px"

# ------------------------------------------------------------------
# Shadows (subtle, purposeful only)
# ------------------------------------------------------------------

SHADOW_SM = "0 1px 2px rgba(0, 0, 0, 0.1)"
SHADOW_MD = "0 4px 6px rgba(0, 0, 0, 0.1)"
SHADOW_LG = "0 10px 15px rgba(0, 0, 0, 0.1)"

# ------------------------------------------------------------------
# Component states
# ------------------------------------------------------------------

STATE_DISABLED_OPACITY = "0.5"

# ------------------------------------------------------------------
# Animation (minimal, purposeful only)
# ------------------------------------------------------------------

TRANSITION_FAST = "150ms ease"
TRANSITION_BASE = "200ms ease"

# ------------------------------------------------------------------
# Status indicators
# ------------------------------------------------------------------

STATUS_CONNECTED = "#10B981"
STATUS_CONNECTING = "#F59E0B"
STATUS_DISCONNECTED = "#EF4444"
STATUS_DEGRADED = "#F59E0B"
STATUS_ERROR = "#EF4444"
STATUS_IDLE = "#6B7280"
STATUS_RUNNING = "#6366F1"
STATUS_UNKNOWN = "#9CA3AF"

# ------------------------------------------------------------------
# Component-specific tokens
# ------------------------------------------------------------------

# Metric card (compact, no oversized stats)
METRIC_CARD_PADDING = "12px 14px"
METRIC_CARD_GAP = "4px"

# Table
TABLE_HEADER_HEIGHT = "32px"
TABLE_ROW_HEIGHT = "36px"
TABLE_CELL_PADDING = "6px 12px"

# Status indicator
STATUS_DOT_SIZE = "8px"

# Progress bar
PROGRESS_BAR_HEIGHT = "4px"
PROGRESS_BAR_RADIUS = "2px"

# Empty state
EMPTY_STATE_PADDING = "24px"

# ------------------------------------------------------------------
# Z-index scale
# ------------------------------------------------------------------

Z_INDEX_BASE = 0
Z_INDEX_DROPDOWN = 100
Z_INDEX_MODAL = 200
Z_INDEX_TOOLTIP = 300

# ------------------------------------------------------------------
# Button variants (Linear-inspired)
# ------------------------------------------------------------------

BTN_PRIMARY_BG = ACCENT_PRIMARY
BTN_PRIMARY_BG_HOVER = ACCENT_PRIMARY_HOVER
BTN_PRIMARY_FG = FG_INVERSE
BTN_PRIMARY_BORDER = "none"

BTN_SECONDARY_BG = BG_SURFACE
BTN_SECONDARY_BG_HOVER = BG_HOVER
BTN_SECONDARY_FG = FG_TEXT
BTN_SECONDARY_BORDER = BORDER_SUBTLE

BTN_GHOST_BG = "transparent"
BTN_GHOST_BG_HOVER = BG_HOVER
BTN_GHOST_FG = FG_TEXT_MUTED
BTN_GHOST_BORDER = "none"

BTN_DANGER_BG = ACCENT_ERROR
BTN_DANGER_BG_HOVER = "#DC2626"
BTN_DANGER_FG = FG_INVERSE
BTN_DANGER_BORDER = "none"

BTN_HEIGHT = "32px"
BTN_PADDING_X = "14px"
BTN_FONT_SIZE = FONT_SIZE_SM
BTN_FONT_WEIGHT = FONT_WEIGHT_MEDIUM
BTN_BORDER_RADIUS = BORDER_RADIUS_MD

# ------------------------------------------------------------------
# Input field tokens
# ------------------------------------------------------------------

INPUT_BG = BG_INPUT
INPUT_BORDER = BORDER_INPUT
INPUT_BORDER_FOCUS = BORDER_FOCUS
INPUT_FG = FG_TEXT
INPUT_PLACEHOLDER = FG_TEXT_DIM
INPUT_HEIGHT = "32px"
INPUT_PADDING_X = SPACE_MD
INPUT_BORDER_RADIUS = BORDER_RADIUS_MD
INPUT_FONT_SIZE = FONT_SIZE_BASE

# ------------------------------------------------------------------
# Select / dropdown tokens
# ------------------------------------------------------------------

SELECT_BG = BG_INPUT
SELECT_BORDER = BORDER_INPUT
SELECT_FG = FG_TEXT
SELECT_HEIGHT = "32px"
SELECT_PADDING_X = SPACE_MD
SELECT_BORDER_RADIUS = BORDER_RADIUS_MD

# ------------------------------------------------------------------
# Navigation item tokens (Linear-inspired: no active border-left, subtle active bg)
# ------------------------------------------------------------------

NAV_ITEM_BG = "transparent"
NAV_ITEM_BG_HOVER = BG_HOVER
NAV_ITEM_BG_ACTIVE = BG_ACTIVE
NAV_ITEM_FG = FG_TEXT_MUTED
NAV_ITEM_FG_ACTIVE = FG_TEXT
NAV_ITEM_HEIGHT = "36px"
NAV_ITEM_PADDING_X = SPACE_MD
NAV_ITEM_FONT_SIZE = FONT_SIZE_BASE
NAV_ITEM_FONT_WEIGHT = FONT_WEIGHT_MEDIUM
NAV_ITEM_BORDER_RADIUS = BORDER_RADIUS_MD
NAV_ITEM_ACTIVE_BORDER_LEFT = "0px"
NAV_ITEM_ACTIVE_BORDER_COLOR = "transparent"

# ------------------------------------------------------------------
# Dialog tokens
# ------------------------------------------------------------------

DIALOG_BG = BG_PANEL
DIALOG_BORDER = BORDER_SUBTLE
DIALOG_BORDER_RADIUS = BORDER_RADIUS_LG
DIALOG_TITLE_FG = FG_TEXT
DIALOG_TITLE_FONT_SIZE = FONT_SIZE_LG
DIALOG_TITLE_FONT_WEIGHT = FONT_WEIGHT_SEMIBOLD
DIALOG_DESC_FG = FG_TEXT_MUTED
DIALOG_DESC_FONT_SIZE = FONT_SIZE_BASE
DIALOG_PADDING = SPACE_XL
DIALOG_GAP = SPACE_MD

# ------------------------------------------------------------------
# Notification tokens
# ------------------------------------------------------------------

NOTIFICATION_BG = BG_SURFACE
NOTIFICATION_BORDER = BORDER_SUBTLE
NOTIFICATION_BORDER_RADIUS = BORDER_RADIUS_MD
NOTIFICATION_PADDING = SPACE_MD
NOTIFICATION_GAP = SPACE_SM
NOTIFICATION_TITLE_FONT_SIZE = FONT_SIZE_SM
NOTIFICATION_TITLE_FONT_WEIGHT = FONT_WEIGHT_SEMIBOLD
NOTIFICATION_BODY_FONT_SIZE = FONT_SIZE_BASE
NOTIFICATION_DISMISS_FONT_SIZE = FONT_SIZE_XS

# ------------------------------------------------------------------
# Page layout tokens
# ------------------------------------------------------------------

PAGE_HEADER_HEIGHT = HEADER_HEIGHT
PAGE_CONTENT_PADDING = SPACE_LG
PAGE_SECTION_GAP = SPACE_XL
PAGE_CARD_GAP = SPACE_MD
PAGE_MAX_WIDTH = CONTENT_MAX_WIDTH

# ------------------------------------------------------------------
# Table enhancements
# ------------------------------------------------------------------

TABLE_HEADER_FONT_SIZE = FONT_SIZE_XS
TABLE_HEADER_FONT_WEIGHT = FONT_WEIGHT_SEMIBOLD
TABLE_ROW_HEIGHT_PX = 36
TABLE_CELL_PADDING_X = SPACE_MD
TABLE_CELL_PADDING_Y = SPACE_SM
TABLE_ALTERNATE_ROW_BG = BG_PANEL
TABLE_HOVER_ROW_BG = BG_HOVER
TABLE_SELECTED_ROW_BG = BG_ACTIVE

# ------------------------------------------------------------------
# Empty / loading state tokens
# ------------------------------------------------------------------

EMPTY_STATE_ICON_SIZE = "40px"
EMPTY_STATE_TITLE_FONT_SIZE = FONT_SIZE_LG
EMPTY_STATE_TITLE_FONT_WEIGHT = FONT_WEIGHT_SEMIBOLD
EMPTY_STATE_DESC_FONT_SIZE = FONT_SIZE_BASE
EMPTY_STATE_DESC_FG = FG_TEXT_MUTED
EMPTY_STATE_ACTION_FONT_SIZE = FONT_SIZE_SM
EMPTY_STATE_ACTION_FONT_WEIGHT = FONT_WEIGHT_MEDIUM

LOADING_SPINNER_SIZE = "20px"
LOADING_SPINNER_COLOR = ACCENT_PRIMARY
LOADING_TEXT_FONT_SIZE = FONT_SIZE_BASE
LOADING_TEXT_FG = FG_TEXT_MUTED

# ------------------------------------------------------------------
# Status badge tokens
# ------------------------------------------------------------------

STATUS_BADGE_HEIGHT = "20px"
STATUS_BADGE_PADDING_X = "8px"
STATUS_BADGE_FONT_SIZE = FONT_SIZE_XS
STATUS_BADGE_FONT_WEIGHT = FONT_WEIGHT_MEDIUM
STATUS_BADGE_BORDER_RADIUS = BORDER_RADIUS_FULL
