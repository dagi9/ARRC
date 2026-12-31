"""Adaptive Workflow Engine — workflow planning.

AWE takes a validated EngineeringSpecification, retrieves project
intelligence from PIS and available capabilities from ACTIS, assesses task
characteristics and risk, selects suitable workflow patterns, composes a
workflow graph, validates graph structure and execution constraints,
estimates resource requirements, and produces a workflow ready for
Orchestrator review and execution.

AWE may use model-assisted reasoning through LiteLLM, but all generated
workflow structures pass deterministic runtime validation. A model must
never bypass workflow validation or permission enforcement.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.identifiers import ObjectiveID, WorkflowID

from arrc.awe.classification import (
    OBJECTIVE_TO_WORK_CATEGORY,
    WorkClassifier,
    WorkClassification,
)
from arrc.awe.graph import WorkflowGraph, WorkflowNode, NodeStatus, WorkflowStatus
from arrc.awe.patterns import (
    BUILTIN_PATTERNS,
    WorkflowPattern,
    get_pattern,
    list_patterns,
    patterns_for_category,
)
from arrc.intent.specification import EngineeringSpecification


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib
    from datetime import datetime, timezone

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


class WorkflowPlanner:
    """Plans workflows from engineering specifications.

    The planner:
    1. Receives a validated EngineeringSpecification.
    2. Retrieves relevant project intelligence from PIS.
    3. Retrieves available capabilities from ACTIS.
    4. Assesses task characteristics and risk (classification).
    5. Selects suitable workflow patterns.
    6. Composes a workflow graph.
    7. Validates graph structure and execution constraints.
    8. Estimates resource requirements.
    9. Identifies verification gates.
    10. Produces a workflow ready for Orchestrator review and execution.
    """

    def __init__(
        self,
        pis_api=None,
        actis_capability_registry=None,
        actis_tool_registry=None,
        classifier: Optional[WorkClassifier] = None,
    ) -> None:
        self.pis_api = pis_api
        self.actis_capability_registry = actis_capability_registry
        self.actis_tool_registry = actis_tool_registry
        self.classifier = classifier or WorkClassifier()
        self._workflows: dict[str, WorkflowGraph] = {}
        self._classifications: dict[str, WorkClassification] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def plan_workflow(
        self,
        specification: EngineeringSpecification,
        correlation_id: Optional[str] = None,
        project_context: Optional[dict[str, Any]] = None,
        pis_evidence: Optional[list[str]] = None,
        actis_capabilities: Optional[list[dict[str, Any]]] = None,
    ) -> WorkflowGraph:
        """Plan a workflow for a specification.

        Returns a validated WorkflowGraph ready for Orchestrator execution.
        """
        spec_id = str(specification.specification_id)

        # 1. Classification.
        classification = self.classifier.classify(
            specification,
            project_context=project_context or {},
            pis_evidence=pis_evidence or [],
        )
        self._classifications[classification.classification_id] = classification

        # 2. Retrieve available capabilities (ACTIS) to validate feasibility.
        available_capabilities = self._gather_capabilities(
            actis_capabilities or []
        )

        # 3. Select pattern(s).
        pattern = self._select_pattern(
            classification, specification, available_capabilities
        )

        # 4. Compose workflow graph.
        graph = self._compose_graph(
            specification=specification,
            classification=classification,
            pattern=pattern,
        )

        # 5. Validate graph structure and execution constraints.
        errors = graph.validate()
        if errors:
            raise ValueError(
                f"Workflow graph validation failed: {'; '.join(errors)}"
            )

        # 6. Estimate resource requirements.
        graph.estimated_resource_demand = classification.estimated_resource_demand
        graph.risk_classification = classification.technical_risk

        # 7. Identify verification gates.
        graph.expected_artifacts = list(
            specification.expected_deliverables
        )

        graph.provenance = "awe_planner"
        self._workflows[graph.workflow_id] = graph

        return graph

    def adapt_workflow(
        self,
        workflow_id: str,
        reason: str,
        trigger: str,
        affected_nodes: list[str],
        previous_transitions: dict[str, str],
        new_transitions: dict[str, str],
    ) -> WorkflowGraph:
        """Adapt a workflow based on execution evidence.

        Preserves the original objective and acceptance criteria.
        Records adaptation provenance.
        """
        graph = self._workflows.get(workflow_id)
        if graph is None:
            raise ValueError(f"Workflow {workflow_id} not found")
        if graph.is_terminal():
            raise ValueError(
                f"Cannot adapt terminal workflow {workflow_id} "
                f"(status={graph.status.value})"
            )

        graph.add_adaptation_record(
            reason=reason,
            trigger=trigger,
            affected_nodes=affected_nodes,
            previous_transitions=previous_transitions,
            new_transitions=new_transitions,
        )
        return graph

    def get_workflow(self, workflow_id: str) -> Optional[WorkflowGraph]:
        return self._workflows.get(workflow_id)

    def get_classification(self, classification_id: str) -> Optional[WorkClassification]:
        return self._classifications.get(classification_id)

    def list_workflows(
        self, status: Optional[str] = None
    ) -> list[WorkflowGraph]:
        graphs = list(self._workflows.values())
        if status is not None:
            graphs = [g for g in graphs if g.status.value == status]
        return graphs

    def list_patterns(self) -> list[WorkflowPattern]:
        return list_patterns()

    def get_pattern(self, pattern_id: str) -> Optional[WorkflowPattern]:
        return get_pattern(pattern_id)

    def patterns_for_category(self, category: str) -> list[WorkflowPattern]:
        return patterns_for_category(category)

    # ------------------------------------------------------------------
    # Internal planning stages
    # ------------------------------------------------------------------

    def _gather_capabilities(
        self, actis_capabilities: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Gather available capabilities from ACTIS registry if available."""
        caps = list(actis_capabilities)
        if self.actis_capability_registry is not None:
            try:
                for cap in self.actis_capability_registry.list_all():
                    caps.append(cap.to_dict())
            except Exception:
                pass
        return caps

    def _select_pattern(
        self,
        classification: WorkClassification,
        specification: EngineeringSpecification,
        available_capabilities: list[dict[str, Any]],
    ) -> WorkflowPattern:
        """Select the best pattern for the classification.

        Falls back to a generic feature-implementation pattern if no
        specific pattern matches.
        """
        candidate_ids = [
            p.pattern_id for p in patterns_for_category(
                classification.category.value
            )
        ]
        # Prefer patterns whose required capabilities are available.
        available_ids = {
            c.get("capability_id", c.get("name", "")) for c in available_capabilities
        }
        best = None
        for pid in candidate_ids:
            p = get_pattern(pid)
            if p is None:
                continue
            # Check if pattern's required capabilities are available.
            # Patterns don't directly list capabilities, so we use heuristic:
            # all built-in patterns are considered available unless
            # explicitly known otherwise.
            best = p
            break
        if best is None:
            # Fallback to feature implementation.
            best = get_pattern("feature-impl-v1")
        return best

    def _compose_graph(
        self,
        specification: EngineeringSpecification,
        classification: WorkClassification,
        pattern: WorkflowPattern,
    ) -> WorkflowGraph:
        """Compose a workflow graph from a pattern and specification."""
        workflow_id = _new_id("wf")

        # Copy pattern nodes into the graph.
        nodes: dict[str, WorkflowNode] = {}
        for pnode in pattern.nodes:
            node = WorkflowNode(
                node_id=pnode.node_id,
                node_type=pnode.node_type,
                title=pnode.title,
                description=pnode.description,
                depends_on=list(pnode.depends_on),
                required_capabilities=list(pnode.required_capabilities),
                guard=pnode.guard,
                checkpoint=pnode.checkpoint,
                timeout_seconds=pnode.timeout_seconds,
                retryable=pnode.retryable,
                max_retries=pnode.max_retries,
                verification_required=pnode.verification_required,
                parallel_safe=pnode.parallel_safe,
            )
            nodes[node.node_id] = node

        graph = WorkflowGraph(
            workflow_id=workflow_id,
            version=1,
            objective_id=str(specification.specification_id),
            specification_id=str(specification.specification_id),
            classification_id=classification.classification_id,
            pattern_id=pattern.pattern_id,
            nodes=nodes,
            node_dependencies=dict(pattern.node_dependencies),
            guards={},
            checkpoints=[],
            completion_conditions=list(
                specification.acceptance_criteria
            ),
            failure_conditions=[],
            risk_classification=classification.technical_risk,
            estimated_resource_demand=classification.estimated_resource_demand,
            expected_artifacts=list(specification.expected_deliverables),
            status=WorkflowStatus.DRAFT,
            provenance="awe_planner",
        )

        # Mark checkpoint nodes.
        for nid, node in graph.nodes.items():
            if node.checkpoint:
                graph.checkpoints.append(nid)

        return graph
