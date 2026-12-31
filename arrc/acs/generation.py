"""Agent Configuration System — Autonomous Agent Generation Engine.

The generation engine receives a validated workflow and determines the
agent team needed to execute it. It does NOT spawn agents itself - it
produces configurations and snapshots that the Orchestrator/AgentRuntime
use for instantiation.

Generation pipeline:
1. Workflow analysis - understand what needs to be done
2. Responsibility extraction - what each workflow node needs
3. Capability requirement resolution - what capabilities are needed
4. Role profile selection or composition - pick or compose roles
5. Model compatibility assessment - pick suitable models
6. Tool assignment - assign ACTIS-registered tools
7. Context strategy selection - determine context needs
9. Collaboration configuration - determine team coordination
10. Autonomy configuration - set autonomy levels
11. Resource allocation - request resources via ResourceGovernor
12. Configuration validation - validate against all constraints
13. Team composition validation - ensure team is viable
14. Configuration snapshot creation - immutable snapshots for execution
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.engineering.identifiers import ObjectiveID, WorkflowID

from arrc.acs.config_model import (
    AgentConfiguration,
    AutonomyConfiguration,
    AutonomyLevel,
    CollaborationConfiguration,
    CollaborationMode,
    ContextConfiguration,
    ModelConfiguration,
    ResourceConfiguration,
    ToolAssignment,
)
from arrc.acs.snapshots import AgentConfigurationSnapshot
from arrc.acs.templates import (
    RoleProfile,
    RoleProfileRegistry,
    TemplateRegistry,
    template_registry,
    role_profile_registry,
)
from arrc.intent.specification import EngineeringSpecification
from arrc.awe.graph import WorkflowGraph
from arrc.actis.registry import (
    CapabilityRegistry,
    ToolRegistry,
    CapabilityDefinition,
    ToolDefinition,
)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class AgentSpecification:
    """Describes what a single agent should do within a workflow."""

    agent_id: str
    role: str
    role_profile: Optional[str]
    responsibilities: list[str] = field(default_factory=list)
    capabilities: list[str] = field(default_factory=list)  # capability IDs
    tools: list[str] = field(default_factory=list)  # tool IDs
    model_alias: str = "default"
    model_requirements: dict[str, Any] = field(default_factory=dict)
    context_requirements: dict[str, Any] = field(default_factory=dict)
    collaboration_mode: str = "independent"
    autonomy_level: str = "supervised"
    resource_requirements: dict[str, Any] = field(default_factory=dict)
    workflow_node_ids: list[str] = field(default_factory=list)
    # which workflow nodes this agent handles
    priority: int = 50
    depends_on_agents: list[str] = field(default_factory=list)
    # agent IDs this agent depends on


@dataclass
class TeamComposition:
    """A proposed engineering team for a workflow."""

    team_id: str
    workflow_id: str
    specification_id: str
    agents: list[AgentSpecification] = field(default_factory=list)
    total_agents: int = 0
    worker_agents: int = 0  # excluding orchestrator
    composition_strategy: str = "minimal"
    # minimal / balanced / specialized / parallel / high_assurance
    total_estimated_tokens: Optional[int] = None
    total_estimated_concurrency: int = 0
    composition_reasoning: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)

    def is_within_agent_cap(self, max_agents_including_orchestrator: int = 7) -> bool:
        return self.worker_agents < max_agents_including_orchestrator

    def to_dict(self) -> dict[str, Any]:
        return {
            "team_id": self.team_id,
            "workflow_id": self.workflow_id,
            "specification_id": self.specification_id,
            "agents": [
                {
                    "agent_id": a.agent_id,
                    "role": a.role,
                    "role_profile": a.role_profile,
                    "responsibilities": a.responsibilities,
                    "capabilities": a.capabilities,
                    "tools": a.tools,
                    "model_alias": a.model_alias,
                    "model_requirements": a.model_requirements,
                    "context_requirements": a.context_requirements,
                    "collaboration_mode": a.collaboration_mode,
                    "autonomy_level": a.autonomy_level,
                    "resource_requirements": a.resource_requirements,
                    "workflow_node_ids": a.workflow_node_ids,
                    "priority": a.priority,
                    "depends_on_agents": a.depends_on_agents,
                }
                for a in self.agents
            ],
            "total_agents": self.total_agents,
            "worker_agents": self.worker_agents,
            "composition_strategy": self.composition_strategy,
            "total_estimated_tokens": self.total_estimated_tokens,
            "total_estimated_concurrency": self.total_estimated_concurrency,
            "composition_reasoning": self.composition_reasoning,
            "created_at": self.created_at,
        }


@dataclass
class GenerationResult:
    """Result of agent team generation."""

    team_composition: TeamConfiguration  # placeholder, will be TeamComposition
    configurations: list[Any] = field(default_factory=list)
    # list of AgentConfiguration
    snapshots: list[Any] = field(default_factory=list)
    # list of AgentConfigurationSnapshot
    validation_errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    success: bool = False


# Fix forward reference
TeamComposition.__annotations__["agents"]  # noqa: F841


class AgentGenerationEngine:
    """Autonomous agent generation engine.

    Determines the agent team needed to execute a workflow and produces
    validated, immutable configuration snapshots. Does NOT spawn agents
    itself - that is the Orchestrator/AgentRuntime's responsibility.
    """

    def __init__(
        self,
        capability_registry: Optional[CapabilityRegistry] = None,
        tool_registry: Optional[ToolRegistry] = None,
        template_registry: Optional[TemplateRegistry] = None,
        role_profile_registry: Optional[RoleProfileRegistry] = None,
        max_agents_including_orchestrator: int = 7,
    ) -> None:
        self.capability_registry = capability_registry
        self.tool_registry = tool_registry
        self.template_registry = template_registry
        self.role_profile_registry = role_profile_registry
        self.max_agents_including_orchestrator = max_agents_including_orchestrator
        self.max_worker_agents = max_agents_including_orchestrator - 1

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate_team(
        self,
        specification: EngineeringSpecification,
        workflow: WorkflowGraph,
        classification: Any,  # WorkClassification
        project_context: Optional[dict[str, Any]] = None,
        pis_evidence: Optional[list[str]] = None,
        available_capabilities: Optional[list[dict[str, Any]]] = None,
        composition_strategy: str = "minimal",
    ) -> TeamComposition:
        """Generate an agent team for a workflow.

        Returns a TeamComposition with agent specifications. The caller
        then creates AgentConfiguration objects from these specifications.
        """
        project_context = project_context or {}
        pis_evidence = pis_evidence or []
        available_capabilities = available_capabilities or []

        reasoning: list[str] = []

        # 1. Analyze workflow
        workflow_analysis = self._analyze_workflow(workflow, specification)
        reasoning.append(
            f"Workflow has {workflow_analysis['node_count']} nodes, "
            f"{workflow_analysis['parallelizable_nodes']} parallelizable"
        )

        # 2. Extract responsibilities per workflow node
        node_responsibilities = self._extract_responsibilities(
            workflow, specification
        )

        # 3. Determine required capabilities
        required_caps = self._determine_required_capabilities(
            node_responsibilities, available_capabilities
        )
        reasoning.append(
            f"Identified {len(required_caps)} required capabilities"
        )

        # 4. Select composition strategy
        strategy = self._select_composition_strategy(
            specification, classification, composition_strategy
        )
        reasoning.append(f"Using {strategy} composition strategy")

        # 5. Determine agent count and assignments
        agent_specs = self._compose_agents(
            workflow=workflow,
            specification=specification,
            classification=classification,
            node_responsibilities=node_responsibilities,
            required_capabilities=required_caps,
            strategy=strategy,
            project_context=project_context,
        )

        # 6. Check agent cap
        worker_count = len(agent_specs)
        if worker_count > self.max_worker_agents:
            reasoning.append(
                f"Worker count {worker_count} exceeds cap {self.max_worker_agents}, reducing"
            )
            agent_specs = self._reduce_team(
                agent_specs, self.max_worker_agents
            )
            worker_count = len(agent_specs)

        # 7. Build team composition
        team = TeamComposition(
            team_id=_new_id("team"),
            workflow_id=workflow.workflow_id,
            specification_id=str(specification.specification_id),
            agents=agent_specs,
            total_agents=worker_count + 1,  # +1 for orchestrator
            worker_agents=worker_count,
            composition_strategy=strategy,
            composition_reasoning=reasoning,
        )

        return team

    def create_configurations(
        self,
        team: TeamComposition,
        model_catalog: Optional[dict[str, Any]] = None,
        pis_context: Optional[dict[str, Any]] = None,
    ) -> list[Any]:  # list[AgentConfiguration]
        """Create AgentConfiguration objects from team specifications."""

        configurations: list[Any] = []  # list[AgentConfiguration]

        for agent_spec in team.agents:
            # Select model
            model_config = self._select_model(
                agent_spec, model_catalog or {}
            )

            # Build context config
            context_config = self._build_context_config(
                agent_spec, pis_context or {}
            )

            # Build collaboration config
            collab_config = CollaborationConfiguration(
                mode=__import__("arrc.acs.config_model", fromlist=["CollaborationMode"]).CollaborationMode(
                    agent_spec.collaboration_mode
                ),
                shared_context_access=agent_spec.collaboration_mode
                in ("collaborative", "peer_review"),
                communication_permissions=[],
                dependency_awareness=True,
                reporting_requirements=["progress_updates", "completion_reports"],
            )

            # Build autonomy config
            autonomy_config = AutonomyConfiguration(
                level=AutonomyLevel(agent_spec.autonomy_level),
                reversible_decisions_only=True,
                scope_locked=True,
                max_concurrent_executions=agent_spec.resource_requirements.get(
                    "max_concurrent_executions", 1
                ),
                execution_timeout_seconds=agent_spec.resource_requirements.get(
                    "execution_timeout_seconds", 300.0
                ),
                max_retries=3,
            )

            # Build resource config
            resource_config = ResourceConfiguration(
                max_concurrent_executions=agent_spec.resource_requirements.get(
                    "max_concurrent_executions", 1
                ),
                context_budget=agent_spec.resource_requirements.get(
                    "context_budget", 8000
                ),
                execution_timeout_seconds=agent_spec.resource_requirements.get(
                    "execution_timeout_seconds", 300.0
                ),
                priority=agent_spec.priority,
                resource_class=agent_spec.resource_requirements.get(
                    "resource_class", "standard"
                ),
            )

            # Build tool assignments
            tool_assignments = []
            for tool_id in agent_spec.tools:
                tool_assignments.append(
                    ToolAssignment(
                        tool_id=tool_id,
                        tool_name=tool_id,
                        permission_scope="scoped",
                    )
                )

            config = AgentConfiguration(
                configuration_id=_new_id("cfg"),
                agent_id=agent_spec.agent_id,
                display_name=f"{agent_spec.role} Agent",
                description=f"{agent_spec.role} for {specification.original_objective[:50]}",
                specialization=agent_spec.role,
                role=agent_spec.role,
                role_profile=agent_spec.role_profile,
                role_responsibilities=agent_spec.responsibilities,
                model=model_config,
                required_capabilities=[
                    # Convert to CapabilityAssignment
                    __import__("arrc.acs.config_model", fromlist=["CapabilityAssignment"]).CapabilityAssignment(
                        capability_id=c,
                        capability_name=c,
                        required=True,
                    )
                    for c in agent_spec.capabilities
                ],
                optional_capabilities=[],
                assigned_tools=tool_assignments,
                context=context_config,
                collaboration=collab_config,
                autonomy=autonomy_config,
                resources=resource_config,
                tags=[agent_spec.role, team.composition_strategy],
            )

            configurations.append(config)

        return configurations

    def create_snapshots(
        self,
        configurations: list[Any],  # list[AgentConfiguration]
    ) -> list[Any]:  # list[AgentConfigurationSnapshot]
        """Create immutable snapshots from configurations."""

        from arrc.acs.config_model import AgentConfigurationSnapshot

        snapshots = []
        for config in configurations:
            if not config.can_be_snapshotted():
                continue
            snapshot = AgentConfigurationSnapshot(
                snapshot_id=_new_id("snap"),
                configuration_id=config.configuration_id,
                resolved_configuration=config,
                source_hierarchy=[
                    "global_defaults",
                    "approved_template",
                    "task_requirements",
                    "runtime_policy",
                ],
            )
            snapshots.append(snapshot)

        return snapshots

    def validate_team(
        self,
        team: TeamComposition,
        capability_registry: Optional[CapabilityRegistry] = None,
        tool_registry: Optional[ToolRegistry] = None,
    ) -> tuple[bool, list[str]]:
        """Validate a team composition.

        Returns (is_valid, errors).
        """
        errors: list[str] = []

        registry = capability_registry or self.capability_registry
        t_registry = tool_registry or self.tool_registry

        # Check agent cap
        if team.worker_agents > self.max_worker_agents:
            errors.append(
                f"Team has {team.worker_agents} workers, exceeding cap of {self.max_worker_agents}"
            )

        # Check each agent's capabilities and tools
        for agent in team.agents:
            for cap_id in agent.capabilities:
                if registry is not None:
                    cap = registry.get(cap_id)
                    if cap is None:
                        errors.append(
                            f"Agent {agent.agent_id}: capability {cap_id} not registered"
                        )
                    elif not cap.availability_status.is_executable():
                        errors.append(
                            f"Agent {agent.agent_id}: capability {cap_id} not executable"
                        )

                for tool_id in agent.tools:
                    if t_registry is not None:
                        tool = t_registry.get(tool_id)
                        if tool is None:
                            errors.append(
                                f"Agent {agent.agent_id}: tool {tool_id} not registered"
                            )
                        elif tool.availability not in ("available",):
                            errors.append(
                                f"Agent {agent.agent_id}: tool {tool_id} not available"
                            )

        return len(errors) == 0, errors

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _analyze_workflow(
        self, workflow: WorkflowGraph, specification: EngineeringSpecification
    ) -> dict[str, Any]:
        return {
            "node_count": workflow.node_count(),
            "parallelizable_nodes": sum(
                1
                for n in workflow.nodes.values()
                if n.parallel_safe
            ),
            "has_verification_nodes": any(
                n.verification_required for n in workflow.nodes.values()
            ),
            "node_types": list({n.node_type for n in workflow.nodes.values()}),
        }

    def _extract_responsibilities(
        self,
        workflow: WorkflowGraph,
        specification: EngineeringSpecification,
    ) -> dict[str, list[str]]:
        """Map workflow nodes to responsibilities."""
        responsibilities: dict[str, list[str]] = {}
        for node_id, node in workflow.nodes.items():
            resp = []
            if "implement" in node.node_type or "write" in node.title.lower():
                resp.append("implement_code")
            if "test" in node.node_type or "verify" in node.title.lower():
                resp.append("run_tests")
            if "review" in node.node_type or "qa" in node.node_type:
                resp.append("review_code")
            if "research" in node.node_type or "investigate" in node.node_type:
                resp.append("gather_information")
            if "plan" in node.node_type:
                resp.append("plan_work")
            if not resp:
                resp.append("execute_task")
            responsibilities[node_id] = resp
        return responsibilities

    def _determine_required_capabilities(
        self,
        node_responsibilities: dict[str, list[str]],
        available_capabilities: list[dict[str, Any]],
    ) -> list[str]:
        """Map responsibilities to required capabilities."""
        cap_map = {
            "implement_code": ["code_generation", "file_write", "file_read"],
            "run_tests": ["test_execution", "quality_assurance"],
            "review_code": ["code_review", "artifact_verification"],
            "gather_information": ["information_gathering", "summarization"],
            "plan_work": ["task_decomposition", "planning"],
            "execute_task": ["code_generation", "file_write", "file_read"],
        }

        required: set[str] = set()
        for resp_list in node_responsibilities.values():
            for resp in resp_list:
                if resp in cap_map:
                    required.update(cap_map[resp])

        return sorted(required)

    def _select_composition_strategy(
        self,
        specification: EngineeringSpecification,
        classification: Any,
        requested: str,
    ) -> str:
        """Select composition strategy."""
        if requested in (
            "minimal",
            "balanced",
            "specialized",
            "parallel",
            "high_assurance",
        ):
            return requested

        # Auto-select based on classification
        if classification.category.value in ("security_remediation",):
            return "high_assurance"
        if classification.category.value in ("greenfield_development",):
            return "balanced"
        if classification.complexity.value in ("complex", "very_complex"):
            return "specialized"
        if classification.expected_parallelism in ("medium", "high"):
            return "parallel"
        return "minimal"

    def _compose_agents(
        self,
        workflow: WorkflowGraph,
        specification: EngineeringSpecification,
        classification: Any,
        node_responsibilities: dict[str, list[str]],
        required_capabilities: list[str],
        strategy: str,
        project_context: dict[str, Any],
    ) -> list[Any]:  # list[AgentSpecification]
        """Compose agent specifications for the workflow."""

        # Simple strategy: one agent per logical workgroup
        agent_specs: list[Any] = []  # list[AgentSpecification]
        agent_counter = 0

        # Group nodes by capability requirements
        for node_id, node in workflow.nodes.items():
            # Skip non-execution nodes
            if node.node_type in ("plan", "assess", "decompose"):
                continue

            agent_id = _new_id("agent")
            agent_counter += 1

            # Determine capabilities for this node
            node_caps = []
            for resp in node_responsibilities.get(node_id, []):
                if resp == "implement_code":
                    node_caps.extend(["code_generation", "file_write", "file_read"])
                elif resp == "run_tests":
                    node_caps.extend(["test_execution", "quality_assurance"])
                elif resp == "review_code":
                    node_caps.extend(["code_review", "artifact_verification"])
                elif resp == "gather_information":
                    node_caps.extend(["information_gathering", "summarization"])
                elif resp == "plan_work":
                    node_caps.extend(["task_decomposition", "planning"])
                else:
                    node_caps.extend(["code_generation", "file_write", "file_read"])

            # Deduplicate
            node_caps = sorted(set(node_caps))

            # Determine role
            role = self._infer_role(node, specification)

            # Determine tools
            tools = self._infer_tools(node_caps)

            agent_specs.append(
                AgentSpecification(
                    agent_id=agent_id,
                    role=role,
                    role_profile=f"role-{role}-v1",
                    responsibilities=node_responsibilities.get(node_id, []),
                    capabilities=node_caps,
                    tools=tools,
                    model_alias="default",
                    context_requirements={
                        "include_task_specification": True,
                        "include_project_intelligence": True,
                        "context_budget": 8000,
                    },
                    collaboration_mode="coordinated",
                    autonomy_level="supervised",
                    resource_requirements={
                        "max_concurrent_executions": 1,
                        "context_budget": 8000,
                        "priority": 50,
                    },
                    workflow_node_ids=[node_id],
                    priority=50,
                )
            )

        return agent_specs

    def _infer_role(
        self, node: WorkflowNode, specification: EngineeringSpecification
    ) -> str:
        """Infer agent role from node type and context."""
        node_type = node.node_type
        title = node.title.lower()
        objective = specification.original_objective.lower()

        if "test" in node_type or "verify" in node_type or "qa" in title:
            return "qa_reviewer"
        if "research" in node_type or "investigate" in node_type:
            return "researcher"
        if "plan" in node_type or "decompose" in node_type:
            return "planner"
        if "security" in objective or "vulnerability" in objective:
            return "security_analyst"
        if "frontend" in objective or "ui" in objective:
            return "frontend_builder"
        return "backend_builder"

    def _infer_tools(self, capabilities: list[str]) -> list[str]:
        """Map capabilities to tool IDs."""
        cap_to_tool = {
            "code_generation": "workspace.write_file",
            "file_write": "workspace.write_file",
            "file_read": "workspace.read_file",
            "test_execution": "bash.execute",
            "quality_assurance": "workspace.read_file",
            "artifact_verification": "workspace.read_file",
            "information_gathering": "workspace.read_file",
            "summarization": "workspace.read_file",
            "task_decomposition": "workspace.read_file",
            "planning": "workspace.read_file",
        }
        tools = []
        for cap in capabilities:
            if cap in cap_to_tool:
                tools.append(cap_to_tool[cap])
        return sorted(set(tools))

    def _select_model(
        self,
        agent_spec: Any,
        model_catalog: dict[str, Any],
    ) -> Any:  # ModelConfiguration
        """Select a model for an agent specification."""
        from arrc.acs.config_model import ModelConfiguration

        # Check catalog for compatible model
        model_alias = "default"
        requirements = {}

        # Check if any model in catalog supports required capabilities
        if model_catalog:
            for alias, info in model_catalog.items():
                info_caps = info.get("capabilities", {})
                if info_caps.get("supports_tools", False):
                    model_alias = alias
                    requirements = info_caps
                    break

        return ModelConfiguration(
            provider="litellm",
            model_alias=model_alias,
            model_requirements=requirements,
            generation_params={"temperature": 0.2},
        )

    def _build_context_config(
        self,
        agent_spec: Any,
        pis_context: dict[str, Any],
    ) -> Any:  # ContextConfiguration
        from arrc.acs.config_model import ContextConfiguration

        return ContextConfiguration(
            include_task_specification=True,
            include_project_intelligence=True,
            include_engineering_knowledge=True,
            include_architecture_context=True,
            include_dependency_outputs=True,
            include_shared_team_context=False,
            include_prior_execution_evidence=True,
            context_budget=agent_spec.resource_requirements.get(
                "context_budget", 8000
            ),
            retrieval_strategy="targeted",
        )


# Alias for backwards compatibility and naming clarity
WorkflowPlanner = AgentGenerationEngine
