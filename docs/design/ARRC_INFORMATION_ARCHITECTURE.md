# ARRC Information Architecture

**Version:** 2.3.1  
**Status:** Draft — implementation in progress  
**Navigation Model:** Three groups — Workspace, Engineering, System + Tools section

---

## 1. Navigation Structure

The application shell uses a left sidebar with grouped navigation items. Eight views total:

### WORKSPACE Group

| ID | Label | Purpose |
|----|-------|---------|
| `overview` | Overview | Operational command center — what ARRC is doing right now |
| `projects` | Projects | Project intelligence — codebase models, decisions, health |
| `workflows` | Workflows | Workflow execution visibility — graphs, nodes, dependencies |

### ENGINEERING Group

| ID | Label | Purpose |
|----|-------|---------|
| `engineering_team` | Engineering Team | Agent operations — configuration, status, controls |
| `deliverables_qa` | Deliverables & QA | Change sets, verification evidence, deliverable acceptance |

### SYSTEM Group

| ID | Label | Purpose |
|----|-------|---------|
| `system_settings` | System & Settings | Runtime management, configuration, security |

### TOOLS Group (Secondary)

| ID | Label | Purpose |
|----|-------|---------|
| `execution_history` | Execution History | ELRS audit timeline, checkpoints, replay safety |
| `authorization_center` | Authorization Center | Human authorization for consequential actions |

---

## 2. View Specifications

### Overview (SCREEN 1)

Primary landing page. Answers: "What is happening in ARRC right now?"

- System status row (Orchestrator, Agent Runtime, Redis, LiteLLM, MCP, Database)
- Active engineering objectives with progress
- Resource monitoring (CPU, RAM, Agents, Inference)
- Recent activity feed
- Important alerts list

### Projects (SCREEN 2)

- Projects list table (ID, Name, Language, Status, Last Indexed)
- Project detail: ID, Name, Language, Status, Codebase Model, Intelligence Health, Engineering Decisions

### Workflows (SCREEN 3)

- Workflows table (ID, Objective, Type, Status, Nodes, Created)
- Workflow detail: ID, Type, Status, Objective, Nodes table
- Authorized controls: Pause, Resume, Cancel

### Engineering Team (SCREEN 4)

- Status metric strip (Active, Idle, Blocked, Failed, Completed)
- Agents table (ID, Role, Model, Status, Task)
- Agent detail panel: Identity, Recent Activity
- Authorized controls: Pause Agent, Resume Agent, Cancel Task

### Deliverables & QA (SCREEN 5)

Three tabs: Change Sets, Verification Center, Deliverables
- Change sets table
- Verification evidence table
- Deliverables table (ID, Type, Created, Integrated, Verified, Accepted)

### Execution History (SCREEN 6)

Three tabs: Objectives Timeline, Checkpoints, Replay Safety
- Timeline table with filter
- Checkpoints table
- Replay safety assessment (read-only guidance)

### System & Settings (SCREEN 7)

Six tabs: Runtime Management, Model Configuration, Resource Policies, Security & Permissions, Configuration, Dependency Health
- Runtime services table
- Model/provider configuration
- Resource policies
- Permissions table
- Configuration management (sensitive values masked)
- Dependency health with install option (DEB only)

### Authorization Center (SCREEN 8)

- Authorization policy notice
- Pending requests table
- Approve / Reject controls
- Authorization history table

---

## 3. Layout Rules

| Rule | Specification |
|------|--------------|
| Sidebar width | 240px |
| Top bar height | 48px |
| Page margins | 16px (SPACE_LG) |
| Section gap | 12px (SPACE_MD) |
| Card gap | 12px (SPACE_MD) |
| Max content width | 1400px |
| View layout | QVBoxLayout with header + content areas |

---

## 4. Backend Data Integration

All views receive real data through `BackendClient` via Qt signals:

| Signal | Payload | Consuming Views |
|--------|---------|-----------------|
| `overview_loaded` | `dict` (health, objectives, resources) | Overview |
| `resources_loaded` | `dict` (cpu, ram, agents, inference) | Overview, System Settings |
| `agents_loaded` | `list[dict]` | Engineering Team |
| `config_loaded` | `dict` | System Settings |
| `authorization_requests_loaded` | `list[dict]` | Authorization Center |
| `audit_loaded` | `list[dict]` | Authorization Center |

Backend integration is real — no mock data.

---

## 5. Navigation Flow

```
Sidebar → View Switch (QStackedWidget) → View Content
   ↑                                          ↓
Top Bar (Refresh, Settings) ← Status Indicator
```

- Clicking a nav item emits `nav_selected(str)` → MainWindow switches view
- View title updates in top bar
- Connection status updates in top bar
- Refresh triggers backend data reload via signals
