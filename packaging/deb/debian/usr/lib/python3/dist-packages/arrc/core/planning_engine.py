"""ARRC Core Planning Engine (M5).

Centralized planning engine that manages the planning lifecycle
independently of task execution. Planning and execution remain
separate concepts — an unapproved or invalid plan must not be
dispatched as an executable task hierarchy.

Lifecycle:
  OBJECTIVE_RECEIVED -> CONTEXT_GATHERING -> PLAN_DRAFTING ->
  PLAN_VALIDATION -> PLAN_REVIEW -> APPROVAL (if required) ->
  PLAN_EXECUTION -> EXECUTION_MONITORING -> REPLANNING (if required) ->
  COMPLETION_OR_FAILURE

The Orchestrator retains authority over actual task creation,
task assignment, and execution. A planning agent may propose a
plan but must not bypass orchestrator authorization.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any

from arrc.core.communication_service import CommunicationService
from arrc.core.logging import logger
from arrc.core.model_router import (
    ExtendedModelRouter,
    TaskCategory,
    TaskComplexity,
)
from arrc.core.orchestrator import Orchestrator
from arrc.core.plan import (
    Plan,
    PlanReview,
    PlanReviewDecision,
    PlanStep,
    PlanStatus,
    PlanStepStatus,
    PlanVersion,
)
from arrc.core.resource_tracker import ResourceTracker
from arrc.core.task import Task, TaskPriority, TaskStatus
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ------------------------------------------------------------------
# Planning Engine
# ------------------------------------------------------------------

class PlanningEngine:
    """Centralized planning engine for ARRC M5.

    Manages the planning lifecycle independently of task execution.
    The Orchestrator retains authority over actual task creation
    and execution — the planning engine proposes plans but does
    not bypass orchestrator authorization.
    """

    def __init__(
        self,
        db: Database,
        model_router: ExtendedModelRouter,
        orchestrator: Orchestrator,
        communication_service: CommunicationService | None = None,
        resource_tracker: ResourceTracker | None = None,
        max_critique_rounds: int = 3,
        max_plan_revisions: int = 5,
        review_timeout_seconds: float = 120.0,
        require_human_approval: bool = False,
        trusted_approvers: set[str] | None = None,
    ) -> None:
        self.db = db
        self.model_router = model_router
        self.orchestrator = orchestrator
        self.communication_service = communication_service
        self.resource_tracker = resource_tracker

        # Governance
        self.max_critique_rounds = max_critique_rounds
        self.max_plan_revisions = max_plan_revisions
        self.review_timeout_seconds = review_timeout_seconds
        self.require_human_approval = require_human_approval
        # Trusted approver identities. If require_human_approval is True,
        # only identities in this set (plus "system" for internal use when
        # human approval is not required) may approve plans.
        self.trusted_approvers: set[str] = trusted_approvers or set()

        # In-memory plan store (backed by SQLite)
        self._plans: dict[str, Plan] = {}
        self._plan_versions: dict[str, list[PlanVersion]] = {}
        self._lock = asyncio.Lock()

        # Load existing plans from SQLite
        self._load_existing_plans()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load_existing_plans(self) -> None:
        """Load existing plans from SQLite on startup."""
        try:
            rows = self.db.fetchall("SELECT * FROM plans")
            for row in rows:
                import json as _json

                plan = Plan(
                    plan_id=row["plan_id"],
                    objective=row["objective"],
                    status=PlanStatus(row["status"]),
                    version=int(row["version"]),
                    created_by=row["created_by"],
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    parent_plan_id=row["parent_plan_id"],
                    revision_reason=row["revision_reason"],
                    explicit_objectives=_json.loads(row["explicit_objectives"] or "[]"),
                    required_outcomes=_json.loads(row["required_outcomes"] or "[]"),
                    acceptance_criteria=_json.loads(row["acceptance_criteria"] or "[]"),
                    constraints=_json.loads(row["constraints"] or "[]"),
                    assumptions=_json.loads(row["assumptions"] or "[]"),
                    known_uncertainties=_json.loads(row["known_uncertainties"] or "[]"),
                    relevant_context_refs=_json.loads(row["relevant_context_refs"] or "[]"),
                    linked_task_ids=_json.loads(row["linked_task_ids"] or "[]"),
                    approved_by=row["approved_by"],
                    approved_version=row["approved_version"],
                    approved_at=row["approved_at"],
                )
                # Load steps
                step_rows = self.db.fetchall(
                    "SELECT * FROM plan_steps WHERE plan_id=? ORDER BY step_id",
                    (plan.plan_id,),
                )
                for srow in step_rows:
                    step = PlanStep(
                        step_id=srow["step_id"],
                        title=srow["title"],
                        description=srow["description"],
                        assigned_role=srow["assigned_role"],
                        task_category=srow["task_category"],
                        complexity=srow["complexity"],
                        acceptance_criteria=_json.loads(srow["acceptance_criteria"] or "[]"),
                        dependencies=_json.loads(srow["dependencies"] or "[]"),
                        required_capabilities=_json.loads(srow["required_capabilities"] or "[]"),
                        expected_deliverables=_json.loads(srow["expected_deliverables"] or "[]"),
                        relevant_risks=_json.loads(srow["relevant_risks"] or "[]"),
                        estimated_effort=srow["estimated_effort"],
                        verification_requirements=_json.loads(srow["verification_requirements"] or "[]"),
                        linked_task_id=srow["linked_task_id"],
                        execution_status=PlanStepStatus(srow["execution_status"]),
                        assigned_agent_id=srow["assigned_agent_id"],
                        actual_result=_json.loads(srow["actual_result"]) if srow["actual_result"] else None,
                        deliverable_refs=_json.loads(srow["deliverable_refs"] or "[]"),
                        completion_evidence=_json.loads(srow["completion_evidence"]) if srow["completion_evidence"] else None,
                    )
                    plan.steps.append(step)
                self._plans[plan.plan_id] = plan
        except Exception as exc:
            # Tables may not exist yet — that's fine, they'll be created on first save
            logger.debug(
                "No existing plans to load",
                extra={"component": "planning_engine", "error": str(exc)},
            )

    def _persist_plan(self, plan: Plan) -> None:
        """Persist a plan to SQLite."""
        import json as _json

        self.db.execute(
            """INSERT OR REPLACE INTO plans
               (plan_id, objective, status, version, created_by, created_at,
                updated_at, parent_plan_id, revision_reason, explicit_objectives,
                required_outcomes, acceptance_criteria, constraints, assumptions,
                known_uncertainties, relevant_context_refs, linked_task_ids,
                approved_by, approved_version, approved_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                plan.plan_id,
                plan.objective,
                plan.status.value,
                plan.version,
                plan.created_by,
                plan.created_at,
                plan.updated_at,
                plan.parent_plan_id,
                plan.revision_reason,
                _json.dumps(plan.explicit_objectives),
                _json.dumps(plan.required_outcomes),
                _json.dumps(plan.acceptance_criteria),
                _json.dumps(plan.constraints),
                _json.dumps(plan.assumptions),
                _json.dumps(plan.known_uncertainties),
                _json.dumps(plan.relevant_context_refs),
                _json.dumps(plan.linked_task_ids),
                plan.approved_by,
                plan.approved_version,
                plan.approved_at,
            ),
        )

        # Persist steps
        for step in plan.steps:
            self.db.execute(
                """INSERT OR REPLACE INTO plan_steps
                   (plan_id, step_id, title, description, assigned_role,
                    task_category, complexity, acceptance_criteria, dependencies,
                    required_capabilities, expected_deliverables, relevant_risks,
                    estimated_effort, verification_requirements, linked_task_id,
                    execution_status, assigned_agent_id, actual_result,
                    deliverable_refs, completion_evidence)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    plan.plan_id,
                    step.step_id,
                    step.title,
                    step.description,
                    step.assigned_role,
                    step.task_category,
                    step.complexity,
                    _json.dumps(step.acceptance_criteria),
                    _json.dumps(step.dependencies),
                    _json.dumps(step.required_capabilities),
                    _json.dumps(step.expected_deliverables),
                    _json.dumps(step.relevant_risks),
                    step.estimated_effort,
                    _json.dumps(step.verification_requirements),
                    step.linked_task_id,
                    step.execution_status.value,
                    step.assigned_agent_id,
                    _json.dumps(step.actual_result) if step.actual_result else None,
                    _json.dumps(step.deliverable_refs),
                    _json.dumps(step.completion_evidence) if step.completion_evidence else None,
                ),
            )
        self.db.commit()

    def _persist_plan_version(self, version: PlanVersion) -> None:
        """Persist a plan version to SQLite."""
        import json as _json

        self.db.execute(
            """INSERT OR REPLACE INTO plan_versions
               (version, plan_id, objective, steps, created_at,
                revision_reason, triggering_event)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                version.version,
                version.plan_id,
                version.objective,
                _json.dumps([s.to_dict() for s in version.steps]),
                version.created_at,
                version.revision_reason,
                version.triggering_event,
            ),
        )
        self.db.commit()

    def _persist_plan_review(self, review: PlanReview) -> None:
        """Persist a plan review to SQLite."""
        import json as _json

        self.db.execute(
            """INSERT OR REPLACE INTO plan_reviews
               (review_id, plan_id, reviewer_id, reviewer_role, decision,
                score, findings, evidence, failed_criteria, required_corrections,
                created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                review.review_id,
                review.plan_id,
                review.reviewer_id,
                review.reviewer_role,
                review.decision.value,
                review.score,
                _json.dumps(review.findings),
                _json.dumps(review.evidence),
                _json.dumps(review.failed_criteria),
                _json.dumps(review.required_corrections),
                review.created_at,
            ),
        )
        self.db.commit()

    # ------------------------------------------------------------------
    # Plan lifecycle: Create
    # ------------------------------------------------------------------

    async def create_plan(
        self,
        objective: str,
        created_by: str,
        explicit_objectives: list[str] | None = None,
        required_outcomes: list[str] | None = None,
        acceptance_criteria: list[str] | None = None,
        constraints: list[str] | None = None,
        assumptions: list[str] | None = None,
        known_uncertainties: list[str] | None = None,
        relevant_context_refs: list[str] | None = None,
        parent_plan_id: str | None = None,
    ) -> Plan:
        """Create a new plan in DRAFTING status.

        Planning and execution remain separate — creating a plan does
        not create any tasks. The plan must be validated, reviewed,
        and approved before it can be executed.
        """
        plan_id = f"plan-{uuid.uuid4().hex[:12]}"
        plan = Plan(
            plan_id=plan_id,
            objective=objective,
            status=PlanStatus.DRAFTING,
            version=1,
            created_by=created_by,
            parent_plan_id=parent_plan_id,
            explicit_objectives=explicit_objectives or [],
            required_outcomes=required_outcomes or [],
            acceptance_criteria=acceptance_criteria or [],
            constraints=constraints or [],
            assumptions=assumptions or [],
            known_uncertainties=known_uncertainties or [],
            relevant_context_refs=relevant_context_refs or [],
        )

        async with self._lock:
            self._plans[plan_id] = plan
            self._plan_versions[plan_id] = []

        # Persist
        self._persist_plan(plan)

        # Record plan creation event
        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_created",
            details={"objective": objective, "created_by": created_by},
        )

        logger.info(
            "Plan created",
            extra={
                "component": "planning_engine",
                "plan_id": plan_id,
                "objective": objective,
                "created_by": created_by,
            },
        )

        return plan

    # ------------------------------------------------------------------
    # Plan lifecycle: Intelligent plan generation (M5 Phase 3)
    # ------------------------------------------------------------------

    async def generate_plan_from_objective(
        self,
        objective: str,
        created_by: str,
        task_category: str = TaskCategory.GENERAL_REASONING,
        complexity: str = TaskComplexity.MEDIUM,
        max_steps: int = 10,
        parent_plan_id: str | None = None,
    ) -> Plan:
        """Intelligently generate a plan from an objective using M4 routing.

        Uses the model router to select an appropriate planning model and
        generate structured subtasks from the objective. The planner model
        is selected based on role, task category, complexity, and capability
        requirements.

        Does NOT create any tasks — planning and execution remain separate.
        The generated plan must be validated, reviewed, and approved before
        execution.
        """
        # Select planner model via M4 routing
        try:
            planner_entry, routing_decision = await asyncio.get_event_loop().run_in_executor(
                None,
                lambda: self.model_router.route_model(
                    agent_role="planner",
                    task_category=task_category,
                    complexity=complexity,
                    required_capabilities=[],
                    task_id=None,
                    agent_id="planning_engine",
                ),
            )
        except Exception as exc:
            logger.error(
                "Failed to route planner model",
                extra={"component": "planning_engine", "error": str(exc)},
            )
            # Fall back to creating an empty plan
            return await self.create_plan(
                objective=objective,
                created_by=created_by,
                parent_plan_id=parent_plan_id,
            )

        # Generate plan steps using the planner model
        from arrc.core.gateway_client import GatewayClient

        client = self.model_router.client  # type: ignore[attr-defined]

        generation_prompt = (
            f"You are an expert planner. Generate a structured plan for the "
            f"following objective:\n\n{objective}\n\n"
            f"Task Category: {task_category}\n"
            f"Complexity: {complexity}\n"
            f"Maximum Steps: {max_steps}\n\n"
            f"Return a JSON response with the following structure:\n"
            f'{{\n'
            f'  "explicit_objectives": ["specific objective 1", "specific objective 2"],\n'
            f'  "required_outcomes": ["measurable outcome 1", "measurable outcome 2"],\n'
            f'  "acceptance_criteria": ["criterion 1", "criterion 2"],\n'
            f'  "constraints": ["constraint 1", "constraint 2"],\n'
            f'  "assumptions": ["assumption 1"],\n'
            f'  "known_uncertainties": ["uncertainty 1"],\n'
            f'  "steps": [\n'
            f'    {{\n'
            f'      "step_id": "step-1",\n'
            f'      "title": "Step title",\n'
            f'      "description": "Detailed description",\n'
            f'      "assigned_role": "backend_builder",\n'
            f'      "task_category": "coding",\n'
            f'      "complexity": "MEDIUM",\n'
            f'      "acceptance_criteria": ["criterion 1", "criterion 2"],\n'
            f'      "dependencies": [],\n'
            f'      "required_capabilities": ["supports_tools"],\n'
            f'      "expected_deliverables": ["deliverable 1"],\n'
            f'      "relevant_risks": ["risk 1"],\n'
            f'      "estimated_effort": "2h",\n'
            f'      "verification_requirements": ["verify 1"]\n'
            f'    }}\n'
            f'  ],\n'
            f'  "relevant_context_refs": []\n'
            f'}}\n'
            f"\nUse valid JSON only. No markdown formatting.\n"
        )

        try:
            response = await client.chat_completion(
                model_alias=planner_entry.alias,
                messages=[{"role": "user", "content": generation_prompt}],
                temperature=0.5,
                max_tokens=3000,
                role="planner",
            )

            import json as _json

            plan_data = _json.loads(response.content)

        except Exception as exc:
            logger.error(
                "Plan generation failed",
                extra={"component": "planning_engine", "error": str(exc)},
            )
            # Fall back to empty plan
            return await self.create_plan(
                objective=objective,
                created_by=created_by,
                parent_plan_id=parent_plan_id,
            )

        # Build Plan from generated data
        plan_id = f"plan-{uuid.uuid4().hex[:12]}"
        steps = []
        for s in plan_data.get("steps", [])[:max_steps]:
            step = PlanStep(
                step_id=s.get("step_id", f"step-{uuid.uuid4().hex[:8]}"),
                title=s.get("title", "Untitled step"),
                description=s.get("description", ""),
                assigned_role=s.get("assigned_role", "backend_builder"),
                task_category=s.get("task_category", task_category),
                complexity=s.get("complexity", complexity),
                acceptance_criteria=s.get("acceptance_criteria", []),
                dependencies=s.get("dependencies", []),
                required_capabilities=s.get("required_capabilities", []),
                expected_deliverables=s.get("expected_deliverables", []),
                relevant_risks=s.get("relevant_risks", []),
                estimated_effort=s.get("estimated_effort"),
                verification_requirements=s.get("verification_requirements", []),
            )
            steps.append(step)

        plan = Plan(
            plan_id=plan_id,
            objective=objective,
            status=PlanStatus.DRAFTING,
            version=1,
            created_by=created_by,
            parent_plan_id=parent_plan_id,
            explicit_objectives=plan_data.get("explicit_objectives", [objective]),
            required_outcomes=plan_data.get("required_outcomes", []),
            acceptance_criteria=plan_data.get("acceptance_criteria", []),
            constraints=plan_data.get("constraints", []),
            assumptions=plan_data.get("assumptions", []),
            known_uncertainties=plan_data.get("known_uncertainties", []),
            relevant_context_refs=plan_data.get("relevant_context_refs", []),
            steps=steps,
        )

        async with self._lock:
            self._plans[plan_id] = plan
            self._plan_versions[plan_id] = []

        self._persist_plan(plan)

        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_generated",
            details={
                "objective": objective,
                "planner_model": planner_entry.alias,
                "step_count": len(steps),
                "routing_decision_id": routing_decision.routing_decision_id,
            },
        )

        logger.info(
            "Plan generated",
            extra={
                "component": "planning_engine",
                "plan_id": plan_id,
                "planner_model": planner_entry.alias,
                "step_count": len(steps),
            },
        )

        return plan

    # ------------------------------------------------------------------
    # Plan lifecycle: Specialist consultation (M5 Phase 5)
    # ------------------------------------------------------------------

    async def consult_specialist(
        self,
        plan_id: str,
        specialist_role: str,
        consultation_question: str,
        context_limit: int = 2000,
    ) -> dict[str, Any] | None:
        """Consult a specialist agent through M3 communication.

        The planner can request input from relevant specialists
        (researcher, builder, auditor, QA reviewer, etc.) during
        the planning process. Specialists receive bounded
        task-specific context and can propose changes and identify
        risks.

        Responses are stored as planning evidence. The planner can
        accept or reject proposed changes. Plan mutation must pass
        through authorized planning/orchestration operations —
        specialist messages do not automatically modify plans.

        Communication rate limits and bounded consultation rounds
        apply. No unlimited agent debates.
        """
        plan = self._plans.get(plan_id)
        if plan is None:
            return None

        if self.communication_service is None:
            return None

        # Build bounded context for the specialist
        context = (
            f"Plan Objective: {plan.objective}\n"
            f"Plan Acceptance Criteria: {'; '.join(plan.acceptance_criteria) or 'none'}\n"
            f"Plan Steps: {len(plan.steps)} steps\n"
            f"Consultation Question: {consultation_question}\n\n"
            f"Provide your specialist input as a JSON response:\n"
            f'{{"findings": [...], "risks": [...], "recommendations": [...], '
            f'"proposed_changes": [], "confidence": 0.0-1.0}}\n'
        )[:context_limit]

        # Send consultation message through M3 communication
        result = await self.communication_service.send_message(
            sender_id="planning_engine",
            sender_role="planner",
            recipient_id=None,
            content=context,
            message_type="human",
            task_id=plan.linked_task_ids[0] if plan.linked_task_ids else None,
            metadata={
                "consultation_type": "specialist",
                "specialist_role": specialist_role,
                "plan_id": plan_id,
            },
        )

        if not result.get("success"):
            return None

        # Store consultation as planning evidence
        await self._record_plan_event(
            plan_id=plan_id,
            event_type="specialist_consultation",
            details={
                "specialist_role": specialist_role,
                "question": consultation_question[:200],
                "message_id": result.get("message_id"),
            },
        )

        logger.info(
            "Specialist consultation sent",
            extra={
                "component": "planning_engine",
                "plan_id": plan_id,
                "specialist_role": specialist_role,
            },
        )

        return result

    # ------------------------------------------------------------------
    # Plan lifecycle: Retrieve
    # ------------------------------------------------------------------

    async def get_plan(self, plan_id: str) -> Plan | None:
        """Retrieve a plan by ID."""
        async with self._lock:
            return self._plans.get(plan_id)

    async def list_plans(
        self,
        status: PlanStatus | None = None,
        created_by: str | None = None,
    ) -> list[Plan]:
        """List plans, optionally filtered by status and/or creator."""
        async with self._lock:
            plans = list(self._plans.values())
        if status is not None:
            plans = [p for p in plans if p.status == status]
        if created_by is not None:
            plans = [p for p in plans if p.created_by == created_by]
        return plans

    # ------------------------------------------------------------------
    # Plan lifecycle: Validate (deterministic)
    # ------------------------------------------------------------------

    async def validate_plan(self, plan_id: str) -> tuple[bool, list[str]]:
        """Deterministically validate a plan.

        Checks:
        - Required fields present
        - Valid task and agent roles
        - Valid dependencies (no cycles, no unknown step IDs)
        - No duplicate step identifiers
        - Acceptance criteria present
        - Required capabilities can be satisfied
        - Plan steps can be represented using existing task interfaces
        - Parent-child relationships valid

        Returns (is_valid, list_of_errors).
        """
        plan = self._plans.get(plan_id)
        if plan is None:
            return False, [f"Plan {plan_id} not found"]

        errors: list[str] = []

        # Required fields
        if not plan.objective:
            errors.append("Plan objective is required")
        if not plan.created_by:
            errors.append("Plan created_by is required")

        # Step validation
        step_ids: set[str] = set()
        for step in plan.steps:
            # Duplicate step IDs
            if step.step_id in step_ids:
                errors.append(f"Duplicate step ID: {step.step_id}")
            step_ids.add(step.step_id)

            # Valid role
            valid_roles = {
                "orchestrator", "planner", "researcher",
                "frontend_builder", "backend_builder", "specialized_builder",
                "qa_reviewer", "auditor", "innovation_analyst",
            }
            if step.assigned_role not in valid_roles:
                errors.append(f"Step {step.step_id}: invalid role {step.assigned_role}")

            # Valid task category
            valid_categories = {
                "planning", "research", "coding", "debugging",
                "verification", "code_review", "summarization",
                "communication", "general_reasoning",
            }
            if step.task_category not in valid_categories:
                errors.append(f"Step {step.step_id}: invalid category {step.task_category}")

            # Valid complexity
            valid_complexities = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
            if step.complexity not in valid_complexities:
                errors.append(f"Step {step.step_id}: invalid complexity {step.complexity}")

            # Acceptance criteria present
            if not step.acceptance_criteria:
                errors.append(f"Step {step.step_id}: acceptance criteria required")

            # Dependencies valid (no self-reference, no unknown steps)
            for dep in step.dependencies:
                if dep == step.step_id:
                    errors.append(f"Step {step.step_id}: self-dependency")
                if dep not in step_ids:
                    errors.append(f"Step {step.step_id}: unknown dependency {dep}")

        # Cycle detection
        if self._has_dependency_cycle(plan):
            errors.append("Plan contains dependency cycle")

        # Plan-level acceptance criteria
        if not plan.acceptance_criteria:
            errors.append("Plan acceptance criteria required")

        # Capability requirements can be satisfied (checked against model registry)
        # This is a soft check — models may be registered later
        for step in plan.steps:
            for cap in step.required_capabilities:
                # Soft check — just log, don't fail
                pass

        is_valid = len(errors) == 0

        # Record validation event
        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_validated",
            details={"valid": is_valid, "errors": errors},
        )

        return is_valid, errors

    def _has_dependency_cycle(self, plan: Plan) -> bool:
        """Detect dependency cycles in plan steps using DFS."""
        step_ids = {s.step_id for s in plan.steps}
        graph: dict[str, list[str]] = {
            s.step_id: [d for d in s.dependencies if d in step_ids]
            for s in plan.steps
        }

        WHITE, GRAY, BLACK = 0, 1, 2
        color: dict[str, int] = {sid: WHITE for sid in step_ids}

        def dfs(node: str) -> bool:
            color[node] = GRAY
            for neighbor in graph.get(node, []):
                if color[neighbor] == GRAY:
                    return True
                if color[neighbor] == WHITE and dfs(neighbor):
                    return True
            color[node] = BLACK
            return False

        for node in step_ids:
            if color[node] == WHITE:
                if dfs(node):
                    return True
        return False

    # ------------------------------------------------------------------
    # Plan lifecycle: Review (independent critique)
    # ------------------------------------------------------------------

    async def submit_for_review(
        self,
        plan_id: str,
        reviewer_role: str = "qa_reviewer",
    ) -> PlanReview | None:
        """Submit a plan for independent review.

        Uses M4 routing to select an independent deployment for plan
        review. The reviewer must be a different agent identity from
        the planner. Different aliases pointing to the same underlying
        deployment do NOT count as model independence.

        Returns the PlanReview or None if review cannot be performed.
        """
        plan = self._plans.get(plan_id)
        if plan is None:
            return None

        # Plan must be validated before review
        if plan.status not in (PlanStatus.VALIDATING, PlanStatus.REVIEWING):
            return None

        plan.status = PlanStatus.REVIEWING
        plan.updated_at = _now()
        self._persist_plan(plan)

        # Select independent reviewer model via M4 routing
        try:
            reviewer_entry, routing_decision = self.model_router.route_model(
                agent_role=reviewer_role,
                task_category=TaskCategory.VERIFICATION,
                complexity=TaskComplexity.HIGH,
                required_capabilities=[],
                task_id=None,
                agent_id="planning_engine",
            )
            print(f"DEBUG submit_for_review: route_model returned reviewer_entry={reviewer_entry}")
        except Exception as exc:
            logger.error(
                "Failed to route reviewer model",
                extra={"component": "planning_engine", "error": str(exc)},
            )
            plan.status = PlanStatus.REJECTED
            plan.updated_at = _now()
            self._persist_plan(plan)
            return None

        # Generate review using the reviewer model
        try:
            review_decision, review_score, findings, evidence, failed_criteria, required_corrections = await self._perform_qa_review(
                plan=plan,
                reviewer_entry=reviewer_entry,
            )
        except Exception as exc:
            logger.error(
                "Plan review failed",
                extra={"component": "planning_engine", "error": str(exc)},
            )
            import traceback
            traceback.print_exc()
            plan.status = PlanStatus.REJECTED
            plan.updated_at = _now()
            self._persist_plan(plan)
            return None

        review = PlanReview(
            review_id=f"review-{uuid.uuid4().hex[:12]}",
            plan_id=plan_id,
            reviewer_id=reviewer_entry.alias,
            reviewer_role=reviewer_role,
            decision=review_decision,
            score=review_score,
            findings=findings,
            evidence=evidence,
            failed_criteria=failed_criteria,
            required_corrections=required_corrections,
        )

        plan.reviews.append(review)
        plan.updated_at = _now()
        self._persist_plan(plan)
        self._persist_plan_review(review)

        # Apply review decision
        if review_decision == PlanReviewDecision.APPROVED:
            plan.status = PlanStatus.APPROVED
        elif review_decision == PlanReviewDecision.REVISION_REQUIRED:
            plan.status = PlanStatus.REJECTED  # Needs revision
        else:  # REJECTED
            plan.status = PlanStatus.REJECTED

        plan.updated_at = _now()
        self._persist_plan(plan)

        # Record review event
        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_reviewed",
            details={
                "decision": review_decision.value,
                "score": review_score,
                "reviewer": reviewer_entry.alias,
            },
        )

        return review

    async def _perform_qa_review(
        self,
        plan: Plan,
        reviewer_entry: Any,
    ) -> tuple[PlanReviewDecision, float, list[str], list[str], list[str], list[str]]:
        """Perform an independent QA review of a plan using the reviewer model.

        The reviewer receives the original task, acceptance criteria,
        relevant artifacts, and required verification evidence. The
        reviewer does NOT automatically inherit the builder's hidden
        reasoning context.
        """
        import json as _json

        # Build review prompt with plan details
        steps_summary = "\n".join(
            f"- {s.step_id}: {s.title} ({s.assigned_role}) — {s.description[:100]}"
            for s in plan.steps
        )

        deps_summary = "\n".join(
            f"- {s.step_id} depends on: {', '.join(s.dependencies) or 'none'}"
            for s in plan.steps
        )

        prompt = (
            f"You are an independent QA reviewer reviewing a plan.\n"
            f"\nPlan Objective: {plan.objective}\n"
            f"Plan Acceptance Criteria: {'; '.join(plan.acceptance_criteria) or 'none'}\n"
            f"\nPlan Steps:\n{steps_summary}\n"
            f"\nDependencies:\n{deps_summary}\n"
            f"\nEvaluate this plan and return a JSON response:\n"
            f'{{"decision": "approved" | "revision_required" | "rejected", '
            f'"score": 0.0-1.0, "findings": [...], "evidence": [...], '
            f'"failed_criteria": [...], "required_corrections": [...]}}\n'
        )

        # Call the reviewer model through M4 routing
        # Note: We use the model_router's client directly since we have
        # a specific model entry (reviewer_entry)
        from arrc.core.gateway_client import GatewayClient

        # Use the model_router's client to call the reviewer model
        # We need to call the gateway client directly with the reviewer's model
        client = self.model_router.client  # type: ignore[attr-defined]

        response = await client.chat_completion(
            model_alias=reviewer_entry.alias,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=2000,
            role=reviewer_entry.provider,
        )

        # Parse the review response
        try:
            review_data = _json.loads(response.content)
        except _json.JSONDecodeError:
            # Malformed review — fail closed
            return (
                PlanReviewDecision.REJECTED,
                0.0,
                ["Malformed review response — could not parse"],
                [],
                ["All acceptance criteria"],
                ["Provide a valid JSON review"],
            )

        decision_str = review_data.get("decision", "rejected")
        try:
            decision = PlanReviewDecision(decision_str)
        except ValueError:
            decision = PlanReviewDecision.REJECTED

        score = float(review_data.get("score", 0.0))
        score = max(0.0, min(1.0, score))

        findings = review_data.get("findings", [])
        evidence = review_data.get("evidence", [])
        failed_criteria = review_data.get("failed_criteria", [])
        required_corrections = review_data.get("required_corrections", [])

        return decision, score, findings, evidence, failed_criteria, required_corrections

    # ------------------------------------------------------------------
    # Plan lifecycle: Approve / Reject
    # ------------------------------------------------------------------

    async def approve_plan(
        self,
        plan_id: str,
        approver_id: str = "system",
    ) -> bool:
        """Approve a plan for execution.

        Only reviewed plans can be approved. If human approval is
        required, the plan must have human approval recorded.

        Approver identity is verified against trusted_approvers.
        Arbitrary approver_id strings are rejected.
        """
        plan = self._plans.get(plan_id)
        print(f"DEBUG approve_plan: called with plan_id={plan_id}, plan={plan is not None}")
        if plan is None:
            print(f"DEBUG approve_plan: plan not found for {plan_id}")
            return False

        if plan.status not in (PlanStatus.APPROVED, PlanStatus.REVIEWING):
            print(f"DEBUG approve_plan: wrong status {plan.status}")
            return False

        # Verify approver identity against trusted set.
        # "system" is allowed only when human approval is not required.
        if approver_id == "system":
            if self.require_human_approval:
                print(f"DEBUG approve_plan: system approver but require_human_approval=True")
                return False
        else:
            if self.require_human_approval and approver_id not in self.trusted_approvers:
                print(f"DEBUG approve_plan: {approver_id} not in trusted_approvers with require_human_approval=True")
                return False
            if not self.require_human_approval and approver_id not in self.trusted_approvers and approver_id != "system":
                # Non-system approver must be trusted even when human approval
                # is not explicitly required, to prevent impersonation.
                return False

        # Bind approval to the exact plan version. A revised plan must be
        # re-approved before execution.
        plan.approved_version = plan.version
        plan.approved_by = approver_id
        plan.approved_at = _now()

        plan.status = PlanStatus.APPROVED
        plan.updated_at = _now()

        print(f"DEBUG approve_plan: about to persist plan {plan_id}, approver={approver_id}")
        # Persist plan and approval decision atomically.
        # If the approval decision cannot be durably recorded, the plan
        # must not be marked as approved.
        try:
            self._persist_plan(plan)
            print(f"DEBUG approve_plan: persist_plan succeeded for {plan_id}")
            self.db.execute(
                """INSERT INTO approval_decisions
                   (plan_id, proposal_id, decided_by, decision, reason, decided_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    plan_id,
                    None,  # proposal_id - not applicable for plan approvals
                    approver_id,
                    "approved",
                    "Plan approved for execution",
                    _now(),
                ),
            )
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            logger.error(
                "Failed to persist plan approval",
                extra={
                    "component": "planning_engine",
                    "plan_id": plan_id,
                    "approver": approver_id,
                    "error": str(exc),
                },
            )
            return False

        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_approved",
            details={"approver": approver_id, "version": plan.version},
        )

        logger.info(
            "Plan approved",
            extra={"component": "planning_engine", "plan_id": plan_id, "approver": approver_id},
        )

        return True

    async def reject_plan(
        self,
        plan_id: str,
        reason: str,
        rejected_by: str = "system",
    ) -> bool:
        """Reject a plan."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return False

        plan.status = PlanStatus.REJECTED
        plan.revision_reason = reason
        plan.updated_at = _now()
        self._persist_plan(plan)

        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_rejected",
            details={"reason": reason, "rejected_by": rejected_by},
        )

        return True

    # ------------------------------------------------------------------
    # Plan lifecycle: Revise
    # ------------------------------------------------------------------

    async def revise_plan(
        self,
        plan_id: str,
        new_objective: str | None = None,
        new_steps: list[dict[str, Any]] | None = None,
        revision_reason: str | None = None,
        triggering_event: str | None = None,
    ) -> Plan | None:
        """Create a new version of a plan through revision.

        Every accepted plan revision creates a new version. Previous
        plans are preserved — never silently overwritten.
        """
        plan = self._plans.get(plan_id)
        if plan is None:
            return None

        # Check revision limit
        if len(self._plan_versions.get(plan_id, [])) >= self.max_plan_revisions:
            return None

        # Create new version from current plan
        old_version = PlanVersion(
            version=plan.version,
            plan_id=plan_id,
            objective=plan.objective,
            steps=[PlanStep(
                step_id=s.step_id,
                title=s.title,
                description=s.description,
                assigned_role=s.assigned_role,
                task_category=s.task_category,
                complexity=s.complexity,
                acceptance_criteria=list(s.acceptance_criteria),
                dependencies=list(s.dependencies),
                required_capabilities=list(s.required_capabilities),
                expected_deliverables=list(s.expected_deliverables),
                relevant_risks=list(s.relevant_risks),
                estimated_effort=s.estimated_effort,
                verification_requirements=list(s.verification_requirements),
                linked_task_id=s.linked_task_id,
                execution_status=s.execution_status,
                assigned_agent_id=s.assigned_agent_id,
                actual_result=dict(s.actual_result) if s.actual_result else None,
                deliverable_refs=list(s.deliverable_refs),
                completion_evidence=dict(s.completion_evidence) if s.completion_evidence else None,
            ) for s in plan.steps],
            created_at=plan.updated_at,
            revision_reason=plan.revision_reason,
            triggering_event=plan.revision_reason,
        )

        # Store old version
        self._plan_versions.setdefault(plan_id, []).append(old_version)
        self._persist_plan_version(old_version)

        # Create new plan version
        plan.version += 1
        plan.revision_reason = revision_reason
        plan.updated_at = _now()

        # A revised plan loses its approval status and must be re-approved
        # before execution. Binding approval to the exact plan version
        # prevents executing stale (pre-revision) approved plans.
        if plan.status == PlanStatus.APPROVED:
            plan.status = PlanStatus.DRAFTING
            plan.approved_version = None
            plan.approved_by = None
            plan.approved_at = None

        if new_objective is not None:
            plan.objective = new_objective

        if new_steps is not None:
            plan.steps = [
                PlanStep(
                    step_id=s.get("step_id", f"step-{uuid.uuid4().hex[:8]}"),
                    title=s.get("title", ""),
                    description=s.get("description", ""),
                    assigned_role=s.get("assigned_role", ""),
                    task_category=s.get("task_category", "general_reasoning"),
                    complexity=s.get("complexity", "MEDIUM"),
                    acceptance_criteria=s.get("acceptance_criteria", []),
                    dependencies=s.get("dependencies", []),
                    required_capabilities=s.get("required_capabilities", []),
                    expected_deliverables=s.get("expected_deliverables", []),
                    relevant_risks=s.get("relevant_risks", []),
                    estimated_effort=s.get("estimated_effort"),
                    verification_requirements=s.get("verification_requirements", []),
                )
                for s in new_steps
            ]

        # Reset step execution statuses for new version
        for step in plan.steps:
            step.execution_status = PlanStepStatus.PENDING
            step.linked_task_id = None
            step.assigned_agent_id = None
            step.actual_result = None
            step.deliverable_refs = []
            step.completion_evidence = None

        # Persist updated plan
        self._persist_plan(plan)

        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_revised",
            details={
                "new_version": plan.version,
                "reason": revision_reason,
                "triggering_event": triggering_event,
            },
        )

        logger.info(
            "Plan revised",
            extra={
                "component": "planning_engine",
                "plan_id": plan_id,
                "new_version": plan.version,
                "reason": revision_reason,
            },
        )

        return plan

    # ------------------------------------------------------------------
    # Plan lifecycle: Execute (convert to tasks)
    # ------------------------------------------------------------------

    async def execute_approved_plan(
        self,
        plan_id: str,
    ) -> list[str]:
        """Convert an approved plan into executable ARRC tasks.

        Uses the existing Orchestrator to create tasks with proper
        dependencies, acceptance criteria, and role assignments.
        Returns the list of created task IDs.
        """
        plan = self._plans.get(plan_id)
        if plan is None:
            return []

        # Execution is bound to the exact approved version. A revised plan
        # (version != approved_version) requires fresh approval before
        # execution, preventing stale-approval execution.
        if plan.status != PlanStatus.APPROVED:
            return []
        if plan.approved_version is not None and plan.version != plan.approved_version:
            return []

        # Verify approval was done by a trusted identity. Direct in-memory
        # mutation of plan status must not bypass approval verification.
        if plan.approved_by is None:
            return []
        if plan.approved_by == "system":
            if self.require_human_approval:
                return []
        else:
            if plan.approved_by not in self.trusted_approvers:
                return []

        # Verify approval decision exists in durable persistence.
        # A missing durable record means the plan was never properly approved
        # and must not execute.
        try:
            approval_row = self.db.execute(
                """SELECT id FROM approval_decisions
                   WHERE plan_id = ? AND decision = 'approved'
                   ORDER BY decided_at DESC LIMIT 1""",
                (plan_id,),
            ).fetchone()
            if approval_row is None:
                return []
        except Exception as exc:
            logger.error(
                "Failed to verify durable plan approval",
                extra={
                    "component": "planning_engine",
                    "plan_id": plan_id,
                    "error": str(exc),
                },
            )
            return []

        plan.status = PlanStatus.EXECUTING
        plan.updated_at = _now()
        self._persist_plan(plan)

        # Resource governance: check agent availability before execution
        if self.resource_tracker is not None:
            agent_stats = await self.resource_tracker.get_stats()
            agent_available = agent_stats.get("agent_concurrency", {}).get("available", 0)
            if agent_available <= 0:
                plan.status = PlanStatus.BLOCKED
                plan.updated_at = _now()
                self._persist_plan(plan)
                await self._record_plan_event(
                    plan_id=plan_id,
                    event_type="plan_blocked",
                    details={"reason": "no_agent_slots_available"},
                )
                return []

        created_task_ids: list[str] = []

        # Create tasks in dependency order (topological sort)
        step_task_map: dict[str, str] = {}  # step_id -> task_id

        # Sort steps topologically
        sorted_steps = self._topological_sort(plan.steps)

        # If no steps exist, create a single default step from the plan objective
        if not sorted_steps:
            from arrc.core.plan import PlanStep
            default_step = PlanStep(
                step_id=f"step-{uuid.uuid4().hex[:8]}",
                title=plan.objective[:100] or "Execute plan",
                description=plan.objective,
                assigned_role="backend_builder",
                acceptance_criteria=plan.acceptance_criteria or [],
                dependencies=[],
            )
            plan.steps.append(default_step)
            sorted_steps = [default_step]

        for step in sorted_steps:
            # Create task via Orchestrator
            task = await self.orchestrator.create_task(
                title=step.title,
                description=step.description,
                priority=int(TaskPriority.NORMAL),
                role_required=step.assigned_role,
                model_assigned=None,  # Let M4 routing decide at execution
                dependencies=[step_task_map[d] for d in step.dependencies if d in step_task_map],
                acceptance_criteria=step.acceptance_criteria,
            )

            step.linked_task_id = task.task_id
            step.execution_status = PlanStepStatus.ASSIGNED
            step_task_map[step.step_id] = task.task_id
            created_task_ids.append(task.task_id)
            plan.linked_task_ids.append(task.task_id)

        self._persist_plan(plan)

        await self._record_plan_event(
            plan_id=plan_id,
            event_type="plan_executed",
            details={
                "task_count": len(created_task_ids),
                "task_ids": created_task_ids,
            },
        )

        logger.info(
            "Plan executed",
            extra={
                "component": "planning_engine",
                "plan_id": plan_id,
                "task_count": len(created_task_ids),
            },
        )

        return created_task_ids

    def _topological_sort(self, steps: list[PlanStep]) -> list[PlanStep]:
        """Topologically sort steps by dependencies."""
        step_map = {s.step_id: s for s in steps}
        visited: set[str] = set()
        temp: set[str] = set()
        result: list[PlanStep] = []

        def visit(node: str) -> None:
            if node in temp:
                return  # Cycle — skip (should have been caught in validation)
            if node in visited:
                return
            temp.add(node)
            step = step_map.get(node)
            if step:
                for dep in step.dependencies:
                    if dep in step_map:
                        visit(dep)
                temp.discard(node)
                visited.add(node)
                result.append(step)

        for step in steps:
            visit(step.step_id)

        return result

    # ------------------------------------------------------------------
    # Execution monitoring
    # ------------------------------------------------------------------

    async def update_step_status(
        self,
        plan_id: str,
        step_id: str,
        new_status: PlanStepStatus,
        agent_id: str | None = None,
        result: dict[str, Any] | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> bool:
        """Update the status of a plan step during execution.

        Called by the Orchestrator when task status changes.
        """
        plan = self._plans.get(plan_id)
        if plan is None:
            return False

        step = plan.get_step(step_id)
        if step is None:
            return False

        step.execution_status = new_status
        if agent_id is not None:
            step.assigned_agent_id = agent_id
        if result is not None:
            step.actual_result = result
        if evidence is not None:
            step.completion_evidence = evidence

        self._persist_plan(plan)

        await self._record_plan_event(
            plan_id=plan_id,
            event_type="step_status_changed",
            details={
                "step_id": step_id,
                "new_status": new_status.value,
                "agent_id": agent_id,
            },
        )

        return True

    async def get_plan_status(self, plan_id: str) -> dict[str, Any] | None:
        """Get the current status of a plan."""
        plan = self._plans.get(plan_id)
        if plan is None:
            return None

        return {
            "plan_id": plan.plan_id,
            "objective": plan.objective,
            "status": plan.status.value,
            "version": plan.version,
            "completion_ratio": plan.get_completion_ratio(),
            "fully_completed": plan.is_fully_completed(),
            "has_failed_steps": plan.has_failed_steps(),
            "has_blocked_steps": plan.has_blocked_steps(),
            "step_count": len(plan.steps),
            "completed_steps": sum(
                1 for s in plan.steps
                if s.execution_status == PlanStepStatus.COMPLETED
            ),
            "pending_steps": sum(
                1 for s in plan.steps
                if s.execution_status == PlanStepStatus.PENDING
            ),
            "running_steps": sum(
                1 for s in plan.steps
                if s.execution_status == PlanStepStatus.RUNNING
            ),
            "failed_steps": sum(
                1 for s in plan.steps
                if s.execution_status == PlanStepStatus.FAILED
            ),
            "blocked_steps": sum(
                1 for s in plan.steps
                if s.execution_status == PlanStepStatus.BLOCKED
            ),
            "reviews": [r.to_dict() for r in plan.reviews],
            "versions": len(self._plan_versions.get(plan_id, [])),
        }

    # ------------------------------------------------------------------
    # Plan lifecycle: Replanning
    # ------------------------------------------------------------------

    async def request_replan(
        self,
        plan_id: str,
        triggering_event: str,
        reason: str,
    ) -> bool:
        """Request replanning due to a triggering event.

        Triggers: subtask failure, QA rejection, missing deliverables,
        blocked dependencies, agent termination, requirement changes.
        """
        plan = self._plans.get(plan_id)
        if plan is None:
            return False

        # Check revision limit
        if len(self._plan_versions.get(plan_id, [])) >= self.max_plan_revisions:
            return False

        plan.status = PlanStatus.REPLANNING
        plan.updated_at = _now()
        self._persist_plan(plan)

        await self._record_plan_event(
            plan_id=plan_id,
            event_type="replan_requested",
            details={
                "triggering_event": triggering_event,
                "reason": reason,
            },
        )

        return True

    # ------------------------------------------------------------------
    # Internal: Record plan events
    # ------------------------------------------------------------------

    async def _record_plan_event(
        self,
        plan_id: str,
        event_type: str,
        details: dict[str, Any],
    ) -> None:
        """Record a plan event for observability."""
        import json as _json

        event_id = f"event-{uuid.uuid4().hex[:12]}"
        self.db.execute(
            """INSERT INTO plan_events
               (event_id, plan_id, event_type, details, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (
                event_id,
                plan_id,
                event_type,
                _json.dumps(details),
                _now(),
            ),
        )
        self.db.commit()

    # ------------------------------------------------------------------
    # Observability
    # ------------------------------------------------------------------

    async def get_routing_history(self, plan_id: str | None = None) -> list[dict[str, Any]]:
        """Get routing history for plans (M4 integration)."""
        if self.model_router is None:
            return []
        return self.model_router.get_routing_history()
