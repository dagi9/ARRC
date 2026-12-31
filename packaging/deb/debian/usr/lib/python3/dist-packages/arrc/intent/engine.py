"""Intent Engineering System — intent processing pipeline.

Converts natural-language objectives into structured, validated,
traceable EngineeringSpecification instances.

Pipeline stages:
1. Objective ingestion (validate input, record provenance)
2. Context acquisition (retrieve PIS project intelligence where applicable)
3. Requirement extraction (distinguish stated vs inferred)
4. Constraint identification (technical / operational / resource / security)
5. Ambiguity detection (identify missing information)
6. Assumption generation (mark assumptions as unconfirmed)
7. Acceptance criteria construction
8. Risk and dependency identification
9. Specification validation
10. Readiness assessment

PIS is used to retrieve repository and project context when applicable.
IES never executes engineering tasks and never bypasses security.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.engineering.identifiers import ObjectiveID, ProjectID

from arrc.intent.clarification import (
    ClarificationNeed,
    ClarificationPolicy,
    ClarificationSession,
)
from arrc.intent.modes import (
    InteractionMode,
    ModeConfiguration,
    ModeDecision,
    ModeResult,
    ModeSelector,
)
from arrc.intent.specification import (
    ApprovalStatus,
    Assumption,
    Constraint,
    EngineeringSpecification,
    Requirement,
    Risk,
    SpecificationCategory,
    Unknown,
    VALID_SPEC_TRANSITIONS,
    _now,
    _new_id,
)

# Avoid a hard import cycle: PIS API is imported lazily inside methods.


class IntentEngine:
    """Processes user objectives into EngineeringSpecifications."""

    def __init__(
        self,
        pis_api=None,
        policy: Optional[ClarificationPolicy] = None,
        mode_selector: Optional[ModeSelector] = None,
        default_mode: InteractionMode = InteractionMode.GUIDED,
    ) -> None:
        self.pis_api = pis_api
        self.policy = policy or ClarificationPolicy()
        self.mode_selector = mode_selector or ModeSelector(
            default_mode=default_mode
        )
        self._specifications: dict[str, EngineeringSpecification] = {}
        self._sessions: dict[str, ClarificationSession] = {}
        self._objective_to_spec: dict[str, str] = {}  # objective hash -> spec id

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def process_objective(
        self,
        objective: str,
        mode: Optional[InteractionMode] = None,
        project_id: Optional[ProjectID] = None,
        explicit_mode: Optional[InteractionMode] = None,
        correlation_id: Optional[str] = None,
    ) -> ModeResult:
        """Process a user objective end-to-end.

        Returns a ModeResult containing the specification id and any
        clarification questions that need user answers.
        """
        if not objective or not objective.strip():
            raise ValueError("Objective must be a non-empty string")
        objective = objective.strip()

        # 1. Ingestion: record the raw objective.
        objective_id = ObjectiveID.generate()

        # 2. Context acquisition: retrieve PIS project intelligence.
        project_context: dict[str, Any] = {}
        pis_evidence: list[str] = []
        if self.pis_api is not None and project_id is not None:
            try:
                context = self.pis_api.get_context_for_task(
                    project_id=project_id,
                    objective=objective,
                    context_budget=8,
                )
                project_context = {
                    "symbols": context.get("symbols", []),
                    "facts": context.get("facts", []),
                    "relevant_tests": context.get("relevant_tests", []),
                    "warnings": context.get("warnings", []),
                }
                pis_evidence = [
                    f"PIS context retrieved for project {project_id}"
                ]
            except Exception:
                # PIS is best-effort; never block intent processing.
                pis_evidence = ["PIS context unavailable"]

        # 3-8. Build the specification.
        spec = self._build_specification(
            objective=objective,
            objective_id=objective_id,
            project_id=project_id,
            project_context=project_context,
            pis_evidence=pis_evidence,
        )
        self._specifications[str(spec.specification_id)] = spec
        self._objective_to_spec[objective] = str(spec.specification_id)

        # 9. Select interaction mode.
        ambiguity_score = self._compute_ambiguity_score(spec)
        decision = self.mode_selector.select(
            objective=objective,
            ambiguity_score=ambiguity_score,
            explicit_mode=explicit_mode,
        )
        selected_mode = decision.selected_mode if mode is None else mode
        config = self.mode_selector.config_for(selected_mode)

        # 10. Apply mode-specific behavior.
        result = self._apply_mode(
            spec=spec,
            mode=selected_mode,
            config=config,
            decision=decision,
        )

        return result

    # ------------------------------------------------------------------
    # Internal pipeline stages
    # ------------------------------------------------------------------

    def _build_specification(
        self,
        objective: str,
        objective_id: ObjectiveID,
        project_id: Optional[ProjectID],
        project_context: dict[str, Any],
        pis_evidence: list[str],
    ) -> EngineeringSpecification:
        """Build a specification from an objective and context."""

        # Categorize the objective (deterministic heuristics).
        category = self._categorize_objective(objective)

        # Extract stated requirements (from the objective text).
        stated = self._extract_stated_requirements(objective)

        # Infer additional requirements from context / patterns.
        inferred = self._infer_requirements(objective, project_context)

        # Identify constraints.
        constraints = self._identify_constraints(objective, project_context)

        # Detect ambiguity / unknowns.
        unknowns = self._detect_unknowns(objective, stated, inferred)

        # Generate assumptions (always marked as requiring confirmation).
        assumptions = self._generate_assumptions(objective, stated, inferred)

        # Build acceptance criteria.
        acceptance = self._build_acceptance_criteria(stated, inferred)

        # Identify expected deliverables.
        deliverables = self._identify_deliverables(objective, stated)

        # Identify risks.
        risks = self._identify_risks(objective, constraints, unknowns)

        # Compute overall confidence.
        confidence = self._compute_confidence(
            stated, inferred, unknowns, assumptions, project_context
        )

        spec = EngineeringSpecification(
            specification_id=str(objective_id),
            original_objective=objective,
            normalized_objective=self._normalize_objective(objective),
            project_id=project_id,
            objective_category=category,
            requested_outcome=objective,
            functional_requirements=stated.get("functional", []),
            non_functional_requirements=stated.get("non_functional", []),
            technical_constraints=constraints.get("technical", []),
            operational_constraints=constraints.get("operational", []),
            user_preferences=project_context.get("user_preferences", {}),
            acceptance_criteria=acceptance,
            expected_deliverables=deliverables,
            dependencies=[],
            assumptions=assumptions,
            unresolved_questions=unknowns,
            identified_risks=risks,
            scope_boundaries={},
            confidence=confidence,
            provenance="intent_engine",
            version=1,
            approval_status=ApprovalStatus.DRAFT,
        )

        # Record provenance sources.
        provenance_parts = ["intent_engine"]
        if pis_evidence:
            provenance_parts.extend(pis_evidence)
        spec.provenance = "; ".join(provenance_parts)

        return spec

    # ------------------------------------------------------------------
    # Deterministic analysis helpers (no model inference)
    # ------------------------------------------------------------------

    def _categorize_objective(self, objective: str) -> SpecificationCategory:
        lower = objective.lower()
        if any(k in lower for k in ["bug", "fix", "error", "issue", "crash"]):
            return SpecificationCategory.BUG_FIX
        if any(k in lower for k in ["create", "build", "new", "greenfield", "from scratch"]):
            return SpecificationCategory.GREENFIELD_DEVELOPMENT
        if any(k in lower for k in ["refactor", "restructure", "reorganize"]):
            return SpecificationCategory.REFACTORING
        if any(k in lower for k in ["test", "testing", "qa", "verify"]):
            return SpecificationCategory.TESTING
        if any(k in lower for k in ["doc", "documentation", "readme"]):
            return SpecificationCategory.DOCUMENTATION
        if any(k in lower for k in ["security", "vulnerability", "auth", "permission"]):
            return SpecificationCategory.SECURITY_REMEDIATION
        if any(k in lower for k in ["performance", "speed", "optimize", "slow"]):
            return SpecificationCategory.PERFORMANCE_OPTIMIZATION
        if any(k in lower for k in ["integrate", "integration", "connect", "api"]):
            return SpecificationCategory.INTEGRATION_WORK
        if any(k in lower for k in ["investigate", "diagnose", "debug", "why"]):
            return SpecificationCategory.INVESTIGATION_DIAGNOSIS
        if any(k in lower for k in ["feature", "implement", "add", "support"]):
            return SpecificationCategory.FEATURE_IMPLEMENTATION
        return SpecificationCategory.OTHER

    def _extract_stated_requirements(self, objective: str) -> dict[str, list[Requirement]]:
        """Extract explicitly stated requirements from the objective text.

        Uses simple keyword/pattern heuristics. These are marked source='stated'.
        """
        functional: list[Requirement] = []
        non_functional: list[Requirement] = []
        lower = objective.lower()

        # Detect deliverable-oriented verbs.
        if any(k in lower for k in ["create", "build", "implement", "write", "develop"]):
            functional.append(
                Requirement(
                    requirement_id=_new_id("req"),
                    description="Implement the core functionality described in the objective",
                    category="functional",
                    source="stated",
                    confidence=0.8,
                    provenance="objective_text",
                )
            )
        if any(k in lower for k in ["test", "verify", "validate"]):
            functional.append(
                Requirement(
                    requirement_id=_new_id("req"),
                    description="Provide test coverage or verification for the implemented functionality",
                    category="functional",
                    source="stated",
                    confidence=0.7,
                    provenance="objective_text",
                )
            )
        if any(k in lower for k in ["document", "readme", "documentation"]):
            non_functional.append(
                Requirement(
                    requirement_id=_new_id("req"),
                    description="Include documentation for the implemented functionality",
                    category="non_functional",
                    source="stated",
                    confidence=0.6,
                    provenance="objective_text",
                )
            )
        if any(k in lower for k in ["secure", "auth", "permission", "encrypt"]):
            non_functional.append(
                Requirement(
                    requirement_id=_new_id("req"),
                    description="Apply appropriate security controls",
                    category="non_functional",
                    source="stated",
                    confidence=0.7,
                    provenance="objective_text",
                )
            )

        return {"functional": functional, "non_functional": non_functional}

    def _infer_requirements(
        self, objective: str, project_context: dict[str, Any]
    ) -> dict[str, list[Requirement]]:
        """Infer additional requirements from context (marked source='inferred')."""
        functional: list[Requirement] = []
        non_functional: list[Requirement] = []

        # If the project has tests, infer that new code should be tested.
        if project_context.get("relevant_tests"):
            functional.append(
                Requirement(
                    requirement_id=_new_id("req"),
                    description="New code should integrate with existing test suite",
                    category="functional",
                    source="inferred",
                    confidence=0.6,
                    provenance="pis_context",
                )
            )

        # If the project is greenfield, infer scaffolding needs.
        if project_context.get("project_type") == "greenfield":
            functional.append(
                Requirement(
                    requirement_id=_new_id("req"),
                    description="Establish project structure and scaffolding",
                    category="functional",
                    source="inferred",
                    confidence=0.7,
                    provenance="pis_context",
                )
            )

        return {"functional": functional, "non_functional": non_functional}

    def _identify_constraints(
        self, objective: str, project_context: dict[str, Any]
    ) -> dict[str, list[Constraint]]:
        technical: list[Constraint] = []
        operational: list[Constraint] = []

        lower = objective.lower()
        if any(k in lower for k in ["python", "javascript", "typescript"]):
            technical.append(
                Constraint(
                    constraint_id=_new_id("con"),
                    description="Implementation must use the project's primary language",
                    category="technical",
                    source="inferred",
                    confidence=0.7,
                )
            )

        return {"technical": technical, "operational": operational}

    def _detect_unknowns(
        self,
        objective: str,
        stated: dict[str, list[Requirement]],
        inferred: dict[str, list[Requirement]],
    ) -> list[Unknown]:
        """Detect unresolved questions / unknowns."""
        unknowns: list[Unknown] = []

        # If no explicit deliverable mentioned, it's unknown what "done" looks like.
        if not any("deliver" in r.description.lower() or "build" in r.description.lower() or "create" in r.description.lower()
                   for r in stated.get("functional", [])):
            unknowns.append(
                Unknown(
                    unknown_id=_new_id("unk"),
                    question="What specific deliverable(s) should the objective produce?",
                    importance="high",
                    affects=[],
                )
            )

        # If no acceptance criteria can be derived, that's unknown.
        if not stated.get("functional") and not stated.get("non_functional"):
            unknowns.append(
                Unknown(
                    unknown_id=_new_id("unk"),
                    question="What acceptance criteria define success for this objective?",
                    importance="critical",
                    affects=[],
                )
            )

        return unknowns

    def _generate_assumptions(
        self,
        objective: str,
        stated: dict[str, list[Requirement]],
        inferred: dict[str, list[Requirement]],
    ) -> list[Assumption]:
        """Generate assumptions, always marked as requiring confirmation."""
        assumptions: list[Assumption] = []

        # Assume the user wants a working, tested implementation.
        assumptions.append(
            Assumption(
                assumption_id=_new_id("ass"),
                description="The user expects a working, tested implementation",
                rationale="Standard software engineering expectation",
                confidence=0.7,
                requires_confirmation=True,
            )
        )

        # Assume existing project conventions apply (if PIS context available).
        assumptions.append(
            Assumption(
                assumption_id=_new_id("ass"),
                description="Existing project conventions and patterns apply",
                rationale="PIS context suggests an existing codebase",
                confidence=0.5,
                requires_confirmation=True,
            )
        )

        return assumptions

    def _build_acceptance_criteria(
        self,
        stated: dict[str, list[Requirement]],
        inferred: dict[str, list[Requirement]],
    ) -> list[str]:
        criteria: list[str] = []
        for r in stated.get("functional", []):
            criteria.append(f"Functional requirement satisfied: {r.description}")
        for r in stated.get("non_functional", []):
            criteria.append(f"Non-functional requirement satisfied: {r.description}")
        if not criteria:
            criteria.append("Objective is fully implemented and verified")
        return criteria

    def _identify_deliverables(
        self, objective: str, stated: dict[str, list[Requirement]]
    ) -> list[str]:
        deliverables: list[str] = []
        lower = objective.lower()
        # Heuristic: look for named deliverables.
        import re
        m = re.search(r"containing\s+(.+?)(?:\.|$)", lower)
        if m:
            parts = re.split(r"\s*,\s*|\s+and\s+", m.group(1))
            deliverables = [p.strip() for p in parts if p.strip()]
        if not deliverables:
            deliverables = ["Implemented functionality per objective"]
        return deliverables

    def _identify_risks(
        self, objective: str, constraints: dict[str, list[Constraint]], unknowns: list[Unknown]
    ) -> list[Risk]:
        risks: list[Risk] = []
        lower = objective.lower()
        if any(k in lower for k in ["security", "auth", "payment", "data"]):
            risks.append(
                Risk(
                    risk_id=_new_id("risk"),
                    description="Security-sensitive implementation requires careful review",
                    severity="high",
                    mitigation="Apply security review and testing",
                )
            )
        if unknowns:
            risks.append(
                Risk(
                    risk_id=_new_id("risk"),
                    description="Unresolved requirements may lead to rework",
                    severity="medium",
                    mitigation="Resolve clarification questions before implementation",
                )
            )
        return risks

    def _compute_confidence(
        self,
        stated: dict[str, list[Requirement]],
        inferred: dict[str, list[Requirement]],
        unknowns: list[Unknown],
        assumptions: list[Assumption],
        project_context: dict[str, Any],
    ) -> float:
        """Compute overall specification confidence (0.0-1.0)."""
        score = 0.4  # base
        if stated.get("functional"):
            score += 0.2
        if stated.get("non_functional"):
            score += 0.1
        if not unknowns:
            score += 0.2
        if project_context:
            score += 0.1
        return min(1.0, score)

    def _compute_ambiguity_score(self, spec: EngineeringSpecification) -> float:
        """Compute ambiguity (0.0-1.0) for mode selection."""
        score = 0.0
        if spec.has_unresolved_questions():
            score += 0.4
        if spec.stated_requirement_count() == 0:
            score += 0.3
        if spec.confidence < 0.5:
            score += 0.2
        if len(spec.assumptions) > 2:
            score += 0.1
        return min(1.0, score)

    def _normalize_objective(self, objective: str) -> str:
        """Light normalization: trim, collapse whitespace."""
        return " ".join(objective.split())

    # ------------------------------------------------------------------
    # Mode application
    # ------------------------------------------------------------------

    def _apply_mode(
        self,
        spec: EngineeringSpecification,
        mode: InteractionMode,
        config: ModeConfiguration,
        decision: ModeDecision,
    ) -> ModeResult:
        """Apply mode-specific behavior to the specification."""

        result = ModeResult(
            mode=mode,
            specification_id=str(spec.specification_id),
        )

        # Expose assumptions in all modes (transparency).
        for a in spec.assumptions:
            result.assumptions_exposed.append(a.description)

        # Determine if clarification is needed.
        needs_clarification = spec.has_unresolved_questions()

        if mode == InteractionMode.DIRECT:
            # Infer reasonable defaults, proceed where safe.
            if config.should_auto_approve(spec.confidence):
                spec.transition(ApprovalStatus.READY_FOR_REVIEW)
                result.auto_approved = True
            else:
                spec.transition(ApprovalStatus.PROCESSING)
            if needs_clarification and config.ask_clarifying_questions:
                result.clarification_needed = True
                result.clarification_questions = [
                    u.question for u in spec.unresolved_questions
                ]
                spec.transition(ApprovalStatus.NEEDS_CLARIFICATION)

        elif mode == InteractionMode.GUIDED:
            # Ask targeted questions when clarification matters.
            spec.transition(ApprovalStatus.PROCESSING)
            if needs_clarification:
                result.clarification_needed = True
                result.clarification_questions = [
                    u.question for u in spec.unresolved_questions[: config.max_clarification_rounds]
                ]
                spec.transition(ApprovalStatus.NEEDS_CLARIFICATION)
            else:
                spec.transition(ApprovalStatus.READY_FOR_REVIEW)

        elif mode == InteractionMode.EXPERT:
            # Expose all assumptions and trade-offs; require explicit approval.
            spec.transition(ApprovalStatus.PROCESSING)
            if config.require_explicit_approval:
                spec.transition(ApprovalStatus.READY_FOR_REVIEW)
            if needs_clarification:
                result.clarification_needed = True
                result.clarification_questions = [
                    u.question for u in spec.unresolved_questions
                ]

        # Warnings for transparency.
        if spec.confidence < 0.5:
            result.warnings.append("Low specification confidence; review recommended")
        if len(spec.identified_risks) > 0:
            result.warnings.append(
                f"{len(spec.identified_risks)} risk(s) identified"
            )

        return result

    # ------------------------------------------------------------------
    # Clarification handling
    # ------------------------------------------------------------------

    def answer_clarification(
        self,
        specification_id: str,
        question: str,
        answer: str,
    ) -> bool:
        """Record a user's answer to a clarification question."""
        spec = self._specifications.get(specification_id)
        if spec is None:
            return False
        # Find the matching unknown.
        for u in spec.unresolved_questions:
            if u.question == question:
                spec.answers_received[question] = answer
                # Remove the now-answered unknown.
                spec.unresolved_questions = [
                    u2 for u2 in spec.unresolved_questions if u2.question != question
                ]
                spec.updated_at = _now()
                # Re-evaluate readiness.
                if not spec.has_unresolved_questions():
                    spec.transition(ApprovalStatus.READY_FOR_REVIEW)
                return True
        return False

    def refine_specification(
        self,
        specification_id: str,
        updates: dict[str, Any],
    ) -> Optional[EngineeringSpecification]:
        """Refine a specification with user-provided updates (Expert mode)."""
        spec = self._specifications.get(specification_id)
        if spec is None:
            return None
        # Apply allowed updates.
        if "requested_outcome" in updates:
            spec.requested_outcome = updates["requested_outcome"]
        if "acceptance_criteria" in updates:
            spec.acceptance_criteria = list(updates["acceptance_criteria"])
        if "expected_deliverables" in updates:
            spec.expected_deliverables = list(updates["expected_deliverables"])
        if "user_preferences" in updates:
            spec.user_preferences.update(updates["user_preferences"])
        spec.updated_at = _now()
        spec.version += 1
        return spec

    def supersede_specification(
        self,
        specification_id: str,
        new_specification_id: str,
    ) -> bool:
        """Mark a specification as superseded by a newer one."""
        old = self._specifications.get(specification_id)
        new = self._specifications.get(new_specification_id)
        if old is None or new is None:
            return False
        old.transition(ApprovalStatus.SUPERSEDED)
        old.superseded_by = new_specification_id
        new.supersedes = specification_id
        new.version = old.version + 1
        return True

    def get_specification(self, specification_id: str) -> Optional[EngineeringSpecification]:
        return self._specifications.get(specification_id)

    def list_specifications(
        self, status: Optional[ApprovalStatus] = None
    ) -> list[EngineeringSpecification]:
        specs = list(self._specifications.values())
        if status is not None:
            specs = [s for s in specs if s.approval_status == status]
        return specs

    # ------------------------------------------------------------------
    # Readiness assessment
    # ------------------------------------------------------------------

    def assess_readiness(self, specification_id: str) -> dict[str, Any]:
        """Assess whether a specification is ready for AWE workflow planning."""
        spec = self._specifications.get(specification_id)
        if spec is None:
            return {"ready": False, "reason": "specification_not_found"}

        blockers: list[str] = []
        if spec.approval_status not in (
            ApprovalStatus.READY_FOR_REVIEW,
            ApprovalStatus.APPROVED,
        ):
            blockers.append(f"Specification status is {spec.approval_status.value}")
        if spec.has_unresolved_questions():
            blockers.append(f"{len(spec.unresolved_questions)} unresolved question(s)")
        if spec.stated_requirement_count() == 0:
            blockers.append("No explicitly stated requirements")
        if spec.confidence < 0.4:
            blockers.append("Low specification confidence")

        return {
            "ready": len(blockers) == 0,
            "specification_id": str(spec.specification_id),
            "approval_status": spec.approval_status.value,
            "confidence": spec.confidence,
            "blockers": blockers,
            "requirement_count": spec.requirement_count(),
            "stated_requirement_count": spec.stated_requirement_count(),
            "unresolved_question_count": len(spec.unresolved_questions),
        }
