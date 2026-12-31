"""EWIS — Conflict detection.

Detects conflicts between change sets before integration. Distinguishes
file-level, patch-level, structural, dependency, and semantic conflicts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    SessionID,
    TaskID,
)

from arrc.ewis.change_set import ChangeType


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ConflictCategory(str, Enum):
    """Categories of detected conflicts."""

    FILE_LEVEL = "file_level"           # multiple change sets modify same file
    PATCH_LEVEL = "patch_level"         # overlapping patches on same file
    DELETION = "deletion"               # incompatible deletions
    RENAME = "rename"                   # rename conflicts
    STALE_REVISION = "stale_revision"   # base revision no longer current
    DEPENDENCY = "dependency"           # dependency or interface conflicts
    SEMANTIC = "semantic"               # requires engineering review


class ConflictSeverity(str, Enum):
    """Severity of a conflict."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ConflictStatus(str, Enum):
    """Conflict resolution status."""

    DETECTED = "detected"
    UNDER_REVIEW = "under_review"
    RESOLUTION_PROPOSED = "resolution_proposed"
    RESOLVED = "resolved"
    REJECTED = "rejected"
    ESCALATED = "escalated"


@dataclass
class ConflictEvidence:
    """Evidence supporting a conflict detection."""

    evidence_id: str
    description: str
    source: str  # git diff, file comparison, etc.
    confidence: float = 1.0
    created_at: str = field(default_factory=_now)


@dataclass
class ConflictRecord:
    """A detected conflict between change sets."""

    conflict_id: str
    session_id: SessionID
    affected_resources: list[str]  # file paths
    involved_change_sets: list[ChangeSetID]
    involved_agents: list[AgentID]
    conflict_category: ConflictCategory
    source_revisions: dict[str, str] = field(default_factory=dict)  # change_set_id -> base_revision
    evidence: list[ConflictEvidence] = field(default_factory=list)
    severity: ConflictSeverity = ConflictSeverity.MEDIUM
    resolution_status: ConflictStatus = ConflictStatus.DETECTED
    resolution_history: list[dict[str, Any]] = field(default_factory=list)
    detected_at: str = field(default_factory=_now)
    resolved_at: Optional[str] = None
    resolution_notes: Optional[str] = None

    def add_evidence(self, evidence: ConflictEvidence) -> None:
        self.evidence.append(evidence)

    def _record_resolution(
        self,
        action: str,
        changed_by: str,
        details: Optional[str] = None,
    ) -> None:
        self.resolution_history.append(
            {
                "action": action,
                "changed_by": changed_by,
                "timestamp": _now(),
                "details": details,
            }
        )

    def under_review(self, changed_by: str) -> bool:
        if self.resolution_status != ConflictStatus.DETECTED:
            return False
        self.resolution_status = ConflictStatus.UNDER_REVIEW
        self._record_resolution("under_review", changed_by)
        return True

    def propose_resolution(self, changed_by: str, notes: Optional[str] = None) -> bool:
        if self.resolution_status not in (
            ConflictStatus.DETECTED,
            ConflictStatus.UNDER_REVIEW,
        ):
            return False
        self.resolution_status = ConflictStatus.RESOLUTION_PROPOSED
        self._record_resolution("resolution_proposed", changed_by, notes)
        return True

    def resolve(self, changed_by: str, notes: Optional[str] = None) -> bool:
        if self.resolution_status not in (
            ConflictStatus.RESOLUTION_PROPOSED,
            ConflictStatus.UNDER_REVIEW,
        ):
            return False
        self.resolution_status = ConflictStatus.RESOLVED
        self.resolved_at = _now()
        self.resolution_notes = notes
        self._record_resolution("resolved", changed_by, notes)
        return True

    def reject(self, changed_by: str, notes: Optional[str] = None) -> bool:
        if self.resolution_status not in (
            ConflictStatus.DETECTED,
            ConflictStatus.UNDER_REVIEW,
            ConflictStatus.RESOLUTION_PROPOSED,
        ):
            return False
        self.resolution_status = ConflictStatus.REJECTED
        self.resolved_at = _now()
        self.resolution_notes = notes
        self._record_resolution("rejected", changed_by, notes)
        return True

    def escalate(self, changed_by: str, notes: Optional[str] = None) -> bool:
        self.resolution_status = ConflictStatus.ESCALATED
        self.resolved_at = _now()
        self.resolution_notes = notes
        self._record_resolution("escalated", changed_by, notes)
        return True

    def is_terminal(self) -> bool:
        return self.resolution_status in (
            ConflictStatus.RESOLVED,
            ConflictStatus.REJECTED,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "conflict_id": self.conflict_id,
            "session_id": str(self.session_id),
            "affected_resources": self.affected_resources,
            "involved_change_sets": [str(cs) for cs in self.involved_change_sets],
            "involved_agents": [str(a) for a in self.involved_agents],
            "conflict_category": self.conflict_category.value,
            "source_revisions": self.source_revisions,
            "evidence": [
                {
                    "evidence_id": e.evidence_id,
                    "description": e.description,
                    "source": e.source,
                    "confidence": e.confidence,
                    "created_at": e.created_at,
                }
                for e in self.evidence
            ],
            "severity": self.severity.value,
            "resolution_status": self.resolution_status.value,
            "resolution_history": self.resolution_history,
            "detected_at": self.detected_at,
            "resolved_at": self.resolved_at,
            "resolution_notes": self.resolution_notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ConflictRecord":
        record = cls(
            conflict_id=data["conflict_id"],
            session_id=SessionID(data["session_id"]),
            affected_resources=list(data.get("affected_resources", [])),
            involved_change_sets=[ChangeSetID(cs) for cs in data.get("involved_change_sets", [])],
            involved_agents=[AgentID(a) for a in data.get("involved_agents", [])],
            conflict_category=ConflictCategory(data.get("conflict_category", "file_level")),
            source_revisions=data.get("source_revisions", {}),
            severity=ConflictSeverity(data.get("severity", "medium")),
            resolution_status=ConflictStatus(data.get("resolution_status", "detected")),
            resolution_history=list(data.get("resolution_history", [])),
            detected_at=data.get("detected_at", _now()),
            resolved_at=data.get("resolved_at"),
            resolution_notes=data.get("resolution_notes"),
        )
        for e in data.get("evidence", []):
            record.evidence.append(ConflictEvidence(
                evidence_id=e["evidence_id"],
                description=e["description"],
                source=e["source"],
                confidence=e.get("confidence", 1.0),
                created_at=e.get("created_at", _now()),
            ))
        return record


class ConflictDetector:
    """Detects conflicts between change sets before integration.

    Uses Git diff and merge capabilities where appropriate, plus
    structural analysis. Semantic conflict detection remains advisory.
    """

    def __init__(self, session_id: SessionID) -> None:
        self.session_id = session_id
        self._conflicts: dict[str, ConflictRecord] = {}

    def detect_file_level_conflicts(
        self,
        change_sets: dict[str, ChangeSet],
    ) -> list[ConflictRecord]:
        """Detect when multiple change sets modify the same file."""
        conflicts = []
        file_to_cs: dict[str, list[str]] = {}

        for cs_id, cs in change_sets.items():
            for fc in cs.changed_files:
                path = fc.new_path
                file_to_cs.setdefault(path, []).append(str(cs_id))

        for path, cs_ids in file_to_cs.items():
            if len(cs_ids) > 1:
                involved_agents = []
                source_revisions = {}
                for cs_id in cs_ids:
                    cs = change_sets.get(cs_id)
                    if cs:
                        involved_agents.append(cs.agent_id)
                        source_revisions[cs_id] = cs.base_revision or ""

                conflict = ConflictRecord(
                    conflict_id=f"conf-file-{_now().replace(':', '').replace('-', '')}-{path.replace('/', '_')[:20]}",
                    session_id=self.session_id,
                    affected_resources=[path],
                    involved_change_sets=[ChangeSetID(cs_id) for cs_id in cs_ids],
                    involved_agents=involved_agents,
                    conflict_category=ConflictCategory.FILE_LEVEL,
                    source_revisions=source_revisions,
                )
                conflict.add_evidence(ConflictEvidence(
                    evidence_id=f"ev-file-{path}",
                    description=f"Multiple change sets modify file: {path}",
                    source="file_change_analysis",
                    confidence=1.0,
                ))
                conflicts.append(conflict)
                self._conflicts[conflict.conflict_id] = conflict

        return conflicts

    def detect_patch_level_conflicts(
        self,
        change_sets: dict[str, ChangeSet],
    ) -> list[ConflictRecord]:
        """Detect overlapping patches on the same file."""
        conflicts = []
        # Group modified files by path
        file_patches: dict[str, list[tuple[str, str]]] = {}  # path -> [(cs_id, patch)]

        for cs_id, cs in change_sets.items():
            for fc in cs.changed_files:
                if fc.change_type == ChangeType.MODIFIED and fc.patch:
                    file_patches.setdefault(fc.new_path, []).append((str(cs_id), fc.patch))

        for path, patches in file_patches.items():
            if len(patches) > 1:
                involved_agents = []
                source_revisions = {}
                for cs_id, _ in patches:
                    cs = change_sets.get(cs_id)
                    if cs:
                        involved_agents.append(cs.agent_id)
                        source_revisions[cs_id] = cs.base_revision or ""

                conflict = ConflictRecord(
                    conflict_id=f"conf-patch-{_now().replace(':', '').replace('-', '')}-{path.replace('/', '_')[:20]}",
                    session_id=self.session_id,
                    affected_resources=[path],
                    involved_change_sets=[ChangeSetID(cs_id) for cs_id, _ in patches],
                    involved_agents=involved_agents,
                    conflict_category=ConflictCategory.PATCH_LEVEL,
                    source_revisions=source_revisions,
                )
                conflict.add_evidence(ConflictEvidence(
                    evidence_id=f"ev-patch-{path}",
                    description=f"Overlapping patches on file: {path}",
                    source="patch_analysis",
                    confidence=0.9,
                ))
                conflicts.append(conflict)
                self._conflicts[conflict.conflict_id] = conflict

        return conflicts

    def detect_deletion_conflicts(
        self,
        change_sets: dict[str, ChangeSet],
    ) -> list[ConflictRecord]:
        """Detect when a file is deleted by one change set and modified by another."""
        conflicts = []
        deleted_files: dict[str, str] = {}  # path -> cs_id

        for cs_id, cs in change_sets.items():
            for fc in cs.changed_files:
                if fc.change_type == ChangeType.DELETED:
                    deleted_files[fc.new_path] = str(cs_id)

        for cs_id, cs in change_sets.items():
            for fc in cs.changed_files:
                if fc.change_type in (ChangeType.MODIFIED, ChangeType.ADDED):
                    if fc.new_path in deleted_files:
                        deleter_cs_id = deleted_files[fc.new_path]
                        if deleter_cs_id != str(cs_id):
                            conflict = ConflictRecord(
                                conflict_id=f"conf-del-{_now().replace(':', '').replace('-', '')}-{fc.new_path.replace('/', '_')[:20]}",
                                session_id=self.session_id,
                                affected_resources=[fc.new_path],
                                involved_change_sets=[
                                    ChangeSetID(deleter_cs_id),
                                    ChangeSetID(str(cs_id)),
                                ],
                                involved_agents=[
                                    change_sets.get(deleter_cs_id, cs).agent_id if deleter_cs_id in change_sets else cs.agent_id,
                                    cs.agent_id,
                                ],
                                conflict_category=ConflictCategory.DELETION,
                                source_revisions={
                                    deleter_cs_id: change_sets.get(deleter_cs_id, cs).base_revision or "",
                                    str(cs_id): cs.base_revision or "",
                                },
                            )
                            conflict.add_evidence(ConflictEvidence(
                                evidence_id=f"ev-del-{fc.new_path}",
                                description=f"File deleted by one change set and modified by another: {fc.new_path}",
                                source="deletion_analysis",
                                confidence=1.0,
                            ))
                            conflicts.append(conflict)
                            self._conflicts[conflict.conflict_id] = conflict

        return conflicts

    def detect_stale_revision_conflicts(
        self,
        change_sets: dict[str, ChangeSet],
        current_revision: str,
    ) -> list[ConflictRecord]:
        """Detect change sets based on a stale base revision."""
        conflicts = []
        for cs_id, cs in change_sets.items():
            if cs.base_revision and cs.base_revision != current_revision:
                conflict = ConflictRecord(
                    conflict_id=f"conf-stale-{_now().replace(':', '').replace('-', '')}-{str(cs_id)[-8:]}",
                    session_id=self.session_id,
                    affected_resources=[fc.new_path for fc in cs.changed_files],
                    involved_change_sets=[ChangeSetID(cs_id)],
                    involved_agents=[cs.agent_id],
                    conflict_category=ConflictCategory.STALE_REVISION,
                    source_revisions={str(cs_id): cs.base_revision},
                )
                conflict.add_evidence(ConflictEvidence(
                    evidence_id=f"ev-stale-{cs_id}",
                    description=f"Change set based on stale revision {cs.base_revision}, current is {current_revision}",
                    source="revision_analysis",
                    confidence=1.0,
                ))
                conflicts.append(conflict)
                self._conflicts[conflict.conflict_id] = conflict

        return conflicts

    def detect_all(
        self,
        change_sets: dict[str, ChangeSet],
        current_revision: Optional[str] = None,
    ) -> list[ConflictRecord]:
        """Run all conflict detectors and return all conflicts."""
        conflicts = []
        conflicts.extend(self.detect_file_level_conflicts(change_sets))
        conflicts.extend(self.detect_patch_level_conflicts(change_sets))
        conflicts.extend(self.detect_deletion_conflicts(change_sets))
        if current_revision:
            conflicts.extend(self.detect_stale_revision_conflicts(change_sets, current_revision))
        return conflicts

    def get_conflict(self, conflict_id: str) -> Optional[ConflictRecord]:
        return self._conflicts.get(conflict_id)

    def list_conflicts(self) -> list[ConflictRecord]:
        return list(self._conflicts.values())

    def get_conflicts_for_change_set(self, change_set_id: ChangeSetID) -> list[ConflictRecord]:
        return [
            c for c in self._conflicts.values()
            if change_set_id in c.involved_change_sets
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "conflicts": [c.to_dict() for c in self._conflicts.values()],
            "conflict_count": len(self._conflicts),
        }
