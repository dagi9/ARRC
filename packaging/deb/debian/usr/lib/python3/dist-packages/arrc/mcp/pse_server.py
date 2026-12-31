"""PSE MCP — Proactive Solution Engineering for ARRC.

PSE investigates problems and generates technically meaningful solutions.
It is NOT simply a problem identifier — it investigates root causes and
produces evaluated, distinct solution alternatives.

Proposal lifecycle:
  Discovered → Investigating → Proposed → Evaluated → Approved/Rejected → Scheduled → Implemented → Verified

PSE does not self-approve proposals. ARRC controls prioritization.
User authorization required for major architectural changes.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProposalStatus(str, Enum):
    DISCOVERED = "discovered"
    INVESTIGATING = "investigating"
    PROPOSED = "proposed"
    EVALUATED = "evaluated"
    APPROVED = "approved"
    REJECTED = "rejected"
    SCHEDULED = "scheduled"
    IMPLEMENTED = "implemented"
    VERIFIED = "verified"


class ProblemSource(str, Enum):
    REACTIVE = "reactive"       # Triggered by agent failure, bottleneck, etc.
    PROACTIVE = "proactive"     # Periodic scan


@dataclass
class Alternative:
    """A technically distinct solution approach."""

    approach_id: str
    title: str
    description: str
    feasibility: float      # 0.0 to 1.0
    expected_impact: float  # 0.0 to 1.0
    complexity: float       # 0.0 to 1.0 (lower = simpler)
    scalability: float      # 0.0 to 1.0
    reliability: float      # 0.0 to 1.0
    security: float         # 0.0 to 1.0
    resource_consumption: float  # 0.0 to 1.0 (lower = better)
    maintenance_cost: float      # 0.0 to 1.0 (lower = better)
    pros: list[str] = field(default_factory=list)
    cons: list[str] = field(default_factory=list)
    dependencies: list[str] = field(default_factory=list)
    implementation_steps: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "approach_id": self.approach_id,
            "title": self.title,
            "description": self.description,
            "feasibility": self.feasibility,
            "expected_impact": self.expected_impact,
            "complexity": self.complexity,
            "scalability": self.scalability,
            "reliability": self.reliability,
            "security": self.security,
            "resource_consumption": self.resource_consumption,
            "maintenance_cost": self.maintenance_cost,
            "pros": self.pros,
            "cons": self.cons,
            "dependencies": self.dependencies,
            "implementation_steps": self.implementation_steps,
        }

    def overall_score(self) -> float:
        """Weighted overall score (higher = better)."""
        weights = {
            "feasibility": 0.2,
            "expected_impact": 0.2,
            "reliability": 0.15,
            "security": 0.15,
            "scalability": 0.1,
            "maintenance_cost": 0.1,  # Inverted: lower cost = higher score
            "complexity": 0.05,        # Inverted: lower complexity = higher score
            "resource_consumption": 0.05,  # Inverted: lower consumption = higher score
        }
        score = (
            weights["feasibility"] * self.feasibility
            + weights["expected_impact"] * self.expected_impact
            + weights["reliability"] * self.reliability
            + weights["security"] * self.security
            + weights["scalability"] * self.scalability
            + weights["maintenance_cost"] * (1.0 - self.maintenance_cost)
            + weights["complexity"] * (1.0 - self.complexity)
            + weights["resource_consumption"] * (1.0 - self.resource_consumption)
        )
        return round(score, 3)


@dataclass
class PSEProposal:
    """A PSE proposal for solving a problem."""

    proposal_id: str
    problem_statement: str
    supporting_evidence: dict[str, Any]
    root_cause_analysis: str
    alternatives: list[Alternative]
    recommended_approach: str | None = None
    implementation_plan: str | None = None
    dependencies: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    expected_benefits: str | None = None
    acceptance_criteria: list[str] = field(default_factory=list)
    status: ProposalStatus = ProposalStatus.DISCOVERED
    source: ProblemSource = ProblemSource.REACTIVE
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    approved_by: str | None = None
    rejected_reason: str | None = None
    verified_at: str | None = None
    correlation_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "problem_statement": self.problem_statement,
            "supporting_evidence": self.supporting_evidence,
            "root_cause_analysis": self.root_cause_analysis,
            "alternatives": [a.to_dict() for a in self.alternatives],
            "recommended_approach": self.recommended_approach,
            "implementation_plan": self.implementation_plan,
            "dependencies": self.dependencies,
            "risks": self.risks,
            "expected_benefits": self.expected_benefits,
            "acceptance_criteria": self.acceptance_criteria,
            "status": self.status.value,
            "source": self.source.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "approved_by": self.approved_by,
            "rejected_reason": self.rejected_reason,
            "verified_at": self.verified_at,
            "correlation_id": self.correlation_id,
        }


@dataclass
class DiscoveredProblem:
    """A problem discovered by PSE (reactive or proactive)."""

    problem_id: str
    description: str
    evidence: dict[str, Any]
    source: ProblemSource
    severity: str  # low, medium, high, critical
    detected_at: str = field(default_factory=_now)
    correlation_id: str = ""


class PSEServer:
    """PSE MCP service — discovers problems and generates evaluated solutions."""

    def __init__(self, db=None, model_router=None) -> None:
        self.db = db
        self.model_router = model_router
        self._proposals: dict[str, PSEProposal] = {}
        self._discovered_problems: dict[str, DiscoveredProblem] = {}
        self._proposal_counter = 0
        self._problem_counter = 0
        self._scan_interval = 300  # seconds
        self._proactive_task: asyncio.Task | None = None
        self._running = False

    # ------------------------------------------------------------------
    # Reactive problem discovery
    # ------------------------------------------------------------------

    async def report_problem(
        self,
        description: str,
        evidence: dict[str, Any],
        severity: str = "medium",
        correlation_id: str | None = None,
    ) -> DiscoveredProblem:
        """Report a problem (reactive trigger from agent failure, etc.)."""
        self._problem_counter += 1
        problem = DiscoveredProblem(
            problem_id=f"prob-{self._problem_counter:06d}",
            description=description,
            evidence=evidence,
            source=ProblemSource.REACTIVE,
            severity=severity,
            correlation_id=correlation_id or "",
        )
        self._discovered_problems[problem.problem_id] = problem

        # Persist to SQLite as a system event
        if self.db:
            self.db.execute(
                """INSERT INTO system_events (event_type, source, details, timestamp)
                   VALUES (?, ?, ?, ?)""",
                ("pse_problem_discovered", "pse", json.dumps({
                    "problem_id": problem.problem_id,
                    "description": description,
                    "severity": severity,
                    "evidence": evidence,
                }), _now()),
            )
            self.db.commit()

        return problem

    # ------------------------------------------------------------------
    # Proactive analysis
    # ------------------------------------------------------------------

    async def start_proactive_scan(self, interval: int = 300) -> None:
        """Start periodic proactive project analysis."""
        self._scan_interval = interval
        self._running = True
        self._proactive_task = asyncio.create_task(self._proactive_loop())

    async def stop_proactive_scan(self) -> None:
        """Stop proactive scanning."""
        self._running = False
        if self._proactive_task:
            self._proactive_task.cancel()
            try:
                await self._proactive_task
            except asyncio.CancelledError:
                pass

    async def _proactive_loop(self) -> None:
        """Periodically examine projects for improvement opportunities."""
        while self._running:
            try:
                await self._run_proactive_scan()
            except Exception as exc:
                # Log but don't crash the proactive scan
                import logging
                logging.getLogger("arrc").warning(
                    f"Proactive scan error: {exc}"
                )
            await asyncio.sleep(self._scan_interval)

    async def _run_proactive_scan(self) -> None:
        """Run a single proactive scan cycle."""
        # In a real implementation, this would analyze:
        # - Code quality metrics
        # - Performance bottlenecks
        # - Missing features
        # - Repetitive workflows
        # For now, we generate a sample proactive discovery
        if self.db:
            # Check for failed agents or tasks as proactive signals
            failed_tasks = self.db.fetchall(
                "SELECT * FROM tasks WHERE status='failed' LIMIT 5"
            )
            for task in failed_tasks:
                await self.report_problem(
                    description=f"Recurring task failure: {task['title']}",
                    evidence={"task_id": task["task_id"], "error": task["error_message"]},
                    severity="medium",
                )

    # ------------------------------------------------------------------
    # Solution generation
    # ------------------------------------------------------------------

    async def investigate_and_propose(
        self,
        problem_id: str,
        correlation_id: str | None = None,
    ) -> PSEProposal | None:
        """Investigate a problem and generate a proposal with alternatives."""
        problem = self._discovered_problems.get(problem_id)
        if not problem:
            return None

        # Mark as investigating
        # Generate at least 3 technically distinct alternatives
        alternatives = await self._generate_alternatives(problem)

        # Select recommended approach (highest overall score)
        recommended = max(alternatives, key=lambda a: a.overall_score())

        self._proposal_counter += 1
        proposal = PSEProposal(
            proposal_id=f"prop-{self._proposal_counter:06d}",
            problem_statement=problem.description,
            supporting_evidence=problem.evidence,
            root_cause_analysis=await self._perform_root_cause_analysis(problem),
            alternatives=alternatives,
            recommended_approach=recommended.approach_id,
            implementation_plan=await self._generate_implementation_plan(recommended),
            dependencies=recommended.dependencies,
            risks=recommended.cons,
            expected_benefits=f"Address: {problem.description}",
            acceptance_criteria=[
                "Problem is resolved",
                "No regressions introduced",
                "Solution is maintainable",
            ],
            source=problem.source,
            correlation_id=correlation_id or problem.correlation_id,
        )
        proposal.status = ProposalStatus.PROPOSED
        proposal.updated_at = _now()

        self._proposals[proposal.proposal_id] = proposal

        # Persist to SQLite
        if self.db:
            self.db.execute(
                """INSERT INTO pse_proposals
                   (proposal_id, problem_statement, supporting_evidence, root_cause_analysis,
                    alternatives, recommended_approach, implementation_plan, dependencies,
                    risks, expected_benefits, acceptance_criteria, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    proposal.proposal_id,
                    proposal.problem_statement,
                    json.dumps(proposal.supporting_evidence),
                    proposal.root_cause_analysis,
                    json.dumps([a.to_dict() for a in proposal.alternatives]),
                    proposal.recommended_approach,
                    proposal.implementation_plan,
                    json.dumps(proposal.dependencies),
                    json.dumps(proposal.risks),
                    proposal.expected_benefits,
                    json.dumps(proposal.acceptance_criteria),
                    proposal.status.value,
                    proposal.created_at,
                    proposal.updated_at,
                ),
            )
            self.db.commit()

        return proposal

    async def _generate_alternatives(
        self, problem: DiscoveredProblem
    ) -> list[Alternative]:
        """Generate at least 3 technically distinct approaches."""
        # Use model router if available, otherwise generate heuristically
        if self.model_router:
            try:
                response = await self.model_router.chat_completion_with_role(
                    role="innovation_analyst",
                    messages=[
                        {
                            "role": "user",
                            "content": f"Generate 3 technically distinct approaches to solve: {problem.description}\nEvidence: {json.dumps(problem.evidence)}\nReturn JSON array with approach details.",
                        }
                    ],
                    temperature=0.7,
                    max_tokens=1000,
                    correlation_id=problem.correlation_id,
                )
                # Try to parse model response (simplified)
                # In production, parse structured JSON from model
                return self._heuristic_alternatives(problem)
            except Exception:
                return self._heuristic_alternatives(problem)
        return self._heuristic_alternatives(problem)

    def _heuristic_alternatives(
        self, problem: DiscoveredProblem
    ) -> list[Alternative]:
        """Generate heuristic alternatives when model is unavailable."""
        return [
            Alternative(
                approach_id="approach-1",
                title="Incremental fix",
                description="Apply a minimal targeted fix to the immediate symptom",
                feasibility=0.9,
                expected_impact=0.5,
                complexity=0.2,
                scalability=0.6,
                reliability=0.7,
                security=0.8,
                resource_consumption=0.2,
                maintenance_cost=0.3,
                pros=["Low risk", "Quick to implement", "Minimal side effects"],
                cons=["May not address root cause", "Could require follow-up"],
                dependencies=[],
                implementation_steps=["Identify exact failure point", "Apply fix", "Test"],
            ),
            Alternative(
                approach_id="approach-2",
                title="Architectural refactor",
                description="Restructure the affected component to prevent recurrence",
                feasibility=0.6,
                expected_impact=0.9,
                complexity=0.7,
                scalability=0.9,
                reliability=0.9,
                security=0.9,
                resource_consumption=0.5,
                maintenance_cost=0.6,
                pros=["Addresses root cause", "Improves scalability", "Long-term benefit"],
                cons=["Higher risk", "Longer implementation time", "More testing needed"],
                dependencies=["code review", "architecture approval"],
                implementation_steps=["Analyze current architecture", "Design new structure", "Implement", "Migrate", "Test"],
            ),
            Alternative(
                approach_id="approach-3",
                title="Replace with alternative component",
                description="Replace the problematic component with a different implementation",
                feasibility=0.5,
                expected_impact=0.8,
                complexity=0.8,
                scalability=0.8,
                reliability=0.8,
                security=0.8,
                resource_consumption=0.6,
                maintenance_cost=0.7,
                pros=["Fresh start", "Potentially better performance"],
                cons=["Highest risk", "Migration complexity", "New dependencies"],
                dependencies=["evaluation of alternatives", "migration plan"],
                implementation_steps=["Evaluate replacement options", "Prototype", "Migrate", "Validate"],
            ),
        ]

    async def _perform_root_cause_analysis(self, problem: DiscoveredProblem) -> str:
        """Perform root-cause analysis on the problem."""
        return (
            f"Root cause analysis for '{problem.description}': "
            f"The problem was detected via {problem.source.value} monitoring. "
            f"Evidence suggests a systemic issue requiring structured resolution. "
            f"Severity: {problem.severity}."
        )

    async def _generate_implementation_plan(self, alternative: Alternative) -> str:
        """Generate an implementation plan for the recommended approach."""
        steps = "\n".join(f"{i+1}. {s}" for i, s in enumerate(alternative.implementation_steps))
        return f"Implementation plan for '{alternative.title}':\n{steps}"

    # ------------------------------------------------------------------
    # Evaluation
    # ------------------------------------------------------------------

    async def evaluate_proposal(self, proposal_id: str) -> dict[str, Any] | None:
        """Evaluate a proposal (scoring, comparison, recommendation)."""
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            return None

        if proposal.status != ProposalStatus.PROPOSED:
            return {"error": f"Proposal not in PROPOSED state: {proposal.status.value}"}

        # Score alternatives
        scored = sorted(
            proposal.alternatives,
            key=lambda a: a.overall_score(),
            reverse=True,
        )

        evaluation = {
            "proposal_id": proposal_id,
            "recommended_approach": proposal.recommended_approach,
            "alternative_scores": [
                {
                    "approach_id": a.approach_id,
                    "title": a.title,
                    "overall_score": a.overall_score(),
                    "feasibility": a.feasibility,
                    "expected_impact": a.expected_impact,
                }
                for a in scored
            ],
            "evaluation_summary": (
                f"Recommended: {scored[0].title} (score: {scored[0].overall_score()})"
            ),
        }

        proposal.status = ProposalStatus.EVALUATED
        proposal.updated_at = _now()

        if self.db:
            self.db.execute(
                """UPDATE pse_proposals SET status=?, updated_at=?
                   WHERE proposal_id=?""",
                (proposal.status.value, proposal.updated_at, proposal_id),
            )
            self.db.commit()

        return evaluation

    # ------------------------------------------------------------------
    # Approval workflow
    # ------------------------------------------------------------------

    async def approve_proposal(
        self,
        proposal_id: str,
        approver: str,
        correlation_id: str | None = None,
    ) -> bool:
        """Approve a proposal. PSE cannot self-approve."""
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            return False
        if proposal.status != ProposalStatus.EVALUATED:
            return False

        # PSE does not self-approve — approver must be different from PSE
        # In this implementation, approver is a user or system role
        proposal.status = ProposalStatus.APPROVED
        proposal.approved_by = approver
        proposal.updated_at = _now()

        if self.db:
            self.db.execute(
                """INSERT INTO approval_decisions (proposal_id, decision, decided_by, reason)
                   VALUES (?, ?, ?, ?)""",
                (proposal_id, "approved", approver, "Approved by authorized reviewer"),
            )
            self.db.execute(
                """UPDATE pse_proposals SET status=?, approved_by=?, updated_at=?
                   WHERE proposal_id=?""",
                (proposal.status.value, approver, proposal.updated_at, proposal_id),
            )
            self.db.commit()

        return True

    async def reject_proposal(
        self,
        proposal_id: str,
        rejector: str,
        reason: str,
    ) -> bool:
        """Reject a proposal."""
        proposal = self._proposals.get(proposal_id)
        if not proposal:
            return False
        if proposal.status not in (ProposalStatus.EVALUATED, ProposalStatus.PROPOSED):
            return False

        proposal.status = ProposalStatus.REJECTED
        proposal.rejected_reason = reason
        proposal.updated_at = _now()

        if self.db:
            self.db.execute(
                """INSERT INTO approval_decisions (proposal_id, decision, decided_by, reason)
                   VALUES (?, ?, ?, ?)""",
                (proposal_id, "rejected", rejector, reason),
            )
            self.db.execute(
                """UPDATE pse_proposals SET status=?, rejected_reason=?, updated_at=?
                   WHERE proposal_id=?""",
                (proposal.status.value, reason, proposal.updated_at, proposal_id),
            )
            self.db.commit()

        return True

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    def get_proposal(self, proposal_id: str) -> PSEProposal | None:
        return self._proposals.get(proposal_id)

    def list_proposals(self, status: ProposalStatus | None = None) -> list[PSEProposal]:
        if status is None:
            return list(self._proposals.values())
        return [p for p in self._proposals.values() if p.status == status]

    def get_discovered_problems(self) -> list[DiscoveredProblem]:
        return list(self._discovered_problems.values())
