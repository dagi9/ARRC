"""Adaptive Workflow Engine — adaptive workflow behavior.

AWE supports evidence-driven adaptation:

- A test failure creates a targeted correction and reverification branch.
- A discovered architectural dependency adds an investigation step.
- An unavailable capability causes workflow replanning.
- A high-risk change increases verification depth.
- A blocked dependency prevents unsafe downstream execution.
- A resource constraint causes a workflow to reduce parallelism.
- Repeated agent failure triggers a different execution strategy.

Adaptation preserves the original objective and acceptance criteria unless
the user explicitly approves a scope change. Adaptation provenance is
maintained (original workflow, current revision, adaptation reason,
triggering evidence, affected nodes, transitions, timestamp).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


@dataclass
class AdaptationTrigger:
    """A trigger that may cause workflow adaptation."""

    trigger_id: str
    trigger_type: str  # test_failure, dependency_discovered, capability_unavailable,
                       # risk_escalation, resource_constraint, agent_failure
    description: str
    severity: str  # low / medium / high / critical
    evidence: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_now)


@dataclass
class AdaptationDecision:
    """A decision to adapt a workflow."""

    decision_id: str
    workflow_id: str
    trigger_id: str
    adaptation_type: str  # add_node, remove_node, change_guard, add_verification,
                          # reduce_parallelism, change_assignment, replan
    description: str
    affected_nodes: list[str] = field(default_factory=list)
    previous_transitions: dict[str, str] = field(default_factory=dict)
    new_transitions: dict[str, str] = field(default_factory=dict)
    approved: bool = False
    approval_required: bool = True
    created_at: str = field(default_factory=_now)


@dataclass
class AdaptationRecord:
    """A recorded adaptation for provenance."""

    record_id: str
    workflow_id: str
    reason: str
    trigger: str
    affected_nodes: list[str] = field(default_factory=list)
    previous_transitions: dict[str, str] = field(default_factory=dict)
    new_transitions: dict[str, str] = field(default_factory=dict)
    timestamp: str = field(default_factory=_now)


class AdaptationEngine:
    """Evaluates adaptation triggers and produces adaptation decisions.

    The engine does not mutate workflows directly; it produces decisions
    that the planner applies via `planner.adapt_workflow()`. This keeps
    adaptation explicit and auditable.
    """

    def __init__(self) -> None:
        self._decisions: dict[str, AdaptationDecision] = {}
        self._records: dict[str, AdaptationRecord] = {}

    def evaluate_trigger(
        self,
        workflow_id: str,
        trigger_type: str,
        description: str,
        severity: str = "medium",
        evidence: Optional[dict[str, Any]] = None,
    ) -> AdaptationTrigger:
        """Record an adaptation trigger."""
        trigger = AdaptationTrigger(
            trigger_id=_new_id("trig"),
            trigger_type=trigger_type,
            description=description,
            severity=severity,
            evidence=evidence or {},
        )
        return trigger

    def decide_adaptation(
        self,
        trigger: AdaptationTrigger,
        workflow_id: str,
        auto_approve_low_risk: bool = False,
    ) -> AdaptationDecision:
        """Decide how to adapt a workflow in response to a trigger.

        Returns a decision that may require approval before application.
        """
        decision = AdaptationDecision(
            decision_id=_new_id("adapt"),
            workflow_id=workflow_id,
            trigger_id=trigger.trigger_id,
            adaptation_type=self._infer_adaptation_type(trigger),
            description=self._infer_description(trigger),
            affected_nodes=[],
            approval_required=not (
                auto_approve_low_risk and trigger.severity == "low"
            ),
        )

        # High-severity triggers always require approval.
        if trigger.severity in ("high", "critical"):
            decision.approval_required = True
            decision.approved = False
        elif auto_approve_low_risk and trigger.severity == "low":
            decision.approved = True
        else:
            decision.approved = False

        self._decisions[decision.decision_id] = decision
        return decision

    def apply_decision(
        self,
        decision: AdaptationDecision,
        previous_transitions: dict[str, str],
        new_transitions: dict[str, str],
    ) -> AdaptationRecord:
        """Apply an approved adaptation decision, producing a record."""
        if decision.approval_required and not decision.approved:
            raise ValueError(
                f"Adaptation {decision.decision_id} requires approval "
                f"before application"
            )

        record = AdaptationRecord(
            record_id=_new_id("adaptrec"),
            workflow_id=decision.workflow_id,
            reason=decision.description,
            trigger=decision.trigger_id,
            affected_nodes=list(decision.affected_nodes),
            previous_transitions=dict(previous_transitions),
            new_transitions=dict(new_transitions),
        )
        self._records[record.record_id] = record
        return record

    def get_decision(self, decision_id: str) -> Optional[AdaptationDecision]:
        return self._decisions.get(decision_id)

    def get_record(self, record_id: str) -> Optional[AdaptationRecord]:
        return self._records.get(record_id)

    def list_decisions(self, workflow_id: Optional[str] = None) -> list[AdaptationDecision]:
        decisions = list(self._decisions.values())
        if workflow_id is not None:
            decisions = [d for d in decisions if d.workflow_id == workflow_id]
        return decisions

    def list_records(self, workflow_id: Optional[str] = None) -> list[AdaptationRecord]:
        records = list(self._records.values())
        if workflow_id is not None:
            records = [r for r in records if r.workflow_id == workflow_id]
        return records

    # ------------------------------------------------------------------
    # Internal inference helpers
    # ------------------------------------------------------------------

    def _infer_adaptation_type(self, trigger: AdaptationTrigger) -> str:
        t = trigger.trigger_type
        if t == "test_failure":
            return "add_verification"
        if t == "dependency_discovered":
            return "add_node"
        if t == "capability_unavailable":
            return "replan"
        if t == "risk_escalation":
            return "add_verification"
        if t == "resource_constraint":
            return "reduce_parallelism"
        if t == "agent_failure":
            return "change_assignment"
        return "add_node"

    def _infer_description(self, trigger: AdaptationTrigger) -> str:
        t = trigger.trigger_type
        desc_map = {
            "test_failure": "Add correction and reverification branch after test failure",
            "dependency_discovered": "Add investigation node for newly discovered dependency",
            "capability_unavailable": "Replan workflow to use available capabilities",
            "risk_escalation": "Increase verification depth due to risk escalation",
            "resource_constraint": "Reduce parallelism to fit resource constraints",
            "agent_failure": "Change agent assignment after repeated failure",
        }
        return desc_map.get(t, f"Adapt workflow for {trigger.trigger_type}")


def adapt_for_test_failure(
    workflow_id: str,
    failed_node_id: str,
    test_name: str,
    failure_detail: str,
) -> tuple[AdaptationTrigger, AdaptationDecision]:
    """Create a test-failure adaptation trigger and decision.

    Adds a correction node and reverification after the failed node.
    """
    engine = AdaptationEngine()
    trigger = engine.evaluate_trigger(
        workflow_id=workflow_id,
        trigger_type="test_failure",
        description=f"Test {test_name} failed on node {failed_node_id}: {failure_detail}",
        severity="high",
        evidence={"failed_node": failed_node_id, "test_name": test_name,
                  "failure_detail": failure_detail},
    )
    decision = engine.decide_adaptation(
        trigger=trigger,
        workflow_id=workflow_id,
        auto_approve_low_risk=False,
    )
    return trigger, decision


def adapt_for_capability_unavailable(
    workflow_id: str,
    capability_id: str,
    capability_name: str,
) -> tuple[AdaptationTrigger, AdaptationDecision]:
    """Create a capability-unavailable adaptation trigger and decision."""
    engine = AdaptationEngine()
    trigger = engine.evaluate_trigger(
        workflow_id=workflow_id,
        trigger_type="capability_unavailable",
        description=f"Capability {capability_name} ({capability_id}) is unavailable",
        severity="medium",
        evidence={"capability_id": capability_id, "capability_name": capability_name},
    )
    decision = engine.decide_adaptation(
        trigger=trigger,
        workflow_id=workflow_id,
        auto_approve_low_risk=False,
    )
    return trigger, decision
