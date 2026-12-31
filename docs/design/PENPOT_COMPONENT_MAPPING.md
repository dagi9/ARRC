# Penpot Component Mapping

**Version:** 2.3.1  
**Status:** Design tokens specified; Penpot file creation blocked  
**Penpot Server:** https://design.penpot.app/mcp/stream  
**Auth:** OAuth token at `/home/dagmawi/.local/share/kilo/mcp-auth.json`

---

## 1. Penpot Connection Status

| Capability | Status | Details |
|------------|--------|---------|
| MCP connection | ✅ Connected | Initialize handshake succeeded |
| Authentication | ✅ Configured | Bearer token stored |
| Active design session | ❌ None | No Penpot sessions connected |
| `penpotMgmt` | ❌ Null | Cannot create pages/components/tokens |
| `execute_code` | ✅ Available | Can inspect design elements if session active |
| `export_shape` | ✅ Available | Can export PNG/SVG if session active |
| `penpot_api_info` | ✅ Available | Can retrieve API docs |
| `high_level_overview` | ✅ Available | Returns tool usage instructions |
| `submit_feedback` | ✅ Available | Can submit feedback |

---

## 2. Blocker

**No active Penpot design session.** The MCP server responds:

> "No Penpot sessions are connected. Please connect the Penpot MCP plugin and retry."

**Required action:** User must:
1. Open the ARRC Penpot design file at `https://design.penpot.app`
2. Activate MCP → Connect inside Penpot
3. Confirm session is available

Until this happens, no Penpot design work can proceed. Design tokens below are specified by code and ready to be transferred to Penpot once the session is active.

---

## 3. Component Inventory → Penpot Mapping

| Component | Penpot Type | Tokens File | Status |
|-----------|-------------|-------------|--------|
| Sidebar | Frame + Group | `design_tokens.py` | Implemented in Qt |
| Navigation Item | Component (button) | `NAV_ITEM_*` | Implemented in Qt |
| Top Bar | Frame | `HEADER_HEIGHT` | Implemented in Qt |
| Status Badge | Component | `STATUS_BADGE_*` | Implemented in Qt |
| Data Table | Component | `TABLE_*` | Implemented in Qt |
| Metric Strip | Row component | `METRIC_CARD_*` | Implemented in Qt |
| Primary Button | Component | `BTN_PRIMARY_*` | Implemented in Qt |
| Secondary Button | Component | `BTN_SECONDARY_*` | Implemented in Qt |
| Ghost Button | Component | `BTN_GHOST_*` | Implemented in Qt |
| Danger Button | Component | `BTN_DANGER_*` | Implemented in Qt |
| Input Field | Component | `INPUT_*` | Implemented in Qt |
| Select / Dropdown | Component | `SELECT_*` | Specified |
| Dialog | Component | `DIALOG_*` | Specified |
| Toast / Notification | Component | `NOTIFICATION_*` | Specified |
| Empty State | Component | `EMPTY_STATE_*` | Implemented in Qt |
| Loading State | Component | `LOADING_SPINNER_*` | Specified |
| Page Layout | Frame | `PAGE_*` | Implemented in Qt |

---

## 4. Page Structure (Penpot-Ready)

When Penpot session becomes available, create file:

**ARRC — ENGINEERING DESIGN SYSTEM**

| Page | Purpose |
|------|---------|
| 00 — Foundations | Color tokens, typography, spacing, dimensions |
| 01 — Components | All reusable components with states |
| 02 — Application Shell | Sidebar, topbar, stacked view container |
| 03 — Overview | Operational command center |
| 04 — Projects | Project intelligence |
| 05 — Workflows | Workflow execution visibility |
| 06 — Engineering Team | Agent operations |
| 07 — Deliverables & QA | Change sets, verification, acceptance |
| 08 — Execution History | ELRS timeline, checkpoints, replay safety |
| 09 — System & Authorization | Runtime management, configuration, authorization |

---

## 5. Implementation Status

| Layer | Status | Notes |
|-------|--------|-------|
| Design tokens | ✅ Complete | `design_tokens.py` |
| Theme stylesheet | ✅ Complete | `theme.py` |
| Sidebar navigation | ✅ Complete | Linear-inspired, grouped |
| Top bar | ✅ Complete | Compact, professional |
| Overview view | ✅ Complete | Reduced cards, compact density |
| Engineering Team view | ✅ Complete | Compact metrics row |
| Workflows view | ✅ Complete | Compact styling |
| Projects view | ✅ Complete | Compact styling |
| Deliverables & QA view | ✅ Complete | Tabbed, compact |
| Execution History view | ✅ Complete | Tabbed, compact |
| System & Settings view | ✅ Complete | Tabbed, compact |
| Authorization Center view | ✅ Complete | Compact styling |
| Remaining views (8 views) | ⚠️ Legacy style | Import from `tokens.py` (re-export) — functional but not refactored |
| Visual QA (screenshots) | ⏳ Pending | Requires app running + screenshot inspection |
| Penpot design file | ❌ Blocked | No active session |
