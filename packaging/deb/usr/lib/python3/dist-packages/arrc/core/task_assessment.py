"""Task complexity assessment engine for ARRC M9.3.

Assesses an incoming task across scope, technical complexity, dependency
complexity, capability requirements, risk, parallelization potential, and
coordination overhead. Produces a bounded, explainable TaskAssessment that
feeds decomposition and delegation decisions.

All scoring is deterministic and rule-based (no model inference), preserving
the strict $0 inference policy. Every score is tagged with its information
lineage: measured, inferred, or unavailable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ComplexityLevel(str, Enum):
    SIMPLE = "simple"
    MODERATE = "moderate"
    COMPLEX = "complex"


class InfoLineage(str, Enum):
    MEASURED = "measured"    # directly observed/counted
    INFERRED = "inferred"    # derived from heuristics/keywords
    UNAVAILABLE = "unavailable"  # not instrumented / cannot determine


@dataclass
class DimensionScore:
    """A single bounded assessment dimension with lineage and rationale."""

    name: str
    value: int           # 0..100
    lineage: InfoLineage
    rationale: str


@dataclass
class TaskAssessment:
    """Structured explainable assessment of a task."""

    task_id: str
    assessment_version: str = "1.0"
    complexity_score: int = 0            # 0..100 aggregate
    complexity_level: ComplexityLevel = ComplexityLevel.SIMPLE
    scope_score: int = 0                 # 0..100
    technical_score: int = 0             # 0..100
    dependency_score: int = 0            # 0..100
    risk_score: int = 0                  # 0..100
    parallelization_score: int = 0       # 0..100 (higher = more parallelizable)
    coordination_cost: int = 0           # 0..100 (higher = more overhead)
    required_capabilities: list[str] = field(default_factory=list)
    estimated_workstreams: int = 1
    confidence: float = 0.0              # 0.0..1.0
    correlation_id: str = ""             # trace key across parent/subtasks
    evidence: dict[str, str] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "assessment_version": self.assessment_version,
            "complexity_score": self.complexity_score,
            "complexity_level": self.complexity_level.value,
            "scope_score": self.scope_score,
            "technical_score": self.technical_score,
            "dependency_score": self.dependency_score,
            "risk_score": self.risk_score,
            "parallelization_score": self.parallelization_score,
            "coordination_cost": self.coordination_cost,
            "required_capabilities": self.required_capabilities,
            "estimated_workstreams": self.estimated_workstreams,
            "confidence": self.confidence,
            "evidence": self.evidence,
            "reasons": self.reasons,
            "warnings": self.warnings,
        }


# ------------------------------------------------------------------
# Scoring bounds and thresholds
# ------------------------------------------------------------------

_MIN = 0
_MAX = 100

# Complexity level thresholds on the aggregate complexity_score.
_LEVEL_SIMPLE_MAX = 30
_LEVEL_MODERATE_MAX = 65

# Parallelization strategy thresholds (on parallelization_score).
_PARALLEL_HIGH = 60
_PARALLEL_LOW = 30

# Capability keywords that imply a supported agent capability.
_CAPABILITY_KEYWORDS: list[tuple[list[str], str]] = [
    (["write", "create", "build", "generate", "file", "deliverable"], "file_write"),
    (["read", "inspect", "view", "open", "cat"], "file_read"),
    (["bash", "command", "execute", "run", "shell"], "bash.execute"),
    (["test", "verify", "validate", "qa", "review"], "testing"),
    (["document", "readme", "docstring", "comment"], "documentation"),
    (["security", "audit", "compliance", "permission"], "security_review"),
    (["architect", "design", "refactor", "structure"], "architecture_analysis"),
    (["debug", "fix", "patch", "resolve"], "debugging"),
    (["plan", "decompose", "strategy", "roadmap"], "planning"),
]


def _clamp(value: int, lo: int = _MIN, hi: int = _MAX) -> int:
    return max(lo, min(hi, value))


def _count_words(text: str) -> int:
    return len([t for t in re.split(r"\s+", text.strip()) if t])


def _contains_any(text: str, keywords: list[str]) -> bool:
    lower = text.lower()
    return any(kw in lower for kw in keywords)


def _infer_capabilities(objective: str) -> list[str]:
    """Infer required capabilities from objective text (inferred lineage)."""
    caps: list[str] = []
    lower = objective.lower()
    for keywords, cap in _CAPABILITY_KEYWORDS:
        if any(kw in lower for kw in keywords) and cap not in caps:
            caps.append(cap)
    return caps


class TaskAssessor:
    """Deterministic task complexity assessor.

    Scores each dimension on a bounded 0..100 scale using keyword heuristics
    and structural cues. No model inference is used.
    """

    def __init__(self) -> None:
        self._assessment_counter = 0

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def assess(
        self,
        task_id: str,
        objective: str,
        context: dict[str, Any] | None = None,
    ) -> TaskAssessment:
        """Assess a task objective and return a bounded TaskAssessment.

        context may contain:
          - expected_files: int | None   (file impact hint, inferred)
          - subsystems: list[str] | None (interacting subsystems, measured if provided)
          - dependencies: list[str] | None (task dependencies, measured)
          - acceptance_criteria: list[str] | None
          - workspace_inspected: bool    (whether file impact was actually measured)
        """
        context = context or {}
        self._assessment_counter += 1
        assessment_id = f"assess-{self._assessment_counter:03d}"

        objective = (objective or "").strip()
        word_count = _count_words(objective)

        # ---- Scope (inferred from length/deliverables; measured if file hint given) ----
        scope_raw, scope_rationale, scope_lineage, scope_warn = self._score_scope(
            objective, word_count, context
        )

        # ---- Technical complexity (inferred from keywords/structural cues) ----
        tech_raw, tech_rationale, tech_lineage = self._score_technical(objective)

        # ---- Dependency complexity (measured if deps provided, else inferred) ----
        dep_raw, dep_rationale, dep_lineage, dep_warn = self._score_dependency(context)

        # ---- Capability requirements (inferred; only supported capabilities) ----
        required_caps = _infer_capabilities(objective)
        cap_rationale = (
            f"Inferred {len(required_caps)} supported capability(ies) from "
            f"objective keywords: {', '.join(required_caps) if required_caps else 'none'}"
        )

        # ---- Risk (inferred from keywords + dependency + scope) ----
        risk_raw, risk_rationale = self._score_risk(objective, scope_raw, dep_raw, required_caps)

        # ---- Parallelization potential (inferred from independent work cues) ----
        par_raw, par_rationale = self._score_parallelization(objective, dep_raw, required_caps)

        # ---- Coordination overhead (inferred from agents/teams/files) ----
        coord_raw, coord_rationale = self._score_coordination(
            scope_raw, tech_raw, dep_raw, required_caps, context
        )

        # ---- Aggregate complexity score (bounded weighted blend) ----
        complexity_score = _clamp(
            round(
                0.25 * scope_raw
                + 0.25 * tech_raw
                + 0.20 * dep_raw
                + 0.15 * risk_raw
                + 0.10 * par_raw
                + 0.05 * coord_raw
            )
        )

        if complexity_score <= _LEVEL_SIMPLE_MAX:
            complexity_level = ComplexityLevel.SIMPLE
        elif complexity_score <= _LEVEL_MODERATE_MAX:
            complexity_level = ComplexityLevel.MODERATE
        else:
            complexity_level = ComplexityLevel.COMPLEX

        # ---- Estimated workstreams (bounded 1..7, derived from parallelization + scope) ----
        estimated_workstreams = self._estimate_workstreams(
            complexity_level, par_raw, scope_raw, context
        )

        # ---- Confidence (based on how much info is measured vs inferred) ----
        measured_dims = sum(
            1
            for ln in (scope_lineage, tech_lineage, dep_lineage)
            if ln == InfoLineage.MEASURED
        )
        confidence = round(0.5 + 0.15 * measured_dims + 0.1 * (1 if required_caps else 0), 2)
        confidence = max(0.0, min(1.0, confidence))

        # ---- Reasons and warnings ----
        reasons: list[str] = []
        reasons.append(
            f"Complexity score {complexity_score}/100 -> {complexity_level.value}: "
            f"scope {scope_raw}, technical {tech_raw}, dependency {dep_raw}, "
            f"risk {risk_raw}, parallelization {par_raw}, coordination {coord_raw}."
        )
        reasons.append(scope_rationale)
        reasons.append(tech_rationale)
        reasons.append(dep_rationale)
        reasons.append(cap_rationale)
        reasons.append(risk_rationale)
        reasons.append(par_rationale)
        reasons.append(coord_rationale)

        warnings: list[str] = []
        if scope_warn:
            warnings.append(scope_warn)
        if dep_warn:
            warnings.append(dep_warn)
        if not required_caps:
            warnings.append(
                "No supported capability inferred; task may require investigation before delegation."
            )
        if complexity_level == ComplexityLevel.COMPLEX and estimated_workstreams > 3:
            warnings.append(
                "High complexity with multiple workstreams; consider sequential integration subtask."
            )
        if confidence < 0.6:
            warnings.append(
                "Low assessment confidence; prefer direct execution or investigation first."
            )

        # ---- Evidence (lineage-tagged) ----
        evidence: dict[str, str] = {}
        evidence["scope"] = f"{scope_lineage.value}: {scope_rationale}"
        evidence["technical"] = f"{tech_lineage.value}: {tech_rationale}"
        evidence["dependency"] = f"{dep_lineage.value}: {dep_rationale}"
        evidence["capabilities"] = f"inferred: {cap_rationale}"
        evidence["risk"] = f"inferred: {risk_rationale}"
        evidence["parallelization"] = f"inferred: {par_rationale}"
        evidence["coordination"] = f"inferred: {coord_rationale}"
        evidence["word_count"] = f"measured: {word_count} words in objective"
        evidence["objective_length"] = f"measured: {len(objective)} characters"

        assessment = TaskAssessment(
            task_id=task_id,
            complexity_score=complexity_score,
            complexity_level=complexity_level,
            scope_score=scope_raw,
            technical_score=tech_raw,
            dependency_score=dep_raw,
            risk_score=risk_raw,
            parallelization_score=par_raw,
            coordination_cost=coord_raw,
            required_capabilities=required_caps,
            estimated_workstreams=estimated_workstreams,
            confidence=confidence,
            evidence=evidence,
            reasons=reasons,
            warnings=warnings,
        )
        return assessment

    # ------------------------------------------------------------------
    # Dimension scorers
    # ------------------------------------------------------------------

    def _score_scope(
        self,
        objective: str,
        word_count: int,
        context: dict[str, Any],
    ) -> tuple[int, str, InfoLineage, str | None]:
        """Scope: breadth of changes and expected file impact.

        Measured when expected_files/workspace_inspected provided;
        otherwise inferred from length and deliverable keywords.
        """
        warn: str | None = None
        score = 0
        parts: list[str] = []

        expected_files = context.get("expected_files")
        workspace_inspected = bool(context.get("workspace_inspected"))

        if expected_files is not None and isinstance(expected_files, int):
            # Measured lineage.
            score = _clamp(min(expected_files * 15, 100))
            lineage = InfoLineage.MEASURED
            parts.append(f"expected file impact {expected_files}")
            if not workspace_inspected:
                warn = "File impact not verified by workspace inspection."
        else:
            # Inferred lineage from length + deliverable cues.
            length_score = _clamp(min(word_count * 2, 60))
            deliverable_bonus = 0
            if _contains_any(objective, ["containing", "and", "plus", "also"]):
                deliverable_bonus = 20
            score = _clamp(length_score + deliverable_bonus)
            lineage = InfoLineage.INFERRED
            parts.append(f"{word_count} words; deliverable cues present: {deliverable_bonus > 0}")
            warn = (
                "Scope inferred from objective text; file impact not measured."
                if not workspace_inspected
                else None
            )

        rationale = "; ".join(parts) if parts else "no scope cues detected"
        return score, rationale, lineage, warn

    def _score_technical(self, objective: str) -> tuple[int, str, InfoLineage]:
        """Technical complexity: interacting subsystems, algorithms, integration."""
        score = 0
        cues: list[str] = []
        lower = objective.lower()

        subsystem_kw = ["api", "database", "ui", "frontend", "backend", "cache",
                        "queue", "auth", "payment", "external", "third-party",
                        "microservice", "service", "layer", "module"]
        subsystem_hits = sum(1 for kw in subsystem_kw if kw in lower)
        score += _clamp(subsystem_hits * 12)
        if subsystem_hits:
            cues.append(f"{subsystem_hits} subsystem keywords")

        algo_kw = ["algorithm", "sort", "search", "graph", "tree", "dynamic",
                   "recursion", "optimization", "crypt", "compression"]
        if _contains_any(objective, algo_kw):
            score += 20
            cues.append("algorithmic difficulty cues")

        integ_kw = ["integrate", "connect", "interface", "protocol", "sdk",
                    "library", "framework", "migrate", "import", "export"]
        if _contains_any(objective, integ_kw):
            score += 15
            cues.append("integration difficulty cues")

        score = _clamp(score)
        rationale = "; ".join(cues) if cues else "no technical complexity cues"
        return score, rationale, InfoLineage.INFERRED

    def _score_dependency(
        self, context: dict[str, Any]
    ) -> tuple[int, str, InfoLineage, str | None]:
        """Dependency complexity: count, depth, sequential requirements.

        Measured when dependencies provided; otherwise low/inferred.
        """
        warn: str | None = None
        deps = context.get("dependencies")
        if deps is not None and isinstance(deps, list):
            lineage = InfoLineage.MEASURED
            count = len(deps)
            score = _clamp(count * 18)
            rationale = f"{count} declared dependency(ies)"
            if count > 4:
                warn = "High dependency count; sequential execution likely required."
        else:
            lineage = InfoLineage.INFERRED
            score = 10  # baseline assumption of some dependency
            rationale = "no explicit dependencies declared; baseline assumed"
        return score, rationale, lineage, warn

    def _score_risk(
        self,
        objective: str,
        scope_score: int,
        dep_score: int,
        required_caps: list[str],
    ) -> tuple[int, str]:
        """Risk: conflicting modifications, breaking changes, data/security."""
        score = 0
        cues: list[str] = []
        lower = objective.lower()

        if _contains_any(objective, ["delete", "remove", "drop", "truncate", "reset"]):
            score += 25
            cues.append("destructive operation cues")
        if _contains_any(objective, ["migrate", "schema", "database", "data"]):
            score += 20
            cues.append("data integrity implications")
        if _contains_any(objective, ["security", "auth", "permission", "credential", "secret"]):
            score += 20
            cues.append("security implications")
        if scope_score > 60:
            score += 15
            cues.append("large scope increases breaking-change potential")
        if dep_score > 40:
            score += 15
            cues.append("dependency depth raises conflict risk")
        if "security_review" in required_caps:
            score += 10
            cues.append("explicit security review required")

        score = _clamp(score)
        rationale = "; ".join(cues) if cues else "no specific risk cues"
        return score, rationale

    def _score_parallelization(
        self,
        objective: str,
        dep_score: int,
        required_caps: list[str],
    ) -> tuple[int, str]:
        """Parallelization potential: independent workstreams, low shared-file contention.

        Higher score = more parallelizable.
        """
        score = 60  # baseline: assume some parallelism possible
        cues: list[str] = []
        lower = objective.lower()

        # Independent module cues raise parallelization.
        indep_kw = ["module", "component", "separate", "independent", "standalone",
                    "each", "individual", "per"]
        indep_hits = sum(1 for kw in indep_kw if kw in lower)
        score += _clamp(indep_hits * 10)
        if indep_hits:
            cues.append("independent workstream cues")

        # High dependency depth lowers parallelization.
        if dep_score > 50:
            score -= 25
            cues.append("high dependency depth limits parallelism")
        elif dep_score > 20:
            score -= 10

        # Shared-interface cues lower parallelization.
        if _contains_any(objective, ["shared", "common", "interface", "api", "contract"]):
            score -= 10
            cues.append("shared interface dependency")

        score = _clamp(score)
        rationale = "; ".join(cues) if cues else "baseline parallelization assumed"
        return score, rationale

    def _score_coordination(
        self,
        scope_score: int,
        tech_score: int,
        dep_score: int,
        required_caps: list[str],
        context: dict[str, Any],
    ) -> tuple[int, str]:
        """Coordination overhead: delegation + communication + integration cost.

        Higher score = more overhead.
        """
        score = 20  # baseline coordination overhead
        cues: list[str] = []

        # More capabilities / roles -> more coordination.
        score += min(len(required_caps) * 5, 25)
        if required_caps:
            cues.append(f"{len(required_caps)} capability(ies) to coordinate")

        # Integration complexity raises coordination.
        if tech_score > 50:
            score += 15
            cues.append("high technical integration cost")
        if dep_score > 40:
            score += 15
            cues.append("dependency synchronization cost")
        if scope_score > 60:
            score += 10
            cues.append("broad scope coordination cost")

        score = _clamp(score)
        rationale = "; ".join(cues) if cues else "baseline coordination overhead"
        return score, rationale

    def _estimate_workstreams(
        self,
        complexity_level: ComplexityLevel,
        par_score: int,
        scope_score: int,
        context: dict[str, Any],
    ) -> int:
        """Estimate bounded workstreams (1..7). Complex tasks get fewer to
        respect the 7-agent cap and coordination cost."""
        if complexity_level == ComplexityLevel.SIMPLE:
            base = 1
        elif complexity_level == ComplexityLevel.MODERATE:
            base = 2
        else:
            base = 3

        if par_score >= _PARALLEL_HIGH:
            base += 1
        if scope_score > 60:
            base += 1

        # Hard cap at 7 total agents including orchestrator concept; leave
        # headroom so orchestrator + QA + agents fit within 7.
        return _clamp(base, 1, 5)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()
