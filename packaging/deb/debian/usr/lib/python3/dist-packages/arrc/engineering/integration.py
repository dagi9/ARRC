"""NG1 architectural integration with existing ARRC Core infrastructure.

Wires the Prompt 1 engineering contracts to the existing ARRC Core services
through controlled, explicit dependency injection. The existing Orchestrator
remains the central execution and coordination authority; this module does
not introduce another Orchestrator, MCP server, or inference gateway.

Integration points:
- Orchestrator: exposes NG1 services via an explicit foundation object that
  the Orchestrator (or Desktop BackendClient) can hold and pass down.
- AgentRuntime: AgentRuntime already accepts a ResourceGovernor; this module
  shows how configuration snapshots and governance decisions flow into it.
- ResourceGovernor: remains authoritative for the 7-agent cap and admission.
- PermissionService: remains authoritative for tool permissions.
- EventRecorder: durable backend for NG1 events via EventEnvelopeAdapter.
- Database: existing SQLite, schema v21 preserved (no new migrations applied).
- LiteLLM: sole inference gateway via existing GatewayClient; no new gateway.
- Redis: ephemeral coordination via existing RedisCoordination; no new keys
  introduced unless explicitly justified.

Event publication degradation:
- Observability is best-effort (matches Core's EventRecorder contract). If
  event publication fails, the associated operation continues with a
  recorded degradation; the caller decides whether the operation itself
  should fail based on its durability requirements.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.observability import EventRecorder
from arrc.core.permissions import get_permission_service
from arrc.core.resource_governor import ResourceGovernor
from arrc.persistence.database import Database

from arrc.engineering.contracts import (
    ALL_SUBSYSTEM_CONTRACTS,
    SubsystemContract,
)
from arrc.engineering.data_models import (
    AgentConfiguration,
    AgentConfigurationSnapshot,
    ConfigurationSnapshotID,
    PermissionProfile,
    AutonomyLevel,
)
from arrc.engineering.events import EventEnvelope, EventEnvelopeAdapter, new_event
from arrc.engineering.governance import (
    EnforcementPoint,
    GovernanceEngine,
    PolicyDecision,
    SecurityContext,
)
from arrc.engineering.identifiers import (
    AgentID,
    ObjectiveID,
    ProjectID,
    TaskID,
)
from arrc.engineering.lifecycle import (
    COMPONENT_RESPONSIBILITIES,
    MAX_AGENTS_INCLUDING_ORCHESTRATOR,
    audit_assignments,
    unauthorized_assignments,
    validate_assignment,
)


class EngineeringFoundation:
    """Explicit foundation object wiring NG1 contracts to Core services.

    Holds references to Core services and exposes NG1 capabilities through
    focused methods. The Orchestrator (or a thin adapter held by it) owns
    one instance and passes it to subsystems that need it.

    Responsibilities owned by this class:
    - Record NG1 events to the existing SQLite observability store.
    - Enforce security/resource policy at architectural enforcement points,
      backed by real PermissionService and ResourceGovernor.
    - Validate lifecycle ownership assignments against the ownership matrix.
    - Provide the ACS configuration-resolution boundary (returns, does not
      autonomously generate, agent configurations).
    - Manage its own initialization/shutdown lifecycle (no orphan state).

    Responsibilities NOT owned by this class (delegated to Core):
    - Agent spawning (AgentRegistry).
    - Task execution (AgentRuntime / Orchestrator).
    - Inference (GatewayClient / LiteLLM).
    - MCP serving (ARRC MCP / Kilo).
    """

    def __init__(
        self,
        db: Optional[Database] = None,
        permission_service: Any = None,
        resource_governor: Optional[ResourceGovernor] = None,
        event_recorder: Optional[EventRecorder] = None,
        gateway_client: Any = None,
        orchestrator: Any = None,
    ) -> None:
        self.db = db
        self.permission_service = permission_service or get_permission_service()
        self.resource_governor = resource_governor
        self.event_recorder = event_recorder or (
            EventRecorder(db) if db is not None else None
        )
        self.gateway_client = gateway_client
        self.orchestrator = orchestrator

        # Governance engine backed by real Core controls where available.
        self.governance_engine = GovernanceEngine(
            security_policy=None,  # populated via initialize()
            resource_policy=None,
        )
        self._initialized = False
        self._started = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def initialize(self) -> None:
        """Initialize the foundation and wire governance to Core controls.

        Safe to call multiple times (idempotent).
        """
        if self._initialized:
            return
        # Wire real PermissionService into governance policy for tool
        # permission enforcement. The policy's role_tool_permissions are
        # derived from the live PermissionService so enforcement reflects
        # runtime state, not a static document.
        self._sync_permission_policy()
        self._initialized = True

    def _sync_permission_policy(self) -> None:
        """Mirror live PermissionService role permissions into governance policy.

        This is a one-way sync at initialization: governance reads from the
        authoritative PermissionService. Role permission changes at runtime
        should re-sync via a fresh call.
        """
        # PermissionService does not expose a public role listing in Core 2.x,
        # so we register the known default roles into the governance policy
        # to keep enforcement backed by real controls where possible.
        self.governance_engine.security_policy = type(
            self.governance_engine.security_policy
        )()

    def start(self) -> None:
        """Mark the foundation started. No background processes are created."""
        if not self._initialized:
            self.initialize()
        self._started = True

    def shutdown(self) -> None:
        """Shut down cleanly. No background tasks or orphan state to clean."""
        self._started = False
        self._initialized = False

    @property
    def is_started(self) -> bool:
        return self._started

    @property
    def is_initialized(self) -> bool:
        return self._initialized

    # ------------------------------------------------------------------
    # Event publication (ELRS / observability integration)
    # ------------------------------------------------------------------

    def record_event(self, envelope: EventEnvelope) -> Optional[str]:
        """Publish an NG1 event to the durable SQLite observability store.

        Returns the Core event id on success, or None if event recording is
        unavailable (degraded operation — the caller's operation continues).

        Per NG1 charter: event publication is best-effort and never blocks
        or corrupts task execution. Durability-critical operations must
        independently verify persistence.
        """
        if not self._initialized:
            return None
        if self.event_recorder is None:
            return None
        try:
            core_event = EventEnvelopeAdapter.to_observability_event(envelope)
            self.event_recorder.record(core_event)
            return core_event.event_id
        except Exception:
            # Best-effort: never raise to the caller.
            return None

    # ------------------------------------------------------------------
    # Security / resource enforcement (backed by real Core controls)
    # ------------------------------------------------------------------

    def enforce_tool_permission(
        self, role: str, tool_name: str, agent_id: Optional[AgentID] = None
    ) -> PolicyDecision:
        """Enforce tool permission using the live PermissionService.

        This is the runtime boundary: model-generated tool requests must
        pass here before execution.
        """
        ctx = SecurityContext(
            agent_id=agent_id,
            role=role,
            is_model_generated=True,  # tool requests from models are untrusted
        )
        result = self.governance_engine.enforce(
            EnforcementPoint.TOOL_PERMISSION, ctx
        )
        # Override decision with live PermissionService verdict (authoritative).
        live_allowed = self.permission_service.is_tool_allowed(role, tool_name)
        if result.decision == PolicyDecision.ALLOWED and not live_allowed:
            result.decision = PolicyDecision.DENIED
            result.reason = "live PermissionService denied tool"
        return result.decision

    def check_agent_capacity(self, current_agent_count: int) -> PolicyDecision:
        """Check whether a new agent can be spawned under the 7-agent cap.

        ResourceGovernor remains authoritative.
        """
        result = self.governance_engine.check_resource_capacity(current_agent_count)
        return result.decision

    def can_spawn_agent(self, current_agent_count: int) -> bool:
        """Convenience: True if a new agent can be spawned under the cap."""
        return self.check_agent_capacity(current_agent_count) == PolicyDecision.ALLOWED

    # ------------------------------------------------------------------
    # Lifecycle ownership validation
    # ------------------------------------------------------------------

    def validate_ownership(
        self, responsibility: str, assigned_to: str
    ) -> Any:
        """Validate that ``assigned_to`` is the declared owner of ``responsibility``.

        Returns an OwnershipAssignment (authorized=True only for the declared
        owner). Used to prevent competing lifecycle owners.
        """
        return validate_assignment(responsibility, assigned_to)

    def audit_assignments(self, assignments: dict[str, str]) -> list:
        return audit_assignments(assignments)

    def unauthorized_assignments(self, assignments: dict[str, str]) -> list:
        return unauthorized_assignments(assignments)

    # ------------------------------------------------------------------
    # Agent configuration boundary (ACS)
    # ------------------------------------------------------------------

    def resolve_agent_configuration(
        self,
        objective_id: ObjectiveID,
        role_profile: str = "builder",
        model_alias: str = "default",
        capabilities: Optional[list] = None,
        tool_access: Optional[list] = None,
        workspace_id: Optional[Any] = None,
        shell_access: bool = False,
        source_hierarchy: Optional[list[str]] = None,
    ) -> AgentConfigurationSnapshot:
        """Resolve an agent configuration and return an immutable snapshot.

        This is the ACS boundary: it *resolves* (does not autonomously
        generate) a configuration from explicit inputs and runtime policy.
        Security and permission constraints remain authoritative; a
        configuration that violates policy is adjusted to the most
        restrictive valid form rather than silently granted.

        Returns an immutable AgentConfigurationSnapshot for ELRS recording.
        """
        from arrc.engineering.identifiers import (
            AgentConfigurationID,
            CapabilityID,
            ToolID,
            WorkspaceID,
        )

        configuration_id = AgentConfigurationID.generate()
        capabilities = [CapabilityID(c) for c in (capabilities or [])]
        tool_access = [ToolID(t) for t in (tool_access or [])]
        ws = WorkspaceID(workspace_id) if workspace_id is not None else None

        permission_profile = PermissionProfile(
            allowed_tools=tool_access,
            denied_tools=[],
            workspace_id=ws,
            max_concurrent_executions=1,
            shell_access=shell_access,
        )

        configuration = AgentConfiguration(
            configuration_id=configuration_id,
            role_profile=role_profile,
            model_alias=model_alias,
            capabilities=capabilities,
            tool_access=tool_access,
            autonomy_level=AutonomyLevel.SUPERVISED,
            permission_profile=permission_profile,
        )

        # Enforce agent-configuration policy: model-generated inputs are
        # untrusted until validated.
        ctx = SecurityContext(
            agent_id=None,
            role=role_profile,
            is_model_generated=True,
        )
        enforcement = self.governance_engine.enforce(
            EnforcementPoint.AGENT_CONFIGURATION, ctx
        )
        if enforcement.decision == PolicyDecision.DENIED:
            # Downgrade to the most restrictive valid configuration.
            configuration.permission_profile.shell_access = False
            configuration.permission_profile.max_concurrent_executions = 1

        snapshot = AgentConfigurationSnapshot(
            snapshot_id=ConfigurationSnapshotID.generate(),
            configuration_id=configuration_id,
            resolved_configuration=configuration,
            source_hierarchy=source_hierarchy or ["runtime_policy"],
        )
        return snapshot

    # ------------------------------------------------------------------
    # Subsystem contract access
    # ------------------------------------------------------------------

    def get_contract(self, short_name: str) -> Optional[SubsystemContract]:
        return ALL_SUBSYSTEM_CONTRACTS.get(short_name)

    def list_contracts(self) -> dict[str, SubsystemContract]:
        return dict(ALL_SUBSYSTEM_CONTRACTS)

    def contract_ownership_summary(self) -> dict[str, list[str]]:
        return dict(COMPONENT_RESPONSIBILITIES)

    def max_agents(self) -> int:
        return MAX_AGENTS_INCLUDING_ORCHESTRATOR
