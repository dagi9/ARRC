"""Strongly-typed engineering identifiers for the NG1 architecture.

All engineering subsystem identifiers derive from :class:`EngineeringID`,
which wraps a non-empty string with a stable prefix. This gives compile-time
type safety (a ``ProjectID`` cannot be mistaken for a ``TaskID``) while
remaining simple, JSON-serializable, and compatible with the existing
ARRC dataclass style.

Every identifier is:
- immutable (a ``str`` subclass),
- non-empty,
- prefix-namespaced for readability and debugging,
- generatable via ``.generate()`` using a UUID4 suffix.

These are *value objects*, not entity records. They carry no business state.
"""

from __future__ import annotations

import uuid
from typing import TypeVar

__all__ = [
    "EngineeringID",
    "ProjectID",
    "ObjectiveID",
    "SpecificationID",
    "WorkflowID",
    "TaskID",
    "TeamID",
    "AgentID",
    "AgentConfigurationID",
    "ConfigurationSnapshotID",
    "CapabilityID",
    "ToolID",
    "WorkspaceID",
    "ChangeSetID",
    "VerificationRunID",
    "ExecutionSessionID",
    "ExecutionEventID",
    "SessionID",
    "CheckpointID",
    "ArtifactID",
    "WorkspaceID",
    "ChangeSetID",
    "new_id",
]


T = TypeVar("T", bound="EngineeringID")


class EngineeringID(str):
    """Base type for all engineering subsystem identifiers.

    Subclasses must set ``_prefix``. The value is validated to be a
    non-empty string and stored stripped of surrounding whitespace.
    """

    _prefix: str = "eng"

    def __new__(cls: type[T], value: str) -> T:
        if value is None:
            raise ValueError(f"{cls.__name__} must be a non-empty string")
        stripped = str(value).strip()
        if not stripped:
            raise ValueError(f"{cls.__name__} must be a non-empty string")
        instance = super().__new__(cls, stripped)
        instance._prefix = cls._prefix  # type: ignore[attr-defined]
        return instance

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}('{self}')"

    @classmethod
    def generate(cls: type[T]) -> T:
        """Generate a new identifier with the subclass prefix."""
        return cls(f"{cls._prefix}-{uuid.uuid4().hex[:12]}")  # type: ignore[call-arg]

    @property
    def prefix(self) -> str:
        return self._prefix


class ProjectID(EngineeringID):
    """Identifier for a software project under ARRC management."""
    _prefix = "proj"


class ObjectiveID(EngineeringID):
    """Identifier for a human engineering objective submitted to ARRC."""
    _prefix = "obj"


class SpecificationID(EngineeringID):
    """Identifier for an IES-produced EngineeringSpecification."""
    _prefix = "spec"


class WorkflowID(EngineeringID):
    """Identifier for an AWE-produced WorkflowGraph."""
    _prefix = "wf"


class TaskID(EngineeringID):
    """Identifier for a unit of work (reuses the Core task concept)."""
    _prefix = "task"


class TeamID(EngineeringID):
    """Identifier for an M-Ma'ed engineering team."""
    _prefix = "team"


class AgentID(EngineeringID):
    """Identifier for an ARRC agent instance (reuses the Core agent concept)."""
    _prefix = "agent"


class AgentConfigurationID(EngineeringID):
    """Identifier for an ACS-produced AgentConfiguration."""
    _prefix = "cfg"


class ConfigurationSnapshotID(EngineeringID):
    """Identifier for an immutable AgentConfigurationSnapshot."""
    _prefix = "snap"


class CapabilityID(EngineeringID):
    """Identifier for an ACTIS-registered capability."""
    _prefix = "cap"


class ToolID(EngineeringID):
    """Identifier for an ACTIS-registered tool interface."""
    _prefix = "tool"


class WorkspaceID(EngineeringID):
    """Identifier for an EWIS-managed workspace."""
    _prefix = "ws"


class ChangeSetID(EngineeringID):
    """Identifier for an EWIS change set."""
    _prefix = "changeset"


class VerificationRunID(EngineeringID):
    """Identifier for a CEFS verification run."""
    _prefix = "verify"


class ExecutionSessionID(EngineeringID):
    """Identifier for an ELRS execution session."""
    _prefix = "session"


class ExecutionEventID(EngineeringID):
    """Identifier for an ELRS execution event."""
    _prefix = "evt"


class SessionID(EngineeringID):
    """Identifier for an M-Ma'ed collective engineering session."""
    _prefix = "sess"


class CheckpointID(EngineeringID):
    """Identifier for an ELRS execution checkpoint."""
    _prefix = "ckpt"


class ArtifactID(EngineeringID):
    """Identifier for a durable engineering artifact."""
    _prefix = "artifact"


class WorkspaceID(EngineeringID):
    """Identifier for an EWIS-managed workspace."""
    _prefix = "ws"


class ChangeSetID(EngineeringID):
    """Identifier for an EWIS change set."""
    _prefix = "changeset"


class VerificationPlanID(EngineeringID):
    """Identifier for a CEFS verification plan."""
    _prefix = "verifyplan"


class VerificationRunID(EngineeringID):
    """Identifier for a CEFS verification run."""
    _prefix = "verifrun"


class QualityGateID(EngineeringID):
    """Identifier for a CEFS quality gate definition."""
    _prefix = "qgate"


class VerificationEvidenceID(EngineeringID):
    """Identifier for a CEFS verification evidence record."""
    _prefix = "qevidence"


def new_id(prefix: str) -> str:
    """Generate a legacy-style identifier string (backward compatible).

    Used by existing Core code paths that expect plain ``str`` ids such as
    ``evt-<hex>`` or ``assess-<task_id>``. New NG1 code should prefer the
    typed identifiers above.
    """
    return f"{prefix}-{uuid.uuid4().hex[:12]}"
