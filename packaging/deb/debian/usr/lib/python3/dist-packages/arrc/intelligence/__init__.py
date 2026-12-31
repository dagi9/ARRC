"""Project Intelligence System (PIS) — NG2 Prompt 1.

PIS gives ARRC an evidence-backed understanding of software projects. It
comprises three coordinated capabilities:

- CIS (Codebase Intelligence): repository discovery, static analysis,
  dependency analysis, and repository maps.
- PIM (Project Intelligence Model): the structured, evidence-backed model
  of a project, with provenance, confidence, freshness, and snapshots.
- EKDS (Engineering Knowledge & Decision System): architectural decisions,
  project conventions, known limitations, lessons, and reusable patterns,
  with lifecycle and conflict management.

PIS exposes a typed internal API
(:class:`arrc.intelligence.api.ProjectIntelligenceAPI`) and integrates with
the existing ARRC Orchestrator and AgentRuntime through controlled,
read-mostly interfaces. It does not introduce a second Orchestrator, MCP
server, or inference gateway.

Subsystem: ``pis`` (per the NG1 ownership matrix).
"""

from __future__ import annotations

from arrc.intelligence.api import ProjectIntelligenceAPI
from arrc.intelligence.cis import (
    CodebaseScanner,
    RepositorySafety,
    RepositoryDiscovery,
    RepositoryMap,
    FileAnalysis,
    Symbol,
    Dependency,
    PythonASTAnalyzer,
    JSTSAnalyzer,
    TextAnalyzer,
    DependencyAnalyzer,
    build_repository_map,
    detect_language,
)
from arrc.intelligence.pim import (
    ProjectFact,
    ProjectModel,
    ProjectSnapshot,
    FactCategory,
    FactFreshness,
    Provenance,
    VerificationStatus,
    compute_content_hash,
    compute_file_fingerprint,
)
from arrc.intelligence.ekds import (
    KnowledgeRecord,
    KnowledgeProvenance,
    KnowledgeCategory,
    KnowledgeLifecycle,
    KnowledgeQuery,
    KnowledgeResult,
    KnowledgeConflict,
    ConflictState,
)
from arrc.intelligence.store import PISStore, PIS_SCHEMA_VERSION

__version__ = "1.0.0-ng2-p1"

__all__ = [
    "__version__",
    "ProjectIntelligenceAPI",
    "CodebaseScanner",
    "RepositorySafety",
    "RepositoryDiscovery",
    "RepositoryMap",
    "FileAnalysis",
    "Symbol",
    "Dependency",
    "PythonASTAnalyzer",
    "JSTSAnalyzer",
    "TextAnalyzer",
    "DependencyAnalyzer",
    "build_repository_map",
    "detect_language",
    "ProjectFact",
    "ProjectModel",
    "ProjectSnapshot",
    "FactCategory",
    "FactFreshness",
    "Provenance",
    "VerificationStatus",
    "compute_content_hash",
    "compute_file_fingerprint",
    "KnowledgeRecord",
    "KnowledgeProvenance",
    "KnowledgeCategory",
    "KnowledgeLifecycle",
    "KnowledgeQuery",
    "KnowledgeResult",
    "KnowledgeConflict",
    "ConflictState",
    "PISStore",
    "PIS_SCHEMA_VERSION",
]
