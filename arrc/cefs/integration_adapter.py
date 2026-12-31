"""CEF — Orchestrator Integration Layer.

Provides `CEFOrchestratorAdapter` that wraps CEFS capabilities for the
Orchestrator and M-Ma'ed. The Orchestrator retains execution authority;
CEFS provides verification planning, quality gate execution, evidence
collection, failure classification, feedback, and remediation services.

This is a clean integration layer: it does not modify AgentRuntime or
Orchestrator directly, does not create a second QA engine, recovery engine,
or task scheduler, and does not bypass existing execution pathways.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.core.orchestrator import Orchestrator
from arrc.core.permissions import get_permission_service
from arrc.core.resource_governor import ResourceGovernor

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    ObjectiveID,
    ProjectID,
    SessionID,
    TaskID,
    VerificationPlanID,
)

from arrc.cefs.evidence import VerificationEvidence
from arrc.cefs.events import CEFEventEmitter
from arrc.cefs.failure_classification import FailureClassifier, VerificationFailure
from arrc.cefs.feedback_loop import (
    EngineeringFeedbackLoop,
    FeedbackMessage,
    FeedbackPriority,
)
from arrc.cefs.quality_gates import (
    QualityGate,
    QualityGateCategory,
    QualityGateManager,
    QualityGateResult,
    QualityGateStatus,
)
from arrc.cefs.remediation import RemediationManager, RemediationAttempt, RemediationStatus
from arrc.cefs.store import CEFStore
from arrc.cefs.verification_execution import VerificationExecutor, VerificationExecutionResult
from arrc.cefs.verification_plan import (
    GateRequirement,
    VerificationPlan,
    VerificationPlanManager,
    VerificationProfile,
    VerificationScope,
)


class CEFOrchestratorAdapter:
    """Adapts CEFS verification and feedback capabilities for the
    Orchestrator and M-Ma'ed.

    The Orchestrator can create verification plans, execute quality gates,
    collect evidence, classify failures, issue feedback, manage remediation,
    and receive final verification status through this adapter.
    """

    def __init__(
        self,
        orchestrator: Orchestrator,
        store: CEFStore,
        event_emitter: CEFEventEmitter,
        verification_executor: VerificationExecutor,
        quality_gate_manager: QualityGateManager,
        plan_manager: VerificationPlanManager,
        feedback_loop: EngineeringFeedbackLoop,
        remediation_manager: RemediationManager,
        mmaed_store: Optional[Any] = None,
        eewis_store: Optional[Any] = None,
        resource_governor: Optional[ResourceGovernor] = None,
        permission_service: Optional[Any] = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.store = store
        self.event_emitter = event_emitter
        self.verification_executor = verification_executor
        self.quality_gate_manager = quality_gate_manager
        self.plan_manager = plan_manager
        self.feedback_loop = feedback_loop
        self.remediation_manager = remediation_manager
        self.mmaed_store = mmaed_store
        self.eewis_store = eewis_store
        self.resource_governor = resource_governor
        self.permission_service = permission_service

        # Per-session state (loaded lazily)
        self._plan_gate_results: dict[str, dict[str, QualityGateResult]] = {}
        self._verification_results: dict[str, VerificationExecutionResult] = {}

    # ------------------------------------------------------------------
    # Verification plan management
    # ------------------------------------------------------------------

    def create_verification_plan(
        self,
        objective_id: str,
        project_id: str,
        scope: str = "individual_task",
        profile: str = "standard",
        risk_classification: str = "medium",
        workflow_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        acceptance_criteria: Optional[list[str]] = None,
        execution_budget_seconds: float = 300.0,
        correlation_id: Optional[str] = None,
    ) -> VerificationPlan:
        """Create a new verification plan."""
        plan = self.plan_manager.create_plan(
            objective_id=ObjectiveID(objective_id),
            project_id=ProjectID(project_id),
            scope=VerificationScope(scope),
            profile=VerificationProfile(profile),
            risk_classification=__import__("arrc.cefs.verification_plan", fromlist=["RiskClassification"]).RiskClassification(risk_classification),
            workflow_id=WorkflowID(workflow_id) if workflow_id else None,
            task_id=TaskID(task_id) if task_id else None,
            change_set_id=ChangeSetID(change_set_id) if change_set_id else None,
            acceptance_criteria=acceptance_criteria,
            execution_budget_seconds=execution_budget_seconds,
        )

        # Persist
        self.store.save_plan(plan.to_dict())

        # Emit event
        self.event_emitter.plan_created(
            session_id=None,
            plan_id=str(plan.plan_id),
            project_id=project_id,
            objective_id=objective_id,
            correlation_id=correlation_id,
            payload={"plan_id": str(plan.plan_id), "scope": scope, "profile": profile},
        )

        return plan

    def get_plan(self, plan_id: str) -> Optional[VerificationPlan]:
        return self.plan_manager.get_plan(VerificationPlanID(plan_id))

    def list_plans(
        self,
        objective_id: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> list[VerificationPlan]:
        result = []
        for data in self.store.list_plans(objective_id=objective_id, project_id=project_id):
            pid = data["plan_id"]
            plan = self.plan_manager.get_plan(VerificationPlanID(pid))
            if plan is None:
                plan = VerificationPlan.from_dict(data)
                self.plan_manager._plans[pid] = plan
            result.append(plan)
        return result

    def add_quality_gate_to_plan(
        self,
        plan_id: str,
        gate_id: str,
        gate_category: str,
        gate_name: str,
        mandatory: bool = True,
        tool_id: Optional[str] = None,
        timeout_seconds: float = 60.0,
        retry_count: int = 0,
        depends_on: Optional[list[str]] = None,
    ) -> bool:
        """Add a quality gate requirement to a verification plan."""
        gate = GateRequirement(
            gate_id=gate_id,
            gate_category=gate_category,
            gate_name=gate_name,
            mandatory=mandatory,
            tool_id=tool_id,
            timeout_seconds=timeout_seconds,
            retry_count=retry_count,
            depends_on=depends_on or [],
        )
        return self.plan_manager.add_gate_requirement(
            VerificationPlanID(plan_id), gate
        )

    # ------------------------------------------------------------------
    # Quality gate execution
    # ------------------------------------------------------------------

    def execute_quality_gate(
        self,
        plan_id: str,
        gate_id: str,
        tool_name: str,
        command: list[str],
        working_directory: str,
        agent_id: str = "cefs-verifier",
        timeout_seconds: Optional[float] = None,
        correlation_id: Optional[str] = None,
    ) -> VerificationExecutionResult:
        """Execute a single quality gate tool and record the result."""
        import time

        start = time.monotonic()

        # Emit verification started event
        self.event_emitter.verification_started(
            session_id=None,
            plan_id=plan_id,
            run_id=None,
            gate_id=gate_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            payload={"gate_id": gate_id, "tool_name": tool_name},
        )

        # Execute the tool
        tool_result = self.verification_executor.execute_tool(
            gate_id=gate_id,
            tool_name=tool_name,
            command=command,
            working_directory=working_directory,
            timeout_seconds=timeout_seconds,
            agent_id=agent_id,
        )

        # Create verification execution result
        run_id = f"run-{gate_id}-{int(time.monotonic() * 1000)}"
        exec_result = VerificationExecutionResult(
            run_id=run_id,
            plan_id=plan_id,
            gate_id=gate_id,
            overall_status=tool_result.overall_status,
            tool_results=[tool_result],
            total_duration_ms=(time.monotonic() - start) * 1000.0,
            completed_at=_now(),
        )

        # Persist
        self.store.save_verification_run({
            "run_id": run_id,
            "plan_id": plan_id,
            "gate_id": gate_id,
            "overall_status": exec_result.overall_status,
            "total_duration_ms": exec_result.total_duration_ms,
            "started_at": exec_result.started_at,
            "completed_at": exec_result.completed_at,
            "error_message": exec_result.error_message,
        })
        self.store.save_tool_result({
            "tool_result_id": tool_result.tool_id,
            "run_id": run_id,
            "tool_id": tool_result.tool_id,
            "tool_name": tool_result.tool_name,
            "command": tool_result.command,
            "working_directory": tool_result.working_directory,
            "exit_code": tool_result.exit_code,
            "overall_status": tool_result.overall_status,
            "stdout": tool_result.stdout,
            "stderr": tool_result.stderr,
            "duration_ms": tool_result.duration_ms,
            "timeout_occurred": tool_result.timeout_occurred,
            "tool_available": tool_result.tool_available,
            "executed_at": tool_result.executed_at,
        })

        # Store result
        self._verification_results[run_id] = exec_result

        # Emit gate completed event
        self.event_emitter.gate_completed(
            session_id=None,
            plan_id=plan_id,
            run_id=run_id,
            gate_id=gate_id,
            agent_id=agent_id,
            correlation_id=correlation_id,
            payload={
                "gate_id": gate_id,
                "status": exec_result.overall_status,
                "tool_name": tool_name,
            },
        )

        return exec_result

    def get_gate_results(self, plan_id: str) -> dict[str, QualityGateResult]:
        """Get all quality gate results for a plan."""
        if plan_id not in self._plan_gate_results:
            self._plan_gate_results[plan_id] = {}
            for data in self.store.list_gate_results(plan_id):
                result = QualityGateResult.from_dict(data)
                self._plan_gate_results[plan_id][result.gate_id] = result
        return self._plan_gate_results[plan_id]

    def record_gate_result(
        self,
        plan_id: str,
        gate_id: str,
        gate_category: str,
        gate_name: str,
        status: str,
        score: float = 0.0,
        mandatory: bool = True,
        evidence_refs: Optional[list[str]] = None,
        error_message: Optional[str] = None,
    ) -> QualityGateResult:
        """Record a quality gate result (from any source)."""
        import uuid

        result = QualityGateResult(
            gate_id=gate_id,
            gate_category=QualityGateCategory(gate_category),
            gate_name=gate_name,
            status=QualityGateStatus(status),
            score=score,
            mandatory=mandatory,
            evidence_refs=evidence_refs or [],
            error_message=error_message,
        )

        if plan_id not in self._plan_gate_results:
            self._plan_gate_results[plan_id] = {}
        self._plan_gate_results[plan_id][gate_id] = result

        # Persist
        self.store.save_gate_result({
            "gate_result_id": f"gate-{uuid.uuid4().hex[:12]}",
            "plan_id": plan_id,
            "gate_id": gate_id,
            "gate_category": gate_category,
            "gate_name": gate_name,
            "status": status,
            "score": score,
            "details": {},
            "evidence_refs": evidence_refs or [],
            "error_message": error_message,
            "mandatory": mandatory,
        })

        return result

    def evaluate_plan_complete(
        self,
        plan_id: str,
    ) -> tuple[bool, list[str]]:
        """Evaluate whether all mandatory gates have passed for a plan."""
        results = self.get_gate_results(plan_id)
        all_passed, failed = self.quality_gate_manager.evaluate_plan_completion(results)
        return all_passed, failed

    # ------------------------------------------------------------------
    # Evidence and failure classification
    # ------------------------------------------------------------------

    def classify_failure(
        self,
        check_id: str,
        gate_id: str,
        check_type: str,
        gate_category: str,
        error_message: Optional[str] = None,
        exit_status: Optional[int] = None,
        stderr: Optional[str] = None,
        stdout: Optional[str] = None,
        affected_components: Optional[list[str]] = None,
        evidence_refs: Optional[list[str]] = None,
        recommended_next_action: Optional[str] = None,
        remediation_safe: bool = True,
        human_escalation_required: bool = False,
        description: Optional[str] = None,
    ) -> VerificationFailure:
        """Classify a verification failure into a structured category."""
        category, severity, likely_cause, safe = FailureClassifier.classify(
            check_type=check_type,
            gate_category=gate_category,
            error_message=error_message,
            exit_status=exit_status,
            stderr=stderr,
            stdout=stdout,
        )

        failure = VerificationFailure(
            failure_id=f"fail-{gate_id}-{check_id}",
            check_id=check_id,
            gate_id=gate_id,
            category=category,
            severity=severity,
            affected_components=affected_components or [],
            evidence_refs=evidence_refs or [],
            likely_cause=likely_cause,
            confidence=0.8,
            recommended_next_action=recommended_next_action,
            remediation_safe=remediation_safe,
            human_escalation_required=human_escalation_required,
            description=description or "",
        )

        # Persist
        self.store.save_failure({
            "failure_id": failure.failure_id,
            "check_id": failure.check_id,
            "gate_id": failure.gate_id,
            "category": failure.category.value,
            "severity": failure.severity.value,
            "affected_components": failure.affected_components,
            "evidence_refs": failure.evidence_refs,
            "likely_cause": failure.likely_cause,
            "confidence": failure.confidence,
            "recommended_next_action": failure.recommended_next_action,
            "remediation_safe": failure.remediation_safe,
            "human_escalation_required": failure.human_escalation_required,
            "description": failure.description,
            "created_at": failure.created_at,
            "metadata": failure.metadata,
        })

        # Emit event
        self.event_emitter.failure_detected(
            session_id=None,
            plan_id=None,
            gate_id=gate_id,
            correlation_id=None,
            payload={
                "failure_id": failure.failure_id,
                "category": failure.category.value,
                "severity": failure.severity.value,
            },
        )

        return failure

    def get_failure(self, failure_id: str) -> Optional[VerificationFailure]:
        failures = self.store.list_failures()
        for data in failures:
            if data["failure_id"] == failure_id:
                return VerificationFailure.from_dict(data)
        return None

    # ------------------------------------------------------------------
    # Evidence management
    # ------------------------------------------------------------------

    def record_evidence(
        self,
        run_id: str,
        plan_id: str,
        gate_id: str,
        project_id: str,
        objective_id: str,
        tool_name: str,
        normalized_result: str,
        source: str = "real",
        confidence: float = 1.0,
        is_real_execution: bool = True,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        tool_version: Optional[str] = None,
        execution_environment: str = "",
        exit_status: Optional[int] = None,
        relevant_output: str = "",
        failure_details: Optional[str] = None,
        artifact_refs: Optional[list[str]] = None,
        provenance: Optional[dict[str, Any]] = None,
        correlation_id: Optional[str] = None,
    ) -> VerificationEvidence:
        """Record verification evidence durably."""
        evidence = VerificationEvidence(
            evidence_id=f"ev-{gate_id}-{run_id}",
            verification_run_id=run_id,
            plan_id=plan_id,
            gate_id=gate_id,
            project_id=project_id,
            objective_id=objective_id,
            task_id=task_id,
            change_set_id=change_set_id,
            tool_name=tool_name,
            tool_version=tool_version,
            execution_environment=execution_environment,
            exit_status=exit_status,
            normalized_result=normalized_result,
            relevant_output=relevant_output,
            failure_details=failure_details,
            artifact_refs=artifact_refs or [],
            provenance=provenance or {},
            source=source,
            confidence=confidence,
            is_real_execution=is_real_execution,
        )

        # Persist
        self.store.save_evidence(evidence.to_dict())

        # Emit event
        self.event_emitter.evidence_recorded(
            session_id=None,
            plan_id=plan_id,
            run_id=run_id,
            gate_id=gate_id,
            correlation_id=correlation_id,
            payload={
                "evidence_id": evidence.evidence_id,
                "normalized_result": normalized_result,
                "source": source,
                "is_real": evidence.is_real(),
            },
        )

        return evidence

    def mark_evidence_stale(self, evidence_id: str) -> bool:
        """Mark evidence as stale when relevant code has changed."""
        evidence_list = self.store.list_evidence()
        for data in evidence_list:
            if data["evidence_id"] == evidence_id:
                data["freshness"] = "stale"
                self.store.save_evidence(data)
                return True
        return False

    # ------------------------------------------------------------------
    # Feedback
    # ------------------------------------------------------------------

    def issue_feedback(
        self,
        session_id: str,
        objective_id: str,
        project_id: str,
        failed_gates: list[str],
        evidence_refs: list[str],
        error_information: Optional[str] = None,
        expected_correction: Optional[str] = None,
        affected_acceptance_criteria: Optional[list[str]] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        recipient_agent_id: Optional[str] = None,
        recipient_orchestrator: bool = False,
        priority: str = "medium",
        required_verification_after_correction: Optional[list[str]] = None,
        correlation_id: Optional[str] = None,
    ) -> FeedbackMessage:
        """Issue structured feedback to an agent or the Orchestrator."""
        message = self.feedback_loop.create_feedback(
            session_id=session_id,
            objective_id=ObjectiveID(objective_id),
            project_id=ProjectID(project_id),
            task_id=TaskID(task_id) if task_id else None,
            change_set_id=ChangeSetID(change_set_id) if change_set_id else None,
            failed_gates=list(failed_gates),
            evidence_refs=list(evidence_refs),
            error_information=error_information,
            expected_correction=expected_correction,
            affected_acceptance_criteria=affected_acceptance_criteria,
            recipient_agent_id=AgentID(recipient_agent_id) if recipient_agent_id else None,
            recipient_orchestrator=recipient_orchestrator,
            priority=FeedbackPriority(priority),
            required_verification_after_correction=required_verification_after_correction,
        )

        # Persist
        self.store.save_feedback(message.to_dict())

        # Emit event
        self.event_emitter.feedback_issued(
            session_id=session_id,
            plan_id=None,
            agent_id=recipient_agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload={
                "feedback_id": message.feedback_id,
                "priority": priority,
                "failed_gates": failed_gates,
            },
        )

        return message

    def get_feedback(self, feedback_id: str) -> Optional[FeedbackMessage]:
        return self.feedback_loop.get_feedback(feedback_id)

    def get_feedback_for_task(self, task_id: str) -> list[FeedbackMessage]:
        return self.feedback_loop.get_feedback_for_task(TaskID(task_id))

    def get_unresolved_feedback(self) -> list[FeedbackMessage]:
        return self.feedback_loop.get_unresolved_feedback()

    # ------------------------------------------------------------------
    # Remediation
    # ------------------------------------------------------------------

    def create_remediation_attempt(
        self,
        session_id: str,
        objective_id: str,
        project_id: str,
        failing_gate_ids: list[str],
        failure_ids: list[str],
        corrective_action: str,
        assigned_agent_id: Optional[str] = None,
        task_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        max_attempts: int = 3,
        correlation_id: Optional[str] = None,
    ) -> RemediationAttempt:
        """Create a bounded remediation attempt."""
        attempt = self.remediation_manager.create_attempt(
            session_id=session_id,
            objective_id=ObjectiveID(objective_id),
            project_id=ProjectID(project_id),
            failing_gate_ids=list(failing_gate_ids),
            failure_ids=list(failure_ids),
            corrective_action=corrective_action,
            assigned_agent_id=AgentID(assigned_agent_id) if assigned_agent_id else None,
            task_id=TaskID(task_id) if task_id else None,
            change_set_id=ChangeSetID(change_set_id) if change_set_id else None,
            max_attempts=max_attempts,
        )

        # Persist
        self.store.save_remediation(attempt.to_dict())

        # Emit event
        self.event_emitter.remediation_started(
            session_id=session_id,
            plan_id=None,
            agent_id=assigned_agent_id,
            task_id=task_id,
            correlation_id=correlation_id,
            payload={
                "attempt_id": attempt.attempt_id,
                "corrective_action": corrective_action,
            },
        )

        return attempt

    def start_remediation(self, attempt_id: str) -> bool:
        return self.remediation_manager.start_attempt(attempt_id)

    def complete_remediation(
        self,
        attempt_id: str,
        result_summary: Optional[dict[str, Any]] = None,
        verification_rerun_ids: Optional[list[str]] = None,
        evidence_invalidated: Optional[list[str]] = None,
    ) -> bool:
        return self.remediation_manager.complete_attempt(
            attempt_id, result_summary, verification_rerun_ids, evidence_invalidated
        )

    def fail_remediation(
        self,
        attempt_id: str,
        reason: Optional[str] = None,
    ) -> bool:
        return self.remediation_manager.fail_attempt(attempt_id, reason)

    def escalate_remediation(
        self,
        attempt_id: str,
        reason: str,
    ) -> bool:
        return self.remediation_manager.escalate_attempt(attempt_id, reason)

    def block_remediation(
        self,
        attempt_id: str,
        reason: str,
    ) -> bool:
        return self.remediation_manager.block_attempt(attempt_id, reason)

    def get_remediation(self, attempt_id: str) -> Optional[RemediationAttempt]:
        return self.remediation_manager.get_attempt(attempt_id)
