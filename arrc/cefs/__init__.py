"""CEFS — Continuous Engineering Feedback System (NG5 Prompt 1).

CEFS transforms ARRC from a system that performs QA at selected points into
a system that continuously evaluates engineering work, detects quality
problems, directs corrective action, and verifies the resulting changes.

CEFS operates throughout the engineering lifecycle:
1. Individual agent contributions
2. Workspace change sets
3. Integrated project changes
4. Build and test execution
5. Regression verification
6. Acceptance-criteria validation
7. Final deliverable verification

CEFS provides an evidence-driven feedback loop between verification systems,
agents, the Orchestrator, and the engineering workflow.

IMPORTANT: CEFS does NOT create another independent QA engine. It extends,
consolidates, and coordinates the existing verification and recovery
infrastructure:
- QAReviewer (semantic review)
- QAEngine (artifact + test + criteria verification)
- ArtifactVerifier (filesystem inspection)
- TestVerificationEngine (test execution)
- AcceptanceCriteriaValidator (criteria evaluation)
- RecoveryManager (failure recovery)

CEFS becomes the continuous quality intelligence layer of ARRC.

Architectural boundaries:
- No second QA engine
- No second recovery engine
- No second Orchestrator
- No second MCP server
- Orchestrator remains the central execution authority
- AWE remains the workflow authority
- CEFS determines verification requirements and outcomes; it does not
  independently schedule or orchestrate the entire engineering team
- Strict $0 inference policy: no paid fallback, no direct NVIDIA NIM clients

Subsystem: ``cefs`` (per the NG1 ownership matrix).
"""

from __future__ import annotations

from arrc.cefs.evidence import (
    VerificationEvidence,
    EvidenceFreshness,
    EvidenceSource,
)
from arrc.cefs.events import CEFEventEmitter
from arrc.cefs.failure_classification import (
    VerificationFailure,
    FailureCategory,
    FailureSeverity,
    FailureClassifier,
)
from arrc.cefs.feedback_loop import (
    FeedbackMessage,
    FeedbackPriority,
    EngineeringFeedbackLoop,
)
from arrc.cefs.integration_adapter import CEFOrchestratorAdapter
from arrc.cefs.quality_gates import (
    QualityGate,
    QualityGateCategory,
    QualityGateStatus,
    QualityGateResult,
    QualityGateManager,
)
from arrc.cefs.remediation import (
    RemediationAttempt,
    RemediationStatus,
    RemediationManager,
)
from arrc.cefs.store import CEFStore, CEF_SCHEMA_VERSION
from arrc.cefs.verification_execution import (
    VerificationExecutor,
    VerificationExecutionResult,
    VerificationTool,
)
from arrc.cefs.verification_plan import (
    GateRequirement,
    VerificationPlan,
    VerificationProfile,
    VerificationScope,
    VerificationPlanManager,
)

__version__ = "1.0.0-ng5-p1"

__all__ = [
    "__version__",
    "CEFStore",
    "CEF_SCHEMA_VERSION",
    "CEFEventEmitter",
    "CEFOrchestratorAdapter",
    "VerificationPlan",
    "VerificationProfile",
    "VerificationScope",
    "GateRequirement",
    "VerificationPlanManager",
    "QualityGate",
    "QualityGateCategory",
    "QualityGateStatus",
    "QualityGateResult",
    "QualityGateManager",
    "VerificationExecutor",
    "VerificationExecutionResult",
    "VerificationTool",
    "VerificationEvidence",
    "EvidenceFreshness",
    "EvidenceSource",
    "VerificationFailure",
    "FailureCategory",
    "FailureSeverity",
    "FailureClassifier",
    "FeedbackMessage",
    "FeedbackPriority",
    "EngineeringFeedbackLoop",
    "RemediationAttempt",
    "RemediationStatus",
    "RemediationManager",
]
