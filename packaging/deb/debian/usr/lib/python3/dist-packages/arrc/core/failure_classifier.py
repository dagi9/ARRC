"""Failure detection and classification for ARRC M9.4.

Classifies failures across agent, execution, provider, dependency,
infrastructure, and quality categories. Each classified failure carries
a retryability verdict (RETRYABLE / RECOVERABLE_WITH_ALTERNATIVE /
PERMANENT / UNKNOWN) and a severity, enabling bounded recovery decisions.

Deterministic and secret-free: diagnostic details are sanitized so no
API keys, credentials, or full provider error bodies are stored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import uuid

    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class FailureCategory(str, Enum):
    """High-level failure category."""

    AGENT = "agent"              # A: agent crashes, timeouts, invalid output
    EXECUTION = "execution"      # B: command/tool/file/permission failures
    PROVIDER = "provider"        # C: rate limits, auth, timeouts, connection
    DEPENDENCY = "dependency"    # D: prerequisite failure, missing artifact
    INFRASTRUCTURE = "infrastructure"  # E: Redis/LiteLLM/SQLite/process
    QUALITY = "quality"          # F: QA rejection, missing deliverable, test failure


class Retryability(str, Enum):
    """Whether and how a failure may be recovered."""

    RETRYABLE = "retryable"              # safe to retry same operation
    RECOVERABLE_WITH_ALTERNATIVE = "recoverable_with_alternative"  # reassign/replan
    PERMANENT = "permanent"              # do not retry
    UNKNOWN = "unknown"                  # conservative default


class Severity(str, Enum):
    """Failure severity."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# Provider error codes that are never retried automatically (per GatewayClient
# NON_RETRYABLE_CODES and HTTP classification).
NON_RETRYABLE_PROVIDER_CODES = {
    "bad_request",
    "unauthorized",
    "invalid_arguments",
    "model_capability_mismatch",
    "all_models_failed",
    "model_not_found",
}

# Transient provider errors that may recover after backoff.
TRANSIENT_PROVIDER_CODES = {
    "rate_limit",
    "timeout",
    "unavailable",
    "connection_error",
}


class FailureRecord:
    """A single classified failure."""

    def __init__(
        self,
        *,
        failure_id: str,
        task_id: str,
        subtask_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        failure_category: FailureCategory,
        failure_code: str,
        severity: Severity,
        retryability: Retryability,
        correlation_id: str = "",
        details: Optional[dict[str, Any]] = None,
        timestamp: Optional[str] = None,
    ) -> None:
        self.failure_id = failure_id
        self.task_id = task_id
        self.subtask_id = subtask_id
        self.agent_id = agent_id
        self.failure_category = failure_category
        self.failure_code = failure_code
        self.severity = severity
        self.retryability = retryability
        self.correlation_id = correlation_id
        self.details = _sanitize_details(details or {})
        self.timestamp = timestamp or _now()

    def to_dict(self) -> dict[str, Any]:
        return {
            "failure_id": self.failure_id,
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
            "agent_id": self.agent_id,
            "failure_category": self.failure_category.value,
            "failure_code": self.failure_code,
            "severity": self.severity.value,
            "retryability": self.retryability.value,
            "correlation_id": self.correlation_id,
            "details": self.details,
            "timestamp": self.timestamp,
        }


def _sanitize_details(details: dict[str, Any]) -> dict[str, Any]:
    """Redact potential secrets and bound diagnostic payloads.

    Never store API keys, credentials, or full provider error bodies.
    """
    import json

    redacted: dict[str, Any] = {}
    for k, v in details.items():
        key_l = str(k).lower()
        if any(term in key_l for term in ("key", "secret", "token", "password", "credential", "api_key")):
            redacted[k] = "[REDACTED]"
            continue
        if isinstance(v, str):
            redacted[k] = _redact_secrets(v)[:2000]
        elif isinstance(v, (int, float, bool)) or v is None:
            redacted[k] = v
        else:
            redacted[k] = json.dumps(v, default=str)[:2000]
    return redacted


_SECRET_PATTERNS = [
    re.compile(r"nvapi_[A-Za-z0-9_-]+"),
    re.compile(r"rc_live_[A-Za-z0-9_-]+"),
    re.compile(r"sk-[A-Za-z0-9_-]+"),
    re.compile(r"AIza[A-Za-z0-9_-]+"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]+"),
]


def _redact_secrets(value: str) -> str:
    for pattern in _SECRET_PATTERNS:
        value = pattern.sub("[REDACTED]", value)
    return value


class FailureClassifier:
    """Classifies raw failures into structured FailureRecords.

    Deterministic rule-based classification (no model inference), preserving
    the $0 inference policy. Transient provider errors are RETRYABLE;
    auth/validation errors are PERMANENT; unknown failures default to
    UNKNOWN (conservative).
    """

    def __init__(self) -> None:
        self._counter = 0

    # ------------------------------------------------------------------
    # Public classification entry points
    # ------------------------------------------------------------------

    def classify_exception(
        self,
        *,
        task_id: str,
        exc: BaseException,
        subtask_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: str = "",
        context: Optional[dict[str, Any]] = None,
    ) -> FailureRecord:
        """Classify a caught Python exception."""
        context = context or {}
        exc_type = type(exc).__name__
        message = str(exc)

        # Timeout-related exceptions -> provider/infrastructure transient.
        if "Timeout" in exc_type or "timeout" in message.lower():
            return self._record(
                task_id=task_id,
                subtask_id=subtask_id,
                agent_id=agent_id,
                category=FailureCategory.PROVIDER,
                code="timeout",
                severity=Severity.HIGH,
                retryability=Retryability.RETRYABLE,
                correlation_id=correlation_id,
                details={"exception": exc_type, "message": message, **context},
            )

        # Connection / network errors -> infrastructure transient.
        if any(term in exc_type.lower() for term in ("connection", "url", "network")):
            return self._record(
                task_id=task_id,
                subtask_id=subtask_id,
                agent_id=agent_id,
                category=FailureCategory.INFRASTRUCTURE,
                code="connection_error",
                severity=Severity.HIGH,
                retryability=Retryability.RETRYABLE,
                correlation_id=correlation_id,
                details={"exception": exc_type, "message": message, **context},
            )

        # Permission / workspace violations -> permanent execution failure.
        if "Permission" in exc_type or "permission" in message.lower():
            return self._record(
                task_id=task_id,
                subtask_id=subtask_id,
                agent_id=agent_id,
                category=FailureCategory.EXECUTION,
                code="permission_denied",
                severity=Severity.HIGH,
                retryability=Retryability.PERMANENT,
                correlation_id=correlation_id,
                details={"exception": exc_type, "message": message, **context},
            )

        # File / workspace violations.
        if any(term in exc_type.lower() for term in ("filenotfound", "isadirectory")):
            return self._record(
                task_id=task_id,
                subtask_id=subtask_id,
                agent_id=agent_id,
                category=FailureCategory.EXECUTION,
                code="file_operation_failure",
                severity=Severity.MEDIUM,
                retryability=Retryability.PERMANENT,
                correlation_id=correlation_id,
                details={"exception": exc_type, "message": message, **context},
            )

        # Default: unknown agent/runtime exception.
        return self._record(
            task_id=task_id,
            subtask_id=subtask_id,
            agent_id=agent_id,
            category=FailureCategory.AGENT,
            code="execution_exception",
            severity=Severity.MEDIUM,
            retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
            correlation_id=correlation_id,
            details={"exception": exc_type, "message": message, **context},
        )

    def classify_provider_error(
        self,
        *,
        task_id: str,
        code: str,
        message: str = "",
        status_code: Optional[int] = None,
        subtask_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        correlation_id: str = "",
        context: Optional[dict[str, Any]] = None,
    ) -> FailureRecord:
        """Classify a LiteLLM/NIM provider error (ModelError or HTTP)."""
        context = context or {}
        code_l = code.lower()

        # HTTP status-based hints.
        if status_code is not None:
            if status_code == 429:
                return self._provider_record(
                    task_id, subtask_id, agent_id, "rate_limit",
                    Severity.HIGH, Retryability.RETRYABLE, correlation_id,
                    message, status_code, context,
                )
            if status_code in (408, 504):
                return self._provider_record(
                    task_id, subtask_id, agent_id, "timeout",
                    Severity.HIGH, Retryability.RETRYABLE, correlation_id,
                    message, status_code, context,
                )
            if status_code in (502, 503):
                return self._provider_record(
                    task_id, subtask_id, agent_id, "unavailable",
                    Severity.CRITICAL, Retryability.RETRYABLE, correlation_id,
                    message, status_code, context,
                )
            if status_code == 401:
                return self._provider_record(
                    task_id, subtask_id, agent_id, "authentication_failure",
                    Severity.CRITICAL, Retryability.PERMANENT, correlation_id,
                    message, status_code, context,
                )
            if status_code == 400:
                return self._provider_record(
                    task_id, subtask_id, agent_id, "bad_request",
                    Severity.HIGH, Retryability.PERMANENT, correlation_id,
                    message, status_code, context,
                )
            if status_code == 404:
                return self._provider_record(
                    task_id, subtask_id, agent_id, "model_not_found",
                    Severity.HIGH, Retryability.PERMANENT, correlation_id,
                    message, status_code, context,
                )

        # Code-based classification.
        if code_l in TRANSIENT_PROVIDER_CODES:
            sev = Severity.CRITICAL if code_l == "unavailable" else Severity.HIGH
            return self._provider_record(
                task_id, subtask_id, agent_id, code_l,
                sev, Retryability.RETRYABLE, correlation_id,
                message, status_code, context,
            )
        if code_l in NON_RETRYABLE_PROVIDER_CODES:
            return self._provider_record(
                task_id, subtask_id, agent_id, code_l,
                Severity.HIGH, Retryability.PERMANENT, correlation_id,
                message, status_code, context,
            )

        # Unknown provider error: conservative, not retried blindly.
        return self._provider_record(
            task_id, subtask_id, agent_id, code_l or "unknown",
            Severity.MEDIUM, Retryability.UNKNOWN, correlation_id,
            message, status_code, context,
        )

    def classify_agent_failure(
        self,
        *,
        task_id: str,
        code: str,
        agent_id: str,
        subtask_id: Optional[str] = None,
        severity: Severity = Severity.MEDIUM,
        correlation_id: str = "",
        context: Optional[dict[str, Any]] = None,
    ) -> FailureRecord:
        """Classify an agent-level failure (crash, timeout, invalid output)."""
        context = context or {}
        code_l = code.lower()

        if code_l in ("agent_crash", "worker_crash", "process_termination"):
            return self._record(
                task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
                category=FailureCategory.AGENT, code=code_l,
                severity=Severity.HIGH,
                retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
                correlation_id=correlation_id,
                details={**context},
            )
        if code_l in ("agent_timeout", "task_timeout"):
            return self._record(
                task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
                category=FailureCategory.AGENT, code=code_l,
                severity=severity,
                retryability=Retryability.RETRYABLE,
                correlation_id=correlation_id,
                details={**context},
            )
        if code_l in ("invalid_output", "invalid_agent_output"):
            return self._record(
                task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
                category=FailureCategory.AGENT, code=code_l,
                severity=severity,
                retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
                correlation_id=correlation_id,
                details={**context},
            )
        if code_l in ("agent_unavailable",):
            return self._record(
                task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
                category=FailureCategory.AGENT, code=code_l,
                severity=Severity.HIGH,
                retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
                correlation_id=correlation_id,
                details={**context},
            )

        return self._record(
            task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
            category=FailureCategory.AGENT, code=code_l,
            severity=severity,
            retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
            correlation_id=correlation_id,
            details={**context},
        )

    def classify_execution_failure(
        self,
        *,
        task_id: str,
        code: str,
        subtask_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        severity: Severity = Severity.MEDIUM,
        correlation_id: str = "",
        context: Optional[dict[str, Any]] = None,
    ) -> FailureRecord:
        """Classify a tool/command/file execution failure."""
        context = context or {}
        code_l = code.lower()

        if code_l in ("permission_denied",):
            return self._record(
                task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
                category=FailureCategory.EXECUTION, code=code_l,
                severity=Severity.HIGH,
                retryability=Retryability.PERMANENT,
                correlation_id=correlation_id,
                details={**context},
            )
        if code_l in ("workspace_violation",):
            return self._record(
                task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
                category=FailureCategory.EXECUTION, code=code_l,
                severity=Severity.CRITICAL,
                retryability=Retryability.PERMANENT,
                correlation_id=correlation_id,
                details={**context},
            )
        if code_l in ("command_failure", "tool_invocation_failure", "file_operation_failure"):
            # Command/tool failures may be transient (e.g. flaky external cmd)
            # but default to recoverable-with-alternative to avoid blind retry
            # of potentially side-effecting operations.
            return self._record(
                task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
                category=FailureCategory.EXECUTION, code=code_l,
                severity=severity,
                retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
                correlation_id=correlation_id,
                details={**context},
            )

        return self._record(
            task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
            category=FailureCategory.EXECUTION, code=code_l,
            severity=severity,
            retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
            correlation_id=correlation_id,
            details={**context},
        )

    def classify_dependency_failure(
        self,
        *,
        task_id: str,
        code: str,
        subtask_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        severity: Severity = Severity.HIGH,
        correlation_id: str = "",
        context: Optional[dict[str, Any]] = None,
    ) -> FailureRecord:
        """Classify a dependency failure (prereq failed, missing artifact)."""
        context = context or {}
        # Dependency failures are generally not retried blindly; they require
        # re-planning or reassignment (RECOVERABLE_WITH_ALTERNATIVE) unless the
        # missing artifact is known to be regenerable.
        return self._record(
            task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
            category=FailureCategory.DEPENDENCY, code=code,
            severity=severity,
            retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
            correlation_id=correlation_id,
            details={**context},
        )

    def classify_infrastructure_failure(
        self,
        *,
        task_id: str,
        code: str,
        subtask_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        severity: Severity = Severity.CRITICAL,
        correlation_id: str = "",
        context: Optional[dict[str, Any]] = None,
    ) -> FailureRecord:
        """Classify infrastructure failure (Redis/LiteLLM/SQLite/process)."""
        context = context or {}
        code_l = code.lower()
        # Infrastructure failures are generally transient (service may recover),
        # but we conservatively mark them RETRYABLE with backoff rather than
        # immediate retry.
        return self._record(
            task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
            category=FailureCategory.INFRASTRUCTURE, code=code_l,
            severity=severity,
            retryability=Retryability.RETRYABLE,
            correlation_id=correlation_id,
            details={**context},
        )

    def classify_quality_failure(
        self,
        *,
        task_id: str,
        code: str,
        subtask_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        severity: Severity = Severity.MEDIUM,
        correlation_id: str = "",
        context: Optional[dict[str, Any]] = None,
    ) -> FailureRecord:
        """Classify a quality failure (QA rejection, missing deliverable)."""
        context = context or {}
        code_l = code.lower()
        # QA rejection requires rework/reassignment, not blind retry.
        return self._record(
            task_id=task_id, subtask_id=subtask_id, agent_id=agent_id,
            category=FailureCategory.QUALITY, code=code_l,
            severity=severity,
            retryability=Retryability.RECOVERABLE_WITH_ALTERNATIVE,
            correlation_id=correlation_id,
            details={**context},
        )

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _record(
        self,
        *,
        task_id: str,
        subtask_id: Optional[str],
        agent_id: Optional[str],
        category: FailureCategory,
        code: str,
        severity: Severity,
        retryability: Retryability,
        correlation_id: str,
        details: dict[str, Any],
    ) -> FailureRecord:
        self._counter += 1
        return FailureRecord(
            failure_id=_new_id("fail"),
            task_id=task_id,
            subtask_id=subtask_id,
            agent_id=agent_id,
            failure_category=category,
            failure_code=code,
            severity=severity,
            retryability=retryability,
            correlation_id=correlation_id,
            details=details,
        )

    def _provider_record(
        self,
        task_id: str,
        subtask_id: Optional[str],
        agent_id: Optional[str],
        code: str,
        severity: Severity,
        retryability: Retryability,
        correlation_id: str,
        message: str,
        status_code: Optional[int],
        context: dict[str, Any],
    ) -> FailureRecord:
        self._counter += 1
        details = {"message": message, **context}
        if status_code is not None:
            details["http_status"] = status_code
        return FailureRecord(
            failure_id=_new_id("fail"),
            task_id=task_id,
            subtask_id=subtask_id,
            agent_id=agent_id,
            failure_category=FailureCategory.PROVIDER,
            failure_code=code,
            severity=severity,
            retryability=retryability,
            correlation_id=correlation_id,
            details=details,
        )
