# Desktop Information Architecture

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 1 of 2

## Primary Navigation (Six Areas)

Per NG6 spec section 5, the main navigation contains six primary operational areas:

| ID | Label | Purpose | Subsystem Integration |
|----|-------|---------|----------------------|
| overview | Overview | Operational command center — "What is happening right now?" | BackendClient, ELRS |
| workflows | Workflows | Workflow inspection and management | AWE, BackendClient |
| engineering_team | Engineering Team | Agent operations and inspection | ACS, ACTIS, M-Ma'ed, BackendClient |
| projects | Projects | Project intelligence | PIS, BackendClient |
| deliverables_qa | Deliverables & QA | Change sets and verification | EWIS, CEFS, BackendClient |
| system_settings | System & Settings | Runtime management and configuration | Runtime Supervisor, BackendClient |

## Secondary Navigation

| ID | Label | Purpose | Subsystem Integration |
|----|-------|---------|----------------------|
| execution_history | Execution History | Execution timeline, checkpoints, replay safety | ELRS, BackendClient |
| authorization_center | Authorization Center | Human authorization for consequential actions | BackendClient |

## Navigation Behavior

- Clicking a navigation item switches the QStackedWidget view
- The TopBar title updates to match the selected view
- All navigation items are enabled when backend is connected, disabled otherwise
- Context is preserved when navigating between related views
- No technical internals exposed in primary navigation

## Contextual Navigation Examples

- Opening a workflow from Overview → opens Workflows view with that workflow selected
- Opening an agent from a workflow → opens Engineering Team with that agent's details
- Opening a project from a ChangeSet → opens Projects view with that project
- Opening a verification failure → opens Deliverables & QA with relevant evidence
- Opening an execution event → opens Execution History with that event's provenance

## Page Responsibilities

### Overview
Answers: "What is happening in ARRC right now?"
- System status (Orchestrator, AgentRuntime, Redis, LiteLLM, MCP, Database)
- Active engineering objectives with status and progress
- Resource monitoring (CPU, RAM, storage, agents, inference)
- Recent activity feed
- Important alerts (infrastructure failures, stalled tasks, verification failures)

### Workflows
Workflow inspection and management:
- Workflow list with status, type, node count
- Workflow graph visualization (nodes + edges)
- Node detail (description, agent, dependencies, inputs, outputs, status)
- Authorized controls: pause, resume, cancel (routed through Orchestrator)

### Engineering Team
Agent operations:
- Team overview (active, idle, blocked, failed, completed counts)
- Seven-agent maximum notice (including Orchestrator)
- Agent identity panel (ID, role, model, config snapshot, capabilities)
- Agent activity (recent events from M-Ma'ed)
- Authorized controls: pause agent, resume agent, cancel task

### Projects
Project intelligence:
- Project list with name, language, status, last indexed
- Project detail (codebase model, modules, dependencies, symbols)
- Intelligence health (freshness, last indexed time)
- Engineering decisions and coding conventions

### Deliverables & QA
Change sets and verification:
- Change set inspection (files changed, conflicts, integration status)
- Verification center (plans, gates, evidence, remediation)
- Deliverable acceptance (created, integrated, verified, accepted)
- Evidence linked to exact code revision

### System & Settings
Runtime management:
- Runtime services (Redis, LiteLLM, Backend, MCP) with state and health
- Model and provider configuration (no API keys exposed)
- Resource policies (max agents, concurrency, timeouts)
- Security and permissions (tool policies, authorization)
- Configuration management (effective vs defaults)

### Execution History
ELRS integration:
- Objectives timeline (chronological event view)
- Checkpoints (validity classification)
- Replay safety assessment (operation classification)

### Authorization Center
Human authorization:
- Pending authorization requests table
- Approve/reject controls (missing response is NOT approval)
- Authorization history

## Files Created

- `docs/architecture/ENGINEERING_COMMAND_CENTER.md` — Application architecture
- `docs/architecture/DESKTOP_INFORMATION_ARCHITECTURE.md` — This file
