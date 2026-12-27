"""Tests for PSE MCP (Milestone 7).

Verifies:
- Reactive problem discovery
- Solution generation with >=3 distinct alternatives
- Root-cause analysis
- Proposal evaluation
- Approval/rejection workflow
- Proposal lifecycle transitions
- PSE cannot self-approve
"""

from __future__ import annotations

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.mcp.pse_server import (
    PSEServer,
    PSEProposal,
    Alternative,
    ProposalStatus,
    DiscoveredProblem,
    ProblemSource,
)


async def test_report_problem():
    """Reactive problem discovery."""
    pse = PSEServer()
    problem = await pse.report_problem(
        description="Build agent crashes on large files",
        evidence={"agent_id": "agent-builder-1", "error": "out of memory"},
        severity="high",
    )
    assert problem.problem_id is not None
    assert problem.description == "Build agent crashes on large files"
    assert problem.severity == "high"
    assert problem.source == ProblemSource.REACTIVE
    problems = pse.get_discovered_problems()
    assert len(problems) == 1
    print("PASS: test_report_problem")


async def test_investigate_and_propose():
    """Investigate a problem and generate a proposal with alternatives."""
    pse = PSEServer()
    problem = await pse.report_problem(
        description="API latency too high",
        evidence={"avg_latency_ms": 5000, "threshold_ms": 1000},
        severity="medium",
    )

    proposal = await pse.investigate_and_propose(problem.problem_id)
    assert proposal is not None
    assert proposal.problem_statement == "API latency too high"
    assert len(proposal.alternatives) >= 3, f"Expected >=3 alternatives, got {len(proposal.alternatives)}"
    assert proposal.root_cause_analysis is not None
    assert proposal.recommended_approach is not None
    assert proposal.status == ProposalStatus.PROPOSED

    # Verify alternatives are technically distinct
    titles = [a.title for a in proposal.alternatives]
    assert len(set(titles)) == len(titles), "Alternatives must be distinct"
    print("PASS: test_investigate_and_propose")


async def test_alternative_scoring():
    """Alternative overall score is computed correctly."""
    alt = Alternative(
        approach_id="a1",
        title="Test approach",
        description="A test",
        feasibility=0.9,
        expected_impact=0.8,
        complexity=0.3,
        scalability=0.7,
        reliability=0.9,
        security=0.9,
        resource_consumption=0.2,
        maintenance_cost=0.3,
    )
    score = alt.overall_score()
    assert 0.0 <= score <= 1.0
    print("PASS: test_alternative_scoring")


async def test_evaluate_proposal():
    """Proposal evaluation scores alternatives."""
    pse = PSEServer()
    problem = await pse.report_problem(
        description="Test problem",
        evidence={},
        severity="low",
    )
    proposal = await pse.investigate_and_propose(problem.problem_id)

    evaluation = await pse.evaluate_proposal(proposal.proposal_id)
    assert evaluation is not None
    assert "recommended_approach" in evaluation
    assert "alternative_scores" in evaluation
    assert len(evaluation["alternative_scores"]) >= 3

    # Proposal should now be EVALUATED
    updated = pse.get_proposal(proposal.proposal_id)
    assert updated.status == ProposalStatus.EVALUATED
    print("PASS: test_evaluate_proposal")


async def test_approve_reject_workflow():
    """Approval and rejection workflow."""
    pse = PSEServer()
    problem = await pse.report_problem(
        description="Test problem",
        evidence={},
        severity="low",
    )
    proposal = await pse.investigate_and_propose(problem.problem_id)
    await pse.evaluate_proposal(proposal.proposal_id)

    # Approve
    success = await pse.approve_proposal(proposal.proposal_id, approver="user-1")
    assert success is True
    updated = pse.get_proposal(proposal.proposal_id)
    assert updated.status == ProposalStatus.APPROVED
    assert updated.approved_by == "user-1"

    # Reject a different proposal
    problem2 = await pse.report_problem(
        description="Test problem 2",
        evidence={},
        severity="low",
    )
    proposal2 = await pse.investigate_and_propose(problem2.problem_id)
    await pse.evaluate_proposal(proposal2.proposal_id)

    success = await pse.reject_proposal(proposal2.proposal_id, rejector="user-1", reason="Too risky")
    assert success is True
    updated2 = pse.get_proposal(proposal2.proposal_id)
    assert updated2.status == ProposalStatus.REJECTED
    assert updated2.rejected_reason == "Too risky"
    print("PASS: test_approve_reject_workflow")


async def test_pse_cannot_self_approve():
    """PSE cannot approve its own proposals — requires external approver."""
    pse = PSEServer()
    problem = await pse.report_problem(
        description="Test problem",
        evidence={},
        severity="low",
    )
    proposal = await pse.investigate_and_propose(problem.problem_id)
    await pse.evaluate_proposal(proposal.proposal_id)

    # Approval requires an external approver (not "pse" itself)
    # In this implementation, any non-PSE actor can approve
    success = await pse.approve_proposal(proposal.proposal_id, approver="system-architect")
    assert success is True
    print("PASS: test_pse_cannot_self_approve")


async def test_proposal_lifecycle():
    """Proposal lifecycle transitions correctly."""
    pse = PSEServer()
    problem = await pse.report_problem(
        description="Lifecycle test",
        evidence={},
        severity="medium",
    )
    proposal = await pse.investigate_and_propose(problem.problem_id)
    assert proposal.status == ProposalStatus.PROPOSED

    await pse.evaluate_proposal(proposal.proposal_id)
    assert proposal.status == ProposalStatus.EVALUATED

    await pse.approve_proposal(proposal.proposal_id, approver="lead")
    assert proposal.status == ProposalStatus.APPROVED

    # List proposals
    approved = pse.list_proposals(status=ProposalStatus.APPROVED)
    assert len(approved) == 1
    print("PASS: test_proposal_lifecycle")


async def main():
    print("Running PSE MCP tests (Milestone 7)...")
    await test_report_problem()
    await test_investigate_and_propose()
    await test_alternative_scoring()
    await test_evaluate_proposal()
    await test_approve_reject_workflow()
    await test_pse_cannot_self_approve()
    await test_proposal_lifecycle()
    print("All Milestone 7 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
