"""Project Intelligence Model (PIM) — evidence-backed project understanding.

PIM is the canonical structured representation of what ARRC knows about a
software project. It is not a copy of the repository tree; it is a curated
model of facts, relationships, and uncertainty.

Every meaningful PIM fact carries evidence:
- provenance (observed / inferred / confirmed / verified / assumed),
- confidence,
- verification status,
- freshness (first observed / last verified / staleness).

A model-generated hypothesis never silently becomes a verified project fact.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.data_models import Provenance, VerificationStatus
from arrc.engineering.identifiers import ProjectID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class FactCategory(str, Enum):
    STRUCTURE = "structure"       # directories, files, modules
    SYMBOL = "symbol"             # classes, functions, imports
    DEPENDENCY = "dependency"     # import/call relationships
    ENTRY_POINT = "entry_point"   # CLI, console scripts, main
    CONFIG = "config"             # build, package, runtime config
    TEST = "test"                 # test files and targets
    LANGUAGE = "language"         # languages, frameworks
    RISK = "risk"                 # architectural risks
    DEBT = "debt"                 # technical debt observations


class FactFreshness(str, Enum):
    FRESH = "fresh"
    STALE = "stale"
    UNKNOWN = "unknown"


@dataclass
class ProjectFact:
    """A single evidence-backed fact about a project."""

    fact_id: str
    project_id: ProjectID
    category: FactCategory
    key: str                      # stable lookup key within the project
    value: Any                    # the fact content (JSON-serializable)
    provenance: Provenance = Provenance.INFERRED
    confidence: float = 0.5       # 0.0-1.0
    verification_status: VerificationStatus = VerificationStatus.PENDING
    source_file: Optional[str] = None
    source_location: Optional[str] = None  # e.g. "src/foo.py:42"
    discovery_method: str = "static_analysis"
    first_observed: str = ""
    last_verified: Optional[str] = None
    freshness: FactFreshness = FactFreshness.UNKNOWN
    version: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "project_id": str(self.project_id),
            "category": self.category.value,
            "key": self.key,
            "value": self.value,
            "provenance": self.provenance.value,
            "confidence": self.confidence,
            "verification_status": self.verification_status.value,
            "source_file": self.source_file,
            "source_location": self.source_location,
            "discovery_method": self.discovery_method,
            "first_observed": self.first_observed,
            "last_verified": self.last_verified,
            "freshness": self.freshness.value,
            "version": self.version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectFact":
        return cls(
            fact_id=data["fact_id"],
            project_id=ProjectID(data["project_id"]),
            category=FactCategory(data["category"]),
            key=data["key"],
            value=data["value"],
            provenance=Provenance(data.get("provenance", "inferred")),
            confidence=float(data.get("confidence", 0.5)),
            verification_status=VerificationStatus(
                data.get("verification_status", "pending")
            ),
            source_file=data.get("source_file"),
            source_location=data.get("source_location"),
            discovery_method=data.get("discovery_method", "static_analysis"),
            first_observed=data.get("first_observed", _now()),
            last_verified=data.get("last_verified"),
            freshness=FactFreshness(data.get("freshness", "unknown")),
            version=int(data.get("version", 1)),
        )

    def is_stale(self) -> bool:
        return self.freshness == FactFreshness.STALE

    def is_verified(self) -> bool:
        return self.verification_status == VerificationStatus.PASSED


@dataclass
class ProjectModel:
    """The structured model of a project's current understanding."""

    project_id: ProjectID
    project_name: str
    facts: dict[str, ProjectFact] = field(default_factory=dict)  # key -> fact
    facts_by_category: dict[str, list[str]] = field(
        default_factory=dict
    )  # category -> [fact_id]
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    analysis_version: int = 1
    repository_fingerprint: Optional[str] = None
    complete: bool = False

    def add_fact(self, fact: ProjectFact) -> None:
        self.facts[fact.key] = fact
        cat = fact.category.value
        self.facts_by_category.setdefault(cat, [])
        if fact.fact_id not in self.facts_by_category[cat]:
            self.facts_by_category[cat].append(fact.fact_id)
        self.updated_at = _now()

    def get_fact(self, key: str) -> Optional[ProjectFact]:
        return self.facts.get(key)

    def facts_by_cat(self, category: FactCategory) -> list[ProjectFact]:
        ids = self.facts_by_category.get(category.value, [])
        return [self.facts[i] for i in ids if i in self.facts]

    def verified_facts(self) -> list[ProjectFact]:
        return [f for f in self.facts.values() if f.is_verified()]

    def stale_facts(self) -> list[ProjectFact]:
        return [f for f in self.facts.values() if f.is_stale()]

    def uncertain_facts(self) -> list[ProjectFact]:
        return [f for f in self.facts.values() if f.confidence < 0.6]

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": str(self.project_id),
            "project_name": self.project_name,
            "fact_count": len(self.facts),
            "facts": {k: f.to_dict() for k, f in self.facts.items()},
            "facts_by_category": self.facts_by_category,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "analysis_version": self.analysis_version,
            "repository_fingerprint": self.repository_fingerprint,
            "complete": self.complete,
        }


@dataclass
class ProjectSnapshot:
    """A versioned, reproducible snapshot of project intelligence."""

    snapshot_id: str
    project_id: ProjectID
    repository_fingerprint: Optional[str]
    analysis_version: int
    created_at: str
    fact_count: int
    categories: list[str] = field(default_factory=list)
    completeness: float = 0.0
    known_limitations: list[str] = field(default_factory=list)
    source_fact_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "snapshot_id": self.snapshot_id,
            "project_id": str(self.project_id),
            "repository_fingerprint": self.repository_fingerprint,
            "analysis_version": self.analysis_version,
            "created_at": self.created_at,
            "fact_count": self.fact_count,
            "categories": self.categories,
            "completeness": self.completeness,
            "known_limitations": self.known_limitations,
            "source_fact_ids": self.source_fact_ids,
        }


# ---------------------------------------------------------------------------
# Freshness / invalidation helpers
# ---------------------------------------------------------------------------


def compute_content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def compute_file_fingerprint(file_path: str) -> Optional[str]:
    """Fingerprint a file by content hash + size + mtime (best effort)."""
    try:
        import os
        stat = os.stat(file_path)
        with open(file_path, "rb") as f:
            content_hash = hashlib.sha256(f.read()).hexdigest()
        return hashlib.sha256(
            f"{file_path}:{stat.st_size}:{stat.st_mtime}:{content_hash}".encode()
        ).hexdigest()
    except OSError:
        return None
