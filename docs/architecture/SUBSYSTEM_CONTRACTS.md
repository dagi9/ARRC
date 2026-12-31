# Subsystem Contracts — ARRC 2.3.0

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 2 of 2

## IES — Intent Engineering System

**Interface:** `arrc.intent.*`

### Contracts
- `IES.parse_objective(text: str) → Specification` — Structure user intent
- `IES.revise_specification(spec_id, revisions) → Specification` — Update spec
- `IES.get_acceptance_criteria(spec_id) → list[Criterion]` — Get criteria

### Data
- Specification: objective, requirements, acceptance criteria, constraints
- Versioned: each revision creates new specification version

### Desktop Integration
- Overview: shows active objectives and specifications
- Projects: shows specification revisions

---

## AWE — Adaptive Workflow Engine

**Interface:** `arrc.awe.*`

### Contracts
- `AWE.create_workflow(specification) → Workflow` — Design workflow from spec
- `AWE.adapt_workflow(workflow_id, changes) → Workflow` — Adapt workflow
- `AWE.get_workflow_graph(workflow_id) → Graph` — Get node/edge graph
- `AWE.get_node_status(node_id) → NodeStatus` — Get node execution status

### Data
- Workflow: nodes, edges, dependencies, status, revision
- Node: description, assigned agent, inputs, outputs, status

### Desktop Integration
- Workflows: workflow list, graph visualization, node details
- Controls: pause, resume, cancel (routed through Orchestrator)

---

## PIS — Project Intelligence System

**Interface:** `arrc.intelligence.*`

### Contracts
- `PIS.get_project_overview(project_id) → ProjectData` — Project summary
- `PIS.get_codebase_model(project_id) → CodebaseModel` — Modules, deps, symbols
- `PIS.get_architecture_summary(project_id) → ArchitectureData` — Architecture
- `PIS.get_intelligence_health(project_id) → HealthData` — Indexing freshness

### Data
- Project: name, location, language, stack, directory structure
- Codebase: modules, dependencies, symbols, tests, conventions
- Health: last indexed, freshness, confidence

### Desktop Integration
- Projects: project list, codebase model, architecture, decisions
- Health: indexing status, freshness indicators

---

## ACTIS — Agent Capability & Tool Interface System

**Interface:** `arrc.actis.*`

### Contracts
- `ACTIS.register_capability(capability) → CapabilityID` — Register capability
- `ACTIS.get_tool_permissions(agent_id) → ToolPermissions` — Agent tool access
- `ACTIS.execute_tool(tool_id, args, context) → ToolResult` — Execute tool

### Data
- Capability: name, version, parameters, requirements
- Tool: name, command, permissions, side effects
- Execution: exit code, output, duration, errors

### Desktop Integration
- Engineering Team: agent capabilities, tool permissions
- System & Settings: model catalog, provider health

---

## ACS — Agent Configuration System

**Interface:** `arrc.acs.*`

### Contracts
- `ACS.configure_agent(role, model, capabilities) → AgentConfig` — Create config
- `ACS.get_agent_configuration(agent_id) → ConfigSnapshot` — Get config
- `ACS.list_agents() → list[AgentInfo]` — List all agents

### Data
- Agent: ID, role, model, configuration snapshot, status, task
- Configuration: role profile, model selection, tool permissions, context

### Desktop Integration
- Engineering Team: agent overview, configuration inspector, activity
- System & Settings: agent concurrency limits

---

## M-Ma'ed — Collective Engineering System

**Interface:** `arrc.mmaed.*`

### Contracts
- `MMaed.create_session(objective_id) → SessionID` — Create collective session
- `MMaed.exchange_message(session_id, agent_id, message) → MessageID` — Send message
- `MMaed.propose_decision(session_id, decision) → DecisionID` — Propose decision
- `MMaed.assign_ownership(session_id, agent_id, resource) → OwnershipID` — Assign ownership

### Data
- Session: ID, objective, participants, status
- Message: sender, recipient, content, timestamp
- Decision: proposer, status (proposed/accepted/rejected), rationale
- Ownership: agent, resource, transfer history

### Desktop Integration
- Engineering Team: collaboration view, collective decisions, ownership
- Projects: engineering decisions, coding conventions

---

## EWIS — Engineering Workspace & Integration System

**Interface:** `arrc.ewis.*`

### Contracts
- `EWIS.create_workspace(project_id) → WorkspaceID` — Create isolated workspace
- `EWIS.create_change_set(workspace_id, files) → ChangeSetID` — Create change set
- `EWIS.detect_conflicts(change_set_id) → list[Conflict]` — Detect conflicts
- `EWIS.integrate_change_set(change_set_id) → IntegrationResult` — Integrate changes
- `EWIS.rollback(change_set_id) → RollbackResult` — Rollback changes

### Data
- Workspace: ID, project, agent, filesystem location, status
- ChangeSet: ID, workspace, files changed, revision, conflict status
- Conflict: category, severity, files, resolution
- Integration: plan, steps, result, authorization

### Desktop Integration
- Deliverables & QA: change sets, file changes, conflicts, integration status
- System & Settings: workspace restrictions

---

## CEFS — Continuous Engineering Feedback System

**Interface:** `arrc.cefs.*`

### Contracts
- `CEFS.create_verification_plan(objective_id, scope, profile) → PlanID` — Create plan
- `CEFS.execute_quality_gate(plan_id, gate_id, tool, args) → GateResult` — Execute gate
- `CEFS.record_evidence(run_id, plan_id, gate_id, tool, result) → EvidenceID` — Record evidence
- `CEFS.classify_failure(check_id, gate_id, error) → FailureClassification` — Classify failure
- `CEFS.create_remediation_attempt(failure_id, agent_id) → AttemptID` — Create remediation
- `CEFS.link_evidence_to_change_set(evidence_id, change_set_id) → LinkResult` — Link evidence

### Data
- Plan: ID, objective, scope, profile, gates, status
- Gate: ID, name, category, mandatory, weight, result
- Evidence: ID, run, gate, tool, result, source, confidence, revision
- Failure: ID, category, severity, cause, recommendation
- Remediation: ID, failure, agent, action, status, result

### Desktop Integration
- Deliverables & QA: verification plans, gate results, evidence, remediation
- Execution History: verification events in timeline

---

## ELRS — Execution Ledger & Replay System

**Interface:** `arrc.elrs.*`

### Contracts
- `ELRS.append_event(event_type, source, payload, ...) → EventID` — Record event
- `ELRS.get_timeline(objective_id) → Timeline` — Get execution timeline
- `ELRS.create_checkpoint(objective_id, session, state) → CheckpointID` — Create checkpoint
- `ELRS.validate_checkpoint(checkpoint_id) → Validation` — Validate checkpoint
- `ELRS.reconstruct_state(objective_id) → ReconstructionState` — Reconstruct state
- `ELRS.assess_replay_safety(operation_type) → SafetyClassification` — Assess replay safety
- `ELRS.request_replay(session_id, objective_id, mode) → RequestID` — Request replay

### Data
- Event: ID, type, version, timestamp, source, category, payload, causal fields
- Checkpoint: ID, type, objective, session, state, integrity hash, eligibility
- Provenance: ID, objective, agent, tool, change_set, evidence, deliverable
- Replay: ID, mode, safety classification, authorization state, result

### Desktop Integration
- Execution History: timelines, checkpoints, replay safety
- System & Settings: replay policies, authorization

## Integration Contracts

| From → To | Contract | Data |
|-----------|----------|------|
| IES → AWE | Specification → Workflow | Specification revision |
| AWE → ACS | Workflow nodes → Agent configs | Role, capabilities, task |
| ACS → ACTIS | Agent → Tool permissions | Capability, tool access |
| ACTIS → M-Ma'ed | Tool execution → Collaboration | Execution results, findings |
| M-Ma'ed → EWIS | Decisions → Change sets | Ownership, file changes |
| EWIS → CEFS | Change sets → Verification | Evidence linked to revision |
| CEFS → ELRS | Verification → Execution history | Evidence, failures, remediation |
| ELRS → Desktop | History → UI | Timelines, checkpoints, replay |
