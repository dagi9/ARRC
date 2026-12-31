"""M-Ma'ed — Collective decision management.

Agents contribute to technical decisions without gaining unrestricted
authority. The Orchestrator remains authoritative for execution changes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class DecisionStatus(str, Enum):
    """Lifecycle states for a collective decision."""

    PROPOSED = "proposed"          # agent proposed a decision
    UNDER_REVIEW = "under_review"  # decision under review
    ACCEPTED = "accepted"          # decision accepted
    REJECTED = "rejected"          # decision rejected
    SUPERSEDED = "superseded"      # decision replaced by newer one
    REQUIRES_USER_APPROVAL = "requires_user_approval"  # needs user sign-off


@dataclass
class DecisionEvidence:
    """A piece of evidence supporting or challenging a decision."""

    evidence_id: str
    description: str
    source: str  # artifact, finding, test result, etc.
    confidence: float = 1.0
    verification_status: str = "proposed"  # proposed/verified/rejected
    contributed_by: Optional[AgentID] = None
    created_at: str = field(default_factory=_now)


@dataclass
class DecisionAlternative:
    """An alternative considered for a decision."""

    alternative_id: str
    description: str
    pros: list[str] = field(default_factory=list)
    cons: list[str] = field(default_factory=list)
    recommended: bool = False


@dataclass
class DecisionRecord:
    """A collective technical decision record.

    Records proposals, evidence, alternatives, and the resolution path.
    Does not grant execution authority — the Orchestrator authorizes.
    """

    decision_id: str
    session_id: SessionID
    subject: str
    proposal: str
    supporting_evidence: list[DecisionEvidence] = field(default_factory=list)
    alternatives: list[DecisionAlternative] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    affected_tasks: list[str] = field(default_factory=list)
    contributing_agents: list[AgentID] = field(default_factory=list)
    decision_authority: str = "orchestrator"  # orchestrator/user
    status: DecisionStatus = DecisionStatus.PROPOSED
    timestamp: str = field(default_factory=_now)
    resolved_by: Optional[AgentID] = None
    resolved_at: Optional[str] = None
    resolution_notes: Optional[str] = None
    superseded_by: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_evidence(self, evidence: DecisionEvidence) -> None:
        self.supporting_evidence.append(evidence)

    def add_alternative(self, alternative: DecisionAlternative) -> None:
        self.alternatives.append(alternative)

    def add_contributor(self, agent_id: AgentID) -> None:
        if agent_id not in self.contributing_agents:
            self.contributing_agents.append(agent_id)

    def add_affected_task(self, task_id: str) -> None:
        if task_id not in self.affected_tasks:
            self.affected_tasks.append(task_id)

    def under_review(self, changed_by: AgentID) -> bool:
        if self.status != DecisionStatus.PROPOSED:
            return False
        self.status = DecisionStatus.UNDER_REVIEW
        self.contributing_agents.append(changed_by)
        return True

    def accept(self, changed_by: AgentID, notes: Optional[str] = None) -> bool:
        if self.status not in (DecisionStatus.PROPOSED, DecisionStatus.UNDER_REVIEW):
            return False
        self.status = DecisionStatus.ACCEPTED
        self.resolved_by = changed_by
        self.resolved_at = _now()
        self.resolution_notes = notes
        return True

    def reject(self, changed_by: AgentID, notes: Optional[str] = None) -> bool:
        if self.status not in (DecisionStatus.PROPOSED, DecisionStatus.UNDER_REVIEW):
            return False
        self.status = DecisionStatus.REJECTED
        self.resolved_by = changed_by
        self.resolved_at = _now()
        self.resolution_notes = notes
        return True

    def requires_user_approval(self, changed_by: AgentID) -> bool:
        if self.status not in (DecisionStatus.PROPOSED, DecisionStatus.UNDER_REVIEW):
            return False
        self.status = DecisionStatus.REQUIRES_USER_APPROVAL
        self.decision_authority = "user"
        self.resolved_by = changed_by
        self.resolved_at = _now()
        return True

    def supersede(self, new_decision_id: str, changed_by: AgentID) -> bool:
        if self.status in (DecisionStatus.SUPERSEDED, DecisionStatus.REJECTED):
            return False
        self.status = DecisionStatus.SUPERSEDED
        self.superseded_by = new_decision_id
        self.resolved_by = changed_by
        self.resolved_at = _now()
        return True

    def is_terminal(self) -> bool:
        return self.status in (
            DecisionStatus.ACCEPTED,
            DecisionStatus.REJECTED,
            DecisionStatus.SUPERSEDED,
        )

    def is_conflicting_with(self, other: "DecisionRecord") -> bool:
        """Detect if this decision conflicts with another."""
        if self.session_id != other.session_id:
            return False
        if self.subject == other.subject and self.decision_id != other.decision_id:
            if self.status in (DecisionStatus.PROPOSED, DecisionStatus.UNDER_REVIEW) and \
               other.status in (DecisionStatus.PROPOSED, DecisionStatus.UNDER_REVIEW):
                return True
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "session_id": str(self.session_id),
            "subject": self.subject,
            "proposal": self.proposal,
            "supporting_evidence": [
                {
                    "evidence_id": e.evidence_id,
                    "description": e.description,
                    "source": e.source,
                    "confidence": e.confidence,
                    "verification_status": e.verification_status,
                    "contributed_by": str(e.contributed_by) if e.contributed_by else None,
                    "created_at": e.created_at,
                }
                for e in self.supporting_evidence
            ],
            "alternatives": [
                {
                    "alternative_id": a.alternative_id,
                    "description": a.description,
                    "pros": a.pros,
                    "cons": a.cons,
                    "recommended": a.recommended,
                }
                for a in self.alternatives
            ],
            "risks": self.risks,
            "affected_tasks": self.affected_tasks,
            "contributing_agents": [str(a) for a in self.contributing_agents],
            "decision_authority": self.decision_authority,
            "status": self.status.value,
            "timestamp": self.timestamp,
            "resolved_by": str(self.resolved_by) if self.resolved_by else None,
            "resolved_at": self.resolved_at,
            "resolution_notes": self.resolution_notes,
            "superseded_by": self.superseded_by,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DecisionRecord":
        record = cls(
            decision_id=data["decision_id"],
            session_id=SessionID(data["session_id"]),
            subject=data["subject"],
            proposal=data["proposal"],
            decision_authority=data.get("decision_authority", "orchestrator"),
            status=DecisionStatus(data.get("status", "proposed")),
            resolved_by=AgentID(data["resolved_by"]) if data.get("resolved_by") else None,
            resolved_at=data.get("resolved_at"),
            resolution_notes=data.get("resolution_notes"),
            superseded_by=data.get("superseded_by"),
            timestamp=data.get("timestamp", _now()),
            metadata=data.get("metadata", {}),
        )
        for e in data.get("supporting_evidence", []):
            record.supporting_evidence.append(DecisionEvidence(
                evidence_id=e["evidence_id"],
                description=e["description"],
                source=e["source"],
                confidence=e.get("confidence", 1.0),
                verification_status=e.get("verification_status", "proposed"),
                contributed_by=AgentID(e["contributed_by"]) if e.get("contributed_by") else None,
                created_at=e.get("created_at", _now()),
            ))
        for a in data.get("alternatives", []):
            record.alternatives.append(DecisionAlternative(
                alternative_id=a["alternative_id"],
                description=a["description"],
                pros=list(a.get("pros", [])),
                cons=list(a.get("cons", [])),
                recommended=a.get("recommended", False),
            ))
        record.risks = list(data.get("risks", []))
        record.affected_tasks = list(data.get("affected_tasks", []))
        record.contributing_agents = [AgentID(a) for a in data.get("contributing_agents", [])]
        return record
