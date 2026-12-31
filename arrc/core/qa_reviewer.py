"""Independent QA Reviewer for ARRC Core.

QA is independent from implementation:
- Uses a different model and independent agent context
- Builder cannot approve its own work
- Examines functional correctness, code quality, security, reliability,
  performance, integration, and regression risk
- Produces structured output: decision, findings, evidence, failed_criteria,
  required_corrections (not keyword-based detection)
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from arrc.core.observability import EventRecorder, qa_event


class QADecision(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"
    REVISION_REQUIRED = "revision_required"


class QAStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_REVISION = "needs_revision"


@dataclass
class QAResult:
    """Result of a QA review with structured output."""

    review_id: str
    task_id: str
    reviewer_agent_id: str
    builder_agent_id: str
    decision: QADecision
    status: QAStatus
    score: float  # 0.0 to 1.0
    findings: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    failed_criteria: list[str] = field(default_factory=list)
    required_corrections: list[str] = field(default_factory=list)
    reviewed_at: str = field(default_factory=lambda: _now())
    correlation_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "review_id": self.review_id,
            "task_id": self.task_id,
            "reviewer_agent_id": self.reviewer_agent_id,
            "builder_agent_id": self.builder_agent_id,
            "decision": self.decision.value,
            "status": self.status.value,
            "score": self.score,
            "findings": self.findings,
            "evidence": self.evidence,
            "failed_criteria": self.failed_criteria,
            "required_corrections": self.required_corrections,
            "reviewed_at": self.reviewed_at,
            "correlation_id": self.correlation_id,
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


from arrc.core.observability import EventRecorder, qa_event


class QAReviewer:
    """Independent QA review of agent work with structured output."""

    def __init__(
        self,
        model_router,
        agent_registry,
        db,
        min_approval_score: float = 0.8,
    ) -> None:
        self.model_router = model_router
        self.agent_registry = agent_registry
        self.db = db
        self.min_approval_score = min_approval_score
        self._reviews: dict[str, QAResult] = {}
        self._review_counter = 0
        # M9.2: observability event recorder.
        self._event_recorder: EventRecorder | None = (
            EventRecorder(db) if db is not None else None
        )

    def _next_review_id(self) -> str:
        self._review_counter += 1
        return f"review-{self._review_counter:06d}"

    async def review_task(
        self,
        task_id: str,
        builder_agent_id: str,
        task_result: dict[str, Any],
        acceptance_criteria: list[str] | None = None,
        correlation_id: str | None = None,
    ) -> QAResult:
        """Review a completed task independently.

        The QA reviewer must be a different agent from the builder
        and use a different model where possible.

        Returns structured QA result with decision, findings, evidence,
        failed_criteria, and required_corrections.
        """
        # M9.2: QA started observability event.
        if self._event_recorder is not None:
            self._event_recorder.record(
                qa_event(
                    "qa.started",
                    task_id=task_id,
                    agent_id=builder_agent_id,
                    correlation_id=correlation_id,
                    metadata={"min_approval_score": self.min_approval_score},
                )
            )

        # Find a QA reviewer agent that is not the builder
        qa_agent = await self._get_qa_reviewer_agent(builder_agent_id)

        # Build structured review prompt
        review_prompt = self._build_review_prompt(
            task_id, task_result, acceptance_criteria or []
        )

        # Perform QA review via model with structured output expectation
        review_content = ""
        try:
            response = await self.model_router.chat_completion_with_role(
                role="qa_reviewer",
                messages=[{"role": "user", "content": review_prompt}],
                temperature=0.3,
                max_tokens=800,
                correlation_id=correlation_id,
            )
            review_content = response.content or ""
        except Exception as exc:
            # If model fails, reject the task with structured error
            result = QAResult(
                review_id=self._next_review_id(),
                task_id=task_id,
                reviewer_agent_id=qa_agent.agent_id,
                builder_agent_id=builder_agent_id,
                decision=QADecision.REJECT,
                status=QAStatus.REJECTED,
                score=0.0,
                findings=[f"QA review failed: {exc}"],
                evidence=[],
                failed_criteria=["qa_review_execution"],
                required_corrections=["Retry QA review after model recovery"],
                correlation_id=correlation_id or "",
            )
            # M9.2: qa.failed observability event (model execution failure).
            if self._event_recorder is not None:
                self._event_recorder.record(
                    qa_event(
                        "qa.failed",
                        task_id=task_id,
                        agent_id=qa_agent.agent_id,
                        correlation_id=correlation_id,
                        metadata={"error": str(exc)},
                    )
                )
            self._persist_review(result)
            self._reviews[result.review_id] = result
            return result

        # Parse structured review output
        decision, score, findings, evidence, failed_criteria, required_corrections = \
            self._parse_review_output(review_content)

        status = QADecisionToStatus(decision, score, self.min_approval_score)

        # M9.2: qa.passed / qa.rejected observability events.
        if self._event_recorder is not None:
            qa_metadata = {
                "score": score,
                "findings": findings,
                "failed_criteria": failed_criteria,
                "required_corrections": required_corrections,
                "reviewer_agent_id": qa_agent.agent_id,
                "builder_agent_id": builder_agent_id,
            }
            if decision == QADecision.APPROVE:
                self._event_recorder.record(
                    qa_event(
                        "qa.passed",
                        task_id=task_id,
                        agent_id=qa_agent.agent_id,
                        correlation_id=correlation_id,
                        duration_ms=None,
                        metadata=qa_metadata,
                    )
                )
            else:
                self._event_recorder.record(
                    qa_event(
                        "qa.rejected",
                        task_id=task_id,
                        agent_id=qa_agent.agent_id,
                        correlation_id=correlation_id,
                        metadata=qa_metadata,
                    )
                )

        result = QAResult(
            review_id=self._next_review_id(),
            task_id=task_id,
            reviewer_agent_id=qa_agent.agent_id,
            builder_agent_id=builder_agent_id,
            decision=decision,
            status=status,
            score=score,
            findings=findings,
            evidence=evidence,
            failed_criteria=failed_criteria,
            required_corrections=required_corrections,
            correlation_id=correlation_id or "",
        )
        self._reviews[result.review_id] = result

        # Persist to SQLite
        self._persist_review(result)

        import logging as _logging
        _logging.getLogger("arrc").info(
            "QA review completed",
            extra={
                "component": "qa",
                "review_id": result.review_id,
                "task_id": task_id,
                "reviewer_agent_id": qa_agent.agent_id,
                "builder_agent_id": builder_agent_id,
                "decision": decision.value,
                "status": status.value,
                "score": score,
                "correlation_id": correlation_id or "-",
            },
        )

        return result
        """Find or spawn a QA reviewer agent that is not the builder."""
        AgentRole = __import__("arrc.core.agent_registry", fromlist=["AgentRole"]).AgentRole

        qa_agents = await self.agent_registry.list_by_role(AgentRole.QA_REVIEWER)

        # Filter out the builder
        other_qa = [a for a in qa_agents if a.agent_id != builder_agent_id]

        if other_qa:
            return other_qa[0]

        # Spawn a new QA reviewer
        import uuid

        agent_id = f"agent-qa-{uuid.uuid4().hex[:8]}"
        qa_agent = await self.agent_registry.spawn(
            agent_id=agent_id,
            role=AgentRole.QA_REVIEWER,
            model="nim/nemotron-mini-4b-instruct",
        )
        return qa_agent

    def _build_review_prompt(
        self,
        task_id: str,
        task_result: dict[str, Any],
        acceptance_criteria: list[str],
    ) -> str:
        result_str = json.dumps(task_result, indent=2)
        criteria_str = "\n".join(f"  {i+1}. {c}" for i, c in enumerate(acceptance_criteria)) if acceptance_criteria else "  (none specified)"

        return f"""You are an independent QA reviewer for task {task_id}. You must NOT be the same agent who built the work.

Review the following implementation result:

{result_str}

Acceptance Criteria:
{criteria_str}

Evaluate against these dimensions:
1. Functional correctness - does the implementation do what was asked?
2. Code quality - is it well-structured, readable, maintainable?
3. Security - are there vulnerabilities or unsafe patterns?
4. Reliability - will it work consistently under expected conditions?
5. Performance - is it efficient for the expected load?
6. Integration - does it work with existing components?
7. Regression risk - could it break existing functionality?

Respond with a JSON object containing exactly these fields:
- "decision": "approve" or "reject"
- "score": 0.0 to 1.0 (quality score)
- "findings": list of strings describing what was found (positive and negative)
- "evidence": list of strings referencing specific evidence from the implementation
- "failed_criteria": list of acceptance criteria that were not met (empty if none)
- "required_corrections": list of specific actions needed to fix issues (empty if approved)

Be thorough, specific, and impartial. Do not approve work that has genuine issues."""

    def _parse_review_output(
        self,
        content: str,
    ) -> tuple[QADecision, float, list[str], list[str], list[str], list[str]]:
        """Parse structured QA output from the model.

        Requires valid JSON output. Falls back to rejection (not keyword
        detection) if JSON parsing fails or required fields are missing.
        """
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return (
                QADecision.REJECT,
                0.0,
                [f"QA review failed: invalid model response format"],
                [],
                ["invalid_json_response"],
                ["Resubmit with valid JSON response"],
            )

        decision_str = str(data.get("decision", "reject")).strip().lower()
        decision = QADecision.APPROVE if decision_str == "approve" else QADecision.REJECT
        score = float(data.get("score", 0.5))
        score = max(0.0, min(1.0, score))
        findings = list(data.get("findings", [])) if isinstance(data.get("findings"), list) else []
        evidence = list(data.get("evidence", [])) if isinstance(data.get("evidence"), list) else []
        failed_criteria = list(data.get("failed_criteria", [])) if isinstance(data.get("failed_criteria"), list) else []
        required_corrections = list(data.get("required_corrections", [])) if isinstance(data.get("required_corrections"), list) else []
        return decision, score, findings, evidence, failed_criteria, required_corrections

    def can_approve(self, reviewer_agent_id: str, builder_agent_id: str) -> bool:
        """QA reviewer cannot approve their own work or the builder's work."""
        return reviewer_agent_id != builder_agent_id

    async def _get_qa_reviewer_agent(self, builder_agent_id: str):
        """Find or spawn a QA reviewer agent that is not the builder."""
        AgentRole = __import__("arrc.core.agent_registry", fromlist=["AgentRole"]).AgentRole

        qa_agents = await self.agent_registry.list_by_role(AgentRole.QA_REVIEWER)

        # Filter out the builder
        other_qa = [a for a in qa_agents if a.agent_id != builder_agent_id]

        if other_qa:
            return other_qa[0]

        # Spawn a new QA reviewer
        import uuid

        agent_id = f"agent-qa-{uuid.uuid4().hex[:8]}"
        qa_agent = await self.agent_registry.spawn(
            agent_id=agent_id,
            role=AgentRole.QA_REVIEWER,
            model="nim/nemotron-mini-4b-instruct",
        )
        return qa_agent

    def _persist_review(self, result: QAResult) -> None:
        """Persist QA review result to SQLite audit_logs."""
        self.db.execute(
            """INSERT INTO audit_logs (correlation_id, event_type, actor, target, details)
               VALUES (?, ?, ?, ?, ?)""",
            (
                result.correlation_id or "",
                "qa_review",
                result.reviewer_agent_id,
                result.task_id,
                __import__("json").dumps({
                    "review_id": result.review_id,
                    "decision": result.decision.value,
                    "status": result.status.value,
                    "score": result.score,
                    "findings": result.findings,
                    "evidence": result.evidence,
                    "failed_criteria": result.failed_criteria,
                    "required_corrections": result.required_corrections,
                }),
            ),
        )
        self.db.commit()

    def get_review(self, review_id: str) -> QAResult | None:
        return self._reviews.get(review_id)

    def get_reviews_for_task(self, task_id: str) -> list[QAResult]:
        return [r for r in self._reviews.values() if r.task_id == task_id]


def QADecisionToStatus(
    decision: QADecision,
    score: float,
    min_approval_score: float,
) -> QAStatus:
    """Convert QADecision and score to QAStatus."""
    if decision == QADecision.REVISION_REQUIRED:
        return QAStatus.NEEDS_REVISION
    if decision == QADecision.APPROVE and score >= min_approval_score:
        return QAStatus.APPROVED
    return QAStatus.REJECTED
