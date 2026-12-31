"""Adaptive Workflow Engine — Orchestrator integration.

Provides an `AWEOrchestratorAdapter` that wraps the existing Orchestrator
and exposes AWE planning capabilities through a clean interface. The
Orchestrator remains the execution authority; AWE is a planning and
adaptation service that the Orchestrator consults.

This is a clean integration layer: it does not modify the Orchestrator,
does not create a second task scheduler, and does not move execution
ownership into AWE.

Usage:
    planner = WorkflowPlanner(pis_api=pis_api,
                              actis_capability_registry=cap_reg,
                              actis_tool_registry=tool_reg)
    adapter = AWEOrchestratorAdapter(orchestrator, planner)
    graph = adapter.plan_workflow_for_objective(specification)
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.agent_runtime import AgentRuntime
from arrc.core.orchestrator import Orchestrator

from arrc.awe.planner import WorkflowPlanner
from arrc.awe.graph import WorkflowGraph
from arrc.intent.specification import EngineeringSpecification


class AWEOrchestratorAdapter:
    """Adapts AWE planning capabilities for the Orchestrator.

    The Orchestrator can request workflow construction, validate workflow
    readiness, inspect dependencies, retrieve executable nodes, report node
    outcomes, request adaptation, and record workflow completion or
    failure — all through this adapter.
    """

    def __init__(
        self,
        orchestrator: Orchestrator,
        planner: WorkflowPlanner,
    ) -> None:
        self.orchestrator = orchestrator
        self.planner = planner

    # ------------------------------------------------------------------
    # Workflow planning
    # ------------------------------------------------------------------

    def plan_workflow_for_specification(
        self,
        specification: EngineeringSpecification,
        project_context: Optional[dict[str, Any]] = None,
        pis_evidence: Optional[list[str]] = None,
        actis_capabilities: Optional[list[dict[str, Any]]] = None,
        correlation_id: Optional[str] = None,
    ) -> WorkflowGraph:
        """Plan a workflow for an EngineeringSpecification.

        The returned graph is validated and ready for Orchestrator review
        and execution.
        """
        return self.planner.plan_workflow(
            specification=specification,
            correlation_id=correlation_id,
            project_context=project_context,
            pis_evidence=pis_evidence,
            actis_capabilities=actis_capabilities,
        )

    def plan_workflow_for_objective(
        self,
        objective: str,
        specification: EngineeringSpecification,
        project_context: Optional[dict[str, Any]] = None,
        pis_evidence: Optional[list[str]] = None,
        actis_capabilities: Optional[list[dict[str, Any]]] = None,
        correlation_id: Optional[str] = None,
    ) -> WorkflowGraph:
        """Plan a workflow for an objective with its specification.

        Convenience wrapper around `plan_workflow_for_specification`.
        """
        return self.plan_workflow_for_specification(
            specification=specification,
            project_context=project_context,
            pis_evidence=pis_evidence,
            actis_capabilities=actis_capabilities,
            correlation_id=correlation_id,
        )

    # ------------------------------------------------------------------
    # Workflow inspection (read-only for the Orchestrator)
    # ------------------------------------------------------------------

    def get_workflow(self, workflow_id: str) -> Optional[WorkflowGraph]:
        return self.planner.get_workflow(workflow_id)

    def get_ready_nodes(self, workflow_id: str) -> list[str]:
        """Return node ids whose dependencies are all completed.

        The Orchestrator can use this to dispatch ready nodes to agents.
        """
        graph = self.planner.get_workflow(workflow_id)
        if graph is None:
            return []
        return graph.ready_nodes()

    def get_workflow_status(self, workflow_id: str) -> Optional[dict[str, Any]]:
        graph = self.planner.get_workflow(workflow_id)
        if graph is None:
            return None
        return {
            "workflow_id": graph.workflow_id,
            "status": graph.status.value,
            "node_count": graph.node_count(),
            "completed_count": graph.completed_count(),
            "failed_count": graph.failed_count(),
            "pending_count": graph.pending_count(),
            "is_complete": graph.is_complete(),
            "is_terminal": graph.is_terminal(),
        }

    # ------------------------------------------------------------------
    # Node outcome reporting
    # ------------------------------------------------------------------

    def report_node_outcome(
        self,
        workflow_id: str,
        node_id: str,
        status: str,
        result: Optional[dict[str, Any]] = None,
        error_message: Optional[str] = None,
        assigned_agent_id: Optional[str] = None,
    ) -> bool:
        """Report the outcome of a workflow node execution.

        The Orchestrator calls this after an agent completes (or fails) a
        node. The graph is updated in place.
        """
        graph = self.planner.get_workflow(workflow_id)
        if graph is None:
            return False
        node = graph.nodes.get(node_id)
        if node is None:
            return False

        from arrc.awe.graph import NodeStatus

        try:
            new_status = NodeStatus(status)
        except ValueError:
            return False

        node.assigned_agent_id = assigned_agent_id
        if result is not None:
            node.result = result
        node.error_message = error_message
        node.execution_count += 1
        node.transition(new_status)

        graph.updated_at = _now()
        return True

    # ------------------------------------------------------------------
    # Workflow adaptation
    # ------------------------------------------------------------------

    def request_adaptation(
        self,
        workflow_id: str,
        reason: str,
        trigger: str,
        affected_nodes: list[str],
        previous_transitions: dict[str, str],
        new_transitions: dict[str, str],
        auto_approve: bool = False,
    ) -> bool:
        """Request an adaptation to a workflow.

        The adaptation preserves the original objective and acceptance
        criteria. Returns True if the adaptation was applied.
        """
        try:
            self.planner.adapt_workflow(
                workflow_id=workflow_id,
                reason=reason,
                trigger=trigger,
                affected_nodes=affected_nodes,
                previous_transitions=previous_transitions,
                new_transitions=new_transitions,
            )
            return True
        except ValueError:
            return False

    # ------------------------------------------------------------------
    # Capability feasibility check
    # ------------------------------------------------------------------

    def check_capability_availability(
        self,
        required_capabilities: list[str],
        actis_capability_registry=None,
    ) -> dict[str, bool]:
        """Check whether required capabilities are available.

        Returns a dict mapping capability id -> available (bool).
        """
        registry = actis_capability_registry or self.planner.actis_capability_registry
        if registry is None:
            return {c: False for c in required_capabilities}
        result: dict[str, bool] = {}
        for cap_id in required_capabilities:
            cap = registry.get(cap_id)
            result[cap_id] = cap is not None and cap.availability_status.is_executable()
        return result


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
