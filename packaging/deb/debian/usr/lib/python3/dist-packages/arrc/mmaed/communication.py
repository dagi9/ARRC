"""M-Ma'ed — Structured agent communication protocol.

Typed communication protocol that replaces unrestricted conversational
messaging. Messages are categorized, routed, and permission-bounded.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MessageCategory(str, Enum):
    """Categories of structured agent communication."""

    TASK_UPDATE = "task_update"
    FINDING = "finding"
    QUESTION = "question"
    CLARIFICATION_REQUEST = "clarification_request"
    DECISION_PROPOSAL = "decision_proposal"
    DECISION_RESPONSE = "decision_response"
    DEPENDENCY_NOTIFICATION = "dependency_notification"
    BLOCKER = "blocker"
    HANDOFF = "handoff"
    REVIEW_REQUEST = "review_request"
    REVIEW_FEEDBACK = "review_feedback"
    COMPLETION_REPORT = "completion_report"
    ESCALATION = "escalation"


class MessageAudience(str, Enum):
    """Audience for a communication message."""

    DIRECT = "direct"           # to a specific agent
    TEAM = "team"              # to all session members
    SESSION = "session"        # session-wide announcement
    ORCHESTRATOR = "orchestrator"  # to the Orchestrator


class MessageStatus(str, Enum):
    """Status of a communication message."""

    SUBMITTED = "submitted"
    DELIVERED = "delivered"
    READ = "read"
    ACKNOWLEDGED = "acknowledged"
    EXPIRED = "expired"
    BLOCKED = "blocked"


@dataclass
class CollectiveMessage:
    """A structured communication message within a session."""

    message_id: str
    session_id: SessionID
    sender_agent_id: AgentID
    recipient_agent_id: Optional[AgentID] = None
    audience: MessageAudience = MessageAudience.TEAM
    message_type: MessageCategory = MessageCategory.TASK_UPDATE
    associated_task: Optional[str] = None
    content: str = ""
    evidence_references: list[str] = field(default_factory=list)
    priority: int = 5  # 1-10, higher = more urgent
    timestamp: str = field(default_factory=_now)
    correlation_id: Optional[str] = None
    status: MessageStatus = MessageStatus.SUBMITTED
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_direct(self) -> bool:
        return self.audience == MessageAudience.DIRECT

    def is_team(self) -> bool:
        return self.audience == MessageAudience.TEAM

    def is_session_wide(self) -> bool:
        return self.audience == MessageAudience.SESSION

    def is_for_orchestrator(self) -> bool:
        return self.audience == MessageAudience.ORCHESTRATOR

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "session_id": str(self.session_id),
            "sender_agent_id": str(self.sender_agent_id),
            "recipient_agent_id": str(self.recipient_agent_id) if self.recipient_agent_id else None,
            "audience": self.audience.value,
            "message_type": self.message_type.value,
            "associated_task": self.associated_task,
            "content": self.content,
            "evidence_references": self.evidence_references,
            "priority": self.priority,
            "timestamp": self.timestamp,
            "correlation_id": self.correlation_id,
            "status": self.status.value,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CollectiveMessage":
        return cls(
            message_id=data["message_id"],
            session_id=SessionID(data["session_id"]),
            sender_agent_id=AgentID(data["sender_agent_id"]),
            recipient_agent_id=AgentID(data["recipient_agent_id"]) if data.get("recipient_agent_id") else None,
            audience=MessageAudience(data.get("audience", "team")),
            message_type=MessageCategory(data.get("message_type", "task_update")),
            associated_task=data.get("associated_task"),
            content=data.get("content", ""),
            evidence_references=list(data.get("evidence_references", [])),
            priority=int(data.get("priority", 5)),
            timestamp=data.get("timestamp", _now()),
            correlation_id=data.get("correlation_id"),
            status=MessageStatus(data.get("status", "submitted")),
            metadata=data.get("metadata", {}),
        )


class CommunicationProtocol:
    """Structured communication protocol for M-Ma'ed sessions.

    Manages message creation, validation, routing, rate limiting,
    duplicate detection, and bounded history retrieval.
    """

    MAX_MESSAGE_SIZE = 4096  # characters
    MAX_MESSAGE_RATE = 30    # messages per minute per agent
    RATE_WINDOW_SECONDS = 60
    MAX_HISTORY_RETRIEVAL = 100  # bounded history

    def __init__(self, session_id: SessionID) -> None:
        self.session_id = session_id
        self._messages: dict[str, CollectiveMessage] = {}
        self._message_order: list[str] = []  # message_ids in submission order
        self._agent_message_count: dict[str, list[float]] = {}  # agent_id -> [timestamps]
        self._content_hashes: dict[str, str] = {}  # content_hash -> message_id (dedup)

    def _content_hash(self, content: str) -> str:
        import hashlib
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def submit(
        self,
        sender_agent_id: AgentID,
        recipient_agent_id: Optional[AgentID],
        audience: MessageAudience,
        message_type: MessageCategory,
        content: str,
        associated_task: Optional[str] = None,
        evidence_references: Optional[list[str]] = None,
        priority: int = 5,
        correlation_id: Optional[str] = None,
    ) -> Optional[CollectiveMessage]:
        """Submit a new message. Returns None if rejected (rate limit, size, duplicate)."""
        # Size limit
        if len(content) > self.MAX_MESSAGE_SIZE:
            return None

        # Rate limit
        now_ts = datetime.now(timezone.utc).timestamp()
        sender_key = str(sender_agent_id)
        timestamps = self._agent_message_count.get(sender_key, [])
        # Prune old timestamps outside the window
        timestamps = [t for t in timestamps if now_ts - t < self.RATE_WINDOW_SECONDS]
        if len(timestamps) >= self.MAX_MESSAGE_RATE:
            return None
        timestamps.append(now_ts)
        self._agent_message_count[sender_key] = timestamps

        # Duplicate detection
        content_hash = self._content_hash(content)
        if content_hash in self._content_hashes:
            return None  # duplicate

        message = CollectiveMessage(
            message_id=f"msg-{_now().replace(':', '').replace('-', '')}-{sender_key[-6:]}",
            session_id=self.session_id,
            sender_agent_id=sender_agent_id,
            recipient_agent_id=recipient_agent_id,
            audience=audience,
            message_type=message_type,
            associated_task=associated_task,
            content=content,
            evidence_references=evidence_references or [],
            priority=priority,
            correlation_id=correlation_id,
        )
        self._messages[message.message_id] = message
        self._message_order.append(message.message_id)
        self._content_hashes[content_hash] = message.message_id
        return message

    def get_message(self, message_id: str) -> Optional[CollectiveMessage]:
        return self._messages.get(message_id)

    def get_messages_for_agent(
        self,
        agent_id: AgentID,
        limit: int = MAX_HISTORY_RETRIEVAL,
    ) -> list[CollectiveMessage]:
        """Get messages relevant to an agent (direct, team, session-wide, or orchestrator-bound)."""
        result = []
        for msg_id in reversed(self._message_order):
            msg = self._messages[msg_id]
            if msg.sender_agent_id == agent_id:
                result.append(msg)
            elif msg.is_direct() and msg.recipient_agent_id == agent_id:
                result.append(msg)
            elif msg.is_team() or msg.is_session_wide():
                result.append(msg)
            elif msg.is_for_orchestrator():
                result.append(msg)
            if len(result) >= limit:
                break
        return result

    def get_messages_for_task(
        self,
        task_id: str,
        limit: int = MAX_HISTORY_RETRIEVAL,
    ) -> list[CollectiveMessage]:
        """Get messages associated with a specific task."""
        result = []
        for msg_id in reversed(self._message_order):
            msg = self._messages[msg_id]
            if msg.associated_task == task_id:
                result.append(msg)
            if len(result) >= limit:
                break
        return result

    def mark_delivered(self, message_id: str) -> bool:
        msg = self._messages.get(message_id)
        if msg is None:
            return False
        msg.status = MessageStatus.DELIVERED
        return True

    def mark_acknowledged(self, message_id: str) -> bool:
        msg = self._messages.get(message_id)
        if msg is None:
            return False
        msg.status = MessageStatus.ACKNOWLEDGED
        return True

    def count_by_category(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for msg in self._messages.values():
            cat = msg.message_type.value
            counts[cat] = counts.get(cat, 0) + 1
        return counts

    def count_by_agent(self, agent_id: AgentID) -> int:
        return sum(1 for m in self._messages.values() if m.sender_agent_id == agent_id)

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "messages": [m.to_dict() for m in self._messages.values()],
            "message_count": len(self._messages),
        }
