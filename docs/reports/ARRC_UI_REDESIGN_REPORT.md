# ARRC UI Redesign Report

**Version:** 2.3.1  
**Date:** 2026-12-31  
**Scope:** ARRC Desktop Command Center (PySide6 NG6)  
**Status:** Phase 1 complete — design tokens + core views refactored

---

## 1. Penpot Connection Verification (Part 3)

### MCP Server Connection
- **Server:** `https://design.penpot.app/mcp/stream`
- **Auth:** OAuth 2.0 Bearer token at `/home/dagmawi/.local/share/kilo/mcp-auth.json`
- **Handshake:** ✅ Succeeded — server name "penpot", version "1.0.0", protocol 2024-11-05
- **Tools discovered:** `execute_code`, `export_shape`, `penpot_api_info`, `high_level_overview`, `submit_feedback`

### Active Design Session
- **Status:** ❌ None — "No Penpot sessions are connected"
- **`penpotMgmt`:** ❌ Null — cannot create pages, components, or design tokens
- **Blocker:** User must open ARRC Penpot file and activate MCP → Connect inside Penpot

### Creation Capabilities
- Pages / components / tokens: ❌ Cannot create (penpotMgmt null)
- Inspect elements: ⚠️ Unverified (requires active session)
- Export elements: ⚠️ Unverified (requires active session)

**Per Part 3 of the assignment:** Penpot design work is blocked. Implementation proceeds based on specified design principles directly in code.

---

## 2. Repository Audit (Part 4)

### Existing Strengths
- Signal-based UI thread safety (BackendClient → Qt signals → views)
- Design token system (design_tokens.py, theme.py)
- Reusable widgets: StatusBadge, DataTable, MetricCard, EmptyState, StatusIndicator
- Real backend data integration (no mocks)
- Setup wizard, runtime supervision, orchestrator lifecycle
- MCP architecture preserved

### Design Problems (vs Part 2 Requirements)
| Problem | Severity | Violation |
|---------|----------|-----------|
| Every element in a card | High | "Every element enclosed in a card" |
| Oversized metric statistics | High | "Oversized dashboard statistics" |
| Bright blue accent dominance | High | "Avoid excessive blue" |
| Generic AI dashboard look | Medium | "Generic AI dashboard aesthetics" |
| Excessive spacing between containers | Medium | "Excessive empty space" |
| No light theme | Low | "Coherent light theme" |

### Backend Data Available (Real, No Mocks)
overview, agents, tasks, resources, artifacts, audit events, metrics, config, CEFS, ELRS, authorization requests

---

## 3. Design Tokens Refined

Linear-inspired neutral graphite system:

- **Surfaces:** BG_APP `#0B1120`, BG_PANEL `#121A2E`, BG_SURFACE `#17223A`
- **Accent:** `#6366F1` (restrained indigo, not bright blue)
- **Typography:** Inter, 11px–32px scale, 400–700 weights
- **Spacing:** 4px-based (4, 8, 12, 16, 24, 32px)
- **Border radius:** 4px–8px max (minimal, not 12px)
- **Borders:** Subtle `#2A3B5C`, no glassmorphism

---

## 4. Files Modified

### Design System
| File | Change |
|------|--------|
| `arrc/desktop/styles/design_tokens.py` | Complete rewrite — Linear-inspired neutral graphite system |
| `arrc/desktop/styles/theme.py` | Updated sidebar/topbar stylesheets, removed heavy border-left active state |
| `arrc/desktop/styles/tokens.py` | Re-export from design_tokens.py for backward compatibility |

### Navigation
| File | Change |
|------|--------|
| `arrc/desktop/widgets/sidebar.py` | Section grouping, compact items (36px), subtle active state, no border-left |
| `arrc/desktop/widgets/topbar.py` | Compact height (48px), clean typography, minimal actions |

### Views Refactored (Linear-Inspired)
| File | Change |
|------|--------|
| `arrc/desktop/views/overview_view.py` | Reduced cards, compact metrics row, status strip |
| `arrc/desktop/views/engineering_team_view.py` | Compact status strip instead of metric cards |
| `arrc/desktop/views/workflows_view.py` | Compact styling, reduced card usage |
| `arrc/desktop/views/projects_view.py` | Compact styling, reduced card usage |
| `arrc/desktop/views/deliverables_qa_view.py` | Tabbed, compact, removed evidence grid card |
| `arrc/desktop/views/execution_history_view.py` | Tabbed, compact |
| `arrc/desktop/views/system_settings_view.py` | Tabbed, compact |
| `arrc/desktop/views/authorization_center_view.py` | Compact styling, restrained warning colors |

### Views Not Yet Refactored (Functional, Legacy Style)
| File | Status |
|------|--------|
| `command_center.py` | Imports from tokens.py (re-export works) |
| `setup_wizard.py` | Imports from design_tokens.py directly |
| `mcp_integration_view.py` | Imports from tokens.py |
| `artifacts_view.py` | Imports from tokens.py |
| `audit_view.py` | Imports from tokens.py |
| `agents_view.py` | Imports from tokens.py |
| `tasks_view.py` | Imports from tokens.py |
| `settings_view.py` | Imports from tokens.py |

---

## 5. Verification Results

### Compilation
- All 28 desktop Python files: ✅ Compile cleanly

### Tests
- `tests/test_dependency_manager.py`: ✅ 23/23 passed

### Application Launch
- `python3 -m arrc.desktop.main`: ✅ Starts successfully, backend initializes
- Backend components: Orchestrator, ResourceGovernor, Runtime Supervisor all start
- No import errors, no signal connection failures

### Gtk Theme Warnings
- `gtk.css` parsing warnings are system theme issues, not ARRC code issues

---

## 6. Remaining Work

### Visual Refinement (8 views)
Refactor remaining views from legacy card-heavy style to Linear-inspired compact style:
- command_center.py, setup_wizard.py, mcp_integration_view.py
- artifacts_view.py, audit_view.py, agents_view.py, tasks_view.py, settings_view.py

### Penpot Design File (Blocked)
Cannot proceed until user:
1. Opens ARRC Penpot design file at `https://design.penpot.app`
2. Activates MCP → Connect inside Penpot
3. Confirms active session

### Visual QA (Part 12)
Requires screenshot inspection capability:
1. Launch ARRC Desktop
2. Capture screenshot per screen
3. Compare against Penpot designs
4. Correct deviations
5. Repeat until acceptable

**Limitation:** Environment cannot visually inspect screenshots. Visual QA must be performed manually or with screenshot inspection capability.

### Documentation
- `docs/design/ARRC_DESIGN_SYSTEM.md` ✅ Created
- `docs/design/ARRC_INFORMATION_ARCHITECTURE.md` ✅ Created
- `docs/design/PENPOT_COMPONENT_MAPPING.md` ✅ Created
- `docs/reports/ARRC_UI_REDESIGN_REPORT.md` ✅ This file

---

## 7. Known Limitations

1. **Penpot blocked:** No active design session — cannot create Penpot design file
2. **No visual QA:** Cannot inspect screenshots in this environment
3. **8 views unrefactored:** Still use legacy card-heavy visual style
4. **Light theme:** Tokens specified but not yet implemented in Qt stylesheets

---

## 8. Next Phase

1. User activates Penpot MCP session
2. Create Penpot design file (pages 00–09)
3. Refactor remaining 8 views
4. Perform visual QA with screenshots
5. Update all documentation with Penpot-extracted values
