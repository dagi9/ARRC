"""Intent Engineering System (IES) — NG3 Prompt 1.

IES translates a user's natural-language objective into a structured,
validated, traceable EngineeringSpecification. It answers:

    WHAT does the user actually want ARRC to accomplish?

IES comprises:
- EngineeringSpecification — the canonical structured specification model
  (with lifecycle states and provenance tracking).
- IntentEngine — the intent processing pipeline (ingestion, context
  acquisition, requirement extraction, constraint identification, ambiguity
  detection, assumption generation, acceptance criteria, risk/dependency
  identification, validation, readiness assessment).
- Interaction modes — Direct / Guided / Expert, with configurable behavior.
- Clarification policy — distinguishes safe inference from consequential
  ambiguity; never invents user approval.
- Persistence — SQLite store (additive migrations v32+) layered on the
  existing ARRC database.
- Observability — event emission via the existing ARRC EventRecorder.

IES does NOT execute engineering tasks and does NOT bypass security.
It integrates with PIS (project context), ACTIS (capability/tool contracts),
and the Orchestrator (execution authority).

Subsystem: ``ies`` (per the NG1 ownership matrix).
"""

from __future__ import annotations

from arrc.intent.clarification import (
    ClarificationNeed,
    ClarificationPolicy,
    ClarificationSession,
)
from arrc.intent.engine import IntentEngine
from arrc.intent.events import ISEventEmitter
from arrc.intent.modes import (
    InteractionMode,
    ModeConfiguration,
    ModeDecision,
    ModeResult,
    ModeSelector,
)
from arrc.intent.persistence import IntentStore, IES_SCHEMA_VERSION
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
)

__version__ = "1.0.0-ng3-p1"

__all__ = [
    "__version__",
    "IntentEngine",
    "EngineeringSpecification",
    "ApprovalStatus",
    "Assumption",
    "Constraint",
    "Requirement",
    "Risk",
    "Unknown",
    "SpecificationCategory",
    "VALID_SPEC_TRANSITIONS",
    "ClarificationNeed",
    "ClarificationPolicy",
    "ClarificationSession",
    "InteractionMode",
    "ModeConfiguration",
    "ModeDecision",
    "ModeResult",
    "ModeSelector",
    "IntentStore",
    "IES_SCHEMA_VERSION",
    "ISEventEmitter",
]
