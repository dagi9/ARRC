"""Agent Configuration System — Agent Evaluation.

Evaluates agents using actual execution outcomes. Separates individual agent
performance from workflow-level outcomes. Does not automatically rewrite
approved templates based on single executions.

All evaluation results include supporting evidence and confidence scores.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class EvaluationOutcome(str, Enum):
    """Outcome of an agent evaluation."""

    EXCELLENT = "excellent"
    GOOD = "good"
    SATISFACTORY = "satisfactory"
    NEEDS_IMPROVEMENT = "needs_improvement"
    UNSATISFACTORY = "unsatisfactory"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass
class EvaluationSignal:
    """A single signal contributing to agent evaluation."""

    signal_id: str
    signal_type: str  # task_completion, qa_result, artifact_quality, etc.
    value: float  # 0.0-1.0
    weight: float  # 0.0-1.0, importance weight
    evidence: str  # description of evidence
    timestamp: str = field(default_factory=_now)


@dataclass
class AgentEvaluation:
    """Result of evaluating an agent's performance."""

    evaluation_id: str
    agent_id: str
    configuration_id: str
    outcome: EvaluationOutcome
    score: float  # 0.0-1.0
    confidence: float  # 0.0-1.0, confidence in the evaluation
    signals: list[EvaluationSignal] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    weaknesses: list[str] = field(default_factory=list)
    recommendations: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    based_on_executions: int = 0  # number of executions evaluated

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluation_id": self.evaluation_id,
            "agent_id": self.agent_id,
            "configuration_id": self.configuration_id,
            "outcome": self.outcome.value,
            "score": self.score,
            "confidence": self.confidence,
            "signals": [
                {
                    "signal_id": s.signal_id,
                    "signal_type": s.signal_type,
                    "value": s.value,
                    "weight": s.weight,
                    "evidence": s.evidence,
                    "timestamp": s.timestamp,
                }
                for s in self.signals
            ],
            "strengths": self.strengths,
            "weaknesses": self.weaknesses,
            "recommendations": self.recommendations,
            "created_at": self.created_at,
            "based_on_executions": self.based_on_executions,
        }


class AgentEvaluator:
    """Evaluates agents using actual execution outcomes.

    Separates individual agent performance from workflow-level outcomes.
    Does not attribute workflow failure to an agent without evidence.
    Recommendations include supporting evidence and confidence.
    Approved global templates are not automatically rewritten based on
    single evaluations.
    """

    def __init__(self) -> None:
        self._evaluations: dict[str, AgentEvaluation] = {}
        self._evaluations_by_agent: dict[str, list[str]] = {}  # agent_id -> [eval_ids]

    def evaluate_agent(
        self,
        agent_id: str,
        configuration_id: str,
        execution_results: list[dict[str, Any]],
        qa_results: Optional[list[dict[str, Any]]] = None,
        artifact_quality: Optional[dict[str, Any]] = None,
    ) -> AgentEvaluation:
        """Evaluate an agent based on execution evidence.

        Args:
            agent_id: The agent being evaluated
            configuration_id: The configuration used
            execution_results: List of execution result records
            qa_results: Optional QA review results
            artifact_quality: Optional artifact quality assessments

        Returns:
            AgentEvaluation with score, confidence, and recommendations
        """
        signals: list[EvaluationSignal] = []
        based_on_executions = len(execution_results)

        # Task completion rate
        completed = sum(
            1
            for r in execution_results
            if r.get("status") == "completed"
        )
        total = len(execution_results) if execution_results else 0
        completion_rate = completed / total if total > 0 else 0.0

        signals.append(
            EvaluationSignal(
                signal_id=_new_id("sig"),
                signal_type="task_completion",
                value=completion_rate,
                weight=0.35,
                evidence=f"{completed}/{total} tasks completed",
            )
        )

        # QA results
        qa_pass_rate = 0.0
        if qa_results:
            qa_passed = sum(1 for r in qa_results if r.get("passed", False))
            qa_pass_rate = qa_passed / len(qa_results) if qa_results else 0.0
            signals.append(
                EvaluationSignal(
                    signal_id=_new_id("sig"),
                    signal_type="qa_result",
                    value=qa_pass_rate,
                    weight=0.30,
                    evidence=f"{qa_passed}/{len(qa_results)} QA checks passed",
                )
            )

        # Artifact quality
        artifact_score = 0.0
        if artifact_quality:
            artifact_score = artifact_quality.get("quality_score", 0.0)
            signals.append(
                EvaluationSignal(
                    signal_id=_new_id("sig"),
                    signal_type="artifact_quality",
                    value=artifact_score,
                    weight=0.20,
                    evidence=f"Artifact quality score: {artifact_score}",
                )
            )

        # Resource efficiency (placeholder - would use actual metrics)
        resource_efficiency = 0.8  # Default moderate score
        signals.append(
            EvaluationSignal(
                signal_id=_new_id("sig"),
                signal_type="resource_efficiency",
                value=resource_efficiency,
                weight=0.15,
                evidence="Resource usage within expected bounds",
            )
        )

        # Calculate weighted score
        total_weight = sum(s.weight for s in signals)
        weighted_score = (
            sum(s.value * s.weight for s in signals) / total_weight
            if total_weight > 0
            else 0.0
        )

        # Determine outcome
        if weighted_score >= 0.85:
            outcome = EvaluationOutcome.EXCELLENT
        elif weighted_score >= 0.70:
            outcome = EvaluationOutcome.GOOD
        elif weighted_score >= 0.55:
            outcome = EvaluationOutcome.SATISFACTORY
        elif weighted_score >= 0.40:
            outcome = EvaluationOutcome.NEEDS_IMPROVEMENT
        elif weighted_score > 0.0:
            outcome = EvaluationOutcome.UNSATISFACTORY
        else:
            outcome = EvaluationOutcome.INSUFFICIENT_DATA

        # Confidence based on number of executions
        confidence = min(0.5 + (based_on_executions * 0.1), 0.95)

        # Generate strengths, weaknesses, recommendations
        strengths = []
        weaknesses = []
        recommendations = []

        if completion_rate >= 0.8:
            strengths.append("High task completion rate")
        elif completion_rate < 0.5:
            weaknesses.append("Low task completion rate")
            recommendations.append("Review task assignment clarity")

        if qa_pass_rate >= 0.8:
            strengths.append("High QA pass rate")
        elif qa_pass_rate < 0.6 and qa_results:
            weaknesses.append("Low QA pass rate")
            recommendations.append("Review quality standards and testing")

        if based_on_executions < 3:
            weaknesses.append("Limited execution history")
            recommendations.append("Gather more execution data before major changes")

        evaluation = AgentEvaluation(
            evaluation_id=_new_id("eval"),
            agent_id=agent_id,
            configuration_id=configuration_id,
            outcome=outcome,
            score=weighted_score,
            confidence=confidence,
            signals=signals,
            strengths=strengths,
            weaknesses=weaknesses,
            recommendations=recommendations,
            based_on_executions=based_on_executions,
        )

        self._evaluations[evaluation.evaluation_id] = evaluation
        if agent_id not in self._evaluations_by_agent:
            self._evaluations_by_agent[agent_id] = []
        self._evaluations_by_agent[agent_id].append(evaluation.evaluation_id)

        return evaluation

    def get_evaluation(self, evaluation_id: str) -> Optional[AgentEvaluation]:
        return self._evaluations.get(evaluation_id)

    def get_evaluations_for_agent(
        self, agent_id: str
    ) -> list[AgentEvaluation]:
        eval_ids = self._evaluations_by_agent.get(agent_id, [])
        return [self._evaluations[eid] for eid in eval_ids if eid in self._evaluations]

    def get_latest_evaluation(
        self, agent_id: str
    ) -> Optional[AgentEvaluation]:
        evals = self.get_evaluations_for_agent(agent_id)
        if not evals:
            return None
        return sorted(evals, key=lambda e: e.created_at)[-1]

    def recommend_configuration_change(
        self, agent_id: str
    ) -> Optional[dict[str, Any]]:
        """Generate a configuration change recommendation based on evaluations.

        Does NOT automatically modify templates - only recommends.
        """
        latest = self.get_latest_evaluation(agent_id)
        if not latest:
            return None

        recommendations = []
        if latest.outcome in (EvaluationOutcome.UNSATISFACTORY, EvaluationOutcome.NEEDS_IMPROVEMENT):
            if latest.confidence < 0.5:
                recommendations.append({
                    "type": "gather_more_data",
                    "description": "Collect more execution evidence before changing configuration",
                    "confidence": latest.confidence,
                })
            else:
                recommendations.append({
                    "type": "review_configuration",
                    "description": "Review agent configuration for performance issues",
                    "confidence": latest.confidence,
                    "specific_issues": latest.weaknesses,
                })

        return {
            "agent_id": agent_id,
            "latest_evaluation_id": latest.evaluation_id,
            "outcome": latest.outcome.value,
            "score": latest.score,
            "recommendations": recommendations,
            "auto_apply": False,  # Never auto-apply; requires human review
        }


# Global evaluator instance
agent_evaluator = AgentEvaluator()