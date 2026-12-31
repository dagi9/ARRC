"""Adaptive Workflow Engine (AWE) — NG3 Prompt 1.

AWE determines how ARRC should accomplish an objective by selecting,
composing, validating, and adapting workflows based on task
characteristics and execution evidence. It answers:

    HOW should ARRC accomplish the objective?

AWE comprises:
- WorkClassification — structured classification of an engineering
  objective (category, complexity, scope, uncertainty, risk, etc.).
- WorkflowPattern — reusable, versioned workflow pattern templates.
- WorkflowGraph — typed, structured workflow graph with nodes,
  dependencies, guards, checkpoints, and verification gates.
- WorkflowPlanner — plans workflows from specifications, classifies work,
  selects and composes patterns, validates graphs, and adapts based on
  execution evidence.
- AdaptationEngine — evidence-driven adaptation decisions with provenance.
- Persistence — SQLite store (additive migrations v36+) layered on the
  existing ARRC database.
- Observability — event emission via the existing ARRC EventRecorder.

AWE proposes and maintains workflow plans. The Orchestrator remains the
execution authority; AWE does not independently execute agents.

AWE integrates with PIS (project intelligence), ACTIS (capability/tool
contracts), ResourceGovernor (resource constraints), and the Orchestrator
(execution authority).

Subsystem: ``awe`` (per the NG1 ownership matrix).
"""

from __future__ import annotations

from arrc.awe.adaptation import (
    AdaptationDecision,
    AdaptationEngine,
    AdaptationRecord,
    AdaptationTrigger,
    adapt_for_capability_unavailable,
    adapt_for_test_failure,
)
from arrc.awe.classification import (
    WorkClassifier,
    WorkClassification,
    OBJECTIVE_TO_WORK_CATEGORY,
    ComplexityLevel,
    ScopeSize,
    UncertaintyLevel,
    VerificationRequirement,
    WorkCategory,
)
from arrc.awe.events import AWEEventEmitter
from arrc.awe.graph import (
    Guard,
    WorkflowGraph,
    WorkflowNode,
    NodeStatus,
    WorkflowStatus,
)
from arrc.awe.integration import AWEOrchestratorAdapter
from arrc.awe.patterns import (
    BUILTIN_PATTERNS,
    WorkflowPattern,
    get_pattern,
    list_patterns,
    patterns_for_category,
    bug_fix_pattern,
    documentation_pattern,
    feature_implementation_pattern,
    greenfield_pattern,
    refactoring_pattern,
    security_remediation_pattern,
    testing_pattern,
)
from arrc.awe.persistence import AWEStore, AWE_SCHEMA_VERSION
from arrc.awe.planner import WorkflowPlanner

__version__ = "1.0.0-ng3-p1"

__all__ = [
    "__version__",
    "WorkflowPlanner",
    "WorkflowGraph",
    "WorkflowNode",
    "NodeStatus",
    "WorkflowStatus",
    "WorkClassification",
    "WorkClassifier",
    "OBJECTIVE_TO_WORK_CATEGORY",
    "ComplexityLevel",
    "ScopeSize",
    "UncertaintyLevel",
    "VerificationRequirement",
    "WorkCategory",
    "WorkflowPattern",
    "BUILTIN_PATTERNS",
    "get_pattern",
    "list_patterns",
    "patterns_for_category",
    "bug_fix_pattern",
    "feature_implementation_pattern",
    "greenfield_pattern",
    "refactoring_pattern",
    "testing_pattern",
    "documentation_pattern",
    "security_remediation_pattern",
    "AdaptationEngine",
    "AdaptationDecision",
    "AdaptationRecord",
    "AdaptationTrigger",
    "adapt_for_test_failure",
    "adapt_for_capability_unavailable",
    "AWEOrchestratorAdapter",
    "AWEStore",
    "AWE_SCHEMA_VERSION",
    "AWEEventEmitter",
]
