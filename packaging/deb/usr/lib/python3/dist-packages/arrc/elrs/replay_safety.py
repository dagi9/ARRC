"""ELRS — Replay Safety Policy and Validator.

Classifies operations as:
1. SAFE_TO_REPLAY
2. SAFE_WITH_VALIDATION
3. REQUIRES_AUTHORIZATION
4. NOT_REPLAYABLE
5. UNKNOWN_SAFETY

Never assumes an operation is safe because it previously succeeded.
Unknown operations must not be replayed automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


class SafetyClassification(str, Enum):
    SAFE_TO_REPLAY = "SAFE_TO_REPLAY"
    SAFE_WITH_VALIDATION = "SAFE_WITH_VALIDATION"
    REQUIRES_AUTHORIZATION = "REQUIRES_AUTHORIZATION"
    NOT_REPLAYABLE = "NOT_REPLAYABLE"
    UNKNOWN_SAFETY = "UNKNOWN_SAFETY"


@dataclass
class SafetyAssessment:
    """Result of a replay safety assessment."""

    operation_id: str
    operation_type: str
    classification: SafetyClassification
    reason: str
    assessed_at: str
    assessor: str = "elrs"

    # Detailed factors
    idempotent: bool = False
    external_side_effects: bool = False
    filesystem_impact: bool = False
    database_mutations: bool = False
    network_operations: bool = False
    requires_permission: bool = False
    requires_resource: bool = False
    state_compatible: bool = False
    duplicate_risk: bool = False

    def can_replay_automatically(self) -> bool:
        """Whether this operation can be replayed without human authorization."""
        return self.classification == SafetyClassification.SAFE_TO_REPLAY

    def requires_explicit_authorization(self) -> bool:
        """Whether this operation requires explicit authorization before replay."""
        return self.classification in (
            SafetyClassification.REQUIRES_AUTHORIZATION,
            SafetyClassification.SAFE_WITH_VALIDATION,
        )

    def is_blocked(self) -> bool:
        """Whether this operation must not be replayed."""
        return self.classification in (
            SafetyClassification.NOT_REPLAYABLE,
            SafetyClassification.UNKNOWN_SAFETY,
        )


class ReplaySafetyPolicy:
    """Deterministic replay safety policy.

    Classification rules:
    - SAFE_TO_REPLAY: read-only, idempotent, no side effects
    - SAFE_WITH_VALIDATION: idempotent but requires state compatibility check
    - REQUIRES_AUTHORIZATION: has side effects, needs human approval
    - NOT_REPLAYABLE: destructive, non-idempotent, external effects
    - UNKNOWN_SAFETY: operation type not recognized
    """

    # Read-only operations that are always safe to replay
    SAFE_READ_ONLY_OPERATIONS = {
        "file.read",
        "file.list",
        "file.search",
        "workspace.inspect",
        "tool.info",
        "capability.list",
        "verification.read",
        "provenance.query",
        "timeline.retrieve",
        "checkpoint.inspect",
    }

    # Operations with known idempotent behavior
    IDEMPOTENT_OPERATIONS = {
        "file.read",
        "file.list",
        "file.search",
        "test.run",
        "lint.check",
        "type.check",
        "security.scan",
        "syntax.validate",
        "artifact.verify",
    }

    # Operations that are never replayable automatically
    NEVER_REPLAYABLE = {
        "external.api.call",
        "database.migration",
        "deployment.publish",
        "repository.push",
        "repository.commit",
        "notification.send",
        "email.send",
        "webhook.trigger",
        "payment.process",
        "resource.delete",
    }

    # Operations requiring authorization
    REQUIRES_AUTHORIZATION = {
        "file.write",
        "file.modify",
        "file.delete",
        "change_set.create",
        "change_set.integrate",
        "workspace.modify",
        "tool.execute",
        "bash.execute",
        "agent.spawn",
        "agent.terminate",
        "verification.execute",
        "remediation.perform",
        "rollback.perform",
    }

    def assess(
        self,
        operation_type: str,
        operation_context: Optional[dict[str, Any]] = None,
    ) -> SafetyAssessment:
        """Assess the safety of replaying an operation.

        Deterministic: same inputs always produce the same classification.
        """
        import uuid

        operation_id = f"op-{uuid.uuid4().hex[:12]}"
        context = operation_context or {}

        # Check if operation is unknown
        if operation_type not in (
            self.SAFE_READ_ONLY_OPERATIONS
            | self.IDEMPOTENT_OPERATIONS
            | self.NEVER_REPLAYABLE
            | self.REQUIRES_AUTHORIZATION
        ):
            return SafetyAssessment(
                operation_id=operation_id,
                operation_type=operation_type,
                classification=SafetyClassification.UNKNOWN_SAFETY,
                reason=f"Operation type '{operation_type}' is not recognized by ELRS safety policy — cannot be replayed automatically",
                assessed_at=self._now(),
                idempotent=False,
                external_side_effects=False,
                filesystem_impact=False,
                database_mutations=False,
                network_operations=False,
                requires_permission=False,
                requires_resource=False,
                state_compatible=False,
                duplicate_risk=True,
            )

        # Check never-replayable
        if operation_type in self.NEVER_REPLAYABLE:
            return SafetyAssessment(
                operation_id=operation_id,
                operation_type=operation_type,
                classification=SafetyClassification.NOT_REPLAYABLE,
                reason=f"Operation type '{operation_type}' is destructive or has external side effects — must not be replayed automatically",
                assessed_at=self._now(),
                idempotent=False,
                external_side_effects=True,
                filesystem_impact=False,
                database_mutations=True,
                network_operations=True,
                requires_permission=True,
                requires_resource=True,
                state_compatible=False,
                duplicate_risk=True,
            )

        # Check read-only safe operations
        if operation_type in self.SAFE_READ_ONLY_OPERATIONS:
            return SafetyAssessment(
                operation_id=operation_id,
                operation_type=operation_type,
                classification=SafetyClassification.SAFE_TO_REPLAY,
                reason=f"Operation type '{operation_type}' is read-only and idempotent — safe to replay",
                assessed_at=self._now(),
                idempotent=True,
                external_side_effects=False,
                filesystem_impact=False,
                database_mutations=False,
                network_operations=False,
                requires_permission=False,
                requires_resource=False,
                state_compatible=True,
                duplicate_risk=False,
            )

        # Check idempotent operations (safe with validation)
        if operation_type in self.IDEMPOTENT_OPERATIONS:
            return SafetyAssessment(
                operation_id=operation_id,
                operation_type=operation_type,
                classification=SafetyClassification.SAFE_WITH_VALIDATION,
                reason=f"Operation type '{operation_type}' is idempotent — safe to replay with state compatibility validation",
                assessed_at=self._now(),
                idempotent=True,
                external_side_effects=False,
                filesystem_impact=False,
                database_mutations=False,
                network_operations=False,
                requires_permission=False,
                requires_resource=False,
                state_compatible=True,
                duplicate_risk=False,
            )

        # Check authorization-required operations
        if operation_type in self.REQUIRES_AUTHORIZATION:
            # Determine filesystem/database impact
            filesystem_impact = operation_type in (
                "file.write", "file.modify", "file.delete",
                "change_set.create", "change_set.integrate",
                "workspace.modify", "rollback.perform",
            )
            database_mutations = operation_type in (
                "change_set.create", "change_set.integrate",
                "workspace.modify",
            )
            network_operations = operation_type in (
                "verification.execute",
            )

            return SafetyAssessment(
                operation_id=operation_id,
                operation_type=operation_type,
                classification=SafetyClassification.REQUIRES_AUTHORIZATION,
                reason=f"Operation type '{operation_type}' has side effects — requires explicit authorization before replay",
                assessed_at=self._now(),
                idempotent=False,
                external_side_effects=True,
                filesystem_impact=filesystem_impact,
                database_mutations=database_mutations,
                network_operations=network_operations,
                requires_permission=True,
                requires_resource=True,
                state_compatible=context.get("state_compatible", False),
                duplicate_risk=True,
            )

        # Fallback — should not reach here
        return SafetyAssessment(
            operation_id=operation_id,
            operation_type=operation_type,
            classification=SafetyClassification.UNKNOWN_SAFETY,
            reason=f"Operation type '{operation_type}' could not be classified",
            assessed_at=self._now(),
        )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()


class ReplaySafetyValidator:
    """Validates replay safety with context-aware checks.

    Goes beyond static classification to check:
    - Current workspace revision compatibility
    - Prior execution results
    - Duplicate execution risk
    - State compatibility
    """

    def __init__(self, store: Any) -> None:
        self.store = store
        self.policy = ReplaySafetyPolicy()

    def validate_replay_safety(
        self,
        operation_type: str,
        operation_context: Optional[dict[str, Any]] = None,
        current_workspace_revision: Optional[str] = None,
        original_workspace_revision: Optional[str] = None,
    ) -> SafetyAssessment:
        """Validate whether an operation can safely be replayed.

        Context-aware: checks workspace revision compatibility, prior
        execution results, and duplicate risk.
        """
        context = operation_context or {}

        # Start with static policy assessment
        assessment = self.policy.assess(operation_type, context)

        # If already blocked, return immediately
        if assessment.is_blocked():
            return assessment

        # Context-aware checks
        # Check workspace revision compatibility
        if current_workspace_revision and original_workspace_revision:
            if current_workspace_revision != original_workspace_revision:
                # Workspace has changed — re-evaluate
                if assessment.classification == SafetyClassification.SAFE_TO_REPLAY:
                    assessment.classification = SafetyClassification.SAFE_WITH_VALIDATION
                    assessment.reason += (
                        f" Workspace revision changed from {original_workspace_revision} "
                        f"to {current_workspace_revision} — state compatibility must be validated"
                    )
                    assessment.state_compatible = False
                elif assessment.classification == SafetyClassification.SAFE_WITH_VALIDATION:
                    assessment.state_compatible = False
                    assessment.reason += (
                        f" Workspace revision changed — compatibility validation required"
                    )

        # Check for duplicate execution risk
        if context.get("already_executed", False):
            assessment.duplicate_risk = True
            if assessment.classification == SafetyClassification.SAFE_TO_REPLAY:
                assessment.classification = SafetyClassification.SAFE_WITH_VALIDATION
                assessment.reason += " Operation was already executed — duplicate execution risk detected"

        # Check state compatibility from context
        if context.get("state_compatible") is False:
            assessment.state_compatible = False
            if assessment.classification == SafetyClassification.SAFE_TO_REPLAY:
                assessment.classification = SafetyClassification.SAFE_WITH_VALIDATION
                assessment.reason += " Current state is not compatible with original execution context"

        # Check permission requirements from context
        if context.get("requires_permission", False):
            assessment.requires_permission = True
            if assessment.classification == SafetyClassification.SAFE_TO_REPLAY:
                assessment.classification = SafetyClassification.REQUIRES_AUTHORIZATION
                assessment.reason += " Operation requires explicit permission — authorization needed"

        # Update assessed timestamp
        assessment.assessed_at = self._now()

        return assessment

    def can_replay(
        self,
        operation_type: str,
        operation_context: Optional[dict[str, Any]] = None,
        require_authorization: bool = False,
    ) -> tuple[bool, SafetyAssessment]:
        """Determine whether an operation can be replayed.

        Returns (can_replay, assessment). If require_authorization is True,
        only SAFE_TO_REPLAY operations can proceed without authorization.
        """
        assessment = self.validate_replay_safety(operation_type, operation_context)

        if assessment.is_blocked():
            return False, assessment

        if require_authorization and not assessment.can_replay_automatically():
            return False, assessment

        return True, assessment

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat()
