"""Extended design tokens for NG6 Engineering Command Center.

Builds on the base tokens in tokens.py with NG6-spec additions:
- Status badges (connected, degraded, disconnected, error, warning, success, info)
- Data table styling
- Progress indicators
- Activity feed styling
- Agent identity panels
- Task cards
- Workflow node styling
- Evidence references
- Permission prompts
- Empty/loading states
- Filter and search controls
- Typography scale extension
"""

from __future__ import annotations

# ------------------------------------------------------------------
# Surface colors (elevated surfaces, NG6 spec section 4.1)
# ------------------------------------------------------------------

BG_SURFACE = "#17223A"         # Elevated surface
BG_SURFACE_HOVER = "#1E2A47"   # Hover state
BG_SURFACE_ACTIVE = "#253357"  # Active state

# Base backgrounds (re-exported from tokens.py for convenience)
BG_APP = "#0B1120"          # Deep navy application background
BG_PANEL = "#121A2E"        # Slightly lighter panel background
BG_CARD = "#17223A"         # Card background
BG_INPUT = "#0E1628"        # Input field background
BG_HOVER = "#1E2A47"        # Hover state background
BG_ACTIVE = "#253357"       # Active/selected state background

# Foregrounds (re-exported from tokens.py for convenience)
FG_TEXT = "#E8EDF5"         # Primary text
FG_TEXT_MUTED = "#9AA5B8"   # Secondary/muted text
FG_TEXT_DIM = "#6B748C"     # Dimmed text
FG_INVERSE = "#0B1120"      # Inverse text (on accent)

# Accents (re-exported from tokens.py for convenience)
ACCENT_PRIMARY = "#3B82F6"     # Blue accent
ACCENT_PRIMARY_HOVER = "#2563EB"
ACCENT_SUCCESS = "#10B981"     # Green (healthy)
ACCENT_WARNING = "#F59E0B"     # Amber (warning)
ACCENT_ERROR = "#EF4444"       # Red (error)
ACCENT_INFO = "#06B6D4"        # Cyan (info)

# ------------------------------------------------------------------
# Border styles (NG6 spec section 4.1)
# ------------------------------------------------------------------

BORDER_SUBTLE = "#2A3B5C"      # Subtle borders
BORDER_FOCUS = "#3B82F6"       # Focus ring
BORDER_INPUT = "#33466B"       # Input borders
BORDER_ERROR = "#EF4444"       # Error borders

# ------------------------------------------------------------------
# Status badge colors (semantic, NG6 spec section 4.1)
# ------------------------------------------------------------------

BADGE_CONNECTED = "#10B981"    # Healthy / connected
BADGE_DEGRADED = "#F59E0B"     # Warning / degraded
BADGE_DISCONNECTED = "#EF4444"  # Error / disconnected
BADGE_UNKNOWN = "#9CA3AF"       # Unknown / muted
BADGE_IDLE = "#6B7280"         # Idle
BADGE_RUNNING = "#3B82F6"      # Running / active
BADGE_COMPLETED = "#10B981"    # Completed / success
BADGE_FAILED = "#EF4444"       # Failed / error
BADGE_BLOCKED = "#EF4444"      # Blocked
BADGE_PENDING = "#F59E0B"      # Pending / waiting
BADGE_CANCELLED = "#6B7280"    # Cancelled
BADGE_AWAITING_REVIEW = "#F59E0B"  # Awaiting review

# ------------------------------------------------------------------
# Foreground colors (NG6 spec section 4.1)
# ------------------------------------------------------------------

FG_SUCCESS = "#10B981"         # Success text
FG_WARNING = "#F59E0B"         # Warning text
FG_ERROR = "#EF4444"           # Error text
FG_INFO = "#06B6D4"            # Info text

# ------------------------------------------------------------------
# Typography scale extension (NG6 spec section 4.2)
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
# Spacing scale (NG6 spec section 4.3)
# ------------------------------------------------------------------

SPACE_XS = "4px"
SPACE_SM = "8px"
SPACE_MD = "12px"
SPACE_LG = "16px"
SPACE_XL = "24px"
SPACE_XL2 = "32px"

# Integer variants for layout calls (pixels)
SPACE_XS_PX = 4
SPACE_SM_PX = 8
SPACE_MD_PX = 12
SPACE_LG_PX = 16
SPACE_XL_PX = 24
SPACE_XL2_PX = 32

# ------------------------------------------------------------------
# Layout dimensions (NG6 spec section 4.3)
# ------------------------------------------------------------------

SIDEBAR_WIDTH = "220px"
SIDEBAR_WIDTH_COLLAPSED = "64px"
HEADER_HEIGHT = "56px"
CONTENT_MAX_WIDTH = "1400px"

# ------------------------------------------------------------------
# Border radius (NG6 spec section 4.3)
# ------------------------------------------------------------------

BORDER_RADIUS_SM = "6px"
BORDER_RADIUS_MD = "8px"
BORDER_RADIUS_LG = "12px"
BORDER_RADIUS_FULL = "9999px"

# ------------------------------------------------------------------
# Border width (NG6 spec section 4.3)
# ------------------------------------------------------------------

BORDER_WIDTH = "1px"

# ------------------------------------------------------------------
# Shadows (NG6 spec section 4.3 - subtle, purposeful)
# ------------------------------------------------------------------

SHADOW_SM = "0 1px 3px rgba(0, 0, 0, 0.3)"
SHADOW_MD = "0 4px 6px rgba(0, 0, 0, 0.3)"
SHADOW_LG = "0 10px 15px rgba(0, 0, 0, 0.3)"

# ------------------------------------------------------------------
# Component states (NG6 spec section 4.3)
# ------------------------------------------------------------------

STATE_DISABLED_OPACITY = "0.5"

# ------------------------------------------------------------------
# Animation (NG6 spec section 4.3 - minimal, purposeful only)
# ------------------------------------------------------------------

TRANSITION_FAST = "150ms ease"
TRANSITION_BASE = "200ms ease"

# ------------------------------------------------------------------
# Status indicators (NG6 spec section 4.1)
# ------------------------------------------------------------------

STATUS_CONNECTED = "#10B981"
STATUS_CONNECTING = "#F59E0B"
STATUS_DISCONNECTED = "#EF4444"
STATUS_DEGRADED = "#F59E0B"
STATUS_ERROR = "#EF4444"
STATUS_IDLE = "#6B7280"
STATUS_RUNNING = "#3B82F6"
STATUS_UNKNOWN = "#9CA3AF"

# ------------------------------------------------------------------
# Component-specific tokens
# ------------------------------------------------------------------

# Metric card
METRIC_CARD_PADDING = "16px 14px"
METRIC_CARD_GAP = "4px"

# Table
TABLE_HEADER_HEIGHT = "40px"
TABLE_ROW_HEIGHT = "48px"
TABLE_CELL_PADDING = "8px 12px"

# Status indicator
STATUS_DOT_SIZE = "8px"

# Progress bar
PROGRESS_BAR_HEIGHT = "6px"
PROGRESS_BAR_RADIUS = "3px"

# Empty state
EMPTY_STATE_PADDING = "32px"

# ------------------------------------------------------------------
# Z-index scale (for layering)
# ------------------------------------------------------------------

Z_INDEX_BASE = 0
Z_INDEX_DROPDOWN = 100
Z_INDEX_MODAL = 200
Z_INDEX_TOOLTIP = 300
