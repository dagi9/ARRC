# ARRC Desktop UI — Forensic Audit Report

**Date:** 2026-12-31  
**Repository:** `/home/dagmawi/Documents/projects/swarm_gateway`  
**Branch:** `main`  
**Application Version:** 2.3.0 (pyproject.toml)  
**Desktop App Version:** `0.1.0-ng6-p1` (inconsistent — Defect #10)

---

## Executive Summary

The ARRC Desktop Command Center is built with **PySide6 >= 6.0, < 7.0** and follows a `QStackedWidget`-based view switching architecture managed by `MainWindow`. The application has a functional backend (`BackendClient` → `Orchestrator` → SQLite + Redis + LiteLLM) but the UI layer contains numerous **critical defects** that cause crashes, silent failures, broken navigation, and misleading displays.

This audit documents:
- Entry point and framework details
- Widget/component inventory with defects
- Styles/themes and design token inventory
- All 16 views and their navigation state
- Backend client/data contracts
- 40+ defects organized by severity
- Views not wired into navigation

---

## 1. Entry Point & Framework

### Entry Point
- **Console script:** `arrc-desktop` → `arrc.desktop.main:main`
- **Module:** `python -m arrc.desktop.main`
- **Chain:** `main()` → `DesktopApplication()` → `create_application()` → `QApplication` → `MainWindow` → `QStackedWidget` → views → `SetupWizard` (if needed) → `exec()`

### Framework
- **PySide6** (`>=6.0,<7.0`)
- All styling is done via Qt stylesheets (no QSS files — all inline Python strings)
- `Theme` class generates all stylesheets from design tokens
- Two token files: `tokens.py` (base) and `design_tokens.py` (extended NG6)

### Application Version Mismatch
- `main_window.py:260`: `app.setApplicationVersion("0.1.0-ng6-p1")`
- `pyproject.toml:7`: `version = "2.3.0"`
- **Defect #10** — UI reports wrong version.

---

## 2. Widget & Component Inventory

### Top-level widgets (`arrc/desktop/widgets/`)
| File | Status |
|------|--------|
| `sidebar.py` | Navigation with 8 items (6 primary, 2 secondary) |
| `topbar.py` | Page title, connection status, refresh/settings |
| `metric_card.py` | Value + label + subtext metric display |
| `status_indicator.py` | Colored dot + status text |
| `empty_state.py` | Title + description empty state |
| `confirm_dialog.py` | Destructive operation confirmation |

### Reusable components (`arrc/desktop/widgets/components/`)
| File | Status |
|------|--------|
| `data_table.py` | Styled QTableView with selection |
| `status_badge.py` | Colored dot + text status badge |
| `task_card.py` | Task display card |
| `activity_feed.py` | Chronological event stream |
| `agent_identity_panel.py` | Read-only agent card |
| `progress_indicator.py` | Progress bar with percentage |
| `search_interface.py` | Debounced search input |
| `filter_control.py` | Dropdown filter |
| `loading_state.py` | Animated spinner |
| `permission_prompt.py` | Authorization dialog |
| `workflow_node.py` | Workflow graph node |
| `evidence_reference.py` | CEFS evidence reference |

---

## 3. Styles & Design Tokens

### `theme.py` (421 lines)
Generates Qt stylesheets via classmethods:
- `application_stylesheet()`, `sidebar_stylesheet()`, `topbar_stylesheet()`
- `metric_card_stylesheet()`, `status_indicator_stylesheet()`, `empty_state_stylesheet()`
- `agent_card_stylesheet()`, `table_stylesheet()`, `status_color()`

### `design_tokens.py` (213 lines) & `tokens.py` (98 lines)
Shared token surface: backgrounds, foregrounds, accents, borders, typography (font sizes XS–XL3, weights Normal–Bold), spacing (XS–XL2), border radius, border width, shadows, z-index scale, transitions.

---

## 4. Views & Navigation

### MainWindow VIEW_MAP (8 wired views)
| View ID | File | Purpose |
|---------|------|---------|
| overview | overview_view.py | Operational command center |
| workflows | workflows_view.py | Workflow execution visibility |
| engineering_team | engineering_team_view.py | Agent operations |
| projects | projects_view.py | Project intelligence |
| deliverables_qa | deliverables_qa_view.py | Deliverables & QA |
| system_settings | system_settings_view.py | System & settings |
| execution_history | execution_history_view.py | ELRS execution history |
| authorization_center | authorization_center_view.py | Human authorization |

### Views NOT wired (absent from VIEW_MAP)
- `tasks_view.py` — Task management
- `audit_view.py` — Audit center
- `artifacts_view.py` — Artifact browser
- `resources_view.py` — Resource overview
- `settings_view.py` — Local settings
- `mcp_integration_view.py` — MCP integration (CRITICAL DEFECT — crashes on construction)
- `command_center.py` — Standalone widget (legacy)
- `agents_view.py` — Agent detail

**Sidebar nav:** 6 primary + 2 secondary items map to the 8 wired views only.

---

## 5. Backend Client / Data Contracts

`BackendClient` (`backend_client.py`, 807 lines) runs an asyncio event loop on a daemon thread. Communication via `BackendSignals` (`signals.py`, 94 lines, 28+ signals).

**Write methods that exist:** `spawn_agent()`, `stop_agent()`, `create_task()`, `approve_authorization()`, `reject_authorization()`

**Read methods that exist (private, async):** `_get_overview()`, `_get_agents()`, `_get_resources()`, `_get_authorization_requests()`, etc.

**Public methods that DON'T exist but are called by views:**
- `get_system_health()` (called by overview_view)
- `list_objectives()` (called by overview_view)
- `get_resources()` (called by overview_view)
- `pause_agent()` (called by engineering_team_view)
- `resume_agent()` (called by engineering_team_view)
- `cancel_agent_task()` (called by engineering_team_view)
- `get_authorization_requests()` (called by authorization_center_view)
- `get_authorization_history()` (called by authorization_center_view)
- `list_models()` (called by system_settings_view)
- `get_safe_config()` (called by system_settings_view)

All such calls raise `AttributeError`, silently caught by bare `except Exception: pass` → views silently fail to load data.

---

## 6. Critical Defects (Crash / Data Loss)

| # | File | Lines | Defect | Impact |
|---|------|-------|--------|--------|
| C1 | `mcp_integration_view.py` | 277–284 | `self._mcp_table` never initialized; `self._tools_table` unused | View crashes on construction — **MCP Integration unreachable** |
| C2 | `mcp_integration_view.py` | 536 | `config` variable undefined in `_on_verification_completed` | `NameError` on successful verification |
| C3 | `command_center.py` | 134 | System readiness StatusIndicator created and discarded | UI never updates from "Not Configured" — misleading status |
| C4 | `command_center.py` | 341 | `self._status_indicator` is a method, not a widget | `AttributeError` on `on_overview_loaded` |
| C5 | `overview_view.py` | 340–360 | Calls non-existent `get_system_health()`, `list_objectives()`, `get_resources()` | Overview silently shows no data |
| C6 | `engineering_team_view.py` | 385–401 | Calls non-existent `pause_agent()`, `resume_agent()`, `cancel_agent_task()` | Agent lifecycle buttons non-functional |
| C7 | `authorization_center_view.py` | 222, 245 | Calls non-existent `get_authorization_requests()`, `get_authorization_history()` | Authorization center shows no data |
| C8 | `system_settings_view.py` | 405, 451 | Calls non-existent `list_models()`, `get_safe_config()` | Model/config tabs show no data |

---

## 7. High/Medium Defects (Functional / Layout)

| # | File | Lines | Defect | Impact |
|---|------|-------|--------|--------|
| H1 | `main_window.py` | 260 | App version "0.1.0-ng6-p1" instead of "2.3.0" | Wrong version displayed in UI |
| H2 | `resources_view.py` | 36–37 | Missing `_start_refresh()` call | No independent refresh timer (works only via global refresh) |
| H3 | `workflows_view.py` | 122 | `selected_row_data` method overwritten with callback; signal never connected | Workflow selection non-functional |
| H4 | `application.py` | 93–99 | Wizard result ignored (both branches `pass`) | Main window shown regardless of setup completion/cancellation |
| H5 | `backend_client.py` | 110 | `asyncio.run()` blocks GUI thread during orchestrator startup | UI freeze on startup |
| H6 | `backend_client.py` | 152 | `_run_coro` blocks calling thread up to 30s per call | UI freeze on agent/task operations |
| H7 | `overview_view.py` | 365 | Accesses private `elrs._store` | Fragile coupling, may break |
| H8 | `execution_history_view.py` | 245, 276 | Accesses private `elrs._store` | Fragile coupling, may break |
| H9 | `overview_view.py` | 417 | Ambiguous progress percentage calculation | May show "7500%" instead of "75%" |

---

## 8. Low Defects (Cosmetic / Logic)

| # | File | Lines | Defect | Impact |
|---|------|-------|--------|--------|
| L1 | `system_settings_view.py` | 459 | Sensitive column always returns "No" | Incorrect security metadata display |
| L2 | `command_center.py` | 216, 250, 284 | Duplicate `layout.addWidget(title)` | Redundant widget in layout |
| L3 | `setup_wizard.py` | 435–436 | Fragile nested `.get()` chain | Silent false negatives for dependency status |
| L4 | `confirm_dialog.py` | 78 | Import after class definition | Style violation |

---

## 9. Rendering & Layout Issues

### Visual Hierarchy
- No clear typographic scale distinction between page headings, section headings, and body text
- `FONT_SIZE_XL` through `FONT_SIZE_XL3` defined but inconsistently applied
- `FG_TEXT_DIM` and `FG_INVERSE` defined but rarely used

### Layout Composition
- Sidebar uses fixed width (`SIDEBAR_WIDTH`) — no collapse option
- Content area has `CONTENT_MAX_WIDTH` constraint but views don't consistently respect it
- No consistent grid or column system across views

### Component Consistency
- `metric_card.py`, `status_indicator.py`, `status_badge.py` each have independent stylesheets
- Button styles vary across views (some use `ACCENT_PRIMARY`, others use hardcoded colors)
- No shared button component

### Spacing & Alignment
- `SPACE_MD.replace("px", "")` pattern used in `mcp_integration_view.py:166` — fragile string parsing
- `divider QLabel` used as horizontal rule in `sidebar.py:83` — semantically wrong element
- Duplicate `layout.addWidget(title)` in `command_center.py` — layout redundancy

### Navigation
- Sidebar has no visual indication of current page beyond checked state
- No breadcrumb navigation
- 8 views exist but cannot be reached via sidebar (not in VIEW_MAP)

### Setup Wizard Usability
- 9 stages with unclear step hierarchy
- Bootstrap stage progress bar lacks detailed per-step feedback
- No clear distinction between required vs optional dependencies
- Wizard result ignored by `application.py`

---

## 10. Information Density

### Overview View
- Attempts to show system status, active objectives, resources, activity feed, alerts in one view
- Calls non-existent backend methods → silently shows empty state
- No clear visual grouping of related information

### Resources View
- Missing `_start_refresh()` — only updates via global refresh signal
- No visual distinction between critical vs nominal resource levels

---

## 11. Launch & Inspection

### Launch Methods
```
arrc-desktop                          # Console script (recommended)
python -m arrc.desktop.main           # Module execution
python arrc/desktop/main.py           # Direct script
```

### Screenshot Capture
No existing screenshot mechanism discovered. Qt provides `QWidget.grab()` / `QScreen.grabWindow()` for programmatic capture. A temporary development-only capture mechanism will need to be implemented using Qt's rendering capabilities.

### Prerequisites for Visual Inspection
- PySide6 installed
- X11/Wayland display available
- `arrc-desktop` command on PATH

---

## 12. Preservation Requirements (Architecture Constraints)

| Constraint | Source |
|------------|--------|
| Runtime Supervisor owns Redis & LiteLLM lifecycle | `runtime_supervisor.py` |
| BackendClient owns in-process Orchestrator lifecycle | `backend_client.py` |
| Kilo owns its persistent stdio MCP process | `mcp_integration_view.py`, docs |
| No second Orchestrator | `runtime_supervisor.py` comments |
| No second MCP server | `runtime_supervisor.py` comments |
| Single stdio MCP server only | `runtime_supervisor.py` comments |
| $0 inference policy (LiteLLM only) | `runtime_supervisor.py` comments |
| Max 7 agents (6 workers + Orchestrator) | `config.py` `ResourceConfig` |
| PermissionService/ResourceGovernor authoritative | docs |
| No Docker/Kubernetes | docs |

---

## 13. Recommended Reconstruction Order

1. **Fix critical defects** (C1–C8) — restore broken functionality
2. **Establish design system** — tokens, components, stylesheets
3. **Rebuild MainWindow navigation** — wire all 14 views, fix sidebar
4. **Reconstruct six primary screens** — Overview, Missions, Projects, Engineering Team, Workflows, Deliverables
5. **Add Settings + System Health screens**
6. **Rebuild Setup Wizard** — polished onboarding with dependency status
7. **Visual development loop** — screenshot, inspect, critique, correct for every screen
8. **Functional validation** — verify navigation, settings, runtime status, error handling
9. **Final reports** — `ARRC_UI_UX_RECONSTRUCTION_REPORT.md`, `ARRC_VISUAL_QA_REPORT.md`

---

## 14. Files to Modify (Priority Order)

| File | Action | Reason |
|------|--------|--------|
| `mcp_integration_view.py` | Rewrite | Critical crash defects C1, C2 |
| `command_center.py` | Rewrite | Critical defects C3, C4; unused standalone widget |
| `overview_view.py` | Fix backend calls | Defects C5, H7, H9 |
| `engineering_team_view.py` | Fix backend calls | Defect C6 |
| `authorization_center_view.py` | Fix backend calls | Defect C7 |
| `system_settings_view.py` | Fix backend calls | Defect C8, L1 |
| `main_window.py` | Fix version + navigation | Defects H1, wire missing views |
| `workflows_view.py` | Fix selection | Defect H3 |
| `resources_view.py` | Add refresh timer | Defect H2 |
| `application.py` | Handle wizard result | Defect H4 |
| `backend_client.py` | Add missing public methods | Defects C5–C8 |
| `theme.py` / `design_tokens.py` | Extend design system | Step 3 |
| All 16 view files | Restyle | Step 4–5 |
| `setup_wizard.py` | Rebuild | Step 5 |

---

## 15. Known Limitations at Audit Time

- No screenshot capture mechanism exists — must be implemented for visual QA
- 8 views not wired into navigation — require MainWindow changes
- BackendClient missing public methods called by views — requires backend client additions
- Asyncio runs on GUI thread — startup freeze risk
- No visual regression testing infrastructure

---

**Next Step:** Produce the design system specification at `docs/reports/ARRC_UI_UX_DESIGN_SYSTEM.md`, then begin UI reconstruction.