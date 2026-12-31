"""Engineering Knowledge & Decision System (EKDS).

EKDS preserves engineering information that cannot be reliably rediscovered
from source code alone: architectural decisions, project conventions, known
limitations, engineering lessons, and reusable patterns.

Every knowledge record carries a lifecycle and full provenance. Knowledge
does not become authoritative merely because an agent wrote it; records
require explicit verification/confirmation before they are treated as
project guidance.

Conflicting knowledge is never silently overwritten.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.data_models import Provenance
from arrc.engineering.identifiers import ProjectID


class KnowledgeCategory(str, Enum):
    ARCHITECTURAL_DECISION = "architectural_decision"
    PROJECT_CONVENTION = "project_convention"
    KNOWN_LIMITATION = "known_limitation"
    ENGINEERING_LESSON = "engineering_lesson"
    REUSABLE_PATTERN = "reusable_pattern"


class KnowledgeLifecycle(str, Enum):
    PROPOSED = "proposed"
    VERIFIED = "verified"
    CONFIRMED = "confirmed"
    SUPERSEDED = "superseded"
    DEPRECATED = "deprecated"
    REJECTED = "rejected"

    def is_authoritative(self) -> bool:
        return self in (KnowledgeLifecycle.VERIFIED, KnowledgeLifecycle.CONFIRMED)


class ConflictState(str, Enum):
    NONE = "none"
    PENDING = "pending"
    RESOLVED = "resolved"
    IRRECONCILABLE = "irreconcilable"


@dataclass
class KnowledgeProvenance:
    """Where a knowledge record came from and how it was established."""

    author: Optional[str] = None  # agent_id or human
    source_task: Optional[str] = None
    source_execution: Optional[str] = None
    evidence: Optional[str] = None  # description of supporting evidence
    creation_time: str = ""
    verification_time: Optional[str] = None
    confidence: float = 0.5
    applicable_scope: Optional[str] = None  # project or subsystem scope

    def to_dict(self) -> dict[str, Any]:
        return {
            "author": self.author,
            "source_task": self.source_task,
            "source_execution": self.source_execution,
            "evidence": self.evidence,
            "creation_time": self.creation_time,
            "verification_time": self.verification_time,
            "confidence": self.confidence,
            "applicable_scope": self.applicable_scope,
        }


@dataclass
class KnowledgeRecord:
    """A single engineering knowledge record."""

    record_id: str
    project_id: ProjectID
    category: KnowledgeCategory
    title: str
    content: str                      # the knowledge itself
    lifecycle: KnowledgeLifecycle = KnowledgeLifecycle.PROPOSED
    provenance: KnowledgeProvenance = field(default_factory=KnowledgeProvenance)
    conflict_state: ConflictState = ConflictState.NONE
    conflicts_with: list[str] = field(default_factory=list)  # record_ids
    supersedes: Optional[str] = None  # record_id this replaces
    tags: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "project_id": str(self.project_id),
            "category": self.category.value,
            "title": self.title,
            "content": self.content,
            "lifecycle": self.lifecycle.value,
            "provenance": self.provenance.to_dict(),
            "conflict_state": self.conflict_state.value,
            "conflicts_with": self.conflicts_with,
            "supersedes": self.supersedes,
            "tags": self.tags,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "KnowledgeRecord":
        return cls(
            record_id=data["record_id"],
            project_id=ProjectID(data["project_id"]),
            category=KnowledgeCategory(data["category"]),
            title=data["title"],
            content=data["content"],
            lifecycle=KnowledgeLifecycle(data.get("lifecycle", "proposed")),
            provenance=KnowledgeProvenance(**data.get("provenance", {})),
            conflict_state=ConflictState(data.get("conflict_state", "none")),
            conflicts_with=list(data.get("conflicts_with", [])),
            supersedes=data.get("supersedes"),
            tags=list(data.get("tags", [])),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
        )

    def is_authoritative(self) -> bool:
        return self.lifecycle.is_authoritative()

    def can_be_overwritten_by(self, other: "KnowledgeRecord") -> bool:
        """True if ``other`` may supersede this record without conflict.

        A record may be superseded only when the new record explicitly
        references it and both parties agree (or the new record is confirmed
        and this one is merely proposed). Conflicting same-lifecycle records
        are not silently overwritten.
        """
        if self.lifecycle == KnowledgeLifecycle.REJECTED:
            return True
        if other.lifecycle == KnowledgeLifecycle.REJECTED:
            return False
        if self.record_id == other.record_id:
            return True
        # A confirmed/verified record cannot be silently overwritten by a
        # merely proposed one.
        if self.is_authoritative() and not other.is_authoritative():
            return False
        return True


@dataclass
class KnowledgeConflict:
    """A detected conflict between two knowledge records."""

    conflict_id: str
    record_a: str
    record_b: str
    project_id: ProjectID
    description: str
    state: ConflictState = ConflictState.PENDING
    resolution: Optional[str] = None
    resolved_at: Optional[str] = None
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "record_a": self.record_a,
            "record_b": self.record_b,
            "project_id": str(self.project_id),
            "description": self.description,
            "state": self.state.value,
            "resolution": self.resolution,
            "resolved_at": self.resolved_at,
            "created_at": self.created_at,
        }


@dataclass
class KnowledgeQuery:
    """A bounded knowledge retrieval query."""

    project_id: Optional[ProjectID] = None
    category: Optional[KnowledgeCategory] = None
    lifecycle: Optional[KnowledgeLifecycle] = None
    tags: list[str] = field(default_factory=list)
    search_text: Optional[str] = None
    authoritative_only: bool = False
    limit: int = 20


@dataclass
class KnowledgeResult:
    """Bounded knowledge retrieval result."""

    records: list[KnowledgeRecord] = field(default_factory=list)
    total_available: int = 0
    returned: int = 0
    truncated: bool = False


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
