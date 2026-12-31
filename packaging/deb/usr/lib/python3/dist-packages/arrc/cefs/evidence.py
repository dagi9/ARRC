"""CEFS — Verification Evidence model.

Every verification result must preserve sufficient evidence to explain the
outcome. Evidence is durable, traceable, and clearly distinguishes real,
mocked, simulated, and externally verified results.

Evidence must never represent a skipped, mocked, simulated, or inconclusive
verification as a real passing test.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EvidenceSource(str, Enum):
    """Source of verification evidence."""

    REAL = "real"               # actual tool execution
    MOCKED = "mocked"           # simulated for testing
    SIMULATED = "simulated"     # modeled, not executed
    EXTERNAL = "external"       # externally verified
    UNAVAILABLE = "unavailable" # could not be obtained


class EvidenceFreshness(str, Enum):
    """Freshness of evidence relative to code changes."""

    FRESH = "fresh"             # evidence matches current code revision
    STALE = "stale"             # code has changed since evidence was gathered
    UNKNOWN = "unknown"         # freshness cannot be determined


@dataclass
class VerificationEvidence:
    """Durable verification evidence record.

    Every verification result must preserve sufficient evidence to explain
    the outcome. Evidence is traceable to the actual code revision or
    change set it verifies.
    """

    evidence_id: str
    verification_run_id: str
    plan_id: str
    gate_id: str
    project_id: str
    objective_id: str
    task_id: Optional[str] = None
    change_set_id: Optional[str] = None
    tool_name: str = ""
    tool_version: Optional[str] = None
    execution_environment: str = ""
    start_timestamp: str = field(default_factory=_now)
    completion_timestamp: Optional[str] = None
    exit_status: Optional[int] = None
    normalized_result: str = ""  # PASSED / FAILED / BLOCKED / SKIPPED / INCONCLUSIVE / NOT_APPLICABLE
    relevant_output: str = ""
    failure_details: Optional[str] = None
    artifact_refs: list[str] = field(default_factory=list)
    provenance: dict[str, Any] = field(default_factory=dict)
    source: EvidenceSource = EvidenceSource.REAL
    confidence: float = 1.0  # 0.0 to 1.0
    freshness: EvidenceFreshness = EvidenceFreshness.FRESH
    is_real_execution: bool = True
    created_at: str = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_passed(self) -> bool:
        return self.normalized_result == "PASSED"

    def is_failed(self) -> bool:
        return self.normalized_result == "FAILED"

    def is_blocked(self) -> bool:
        return self.normalized_result == "BLOCKED"

    def is_skipped(self) -> bool:
        return self.normalized_result == "SKIPPED"

    def is_inconclusive(self) -> bool:
        return self.normalized_result == "INCONCLUSIVE"

    def is_not_applicable(self) -> bool:
        return self.normalized_result == "NOT_APPLICABLE"

    def is_real(self) -> bool:
        """True only if this is real tool execution (not mocked/simulated)."""
        return self.source == EvidenceSource.REAL and self.is_real_execution

    def is_stale(self) -> bool:
        return self.freshness == EvidenceFreshness.STALE

    def mark_stale(self) -> None:
        self.freshness = EvidenceFreshness.STALE

    def mark_fresh(self) -> None:
        self.freshness = EvidenceFreshness.FRESH

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "verification_run_id": self.verification_run_id,
            "plan_id": self.plan_id,
            "gate_id": self.gate_id,
            "project_id": self.project_id,
            "objective_id": self.objective_id,
            "task_id": self.task_id,
            "change_set_id": self.change_set_id,
            "tool_name": self.tool_name,
            "tool_version": self.tool_version,
            "execution_environment": self.execution_environment,
            "start_timestamp": self.start_timestamp,
            "completion_timestamp": self.completion_timestamp,
            "exit_status": self.exit_status,
            "normalized_result": self.normalized_result,
            "relevant_output": self.relevant_output,
            "failure_details": self.failure_details,
            "artifact_refs": self.artifact_refs,
            "provenance": self.provenance,
            "source": self.source.value,
            "confidence": self.confidence,
            "freshness": self.freshness.value,
            "is_real_execution": self.is_real_execution,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "VerificationEvidence":
        return cls(
            evidence_id=data["evidence_id"],
            verification_run_id=data["verification_run_id"],
            plan_id=data["plan_id"],
            gate_id=data["gate_id"],
            project_id=data["project_id"],
            objective_id=data["objective_id"],
            task_id=data.get("task_id"),
            change_set_id=data.get("change_set_id"),
            tool_name=data.get("tool_name", ""),
            tool_version=data.get("tool_version"),
            execution_environment=data.get("execution_environment", ""),
            start_timestamp=data.get("start_timestamp", _now()),
            completion_timestamp=data.get("completion_timestamp"),
            exit_status=data.get("exit_status"),
            normalized_result=data.get("normalized_result", ""),
            relevant_output=data.get("relevant_output", ""),
            failure_details=data.get("failure_details"),
            artifact_refs=list(data.get("artifact_refs", [])),
            provenance=data.get("provenance", {}),
            source=EvidenceSource(data.get("source", "real")),
            confidence=float(data.get("confidence", 1.0)),
            freshness=EvidenceFreshness(data.get("freshness", "fresh")),
            is_real_execution=bool(data.get("is_real_execution", True)),
            created_at=data.get("created_at", _now()),
            metadata=data.get("metadata", {}),
        )
