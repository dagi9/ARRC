# ARRC Design System

**Version:** 2.3.1  
**Status:** Draft — implementation in progress  
**Visual Direction:** Linear-inspired minimal, precise, sophisticated professional  
**Primary Theme:** Dark (graphite)  
**Secondary Theme:** Light (neutral warm gray)

---

## 1. Overview

The ARRC Design System defines the visual language for the ARRC Desktop Command Center.
It is inspired by Linear's design principles — restraint, precision, hierarchy — but
develops its own identity as serious engineering infrastructure.

**Penpot is the design authority.** This document reflects the design tokens and
component specifications extracted from Penpot where available. Where Penpot creation
capabilities are unavailable (no active design session / `penpotMgmt` null), tokens are
defined by specification and marked accordingly.

---

## 2. Color System

### Dark Theme (Primary)

| Token | Value | Usage |
|-------|-------|-------|
| `BG_APP` | `#0B1120` | Deep app background |
| `BG_PANEL` | `#121A2E` | Sidebar, topbar, secondary surfaces |
| `BG_SURFACE` | `#17223A` | Elevated surface / cards |
| `BG_CARD` | `#17223A` | Card background (alias for BG_SURFACE) |
| `BG_INPUT` | `#0E1628` | Input field background |
| `BG_HOVER` | `#1E2A47` | Hover states |
| `BG_ACTIVE` | `#253357` | Active / selected states |
| `FG_TEXT` | `#E8EDF5` | Primary text |
| `FG_TEXT_MUTED` | `#9AA5B8` | Secondary / muted text |
| `FG_TEXT_DIM` | `#6B748C` | Dimmed text |
| `FG_INVERSE` | `#0B1120` | Inverse text (on accent) |
| `ACCENT_PRIMARY` | `#6366F1` | Restrained indigo accent |
| `ACCENT_PRIMARY_HOVER` | `#4F46E5` | Accent hover |
| `ACCENT_PRIMARY_LIGHT` | `#4F46E5` | Accent light variant |
| `ACCENT_SUCCESS` | `#10B981` | Green (healthy) |
| `ACCENT_WARNING` | `#F59E0B` | Amber (warning) |
| `ACCENT_ERROR` | `#EF4444` | Red (error) |
| `ACCENT_INFO` | `#06B6D4` | Cyan (info) |
| `BORDER_SUBTLE` | `#2A3B5C` | Subtle borders |
| `BORDER_FOCUS` | `#6366F1` | Focus ring |
| `BORDER_INPUT` | `#33466B` | Input borders |
| `BORDER_ERROR` | `#EF4444` | Error borders |

### Light Theme

| Token | Value | Usage |
|-------|-------|-------|
| `BG_APP_LIGHT` | `#FAFAF9` | Deep app background |
| `BG_PANEL_LIGHT` | `#F3F4F6` | Sidebar, topbar |
| `BG_SURFACE_LIGHT` | `#FFFFFF` | Elevated surface |
| `BG_INPUT_LIGHT` | `#F9FAFB` | Input fields |
| `BG_HOVER_LIGHT` | `#E5E7EB` | Hover states |
| `BG_ACTIVE_LIGHT` | `#D1D5DB` | Active states |
| `FG_TEXT_LIGHT` | `#111827` | Primary text |
| `FG_TEXT_MUTED_LIGHT` | `#6B7280` | Secondary text |
| `FG_TEXT_DIM_LIGHT` | `#9CA3AF` | Dimmed text |
| `FG_INVERSE_LIGHT` | `#FAFAF9` | Inverse text |

### Status Colors

| Token | Value | Usage |
|-------|-------|-------|
| `STATUS_CONNECTED` | `#10B981` | Healthy / connected |
| `STATUS_CONNECTING` | `#F59E0B` | Connecting |
| `STATUS_DISCONNECTED` | `#EF4444` | Disconnected |
| `STATUS_DEGRADED` | `#F59E0B` | Degraded |
| `STATUS_ERROR` | `#EF4444` | Error |
| `STATUS_IDLE` | `#6B7280` | Idle |
| `STATUS_RUNNING` | `#6366F1` | Running |
| `STATUS_UNKNOWN` | `#9CA3AF` | Unknown |

---

## 3. Typography

| Token | Value | Usage |
|-------|-------|-------|
| `FONT_FAMILY` | `Inter, 'Segoe UI', system-ui, sans-serif` | Body / UI text |
| `FONT_FAMILY_MONO` | `ui-monospace, 'SF Mono', 'Consolas', monospace` | Logs, code, IDs |
| `FONT_SIZE_XS` | `11px` | Metadata, labels |
| `FONT_SIZE_SM` | `12px` | Secondary text |
| `FONT_SIZE_BASE` | `13px` | Body text |
| `FONT_SIZE_MD` | `14px` | Section body |
| `FONT_SIZE_LG` | `16px` | Section titles |
| `FONT_SIZE_XL` | `20px` | Page titles |
| `FONT_SIZE_XL2` | `24px` | Display |
| `FONT_SIZE_XL3` | `32px` | Large display |
| `FONT_WEIGHT_NORMAL` | `400` | Regular |
| `FONT_WEIGHT_MEDIUM` | `500` | Emphasis |
| `FONT_WEIGHT_SEMIBOLD` | `600` | Strong emphasis |
| `FONT_WEIGHT_BOLD` | `700` | Headings |

---

## 4. Spacing Scale (4px-based)

| Token | Value (px) | Usage |
|-------|-----------|-------|
| `SPACE_XS` | `4px` | Tight component spacing |
| `SPACE_SM` | `8px` | Standard component gap |
| `SPACE_MD` | `12px` | Section gap |
| `SPACE_LG` | `16px` | Page margin |
| `SPACE_XL` | `24px` | Major section gap |
| `SPACE_XL2` | `32px` | Large gap |

---

## 5. Layout Dimensions

| Token | Value | Usage |
|-------|-------|-------|
| `SIDEBAR_WIDTH` | `240px` | Primary navigation width |
| `SIDEBAR_WIDTH_COLLAPSED` | `64px` | Collapsed sidebar width |
| `HEADER_HEIGHT` | `48px` | Top bar height |
| `CONTENT_MAX_WIDTH` | `1400px` | Max content width |

---

## 6. Border Radius (Minimal)

Linear uses 4-6px, not 12px.

| Token | Value | Usage |
|-------|-------|-------|
| `BORDER_RADIUS_SM` | `4px` | Small elements |
| `BORDER_RADIUS_MD` | `6px` | Cards, inputs, buttons |
| `BORDER_RADIUS_LG` | `8px` | Modals, dialogs |
| `BORDER_RADIUS_FULL` | `9999px` | Pills, badges |
| `BORDER_WIDTH` | `1px` | Border stroke |

---

## 7. Component Specifications

### Button Variants

| Variant | Background | Hover | Text | Border |
|---------|-----------|-------|------|--------|
| Primary | `#6366F1` | `#4F46E5` | `#0B1120` | none |
| Secondary | `#17223A` | `#1E2A47` | `#E8EDF5` | `#2A3B5C` |
| Ghost | `transparent` | `#1E2A47` | `#9AA5B8` | none |
| Danger | `#EF4444` | `#DC2626` | `#0B1120` | none |

| Token | Value |
|-------|-------|
| `BTN_HEIGHT` | `32px` |
| `BTN_PADDING_X` | `12px` |
| `BTN_FONT_SIZE` | `12px` |
| `BTN_FONT_WEIGHT` | `500` |
| `BTN_BORDER_RADIUS` | `6px` |

### Navigation Items

| Token | Value |
|-------|-------|
| `NAV_ITEM_HEIGHT` | `36px` |
| `NAV_ITEM_PADDING_X` | `12px` |
| `NAV_ITEM_FONT_SIZE` | `13px` |
| `NAV_ITEM_FONT_WEIGHT` | `500` |
| `NAV_ITEM_BORDER_RADIUS` | `6px` |
| Active state | Background fill (`#253357`), no heavy border-left |
| Hover state | Background fill (`#1E2A47`) |

### Input Fields

| Token | Value |
|-------|-------|
| `INPUT_HEIGHT` | `32px` |
| `INPUT_PADDING_X` | `12px` |
| `INPUT_BORDER_RADIUS` | `6px` |
| `INPUT_FONT_SIZE` | `13px` |

### Table

| Token | Value |
|-------|-------|
| `TABLE_HEADER_HEIGHT` | `32px` |
| `TABLE_ROW_HEIGHT` | `36px` |
| `TABLE_CELL_PADDING` | `6px 12px` |

### Metric Card

| Token | Value |
|-------|-------|
| `METRIC_CARD_PADDING` | `12px 14px` |
| `METRIC_CARD_GAP` | `4px` |

---

## 8. Design Principles (Linear-Inspired)

1. **No excessive cards** — only use cards where grouping adds clarity
2. **No oversized dashboard statistics** — compact metric strips instead
3. **No excessive blue** — restrained indigo accent (`#6366F1`), not bright blue
4. **No glassmorphism** — flat surfaces with subtle borders
5. **No decorative animations** — minimal transitions for state changes only
6. **No generic AI dashboard aesthetics** — engineering infrastructure feel
7. **Neutral surfaces** — graphite, not pure black or colored backgrounds
8. **Precise typography** — Inter type scale, consistent weights
9. **Consistent spacing** — 4px-based scale throughout
10. **Clear hierarchy** — font size and weight communicate importance

---

## 9. Penpot Status

| Capability | Status | Notes |
|------------|--------|-------|
| MCP connection | ✅ Connected | `https://design.penpot.app/mcp/stream` |
| Authentication | ✅ Configured | OAuth token at `mcp-auth.json` |
| Active design session | ❌ None | No Penpot sessions connected |
| `penpotMgmt` | ❌ Null | Cannot create pages/components/tokens |
| Inspect design elements | ⚠️ Unverified | Requires active session |
| Export design elements | ⚠️ Unverified | Requires active session |

**Blocker:** User must open the ARRC Penpot file and activate MCP → Connect inside Penpot before design work can proceed in Penpot.

---

## 10. Files

| File | Purpose |
|------|---------|
| `arrc/desktop/styles/design_tokens.py` | Central design token definitions |
| `arrc/desktop/styles/theme.py` | Qt stylesheet generator using tokens |
| `arrc/desktop/styles/tokens.py` | Backward-compatible re-export |
| `arrc/desktop/widgets/sidebar.py` | Linear-inspired sidebar navigation |
| `arrc/desktop/widgets/topbar.py` | Compact top bar |
