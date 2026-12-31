"""M-Ma'ed — Shared engineering context system.

Provides controlled, relevance-based access to shared engineering information
without duplicating the entire project context into every agent prompt.

PIS remains the authoritative source for project intelligence. M-Ma'ed
maintains session-specific collective knowledge and references PIS evidence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ContextAccessLevel(str, Enum):
    """Levels of context access for an agent within a session."""

    SESSION_WIDE = "session_wide"     # full shared context
    TASK_SPECIFIC = "task_specific"   # context relevant to assigned tasks
    ROLE_SPECIFIC = "role_specific"   # context relevant to agent's role
    DEPENDENCY_DERIVED = "dependency_derived"  # context from dependency outputs
    AGENT_SPECIFIC = "agent_specific"   # context scoped to the agent alone


@dataclass
class ContextEntry:
    """A single entry in the shared engineering context."""

    entry_id: str
    session_id: SessionID
    key: str
    value: Any
    access_level: ContextAccessLevel
    contributing_agent: Optional[AgentID] = None
    associated_task: Optional[str] = None
    source_artifact: Optional[str] = None
    source_evidence: Optional[str] = None
    confidence: float = 1.0
    verification_status: str = "proposed"  # proposed/verified/rejected
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def is_verified(self) -> bool:
        return self.verification_status == "verified"


@dataclass
class ContextUpdate:
    """An update submitted by an agent to the shared context."""

    update_id: str
    session_id: SessionID
    contributing_agent: AgentID
    key: str
    value: Any
    access_level: ContextAccessLevel
    associated_task: Optional[str] = None
    source_artifact: Optional[str] = None
    source_evidence: Optional[str] = None
    confidence: float = 1.0
    verification_status: str = "proposed"
    created_at: str = field(default_factory=_now)


class SharedEngineeringContext:
    """Shared engineering context for a collective session.

    Context is organized by access level. Agents receive only the context
    relevant to their responsibility — never the entire team history.
    """

    def __init__(self, session_id: SessionID) -> None:
        self.session_id = session_id
        self._entries: dict[str, ContextEntry] = {}
        self._task_context: dict[str, list[str]] = {}  # task_id -> [entry_ids]
        self._role_context: dict[str, list[str]] = {}  # role -> [entry_ids]
        self._agent_context: dict[str, list[str]] = {}  # agent_id -> [entry_ids]

    def add_entry(
        self,
        key: str,
        value: Any,
        access_level: ContextAccessLevel,
        contributing_agent: Optional[AgentID] = None,
        associated_task: Optional[str] = None,
        source_artifact: Optional[str] = None,
        source_evidence: Optional[str] = None,
        confidence: float = 1.0,
        verification_status: str = "proposed",
    ) -> ContextEntry:
        """Add or update a context entry."""
        entry = ContextEntry(
            entry_id=f"ctx-{key}",
            session_id=self.session_id,
            key=key,
            value=value,
            access_level=access_level,
            contributing_agent=contributing_agent,
            associated_task=associated_task,
            source_artifact=source_artifact,
            source_evidence=source_evidence,
            confidence=confidence,
            verification_status=verification_status,
        )
        self._entries[key] = entry
        if associated_task:
            self._task_context.setdefault(associated_task, []).append(key)
        if contributing_agent:
            self._agent_context.setdefault(str(contributing_agent), []).append(key)
        return entry

    def get_entry(self, key: str) -> Optional[ContextEntry]:
        return self._entries.get(key)

    def get_for_agent(
        self,
        agent_id: AgentID,
        access_levels: Optional[list[ContextAccessLevel]] = None,
        task_id: Optional[str] = None,
    ) -> dict[str, ContextEntry]:
        """Get context entries relevant to an agent.

        Returns entries filtered by access level and optionally by task.
        Agents only see what they are authorized to access.
        """
        if access_levels is None:
            access_levels = [
                ContextAccessLevel.SESSION_WIDE,
                ContextAccessLevel.TASK_SPECIFIC,
                ContextAccessLevel.ROLE_SPECIFIC,
                ContextAccessLevel.DEPENDENCY_DERIVED,
                ContextAccessLevel.AGENT_SPECIFIC,
            ]

        result: dict[str, ContextEntry] = {}
        agent_key = str(agent_id)
        for key, entry in self._entries.items():
            if entry.access_level not in access_levels:
                continue
            if task_id and entry.associated_task != task_id:
                continue
            # Agent-specific context is only visible to the contributing agent
            if entry.access_level == ContextAccessLevel.AGENT_SPECIFIC:
                if entry.contributing_agent is None or str(entry.contributing_agent) != agent_key:
                    continue
            result[key] = entry
        return result

    def get_for_task(self, task_id: str) -> dict[str, ContextEntry]:
        """Get all context entries associated with a task."""
        entry_ids = self._task_context.get(task_id, [])
        return {
            eid: self._entries[eid]
            for eid in entry_ids
            if eid in self._entries
        }

    def get_verified(self) -> dict[str, ContextEntry]:
        """Get only verified context entries."""
        return {
            k: e for k, e in self._entries.items() if e.is_verified()
        }

    def mark_verified(self, key: str, verified_by: Optional[AgentID] = None) -> bool:
        """Mark a context entry as verified."""
        entry = self._entries.get(key)
        if entry is None:
            return False
        entry.verification_status = "verified"
        entry.updated_at = _now()
        return True

    def mark_rejected(self, key: str) -> bool:
        """Mark a context entry as rejected."""
        entry = self._entries.get(key)
        if entry is None:
            return False
        entry.verification_status = "rejected"
        entry.updated_at = _now()
        return True

    def list_keys(self) -> list[str]:
        return list(self._entries.keys())

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "entries": {
                k: {
                    "entry_id": e.entry_id,
                    "key": e.key,
                    "value": e.value,
                    "access_level": e.access_level.value,
                    "contributing_agent": str(e.contributing_agent) if e.contributing_agent else None,
                    "associated_task": e.associated_task,
                    "source_artifact": e.source_artifact,
                    "source_evidence": e.source_evidence,
                    "confidence": e.confidence,
                    "verification_status": e.verification_status,
                    "created_at": e.created_at,
                    "updated_at": e.updated_at,
                }
                for k, e in self._entries.items()
            },
        }
