"""Design tokens for ARRC Desktop Command Center.

Midnight blue / deep navy foundation with restrained accent colors.
All colors are hex strings usable in Qt stylesheets.
"""

# ------------------------------------------------------------------
# Color palette
# ------------------------------------------------------------------

# Backgrounds
BG_APP = "#0B1120"          # Deep navy application background
BG_PANEL = "#121A2E"        # Slightly lighter panel background
BG_CARD = "#17223A"         # Card background
BG_INPUT = "#0E1628"        # Input field background
BG_HOVER = "#1E2A47"        # Hover state background
BG_ACTIVE = "#253357"       # Active/selected state background

# Foregrounds
FG_TEXT = "#E8EDF5"         # Primary text
FG_TEXT_MUTED = "#9AA5B8"   # Secondary/muted text
FG_TEXT_DIM = "#6B748C"     # Dimmed text
FG_INVERSE = "#0B1120"      # Inverse text (on accent)

# Accents
ACCENT_PRIMARY = "#3B82F6"   # Blue accent
ACCENT_PRIMARY_HOVER = "#2563EB"
ACCENT_SUCCESS = "#10B981"   # Green (healthy)
ACCENT_WARNING = "#F59E0B"   # Amber (warning)
ACCENT_ERROR = "#EF4444"     # Red (error)
ACCENT_INFO = "#06B6D4"      # Cyan (info)

# Status colors
STATUS_CONNECTED = "#10B981"
STATUS_CONNECTING = "#F59E0B"
STATUS_DISCONNECTED = "#EF4444"
STATUS_DEGRADED = "#F59E0B"
STATUS_ERROR = "#EF4444"
STATUS_IDLE = "#6B7280"
STATUS_RUNNING = "#3B82F6"
STATUS_UNKNOWN = "#9CA3AF"

# Borders
BORDER_SUBTLE = "#2A3B5C"    # Subtle borders
BORDER_FOCUS = "#3B82F6"     # Focus ring
BORDER_INPUT = "#33466B"     # Input borders

# ------------------------------------------------------------------
# Typography
# ------------------------------------------------------------------

FONT_FAMILY = "Inter, 'Segoe UI', system-ui, sans-serif"
FONT_SIZE_XS = "11px"
FONT_SIZE_SM = "12px"
FONT_SIZE_BASE = "13px"
FONT_SIZE_MD = "14px"
FONT_SIZE_LG = "16px"
FONT_SIZE_XL = "20px"
FONT_SIZE_XL2 = "24px"

FONT_WEIGHT_NORMAL = "400"
FONT_WEIGHT_MEDIUM = "500"
FONT_WEIGHT_SEMIBOLD = "600"
FONT_WEIGHT_BOLD = "700"

# ------------------------------------------------------------------
# Spacing
# ------------------------------------------------------------------

SPACE_XS = "4px"
SPACE_SM = "8px"
SPACE_MD = "12px"
SPACE_LG = "16px"
SPACE_XL = "24px"
SPACE_XL2 = "32px"

# ------------------------------------------------------------------
# Borders and radius
# ------------------------------------------------------------------

BORDER_WIDTH = "1px"
BORDER_RADIUS_SM = "6px"
BORDER_RADIUS_MD = "8px"
BORDER_RADIUS_LG = "12px"

# ------------------------------------------------------------------
# Shadows
# ------------------------------------------------------------------

SHADOW_SM = "0 1px 3px rgba(0, 0, 0, 0.3)"
SHADOW_MD = "0 4px 6px rgba(0, 0, 0, 0.3)"
SHADOW_LG = "0 10px 15px rgba(0, 0, 0, 0.3)"

# ------------------------------------------------------------------
# Component states
# ------------------------------------------------------------------

STATE_DISABLED_OPACITY = "0.5"
