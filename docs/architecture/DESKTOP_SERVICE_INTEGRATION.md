# Desktop Service Integration

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 1 of 2

## Subsystem Integration Matrix

| Subsystem | Service Interface | Data Availability | Desktop Integration | Missing Functionality |
|-----------|------------------|-------------------|---------------------|----------------------|
| NG1 IES | BackendClient.get_safe_config() | Specification data | Overview, Projects | Full specification revision history |
| NG2 PIS | PISAdapter | Project overview, codebase model, architecture, tests, decisions, health | Projects view | Real-time indexing status |
| NG3 IES/AWE/ACS | AWEAdapter, BackendClient | Workflows, nodes, transitions, agent configs | Workflows, Engineering Team | Workflow execution control beyond pause/resume/cancel |
| NG4 M-Ma'ed | MMaedAdapter | Collective sessions, messages, findings, decisions, ownership | Engineering Team | Real-time message streaming |
| NG4 EWIS | EWISAdapter | Workspaces, change sets, conflicts, integrations, rollbacks | Deliverables & QA | Diff visualization, rollback execution |
| NG5 CEFS | CEFSAdapter | Verification plans, evidence, failures, feedback, remediation | Deliverables & QA | Real-time gate execution status |
| NG5 ELRS | ELRSAdapter | Execution timelines, checkpoints, provenance, replay safety, audit | Execution History | Replay execution (Desktop submits requests only) |
| Orchestrator | BackendClient | Agent lifecycle, task management, overview | All views | Direct workflow engine control |
| AgentRuntime | BackendClient | Agent status, spawning, stopping | Engineering Team | Direct agent execution control |
| ACTIS | BackendClient | Capabilities, tools, permissions | Engineering Team | Tool execution monitoring |
| Runtime Supervisor | RuntimeSupervisor | Service lifecycle (Redis, LiteLLM, Backend, MCP) | System & Settings | Service configuration editing |
| PermissionService | BackendClient | Tool authorization policies | System & Settings | Permission rule editing |
| ResourceGovernor | BackendClient | Agent caps, concurrency limits | System & Settings | Policy value editing |
| ModularMCP | Kilo (external) | MCP server configuration | System & Settings | MCP client connection management |

## Service Adapters

All adapters are read-only and located in `arrc/desktop/adapters/`:

| Adapter | File | Subsystem | Data Provided |
|---------|------|-----------|---------------|
| CEFSAdapter | `cefs_adapter.py` | CEFS (NG5P1) | Plans, evidence, failures, feedback, remediation |
| ELRSAdapter | `elrs_adapter.py` | ELRS (NG5P2) | Timelines, checkpoints, provenance, replay safety, audit |
| PISAdapter | `pis_adapter.py` | PIS (NG2) | Projects, codebase model, architecture, tests, decisions |
| AWEAdapter | `awe_adapter.py` | AWE (NG3) | Workflows, nodes, transitions, graph |
| MMaedAdapter | `mmaed_adapter.py` | M-Ma'ed (NG4) | Sessions, messages, findings, decisions, ownership |
| EWISAdapter | `ewis_adapter.py` | EWIS (NG4) | Workspaces, change sets, conflicts, integrations |

## Data Flow Pattern

```
BackendClient → [subsystem] → Adapter → View Model → Qt Widget
```

1. BackendClient fetches raw data from Orchestrator/database
2. Adapter transforms raw data into UI-friendly format
3. View populates Qt widgets with transformed data
4. User interacts with widget → BackendClient executes action

## Error Handling by Subsystem

| Subsystem | Unavailable Behavior |
|-----------|---------------------|
| BackendClient | Connection error shown, views disabled |
| CEFS | Empty evidence table, "No verification data" |
| ELRS | Empty timeline, "No execution history" |
| PIS | Empty project list, "No project data" |
| AWE | Empty workflow list, "No workflows" |
| M-Ma'ed | Empty collaboration, "No collective sessions" |
| EWIS | Empty change sets, "No change sets" |

## Integration Limitations

1. **CEFS MCP integration** was missing from NG5 Prompt 1 — added in NG6 Prompt 1 via `register_cefs_modules()` in modular_server.py
2. **Workflow execution control** — Desktop can request pause/resume/cancel but cannot directly modify workflow definitions
3. **Real-time streaming** — Desktop uses 5-second refresh polling, not WebSocket streaming
4. **Replay execution** — Desktop submits replay requests to ELRS but does not execute them directly
5. **Diff visualization** — Change set file diffs are not rendered (file paths shown only)
6. **MCP connection** — Desktop configures MCP in Kilo's agent-manager.json but does not manage the MCP client connection

## Files Created

- `arrc/desktop/adapters/cefs_adapter.py`
- `arrc/desktop/adapters/elrs_adapter.py`
- `arrc/desktop/adapters/pis_adapter.py`
- `arrc/desktop/adapters/awe_adapter.py`
- `arrc/desktop/adapters/mmaed_adapter.py`
- `arrc/desktop/adapters/ewis_adapter.py`

### Modified Files
- `arrc/mcp/modular_server.py` — Added `register_cefs_modules()` and `register_elrs_modules()` (CEFS was missing from NG5 Prompt 1)
