# Engineering Command Center — Desktop Architecture

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 1 of 2
**Subsystem:** Desktop Application (Engineering Command Center)

## Purpose

The Desktop application is ARRC's Engineering Command Center — the operational
interface through which a human can understand, inspect, supervise and control
the autonomous collective software engineering platform.

It is NOT a conversational interface competing with Kilo. Kilo remains the
primary human-facing conversational and coding interface. Desktop is the
operational command center.

## Architectural Boundaries (Strict Non-Goals)

- No second Orchestrator — Orchestrator remains the central execution authority
- No second MCP server — Desktop connects through existing ModularMCP
- No replacement of Kilo as conversational interface
- No duplication of subsystem business logic
- No duplication of persistence — Desktop uses BackendClient, not direct SQLite
- No hardcoded operational data — all views use real backend data
- No exposure of secrets or API keys
- No paid inference — LiteLLM remains the sole inference gateway
- No Docker or Kubernetes
- No competing persistent MCP process — Kilo owns the MCP client connection
- No automatic commit or push

## Application Architecture

```
Desktop UI (PySide6)
├── MainWindow (shell, navigation, view switching)
├── Sidebar (6 primary + 2 secondary navigation areas)
├── TopBar (page title, connection status, actions)
└── QStackedWidget (view containers)
    ├── OverviewView (operational command center)
    ├── WorkflowsView (AWE integration)
    ├── EngineeringTeamView (ACS, ACTIS, M-Ma'ed integration)
    ├── ProjectsView (PIS integration)
    ├── DeliverablesQAView (EWIS, CEFS integration)
    ├── SystemSettingsView (runtime management, config, security)
    ├── ExecutionHistoryView (ELRS integration)
    └── AuthorizationCenterView (human authorization)
```

## Data Flow

```
BackendClient → Orchestrator/AgentRuntime → Desktop UI
           ↓
    Subsystem Adapters (CEFS, ELRS, PIS, AWE, M-Ma'ed, EWIS)
           ↓
    View Models → Qt Widgets → User
```

Desktop never accesses SQLite directly. All data flows through BackendClient
and subsystem adapters. BackendClient creates its own Orchestrator instance —
Desktop does not manage the Orchestrator lifecycle independently.

## Runtime Ownership

| Service | Owner | Desktop Role |
|---------|-------|-------------|
| Redis | Runtime Supervisor | Detects, starts, monitors (owned) |
| LiteLLM | Runtime Supervisor | Detects, starts, monitors (owned) |
| ARRC Backend (Orchestrator) | Runtime Supervisor | Detects, starts, monitors (owned) |
| MCP Server | Kilo (external) | Configures agent-manager.json, no process ownership |
| Kilo CLI | User (external) | Detection only, no process management |

Desktop never terminates externally-owned services. It only starts and stops
services it owns.

## Service Interfaces

### BackendClient
- `list_agents()` — agent list with status, role, model, task
- `list_tasks()` — task list with status, priority, assignee
- `get_resources()` — resource governor stats (agent concurrency, limits)
- `list_artifacts()` — artifact list with verification status
- `get_safe_config()` — non-sensitive configuration values
- `refresh()` — trigger data refresh
- `shutdown()` — clean shutdown

### Subsystem Adapters (read-only)
- **CEFSAdapter** — verification plans, evidence, failures, feedback, remediation
- **ELRSAdapter** — execution timelines, checkpoints, provenance, replay safety, audit
- **PISAdapter** — project overview, codebase model, architecture, tests, decisions
- **AWEAdapter** — workflows, nodes, transitions, graph visualization
- **MMaedAdapter** — collective sessions, messages, findings, decisions, ownership
- **EWISAdapter** — workspaces, change sets, conflicts, integrations, rollbacks

### Signals (BackendSignals)
Qt signals for cross-thread communication:
- `connection_state_changed(str)` — backend connection status
- `overview_loaded(dict)` — overview data
- `agents_loaded(list)` — agent data
- `tasks_loaded(list)` — task data
- `resources_loaded(dict)` — resource data
- `artifacts_loaded(list)` — artifact data
- `audit_loaded(list)` — audit events
- `system_events_loaded(list)` — system events
- `metrics_loaded(dict)` — observability metrics
- `config_loaded(dict)` — safe configuration
- `refresh_started()` / `refresh_completed()` — refresh lifecycle
- `backend_shutdown()` — backend shutdown

## View Responsibilities

| View | Primary Responsibility | Subsystem Integration |
|------|----------------------|----------------------|
| Overview | System health, active objectives, resources, activity, alerts | BackendClient, ELRS |
| Workflows | Workflow graphs, node inspection, authorized pause/resume/cancel | AWE, BackendClient |
| Engineering Team | Agent overview, configuration, activity, collaboration | ACS, ACTIS, M-Ma'ed, BackendClient |
| Projects | Project overview, codebase model, architecture, decisions | PIS, BackendClient |
| Deliverables & QA | Change sets, verification evidence, deliverable acceptance | EWIS, CEFS, BackendClient |
| System & Settings | Runtime services, model config, resource policies, security | Runtime Supervisor, BackendClient |
| Execution History | Execution timelines, checkpoints, replay safety | ELRS, BackendClient |
| Authorization Center | Pending authorization requests, approve/reject, history | BackendClient |

## Error Handling

- Connection loss: TopBar shows disconnected status, sidebar items disabled
- Timeouts: Views show error states, not hardcoded success
- Partial data: Views display what's available, mark missing data as unavailable
- Service errors: Error labels shown, empty states for missing data
- Stale responses: Data marked as cached with timestamps
- Empty states: Clear messaging when no data is available

## Files Created

### Source Code
- `arrc/desktop/styles/design_tokens.py` — NG6 design tokens (extended)
- `arrc/desktop/widgets/components/status_badge.py` — Status badge component
- `arrc/desktop/widgets/components/data_table.py` — Data table component
- `arrc/desktop/widgets/components/progress_indicator.py` — Progress indicator
- `arrc/desktop/widgets/components/activity_feed.py` — Activity feed component
- `arrc/desktop/widgets/components/agent_identity_panel.py` — Agent identity card
- `arrc/desktop/widgets/components/task_card.py` — Task card component
- `arrc/desktop/widgets/components/workflow_node.py` — Workflow node component
- `arrc/desktop/widgets/components/evidence_reference.py` — Evidence reference card
- `arrc/desktop/widgets/components/permission_prompt.py` — Authorization dialog
- `arrc/desktop/widgets/components/loading_state.py` — Loading state component
- `arrc/desktop/widgets/components/filter_control.py` — Filter control component
- `arrc/desktop/widgets/components/search_interface.py` — Search interface component
- `arrc/desktop/adapters/cefs_adapter.py` — CEFS service adapter
- `arrc/desktop/adapters/elrs_adapter.py` — ELRS service adapter
- `arrc/desktop/adapters/pis_adapter.py` — PIS service adapter
- `arrc/desktop/adapters/awe_adapter.py` — AWE service adapter
- `arrc/desktop/adapters/mmaed_adapter.py` — M-Ma'ed service adapter
- `arrc/desktop/adapters/ewis_adapter.py` — EWIS service adapter
- `arrc/desktop/views/overview_view.py` — Overview view
- `arrc/desktop/views/workflows_view.py` — Workflows view
- `arrc/desktop/views/engineering_team_view.py` — Engineering Team view
- `arrc/desktop/views/projects_view.py` — Projects view
- `arrc/desktop/views/deliverables_qa_view.py` — Deliverables & QA view
- `arrc/desktop/views/execution_history_view.py` — Execution History view
- `arrc/desktop/views/authorization_center_view.py` — Authorization Center view
- `arrc/desktop/views/system_settings_view.py` — System & Settings view
- `arrc/desktop/windows/main_window.py` — Main window (rewritten for NG6 navigation)

### Modified Files
- `arrc/desktop/widgets/sidebar.py` — Updated to six NG6 primary navigation areas
- `arrc/desktop/styles/theme.py` — No changes needed (uses existing tokens)

### Tests
- No new Desktop test files (existing Desktop tests exercise views through MainWindow)
