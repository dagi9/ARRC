# Desktop Design System

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 1 of 2
**Module:** `arrc/desktop/styles/design_tokens.py`, `arrc/desktop/styles/theme.py`, `arrc/desktop/styles/tokens.py`

## Visual Direction

- Dark graphite and midnight blue foundation
- Restrained cyan or blue accent
- Professional engineering software aesthetic
- High information density without visual clutter
- Clear typography
- Consistent spacing
- Purposeful iconography
- Subtle status indicators
- Readable data visualizations
- Strong information hierarchy

## Avoid

- Excessive gradients
- Unnecessary glowing effects
- Oversized cards
- Decorative animations
- Excessive borders
- Unnecessary empty space
- Inconsistent component styling
- Unreadable tiny text
- Decorative charts with no operational meaning

## Color System (Semantic Tokens)

### Backgrounds

| Token | Value | Usage |
|-------|-------|-------|
| BG_APP | #0B1120 | Deep navy application background |
| BG_PANEL | #121A2E | Slightly lighter panel background |
| BG_CARD | #17223A | Card background |
| BG_INPUT | #0E1628 | Input field background |
| BG_HOVER | #1E2A47 | Hover state background |
| BG_ACTIVE | #253357 | Active/selected state background |
| BG_SURFACE | #17223A | Elevated surface |

### Foregrounds

| Token | Value | Usage |
|-------|-------|-------|
| FG_TEXT | #E8EDF5 | Primary text |
| FG_TEXT_MUTED | #9AA5B8 | Secondary/muted text |
| FG_TEXT_DIM | #6B748C | Dimmed text |
| FG_INVERSE | #0B1120 | Inverse text (on accent) |

### Accents

| Token | Value | Usage |
|-------|-------|-------|
| ACCENT_PRIMARY | #3B82F6 | Blue accent (primary actions) |
| ACCENT_SUCCESS | #10B981 | Green (healthy, success) |
| ACCENT_WARNING | #F59E0B | Amber (warning, pending) |
| ACCENT_ERROR | #EF4444 | Red (error, failed) |
| ACCENT_INFO | #06B6D4 | Cyan (info, running) |

### Status Badges

| Token | Value | Usage |
|-------|-------|-------|
| BADGE_CONNECTED | #10B981 | Healthy / connected |
| BADGE_DEGRADED | #F59E0B | Warning / degraded |
| BADGE_DISCONNECTED | #EF4444 | Error / disconnected |
| BADGE_IDLE | #6B7280 | Idle |
| BADGE_RUNNING | #3B82F6 | Running / active |
| BADGE_COMPLETED | #10B981 | Completed / success |
| BADGE_FAILED | #EF4444 | Failed / error |
| BADGE_BLOCKED | #EF4444 | Blocked |
| BADGE_PENDING | #F59E0B | Pending / waiting |

**Color is never used alone to communicate critical state** — every status badge includes a text label.

## Typography

| Token | Value | Usage |
|-------|-------|-------|
| FONT_FAMILY | Inter, system-ui, sans-serif | Primary interface font |
| FONT_FAMILY_MONO | ui-monospace, SF Mono, Consolas | Monospaced technical text |
| FONT_SIZE_XS | 11px | Labels, metadata |
| FONT_SIZE_SM | 12px | Body text, small text |
| FONT_SIZE_BASE | 13px | Default body text |
| FONT_SIZE_MD | 14px | Data table typography |
| FONT_SIZE_LG | 16px | Section headings |
| FONT_SIZE_XL | 20px | Page titles |
| FONT_SIZE_XL2 | 24px | Metric values |
| FONT_SIZE_XL3 | 32px | Hero headings |

| Token | Value | Usage |
|-------|-------|-------|
| FONT_WEIGHT_NORMAL | 400 | Regular text |
| FONT_WEIGHT_MEDIUM | 500 | Emphasized text |
| FONT_WEIGHT_SEMIBOLD | 600 | Subheadings |
| FONT_WEIGHT_BOLD | 700 | Important values |

## Spacing and Layout

| Token | Value | Usage |
|-------|-------|-------|
| SPACE_XS | 4px | Tight component padding |
| SPACE_SM | 8px | Standard component padding |
| SPACE_MD | 12px | Panel spacing |
| SPACE_LG | 16px | Page margins |
| SPACE_XL | 24px | Section spacing |
| SPACE_XL2 | 32px | Major section spacing |

| Token | Value | Usage |
|-------|-------|-------|
| SIDEBAR_WIDTH | 220px | Sidebar width |
| HEADER_HEIGHT | 56px | Top bar height |
| CONTENT_MAX_WIDTH | 1400px | Maximum content width |

| Token | Value | Usage |
|-------|-------|-------|
| BORDER_RADIUS_SM | 6px | Small components |
| BORDER_RADIUS_MD | 8px | Cards, panels |
| BORDER_RADIUS_LG | 12px | Large cards |
| BORDER_RADIUS_FULL | 9999px | Pills, badges |

## Reusable Components

| Component | Module | Purpose |
|-----------|--------|---------|
| StatusBadge | `widgets/components/status_badge.py` | Colored dot + text label (never color-only) |
| DataTable | `widgets/components/data_table.py` | Consistent table with selection, empty states |
| ProgressIndicator | `widgets/components/progress_indicator.py` | Progress bar with percentage |
| ActivityFeed | `widgets/components/activity_feed.py` | Chronological event stream |
| AgentIdentityPanel | `widgets/components/agent_identity_panel.py` | Agent identity, role, model, status |
| TaskCard | `widgets/components/task_card.py` | Task status, agent, progress, metadata |
| WorkflowNode | `widgets/components/workflow_node.py` | Workflow node in graph views |
| EvidenceReference | `widgets/components/evidence_reference.py` | CEFS verification evidence |
| PermissionPrompt | `widgets/components/permission_prompt.py` | Authorization request dialog |
| LoadingState | `widgets/components/loading_state.py` | Spinner + loading message |
| FilterControl | `widgets/components/filter_control.py` | Dropdown filter control |
| SearchInterface | `widgets/components/search_interface.py` | Debounced search input |

### Existing Components (reused)

| Component | Module | Purpose |
|-----------|--------|---------|
| Sidebar | `widgets/sidebar.py` | Left navigation (6 primary + 2 secondary areas) |
| TopBar | `widgets/topbar.py` | Page title, connection status, actions |
| StatusIndicator | `widgets/status_indicator.py` | Backend connection status |
| MetricCard | `widgets/metric_card.py` | Key system metrics |
| EmptyState | `widgets/empty_state.py` | Empty state with title and description |
| ConfirmDialog | `widgets/confirm_dialog.py` | Confirmation for destructive operations |

## Theme Application

`Theme` class in `theme.py` generates Qt stylesheets from design tokens:
- `application_stylesheet()` — base QApplication styles
- `sidebar_stylesheet()` — sidebar styling
- `topbar_stylesheet()` — top bar styling
- `metric_card_stylesheet()` — metric card styling
- `table_stylesheet()` — data table styling
- `agent_card_stylesheet()` — agent card styling
- `empty_state_stylesheet()` — empty state styling
- `status_color(status)` — color lookup for status strings

## Files Created

- `arrc/desktop/styles/design_tokens.py` — Extended NG6 design tokens
- `arrc/desktop/widgets/components/*.py` — 13 reusable NG6 components

### Modified Files
- None (theme.py and tokens.py unchanged)
