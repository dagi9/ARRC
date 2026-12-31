"""Explicit architectural contracts for the nine NG1 subsystems.

Each subsystem is represented by a :class:`SubsystemContract` dataclass that
states its responsibility, inputs, outputs, owned data, dependencies, public
interfaces, events produced/consumed, lifecycle, error handling, permission
requirements, resource constraints, persistence requirements, integration
points, and explicit non-responsibilities.

These contracts are *machine-checkable data structures* that document the
intended architecture. They are not service implementations — per the NG1
charter, the nine subsystems are not fully implemented in Prompt 1. The
contracts establish the boundaries so that Prompt 2 (and later) can implement
them without colliding.

The existing ARRC Core Orchestrator remains the central execution and
coordination authority; none of these contracts introduce a second
Orchestrator, MCP server, or inference gateway.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.engineering.events import EventCategory


@dataclass
class SubsystemContract:
    """A complete architectural contract for one NG1 subsystem."""

    name: str
    short_name: str
    responsibility: str
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    owned_data: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    public_interfaces: list[str] = field(default_factory=list)
    events_produced: list[str] = field(default_factory=list)
    events_consumed: list[str] = field(default_factory=list)
    lifecycle: str = ""
    error_handling: str = ""
    permission_requirements: list[str] = field(default_factory=list)
    resource_constraints: list[str] = field(default_factory=list)
    persistence_requirements: list[str] = field(default_factory=list)
    integration_points: list[str] = field(default_factory=list)
    non_responsibilities: list[str] = field(default_factory=list)

    def event_categories(self) -> list[str]:
        """Derive the event categories this subsystem touches."""
        cats: set[str] = set()
        for et in self.events_produced + self.events_consumed:
            # Prefix-based mapping to EventCategory constants.
            prefix = et.split(".")[0]
            mapping = {
                "intent": EventCategory.INTENT,
                "workflow": EventCategory.WORKFLOW,
                "project": EventCategory.PROJECT_INTELLIGENCE,
                "agent_configuration": EventCategory.AGENT_CONFIGURATION,
                "agent": EventCategory.AGENT_LIFECYCLE,
                "capability": EventCategory.CAPABILITY_EXECUTION,
                "collaboration": EventCategory.COLLABORATION,
                "contribution": EventCategory.COLLABORATION,
                "workspace": EventCategory.WORKSPACE,
                "integration": EventCategory.INTEGRATION,
                "verification": EventCategory.VERIFICATION,
                "recovery": EventCategory.RECOVERY,
                "execution": EventCategory.EXECUTION_HISTORY,
            }
            cats.add(mapping.get(prefix, EventCategory.EXECUTION_HISTORY))
        return sorted(cats)


# ===========================================================================
# 4.1 Intent Engineering System (IES)
# ===========================================================================

IES_CONTRACT = SubsystemContract(
    name="Intent Engineering System",
    short_name="ies",
    responsibility=(
        "Translate ordinary human objectives into structured engineering "
        "specifications. Supports intent understanding, requirements "
        "discovery, ambiguity detection, assumption management, constraint "
        "extraction, acceptance criteria generation, deliverable definition, "
        "and risk identification. Three future interaction modes: Direct, "
        "Guided, Expert."
    ),
    inputs=[
        "Human objective (natural language)",
        "Project context (PIS)",
        "User clarification responses (Guided/Expert modes)",
    ],
    outputs=[
        "EngineeringSpecification (SpecificationID)",
        "Ambiguity/clarification questions",
        "Acceptance criteria",
    ],
    owned_data=[
        "EngineeringSpecification records",
        "Specification versions",
        "User-confirmed decisions",
    ],
    dependencies=[
        "PIS (project context)",
        "Orchestrator (objective submission entry point)",
    ],
    public_interfaces=[
        "translate_objective(objective, context) -> EngineeringSpecification",
        "detect_ambiguity(specification) -> list[question]",
        "refine_specification(specification_id, decisions) -> EngineeringSpecification",
    ],
    events_produced=[
        "intent.received",
        "intent.specification_created",
        "intent.ambiguity_detected",
    ],
    events_consumed=[],
    lifecycle=(
        "Created on objective submission; versioned on refinement; "
        "consumed by AWE to build a WorkflowGraph."
    ),
    error_handling=(
        "Ambiguous objectives return clarification questions rather than "
        "guessing. Malformed objectives are rejected with a structured error."
    ),
    permission_requirements=["read project context"],
    resource_constraints=[
        "Bounded context window; no unbounded requirement enumeration.",
    ],
    persistence_requirements=[
        "EngineeringSpecification persisted to SQLite (durable).",
    ],
    integration_points=[
        "Orchestrator submits objectives; AWE consumes specifications.",
    ],
    non_responsibilities=[
        "Does not execute code, assign agents, or own workflow execution.",
        "Does not replace the Orchestrator.",
    ],
)

# ===========================================================================
# 4.2 Adaptive Workflow Engine (AWE)
# ===========================================================================

AWE_CONTRACT = SubsystemContract(
    name="Adaptive Workflow Engine",
    short_name="awe",
    responsibility=(
        "Determine how ARRC should execute a given engineering objective. "
        "Produces a structured WorkflowGraph (nodes, dependencies, guards, "
        "checkpoints, completion/failure conditions) that the Orchestrator "
        "validates and enforces. Supports workflow classification, pattern "
        "selection, composition, validation, and runtime adaptation."
    ),
    inputs=[
        "EngineeringSpecification (IES)",
        "Project intelligence (PIS)",
        "Available agent capabilities (ACTIS)",
        "Resource constraints (ResourceGovernor)",
    ],
    outputs=[
        "WorkflowGraph (WorkflowID)",
        "Workflow adaptation decisions",
    ],
    owned_data=[
        "WorkflowGraph definitions and versions",
        "Transition rules and guards",
        "Checkpoint definitions",
    ],
    dependencies=[
        "IES (specification)",
        "PIS (project context)",
        "ACTIS (capabilities)",
        "ResourceGovernor (limits)",
    ],
    public_interfaces=[
        "plan_workflow(specification) -> WorkflowGraph",
        "validate_workflow(graph) -> bool",
        "adapt_workflow(workflow_id, trigger) -> WorkflowGraph",
    ],
    events_produced=[
        "workflow.planned",
        "workflow.adapted",
        "workflow.transitioned",
    ],
    events_consumed=[
        "intent.specification_created",
        "project.model_updated",
        "verification.regression_found",
    ],
    lifecycle=(
        "Planned once per objective; adapted reactively on PIS or CEFS "
        "signals; executed/enforced by the Orchestrator."
    ),
    error_handling=(
        "Invalid graphs (cycles, missing guards) are rejected before "
        "execution. Adaptation failures fall back to the last valid graph."
    ),
    permission_requirements=["read specification, capabilities, limits"],
    resource_constraints=[
        "Workflow node count bounded; concurrency gated by ResourceGovernor.",
    ],
    persistence_requirements=[
        "WorkflowGraph persisted to SQLite; versions retained.",
    ],
    integration_points=[
        "IES produces input; Orchestrator executes/enforces output.",
    ],
    non_responsibilities=[
        "Does not execute tasks or spawn agents (Orchestrator owns execution).",
        "Must not become a second Orchestrator.",
    ],
)

# ===========================================================================
# 4.3 Project Intelligence System (PIS)
# ===========================================================================

PIS_CONTRACT = SubsystemContract(
    name="Project Intelligence System",
    short_name="pis",
    responsibility=(
        "Maintain an evidence-backed, continuously updated understanding of "
        "the software project. Consolidates Codebase Intelligence (CIS), "
        "Project Intelligence Model (PIM), and Engineering Knowledge & "
        "Decision System (EKDS) within one coherent foundation."
    ),
    inputs=[
        "Repository contents (CIS)",
        "Execution evidence (ELRS)",
        "Verification findings (CEFS)",
        "Architectural decisions (EKDS)",
    ],
    outputs=[
        "Project model (architecture, components, dependencies)",
        "Discovered facts vs. inferred relationships",
        "Verified decisions and known limitations",
    ],
    owned_data=[
        "Codebase index (structure, modules, APIs, tests)",
        "PIM (current project model)",
        "EKDS (decisions, conventions, lessons learned)",
    ],
    dependencies=[
        "ELRS (execution evidence)",
        "CEFS (verification findings)",
        "Orchestrator (task completion events)",
    ],
    public_interfaces=[
        "index_repository(project_id) -> codebase_intelligence",
        "get_project_model(project_id) -> PIM",
        "record_decision(decision) -> decision_id",
        "query_intelligence(project_id, query) -> result",
    ],
    events_produced=[
        "project.discovered",
        "project.model_updated",
        "project.decision_recorded",
    ],
    events_consumed=[
        "execution.session_completed",
        "verification.run_completed",
    ],
    lifecycle=(
        "Continuously updated; facts carry provenance, freshness, confidence, "
        "and verification status."
    ),
    error_handling=(
        "Indexing failures are logged and do not block execution; inferred "
        "relationships are flagged as unverified."
    ),
    permission_requirements=["read repository, execution evidence"],
    resource_constraints=[
        "Repository indexing bounded in time and memory (constrained hardware).",
    ],
    persistence_requirements=[
        "PIM and EKDS persisted to SQLite; codebase index may cache in Redis.",
    ],
    integration_points=[
        "Feeds AWE (planning), ACS (agent config), M-Ma'ed (team context).",
    ],
    non_responsibilities=[
        "Not three competing persistence systems; one foundation.",
        "Does not execute code or modify the repository.",
    ],
)

# ===========================================================================
# 4.4 Agent Capability & Tool Interface System (ACTIS)
# ===========================================================================

ACTIS_CONTRACT = SubsystemContract(
    name="Agent Capability & Tool Interface System",
    short_name="actis",
    responsibility=(
        "Define what agents can actually do and how they interact with "
        "engineering tools. Explicitly distinguishes Role (responsibility), "
        "Capability (ability), and Tool (interface). Agents may invoke only "
        "registered and permitted tools."
    ),
    inputs=[
        "Capability definitions",
        "Tool schemas (input/output)",
        "Permission requirements",
    ],
    outputs=[
        "CapabilityID / ToolID registrations",
        "Capability discovery results",
        "Tool compatibility validations",
    ],
    owned_data=[
        "Capability registry",
        "Tool interface definitions",
        "Capability health and reliability records",
    ],
    dependencies=[
        "PermissionService (authorization)",
        "ResourceGovernor (resource limits)",
    ],
    public_interfaces=[
        "register_capability(definition) -> CapabilityID",
        "register_tool(schema) -> ToolID",
        "discover_capabilities(role) -> list[capability]",
        "validate_tool_call(tool_id, input) -> bool",
    ],
    events_produced=[
        "capability.registered",
        "capability.executed",
    ],
    events_consumed=[
        "agent_configuration.resolved",
    ],
    lifecycle=(
        "Capabilities and tools registered at startup or dynamically; "
        "health monitored; invalid calls rejected before execution."
    ),
    error_handling=(
        "Unknown tools and invalid schemas rejected with structured errors; "
        "tool failures recorded for health tracking."
    ),
    permission_requirements=[
        "Tool invocation requires role-based permission (PermissionService).",
    ],
    resource_constraints=[
        "Tool executions counted against ResourceGovernor limits.",
    ],
    persistence_requirements=[
        "Capability/tool registry persisted to SQLite.",
    ],
    integration_points=[
        "ACS assigns tool access; AgentRuntime invokes tools via MCP.",
    ],
    non_responsibilities=[
        "Agents cannot invoke arbitrary tools outside registered interfaces.",
        "Does not execute tools itself; MCP/agent runtime does.",
    ],
)

# ===========================================================================
# 4.5 Agent Configuration System (ACS)
# ===========================================================================

ACS_CONTRACT = SubsystemContract(
    name="Agent Configuration System",
    short_name="acs",
    responsibility=(
        "Autonomously generate, configure, validate, instantiate, manage, "
        "and evaluate agents. Produces AgentConfiguration and immutable "
        "AgentConfigurationSnapshot for every agent execution."
    ),
    inputs=[
        "Task requirements",
        "Project configuration",
        "Approved agent templates",
        "Global defaults",
        "Runtime policies",
    ],
    outputs=[
        "AgentConfiguration (AgentConfigurationID)",
        "AgentConfigurationSnapshot (immutable, per execution)",
    ],
    owned_data=[
        "Agent configurations and versions",
        "Configuration snapshots (immutable)",
        "Role profiles and templates",
    ],
    dependencies=[
        "ACTIS (capabilities, tools)",
        "PermissionService (authorization)",
        "ResourceGovernor (limits)",
        "PIS (project context)",
    ],
    public_interfaces=[
        "resolve_configuration(task_requirements) -> AgentConfiguration",
        "snapshot_configuration(configuration) -> AgentConfigurationSnapshot",
        "validate_configuration(configuration) -> bool",
    ],
    events_produced=[
        "agent_configuration.resolved",
        "agent_configuration.snapshotted",
    ],
    events_consumed=[
        "workflow.planned",
        "project.model_updated",
    ],
    lifecycle=(
        "Resolved through hierarchy: global defaults -> templates -> project "
        "config -> task requirements -> runtime policies. Snapshots are "
        "immutable and recorded by ELRS."
    ),
    error_handling=(
        "Invalid configurations rejected before agent spawn; lower-level "
        "proposals never override runtime security policies.",
    ),
    permission_requirements=[
        "Cannot invent unrestricted permissions or bypass ResourceGovernor.",
    ],
    resource_constraints=[
        "Subject to 7-agent cap and ResourceGovernor admission control.",
    ],
    persistence_requirements=[
        "Configurations and snapshots persisted to SQLite (durable, "
        "immutable snapshots).",
    ],
    integration_points=[
        "Feeds AgentRuntime; snapshots consumed by ELRS.",
    ],
    non_responsibilities=[
        "Does not spawn agents directly (AgentRegistry/AgentRuntime do).",
        "Does not bypass security policies.",
    ],
)

# ===========================================================================
# 4.6 M-Ma'ed — Collective Engineering System
# ===========================================================================

MMAED_CONTRACT = SubsystemContract(
    name="M-Ma'ed — Collective Engineering System",
    short_name="mmaed",
    responsibility=(
        "Coordinate agents as a collaborative engineering team working toward "
        "a shared objective. Supports shared objectives, shared engineering "
        "context, task ownership, dependency coordination, structured agent "
        "communication, collaboration requests, contribution tracking, "
        "team-level progress, and collective accountability."
    ),
    inputs=[
        "Shared objective",
        "Team roster (ACS agent configurations)",
        "Collaboration requests",
        "Contribution submissions",
    ],
    outputs=[
        "EngineeringTeam (TeamID)",
        "TeamProgress",
        "CollaborationRequest routing",
        "Contribution records",
    ],
    owned_data=[
        "Team membership and roles",
        "Shared objective state",
        "Collaboration request log",
        "Contribution history",
    ],
    dependencies=[
        "ACS (agent configurations)",
        "ACTIS (collaboration tools)",
        "Orchestrator (task delegation)",
    ],
    public_interfaces=[
        "form_team(objective, members) -> EngineeringTeam",
        "request_collaboration(request) -> request_id",
        "track_contribution(contribution) -> contribution_id",
        "get_team_progress(team_id) -> TeamProgress",
    ],
    events_produced=[
        "collaboration.requested",
        "collaboration.responded",
        "contribution.tracked",
    ],
    events_consumed=[
        "agent.completed",
        "contribution.tracked",
    ],
    lifecycle=(
        "Team formed around a shared objective; members collaborate via "
        "structured requests; progress tracked until objective complete."
    ),
    error_handling=(
        "Collaboration requests time out; unresponsive members are flagged "
        "to the Orchestrator for reassignment."
    ),
    permission_requirements=[
        "Collaboration requests limited to permitted communication tools.",
    ],
    resource_constraints=[
        "Team worker count capped at 6; Orchestrator is the 7th agent.",
    ],
    persistence_requirements=[
        "Team, contribution, and progress records persisted to SQLite.",
    ],
    integration_points=[
        "Orchestrator delegates tasks to team members; M-Ma'ed coordinates.",
    ],
    non_responsibilities=[
        "Does not own central execution authority (Orchestrator does).",
        "No unrestricted agent-to-agent conversational loops.",
    ],
)

# ===========================================================================
# 4.7 Engineering Workspace & Integration System (EWIS)
# ===========================================================================

EWIS_CONTRACT = SubsystemContract(
    name="Engineering Workspace & Integration System",
    short_name="ewis",
    responsibility=(
        "Manage the physical engineering environment in which agents "
        "collaborate. Handles project workspaces, agent workspaces, file "
        "ownership, change sets, integration requests, conflicts, and "
        "rollbacks. Prefers lightweight isolation (directory/git worktree); "
        "no Docker/Kubernetes."
    ),
    inputs=[
        "Project definition",
        "Agent workspace requests",
        "Change sets",
        "Integration requests",
    ],
    outputs=[
        "ProjectWorkspace / AgentWorkspace (WorkspaceID)",
        "ChangeSet (ChangeSetID)",
        "IntegrationRequest / MergeResult",
        "Conflict / RollbackOperation",
    ],
    owned_data=[
        "Workspace definitions and ownership",
        "File ownership records",
        "Change sets and integration history",
        "Conflict and rollback records",
    ],
    dependencies=[
        "Orchestrator (workspace lifecycle events)",
        "PermissionService (file access boundaries)",
    ],
    public_interfaces=[
        "create_workspace(project_id) -> ProjectWorkspace",
        "create_agent_workspace(agent_id, project_workspace) -> AgentWorkspace",
        "record_change_set(changes) -> ChangeSet",
        "request_integration(change_set_id) -> IntegrationRequest",
        "resolve_conflict(conflict_id, resolution) -> bool",
    ],
    events_produced=[
        "workspace.created",
        "workspace.conflict_detected",
        "integration.requested",
        "integration.conflict",
        "integration.merged",
    ],
    events_consumed=[
        "agent.completed",
        "agent.failed",
    ],
    lifecycle=(
        "Workspace created per project; agents get isolated views; change "
        "sets integrated with conflict detection; rollbacks supported after "
        "failed integration."
    ),
    error_handling=(
        "Conflicts require manual or configured resolution; integration "
        "failures trigger rollback candidates."
    ),
    permission_requirements=[
        "File access bounded by workspace ownership and PermissionService.",
    ],
    resource_constraints=[
        "No simultaneous unsafe edits to shared files (ownership locking).",
    ],
    persistence_requirements=[
        "Workspace and change-set metadata persisted to SQLite; file content "
        "on disk.",
    ],
    integration_points=[
        "AgentRuntime writes through workspace; EWIS exposes file metadata.",
    ],
    non_responsibilities=[
        "Not OS-level sandboxing; assumes controlled directory isolation.",
        "Does not introduce Docker or Kubernetes.",
    ],
)

# ===========================================================================
# 4.8 Continuous Engineering Feedback System (CEFS)
# ===========================================================================

CEFS_CONTRACT = SubsystemContract(
    name="Continuous Engineering Feedback System",
    short_name="cefs",
    responsibility=(
        "Coordinate continuous engineering verification and improvement. "
        "Coordinates targeted testing, regression detection, build "
        "verification, integration verification, QA feedback, correction "
        "cycles, and re-verification. Reuses the existing QA Engine, artifact "
        "verifier, acceptance criteria validator, and recovery infrastructure."
    ),
    inputs=[
        "Artifacts (EWIS)",
        "Test/build targets",
        "Acceptance criteria (IES)",
        "Verification plan",
    ],
    outputs=[
        "VerificationRun (VerificationRunID)",
        "TestResult / BuildResult",
        "RegressionFinding",
        "EngineeringFeedback / CorrectionRequest",
        "ReverificationResult",
    ],
    owned_data=[
        "Verification plans and runs",
        "Test and build results",
        "Regression findings",
        "Correction requests and re-verification outcomes",
    ],
    dependencies=[
        "QA Engine / artifact verification (existing Core)",
        "TestVerificationEngine (existing Core)",
        "Recovery infrastructure (existing Core)",
    ],
    public_interfaces=[
        "create_verification_plan(objective) -> VerificationPlan",
        "run_verification(plan_id) -> VerificationRun",
        "report_regression(finding) -> finding_id",
        "request_correction(feedback) -> CorrectionRequest",
        "reverify(correction_id) -> ReverificationResult",
    ],
    events_produced=[
        "verification.plan_created",
        "verification.run_completed",
        "verification.regression_found",
    ],
    events_consumed=[
        "integration.merged",
        "agent.completed",
    ],
    lifecycle=(
        "Verification planned per objective; run after integration; findings "
        "trigger correction requests; re-verification closes the loop."
    ),
    error_handling=(
        "Verification failures are classified (regression vs. flaky vs. "
        "genuine); corrections bounded by existing recovery limits.",
    ),
    permission_requirements=[
        "Read artifacts; execute tests within ResourceGovernor limits.",
    ],
    resource_constraints=[
        "Test execution bounded by time, memory, and concurrency limits.",
    ],
    persistence_requirements=[
        "Verification runs and results persisted to SQLite.",
    ],
    integration_points=[
        "Reuses Core QA Engine; findings feed AWE adaptation and PIS model.",
    ],
    non_responsibilities=[
        "Does not build a duplicate QA or recovery engine.",
        "Does not execute production deployment.",
    ],
)

# ===========================================================================
# 4.9 Execution Ledger & Replay System (ELRS)
# ===========================================================================

ELRS_CONTRACT = SubsystemContract(
    name="Execution Ledger & Replay System",
    short_name="elrs",
    responsibility=(
        "Maintain a durable, evidence-backed record of engineering execution. "
        "Supports reconstruction of what happened, which agent acted, which "
        "configuration was used, which tools were invoked, which files "
        "changed, which decisions were made, and why execution succeeded or "
        "failed. Replay is safe (no blind repetition of side effects)."
    ),
    inputs=[
        "Execution events (all subsystems)",
        "Configuration snapshots (ACS)",
        "Workflow transitions (AWE/Orchestrator)",
        "Tool executions (ACTIS/AgentRuntime)",
        "Artifact references (EWIS)",
    ],
    outputs=[
        "ExecutionSession (ExecutionSessionID)",
        "ExecutionEvent / ExecutionCheckpoint",
        "DecisionRecord / AgentAction / ToolExecution",
        "ReplayRequest / ReplayResult",
    ],
    owned_data=[
        "Execution sessions and event ledger",
        "Checkpoints and replay metadata",
        "Decision and provenance records",
    ],
    dependencies=[
        "Existing observability (EventRecorder)",
        "Existing checkpoints (CheckpointManager)",
        "ACS (configuration snapshots)",
    ],
    public_interfaces=[
        "record_event(event) -> event_id",
        "create_checkpoint(session, stage) -> CheckpointID",
        "request_replay(session_id) -> ReplayResult",
        "get_session_history(session_id) -> list[event]",
    ],
    events_produced=[
        "execution.session_started",
        "execution.session_completed",
        "execution.checkpoint",
    ],
    events_consumed=[],
    lifecycle=(
        "Session created on objective execution start; events appended "
        "durably; checkpoints at stage boundaries; replay on demand (safe)."
    ),
    error_handling=(
        "Event recording is best-effort (never blocks execution). Replay "
        "refuses non-idempotent side effects by default.",
    ),
    permission_requirements=[
        "Append-only ledger; replay requires explicit authorization.",
    ],
    resource_constraints=[
        "Event accumulation bounded (no unbounded growth); old sessions "
        "may be archived.",
    ],
    persistence_requirements=[
        "Ledger persisted to SQLite (durable execution evidence).",
    ],
    integration_points=[
        "Extends existing observability and checkpoint infrastructure.",
    ],
    non_responsibilities=[
        "Does not blindly repeat external side effects (replay-safe).",
        "Does not create a duplicate event system.",
    ],
)


ALL_SUBSYSTEM_CONTRACTS: dict[str, SubsystemContract] = {
    "ies": IES_CONTRACT,
    "awe": AWE_CONTRACT,
    "pis": PIS_CONTRACT,
    "actis": ACTIS_CONTRACT,
    "acs": ACS_CONTRACT,
    "mmaed": MMAED_CONTRACT,
    "ewis": EWIS_CONTRACT,
    "cefs": CEFS_CONTRACT,
    "elrs": ELRS_CONTRACT,
}

SUBSYSTEM_SHORT_NAMES = list(ALL_SUBSYSTEM_CONTRACTS.keys())
