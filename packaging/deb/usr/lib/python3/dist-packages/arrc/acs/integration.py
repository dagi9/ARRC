"""Agent Configuration System — Orchestrator/AgentRuntime Integration.

Provides an `ACSRuntimeAdapter` that wraps the existing AgentRuntime and
exposes ACS configuration capabilities to the Orchestrator. The Orchestrator
remains the execution authority; ACS provides configuration snapshots and
agent lifecycle management.

This is a clean integration layer: it does not modify AgentRuntime or
Orchestrator directly, does not create a second execution engine, and does
not bypass existing execution pathways.

Usage:
    store = ACSStore(db)
    engine = AgentGenerationEngine(...)
    governor_integration = ResourceGovernorIntegration(...)
    adapter = ACSRuntimeAdapter(orchestrator, store, engine, governor_integration)
    config = adapter.generate_and_configure_agent(specification, workflow)
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.agent_runtime import AgentRuntime
from arrc.core.orchestrator import Orchestrator

from arrc.acs.config_model import AgentConfiguration
from arrc.acs.snapshots import AgentConfigurationSnapshot
from arrc.acs.store import ACSStore
from arrc.acs.generation import WorkflowPlanner as _WorkflowPlannerPlaceholder  # noqa
from arrc.acs.lifecycle import lifecycle_manager
from arrc.acs.snapshots import snapshot_registry


class ACSRuntimeAdapter:
    """Adapts ACS configuration capabilities for the Orchestrator.

    The Orchestrator can request agent team generation, configuration
    validation, team inspection, configuration snapshots, agent
    instantiation, lifecycle updates, and evaluation results through this
    adapter.
    """

    def __init__(
        self,
        orchestrator: Orchestrator,
        store: ACSStore,
        generation_engine: Any,  # AgentGenerationEngine
        lifecycle_manager: Any,  # AgentLifecycleManager
        snapshot_registry: Any,  # ConfigurationSnapshotRegistry
        resource_governor: Optional[Any] = None,
        permission_service: Optional[Any] = None,
        capability_registry: Optional[Any] = None,
        tool_registry: Optional[Any] = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.store = store
        self.generation_engine = generation_engine
        self.lifecycle_manager = lifecycle_manager
        self.snapshot_registry = snapshot_registry
        self.resource_governor = resource_governor
        self.permission_service = permission_service
        self.capability_registry = capability_registry
        self.tool_registry = tool_registry

    # ------------------------------------------------------------------
    # Team Generation
    # ------------------------------------------------------------------

    def generate_team_for_objective(
        self,
        specification: Any,  # EngineeringSpecification
        workflow: Any,  # WorkflowGraph
        classification: Any,  # WorkClassification
        project_context: Optional[dict[str, Any]] = None,
        pis_evidence: Optional[list[str]] = None,
        actis_capabilities: Optional[list[dict[str, Any]]] = None,
        composition_strategy: str = "minimal",
        correlation_id: Optional[str] = None,
    ) -> Any:  # TeamComposition
        """Generate an agent team for an objective.

        Returns a TeamComposition with agent specifications. The caller
        then creates configurations from these specifications.
        """
        return self.generation_engine.generate_team(
            specification=specification,
            workflow=workflow,
            classification=classification,
            project_context=project_context,
            pis_evidence=pis_evidence,
            actis_capabilities=actis_capabilities,
            composition_strategy=composition_strategy,
        )

    # ------------------------------------------------------------------
    # Configuration Creation
    # ------------------------------------------------------------------

    def create_configurations_from_team(
        self,
        team: Any,  # TeamComposition
        model_catalog: Optional[dict[str, Any]] = None,
        pis_context: Optional[dict[str, Any]] = None,
    ) -> list[Any]:  # list[AgentConfiguration]
        """Create AgentConfiguration objects from team specifications."""
        return self.generation_engine.create_configurations(
            team=team,
            model_catalog=model_catalog,
            pis_context=pis_context,
        )

    def validate_configurations(
        self,
        configurations: list[Any],  # list[AgentConfiguration]
    ) -> Any:  # ValidationResult
        """Validate agent configurations against ACTIS, ResourceGovernor,
        and policy constraints."""
        from arrc.acs.collaboration import ConfigurationValidator

        validator = ConfigurationValidator(
            capability_registry=self.capability_registry,
            tool_registry=self.tool_registry,
            resource_governor=self.resource_governor,
            max_agents_including_orchestrator=7,
        )
        return validator.validate_team(configurations)

    def create_snapshots(
        self,
        configurations: list[Any],  # list[AgentConfiguration]
    ) -> list[Any]:  # list[AgentConfigurationSnapshot]
        """Create immutable snapshots from configurations."""
        from arrc.acs.generation import AgentGenerationEngine

        engine = AgentGenerationEngine(
            capability_registry=self.capability_registry,
            tool_registry=self.tool_registry,
        )
        return engine.create_snapshots(configurations)

    # ------------------------------------------------------------------
    # Agent Lifecycle
    # ------------------------------------------------------------------

    def register_agent_lifecycle(
        self,
        agent_id: str,
        configuration_id: str,
        snapshot_id: str,
        orchestrator_id: Optional[str] = None,
    ) -> Any:  # AgentLifecycleRecord
        """Register a new agent lifecycle record."""
        return self.lifecycle_manager.create_record(
            agent_id=agent_id,
            configuration_id=configuration_id,
            snapshot_id=snapshot_id,
            orchestrator_id=orchestrator_id,
        )

    def transition_agent_lifecycle(
        self,
        agent_id: str,
        new_state: str,
        changed_by: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Transition an agent to a new lifecycle state."""
        from arrc.acs.lifecycle import AgentLifecycleState

        try:
            new_state_enum = AgentLifecycleState(new_state)
        except ValueError:
            return False

        return self.lifecycle_manager.transition(
            agent_id=agent_id,
            new_state=new_state_enum,
            changed_by=changed_by,
            reason=reason,
        )

    def get_agent_lifecycle(self, agent_id: str) -> Optional[dict[str, Any]]:
        return self.lifecycle_manager.get_record(agent_id)

    def is_agent_active(self, agent_id: str) -> bool:
        return self.lifecycle_manager.is_active(agent_id)

    def is_agent_terminal(self, agent_id: str) -> bool:
        return self.lifecycle_manager.is_terminal(agent_id)

    # ------------------------------------------------------------------
    # Snapshot Management
    # ------------------------------------------------------------------

    def register_snapshot(self, snapshot: Any) -> bool:
        """Register a configuration snapshot."""
        return self.snapshot_registry.register(snapshot)

    def get_snapshot(self, snapshot_id: str) -> Optional[Any]:
        return self.snapshot_registry.get(snapshot_id)

    def get_snapshots_for_configuration(
        self, configuration_id: str
    ) -> list[Any]:
        return self.snapshot_registry.get_by_configuration(configuration_id)

    def get_snapshots_for_workflow(
        self, workflow_id: str
    ) -> list[Any]:
        return self.snapshot_registry.get_by_workflow(workflow_id)

    # ------------------------------------------------------------------
    # Resource Governance Check
    # ------------------------------------------------------------------

    def check_agent_capacity(
        self, current_agent_count: int
    ) -> tuple[bool, Optional[str]]:
        """Check if a new agent can be spawned under the 7-agent cap."""
        if current_agent_count >= self.orchestrator_agents_max():
            return False, (
                f"Agent cap reached: {current_agent_count}/"
                f"{self.orchestrator_agents_max()}"
            )
        return True, None

    def orchestrator_agents_max(self) -> int:
        return 7  # Including orchestrator

    def max_worker_agents(self) -> int:
        return 6  # Excluding orchestrator