# Desktop Experience Blueprint

**Project:** swarm_gateway (ARRC)
**Milestone:** NG1 — Core Architecture, Contracts & Performance Foundations (Prompt 1)
**Status:** Blueprint only; no new screens implemented

The Desktop evolves into the **ARRC Engineering Command Center**. Kilo remains
the primary conversational interface. The Desktop provides operational
visibility, inspection, and governance — it does not duplicate the Orchestrator
and does not create a competing chat interface.

## Information architecture

1. **Overview** — system health, runtime status, active objectives
2. **Workflows** — workflow graphs, stage transitions, checkpoints
3. **Engineering Team** — team membership, agent workload, collaboration
4. **Projects** — project intelligence, workspace, file ownership
5. **Deliverables & QA** — artifacts, verification results, QA decisions
6. **System & Settings** — configuration, MCP integration, secrets (redacted)

## Data contracts required by Desktop views

Each view consumes real backend state (never decorative mock data):

- Overview → `ExecutionSession`, `ELRS` events, `RuntimeSupervisor` health
- Workflows → `WorkflowGraph`, `WorkflowTransition`, AWE state
- Engineering Team → `EngineeringTeam`, `TeamMember`, `TeamProgress`, M-Ma'ed
- Projects → `ProjectWorkspace`, `WorkspaceOwnership`, PIS model
- Deliverables & QA → `ArtifactID`, `VerificationRun`, `TestResult`, CEFS
- System & Settings → `SecurityPolicy`, `ResourcePolicy`, MCP config status

## Design-system foundations

- Dark graphite / midnight-blue visual direction
- Restrained blue or cyan accents
- Clear information hierarchy
- Consistent status semantics (pending / running / passed / failed / blocked)
- Readable data density with progressive disclosure
- Keyboard accessibility
- Responsive desktop layouts

## Backend integration blueprint

The Desktop talks to ARRC Core through:

- The existing `BackendClient` (sole owner of the in-process Orchestrator)
- The `RuntimeSupervisor` (owns Redis/LiteLLM/Backend lifecycle)
- The `EventRecorder` / observability store (durable events)
- MCP integration state (Kilo owns the persistent stdio MCP process; Desktop
  does not launch a competing process)

## What is NOT done in Prompt 1

No new Desktop screens, widgets, or view implementations are added. The
existing Desktop (PySide6) is preserved unchanged. This blueprint documents
the information architecture and service interfaces Prompt 2 will implement
against.

## Status

Blueprint documented here. No code changes to `arrc/desktop/` in Prompt 1.
