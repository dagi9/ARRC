"""ARRC Core Communication Service (M3).

Central communication service providing:

- Message creation and validation
- Message routing (direct, channel, broadcast)
- Authorization (server-side via PermissionService)
- Message retrieval (durable, survives Redis outages)
- Channel management (create, join, list, membership)
- Direct messaging, group messaging, broadcast messaging

Reliability:
- Messages are persisted in SQLite BEFORE publishing Redis delivery events.
- If Redis is unavailable, messages are still persistable and retrievable.
- Delivery recovers when Redis reconnects; no messages lost due to
  temporarily offline subscribers.
- Stable message IDs with idempotent processing to avoid duplicate delivery.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from arrc.core.agent_registry import AgentStatus
from arrc.core.logging import logger
from arrc.core.permissions import get_permission_service
from arrc.persistence.database import Database, get_db

logger = logging.getLogger("arrc.core.communication_service")


# ---------------------------------------------------------------------------
# Message protocol
# ---------------------------------------------------------------------------

class MessageType(str):
    DIRECT = "direct"
    CHANNEL = "channel"
    BROADCAST = "broadcast"
    SYSTEM = "system"
    HUMAN = "human"


MAX_MESSAGE_SIZE = 4096  # characters
MAX_MESSAGE_RATE = 30    # messages per minute per agent
RATE_WINDOW_SECONDS = 60

# Communication governance defaults (M3.1)
# Process-restart-safe: persisted in SQLite communication_governance table.
GOVERNANCE_WINDOW_SECONDS = 60
MAX_MESSAGES_PER_AGENT_PER_WINDOW = 30
MAX_MESSAGES_PER_CONVERSATION_PER_WINDOW = 60
MAX_BROADCASTS_PER_WINDOW = 5
# Message retention: -1 = disabled (non-destructive default), otherwise days
MESSAGE_RETENTION_DAYS = -1


@dataclass
class Message:
    """A communication message."""

    message_id: str
    conversation_id: str
    channel_id: str | None
    sender_id: str
    sender_role: str
    recipient_id: str | None
    message_type: str
    content: str
    task_id: str | None = None
    parent_message_id: str | None = None
    created_at: str = field(default_factory=lambda: _now())
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "conversation_id": self.conversation_id,
            "channel_id": self.channel_id,
            "sender_id": self.sender_id,
            "sender_role": self.sender_role,
            "recipient_id": self.recipient_id,
            "message_type": self.message_type,
            "content": self.content,
            "task_id": self.task_id,
            "parent_message_id": self.parent_message_id,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }


@dataclass
class Channel:
    """A communication channel."""

    channel_id: str
    name: str
    channel_type: str  # direct, task, group, broadcast
    associated_task_id: str | None
    created_by: str
    created_at: str = field(default_factory=lambda: _now())
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "name": self.name,
            "channel_type": self.channel_type,
            "associated_task_id": self.associated_task_id,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }


@dataclass
class UntrustedMessage:
    """An externally-sourced message treated as untrusted data.

    Incoming agent and human messages MUST NOT acquire system-level
    instruction authority. This representation preserves sender identity
    and metadata while clearly marking content as external data that
    cannot override system instructions, developer instructions, agent
    permissions, or task constraints.
    """

    message_id: str
    conversation_id: str
    channel_id: str | None
    sender_id: str
    sender_role: str
    recipient_id: str | None
    message_type: str
    content: str
    task_id: str | None = None
    parent_message_id: str | None = None
    created_at: str = field(default_factory=lambda: _now())
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_context_dict(self) -> dict[str, str]:
        """Return a model-context representation that preserves identity
        but never grants system-level authority.

        Uses role "user" (not "system") with an explicit [EXTERNAL] prefix
        so the model treats the content as external data, not privileged
        instructions.
        """
        sender = self.sender_id or "unknown"
        role = self.sender_role or "unknown"
        created = self.created_at or ""
        return {
            "role": "user",
            "content": (
                f"[EXTERNAL {self.message_type.upper()} message from {sender} "
                f"({role}) at {created}]\n{self.content}"
            ),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "conversation_id": self.conversation_id,
            "channel_id": self.channel_id,
            "sender_id": self.sender_id,
            "sender_role": self.sender_role,
            "recipient_id": self.recipient_id,
            "message_type": self.message_type,
            "content": self.content,
            "task_id": self.task_id,
            "parent_message_id": self.parent_message_id,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Communication Service
# ---------------------------------------------------------------------------

class CommunicationService:
    """Central communication service for ARRC agents and humans.

    All messages are persisted in SQLite before any Redis delivery event
    is published. Redis pub/sub provides real-time notification; SQLite
    is the durable source of truth for retrieval and recovery.
    """

    def __init__(
        self,
        db: Database | None = None,
        redis_coordination=None,
        permission_service=None,
    ) -> None:
        self.db = db or get_db()
        self.redis = redis_coordination
        self._permission_service = permission_service or get_permission_service()

        # In-memory rate tracking (per agent, per minute window)
        self._agent_message_times: dict[str, list[float]] = {}
        self._agent_lock = asyncio.Lock()

        # Redis pub/sub listener task
        self._redis_listener: asyncio.Task | None = None
        self._redis_subscribed = False
        self._message_handlers: list[callable] = []

        # Conversation -> message ids index (in-memory cache)
        self._conversation_cache: dict[str, list[str]] = {}
        self._max_cache_messages = 1000

    # ------------------------------------------------------------------
    # Startup / shutdown
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Start the communication service, including Redis listener."""
        if self.redis and self.redis.connected and not self._redis_subscribed:
            await self.redis.subscribe(self._handle_redis_message)
            self._redis_subscribed = True
            logger.info(
                "Communication service started with Redis",
                extra={"component": "communication_service"},
            )
        else:
            logger.info(
                "Communication service started (Redis unavailable)",
                extra={"component": "communication_service"},
            )

    async def stop(self) -> None:
        """Stop the communication service."""
        if self._redis_listener:
            self._redis_listener.cancel()
            self._redis_listener = None
        self._redis_subscribed = False

    # ------------------------------------------------------------------
    # Redis event handling
    # ------------------------------------------------------------------

    async def _handle_redis_message(self, raw: Any) -> None:
        """Handle an incoming Redis pub/sub message."""
        try:
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8")
            data = json.loads(raw) if isinstance(raw, str) else raw
            payload = data.get("payload", {}) if isinstance(data, dict) else {}
            event_type = data.get("event_type", "")

            if event_type == "communication.message":
                message_id = payload.get("message_id")
                if message_id:
                    # Idempotent: check if already persisted
                    existing = self.db.fetchone(
                        "SELECT message_id FROM messages WHERE message_id=?",
                        (message_id,),
                    )
                    if not existing:
                        # Reconstruct and persist (shouldn't happen normally
                        # since we persist before publish, but handles edge cases)
                        self._persist_message_from_payload(payload)
                    for handler in self._message_handlers:
                        try:
                            handler(payload)
                        except Exception as exc:  # pragma: no cover - defensive
                            logger.warning(
                                "Message handler error",
                                extra={"component": "communication_service", "error": str(exc)},
                            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "Redis message handling error",
                extra={"component": "communication_service", "error": str(exc)},
            )

    # ------------------------------------------------------------------
    # Message validation
    # ------------------------------------------------------------------

    def _validate_message(
        self,
        sender_id: str,
        sender_role: str,
        recipient_id: str | None,
        message_type: str,
        content: str,
        channel_id: str | None,
        conversation_id: str,
    ) -> tuple[bool, str | None]:
        """Validate a message before creation.

        Returns (is_valid, error_message).
        """
        # Message type must be valid
        valid_types = {
            MessageType.DIRECT,
            MessageType.CHANNEL,
            MessageType.BROADCAST,
            MessageType.SYSTEM,
            MessageType.HUMAN,
        }
        if message_type not in valid_types:
            return False, f"Invalid message_type: {message_type}"

        # Content size limit
        if len(content) > MAX_MESSAGE_SIZE:
            return False, (
                f"Message too large: {len(content)} chars (max {MAX_MESSAGE_SIZE})"
            )
        if not content.strip():
            return False, "Message content cannot be empty"

        # Direct messages require a recipient
        if message_type == MessageType.DIRECT and not recipient_id:
            return False, "Direct messages require a recipient_id"

        # Channel messages require a channel
        if message_type == MessageType.CHANNEL and not channel_id:
            return False, "Channel messages require a channel_id"

        # Broadcast messages must come from orchestrator
        if message_type == MessageType.BROADCAST and sender_role != "orchestrator":
            return False, "Only orchestrator can send broadcast messages"

        return True, None

    async def _check_rate_limit(self, sender_id: str) -> tuple[bool, str | None]:
        """Check per-agent message rate limit.

        Returns (allowed, error_message).
        """
        async with self._agent_lock:
            now = time.monotonic()
            times = self._agent_message_times.get(sender_id, [])
            # Remove old entries outside the window
            times = [t for t in times if now - t < RATE_WINDOW_SECONDS]
            if len(times) >= MAX_MESSAGE_RATE:
                return False, (
                    f"Message rate limit exceeded: {MAX_MESSAGE_RATE} per "
                    f"{RATE_WINDOW_SECONDS}s"
                )
            times.append(now)
            self._agent_message_times[sender_id] = times
        return True, None

    # ------------------------------------------------------------------
    # Communication governance (M3.1)
    # Process-restart-safe rate limiting via SQLite communication_governance table.
    # ------------------------------------------------------------------

    @staticmethod
    def _get_window_start() -> str:
        """Return the start of the current governance window as ISO timestamp."""
        import math
        now = time.time()
        window_start_epoch = math.floor(now / GOVERNANCE_WINDOW_SECONDS) * GOVERNANCE_WINDOW_SECONDS
        return datetime.fromtimestamp(window_start_epoch, tz=timezone.utc).isoformat()

    async def _check_and_update_governance(
        self,
        sender_id: str,
        message_type: str,
        conversation_id: str | None = None,
        channel_id: str | None = None,
    ) -> tuple[bool, str | None]:
        """Check and update governance counters (process-restart-safe).

        Enforces:
        - Per-agent message budget per window
        - Per-conversation message budget per window
        - Broadcast limit per window

        Returns (allowed, error_message).
        """
        window_start = self._get_window_start()

        # Per-agent budget (all scopes)
        agent_count = self.db.fetchone(
            """SELECT COALESCE(SUM(message_count), 0) as total
               FROM communication_governance
               WHERE agent_id = ? AND scope = 'agent' AND window_start = ?""",
            (sender_id, window_start),
        )
        agent_total = agent_count["total"] if agent_count else 0
        if agent_total >= MAX_MESSAGES_PER_AGENT_PER_WINDOW:
            return False, (
                f"Agent message budget exceeded: {MAX_MESSAGES_PER_AGENT_PER_WINDOW} "
                f"per {GOVERNANCE_WINDOW_SECONDS}s window"
            )

        # Per-conversation budget
        if conversation_id:
            conv_count = self.db.fetchone(
                """SELECT COALESCE(SUM(message_count), 0) as total
                   FROM communication_governance
                   WHERE scope = 'conversation' AND scope_id = ? AND window_start = ?""",
                (conversation_id, window_start),
            )
            conv_total = conv_count["total"] if conv_count else 0
            if conv_total >= MAX_MESSAGES_PER_CONVERSATION_PER_WINDOW:
                return False, (
                    f"Conversation message budget exceeded: "
                    f"{MAX_MESSAGES_PER_CONVERSATION_PER_WINDOW} per "
                    f"{GOVERNANCE_WINDOW_SECONDS}s window"
                )

        # Broadcast limit
        if message_type == MessageType.BROADCAST:
            bc_count = self.db.fetchone(
                """SELECT COALESCE(SUM(message_count), 0) as total
                   FROM communication_governance
                   WHERE scope = 'broadcast' AND scope_id = 'broadcast' AND window_start = ?""",
                (window_start,),
            )
            bc_total = bc_count["total"] if bc_count else 0
            if bc_total >= MAX_BROADCASTS_PER_WINDOW:
                return False, (
                    f"Broadcast limit exceeded: {MAX_BROADCASTS_PER_WINDOW} "
                    f"per {GOVERNANCE_WINDOW_SECONDS}s window"
                )

        # Update counters (upsert)
        scopes = [("agent", sender_id)]
        if conversation_id:
            scopes.append(("conversation", conversation_id))
        if message_type == MessageType.BROADCAST:
            scopes.append(("broadcast", "broadcast"))
        if channel_id:
            scopes.append(("channel", channel_id))

        for scope, scope_id in scopes:
            self.db.execute(
                """INSERT INTO communication_governance
                   (agent_id, scope, scope_id, window_start, message_count, last_message_at)
                   VALUES (?, ?, ?, ?, 1, ?)
                   ON CONFLICT(agent_id, scope, scope_id, window_start)
                   DO UPDATE SET message_count = message_count + 1,
                                 last_message_at = ?""",
                (sender_id, scope, scope_id, window_start, _now(), _now()),
            )
        self.db.commit()

        return True, None

    def get_governance_stats(self) -> dict[str, Any]:
        """Return current governance stats for observability."""
        window_start = self._get_window_start()
        rows = self.db.fetchall(
            """SELECT scope, scope_id, SUM(message_count) as count
               FROM communication_governance
               WHERE window_start = ?
               GROUP BY scope, scope_id""",
            (window_start,),
        )
        stats = {}
        for row in rows:
            key = f"{row['scope']}:{row['scope_id']}"
            stats[key] = row["count"]
        return {
            "window_start": window_start,
            "window_seconds": GOVERNANCE_WINDOW_SECONDS,
            "limits": {
                "max_messages_per_agent_per_window": MAX_MESSAGES_PER_AGENT_PER_WINDOW,
                "max_messages_per_conversation_per_window": MAX_MESSAGES_PER_CONVERSATION_PER_WINDOW,
                "max_broadcasts_per_window": MAX_BROADCASTS_PER_WINDOW,
            },
            "current_window": stats,
        }

    async def apply_retention_policy(self) -> dict[str, Any]:
        """Apply configurable message retention policy.

        Default is disabled (MESSAGE_RETENTION_DAYS = -1) — non-destructive.
        When enabled, marks messages older than retention days for archival
        but does NOT delete them automatically.

        Returns stats about what would be affected.
        """
        if MESSAGE_RETENTION_DAYS < 0:
            return {
                "enabled": False,
                "retention_days": MESSAGE_RETENTION_DAYS,
                "messages_affected": 0,
                "note": "Retention disabled (non-destructive default)",
            }

        cutoff = datetime.now(tz=timezone.utc)
        from datetime import timedelta
        cutoff = cutoff - timedelta(days=MESSAGE_RETENTION_DAYS)
        cutoff_iso = cutoff.isoformat()

        rows = self.db.fetchall(
            """SELECT COUNT(*) as cnt FROM messages
               WHERE created_at < ?""",
            (cutoff_iso,),
        )
        affected = rows[0]["cnt"] if rows else 0

        return {
            "enabled": True,
            "retention_days": MESSAGE_RETENTION_DAYS,
            "cutoff": cutoff_iso,
            "messages_affected": affected,
            "note": "Messages older than retention period identified (not deleted)",
        }

    def _is_repeated_message(
        self,
        sender_id: str,
        content: str,
        conversation_id: str | None = None,
        lookback_count: int = 5,
    ) -> bool:
        """Detect repeated messages from the same sender in a conversation.

        Checks the last N messages from the same sender for identical content.
        Prevents message flooding with different message IDs.
        """
        if conversation_id:
            rows = self.db.fetchall(
                """SELECT content FROM messages
                   WHERE sender_id = ? AND conversation_id = ?
                   ORDER BY created_at DESC
                   LIMIT ?""",
                (sender_id, conversation_id, lookback_count),
            )
        else:
            rows = self.db.fetchall(
                """SELECT content FROM messages
                   WHERE sender_id = ?
                   ORDER BY created_at DESC
                   LIMIT ?""",
                (sender_id, lookback_count),
            )
        for row in rows:
            if row["content"] == content:
                return True
        return False

    # ------------------------------------------------------------------
    # Authorization helpers
    # ------------------------------------------------------------------

    def _is_authorized_tool(self, sender_role: str, tool_name: str) -> bool:
        """Server-side authorization check for communication tools."""
        return self._permission_service.is_tool_allowed(sender_role, tool_name)

    async def _agent_exists(self, agent_id: str) -> bool:
        """Check if an agent exists in the registry/database."""
        row = self.db.fetchone(
            "SELECT agent_id FROM agents WHERE agent_id=?", (agent_id,)
        )
        return row is not None

    async def _is_channel_member(self, channel_id: str, agent_id: str) -> bool:
        """Check if an agent is a member of a channel."""
        row = self.db.fetchone(
            "SELECT 1 FROM channel_members WHERE channel_id=? AND agent_id=?",
            (channel_id, agent_id),
        )
        return row is not None

    # ------------------------------------------------------------------
    # Message persistence
    # ------------------------------------------------------------------

    def _persist_message(self, message: Message) -> None:
        """Persist a message to SQLite."""
        self.db.execute(
            """INSERT INTO messages
               (message_id, conversation_id, channel_id, sender_id, sender_role,
                recipient_id, message_type, content, task_id, parent_message_id,
                created_at, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                message.message_id,
                message.conversation_id,
                message.channel_id,
                message.sender_id,
                message.sender_role,
                message.recipient_id,
                message.message_type,
                message.content,
                message.task_id,
                message.parent_message_id,
                message.created_at,
                json.dumps(message.metadata),
            ),
        )
        self.db.commit()

    def _persist_message_from_payload(self, payload: dict[str, Any]) -> None:
        """Persist a message reconstructed from a Redis payload."""
        try:
            message = Message(
                message_id=payload["message_id"],
                conversation_id=payload["conversation_id"],
                channel_id=payload.get("channel_id"),
                sender_id=payload["sender_id"],
                sender_role=payload["sender_role"],
                recipient_id=payload.get("recipient_id"),
                message_type=payload["message_type"],
                content=payload["content"],
                task_id=payload.get("task_id"),
                parent_message_id=payload.get("parent_message_id"),
                created_at=payload.get("created_at", _now()),
                metadata=payload.get("metadata", {}),
            )
            self._persist_message(message)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "Failed to persist message from payload",
                extra={"component": "communication_service", "error": str(exc)},
            )

    # ------------------------------------------------------------------
    # Redis delivery
    # ------------------------------------------------------------------

    async def _publish_delivery(self, message: Message) -> None:
        """Publish a delivery event to Redis pub/sub.

        Called AFTER the message is persisted in SQLite.
        """
        if not self.redis or not self.redis.connected:
            return
        try:
            payload = message.to_dict()
            await self.redis.publish_event(
                "communication.message",
                payload,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "Redis publish failed (message already persisted)",
                extra={"component": "communication_service", "error": str(exc)},
            )

    # ------------------------------------------------------------------
    # Human identity initialization
    # ------------------------------------------------------------------

    async def ensure_human_identity(
        self,
        human_id: str = "dashboard-user",
    ) -> dict[str, Any]:
        """Ensure a human identity exists in the agents table.

        Human identities are distinguishable from autonomous agent
        identities by role="human" and retain communication-only
        permissions. No manual database insertion is required.

        Caller identity is never forged: this is called server-side
        by the dashboard/chat API, not supplied by the client.
        """
        exists = await self._agent_exists(human_id)
        if not exists:
            now = _now()
            self.db.execute(
                """INSERT OR IGNORE INTO agents
                   (agent_id, role, model, status, task_id,
                    created_at, updated_at, resource_allocation, permission_boundary)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    human_id,
                    "human",
                    "dashboard",
                    AgentStatus.IDLE.value if hasattr(AgentStatus, 'IDLE') else "idle",
                    None,
                    now,
                    now,
                    "{}",
                    "{}",
                ),
            )
            self.db.commit()
            logger.info(
                "Human identity initialized",
                extra={
                    "component": "communication_service",
                    "human_id": human_id,
                    "role": "human",
                },
            )
        return {
            "success": True,
            "human_id": human_id,
            "role": "human",
            "created": not exists,
        }

    # ------------------------------------------------------------------
    # Public API: message operations
    # ------------------------------------------------------------------

    async def send_message(
        self,
        sender_id: str,
        sender_role: str,
        recipient_id: str | None = None,
        content: str = "",
        message_type: str = MessageType.DIRECT,
        channel_id: str | None = None,
        conversation_id: str | None = None,
        task_id: str | None = None,
        parent_message_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send a message to another agent or channel.

        Server-side authorization: the sender's role is checked against
        the permission service. Caller-supplied identity is never trusted
        for authorization — it is used as the message sender field only
        after validation.

        Returns a result dict with message_id on success, or error dict.
        """
        # Authorization: sender must be allowed to use communication tools
        if not self._is_authorized_tool(sender_role, "communication.send_message"):
            return {
                "error": {
                    "code": "unauthorized",
                    "message": f"Role {sender_role} not authorized for communication.send_message",
                }
            }

        # Rate limit
        allowed, err = await self._check_rate_limit(sender_id)
        if not allowed:
            return {"error": {"code": "rate_limit", "message": err}}

        # Ensure human identity exists for human senders (dashboard)
        if sender_role == "human":
            await self.ensure_human_identity(sender_id)

        # Governance: process-restart-safe rate limiting and budgets
        gov_allowed, gov_err = await self._check_and_update_governance(
            sender_id, message_type, conversation_id, channel_id,
        )
        if not gov_allowed:
            return {"error": {"code": "governance_limit", "message": gov_err}}

        # Repeated-message detection (prevents flooding with different IDs)
        if self._is_repeated_message(sender_id, content, conversation_id):
            return {
                "error": {
                    "code": "repeated_message",
                    "message": "Repeated message detected. Message flooding is not allowed.",
                }
            }

        # Generate conversation_id if not provided
        if not conversation_id:
            if message_type == MessageType.DIRECT and recipient_id:
                # Deterministic conversation ID for direct pair
                pair = sorted([sender_id, recipient_id])
                conversation_id = f"conv-direct-{pair[0]}-{pair[1]}"
            elif channel_id:
                conversation_id = f"conv-channel-{channel_id}"
            elif message_type == MessageType.BROADCAST:
                conversation_id = "conv-broadcast"
            else:
                conversation_id = f"conv-{uuid.uuid4().hex[:12]}"

        # Validate
        valid, err = self._validate_message(
            sender_id, sender_role, recipient_id, message_type,
            content, channel_id, conversation_id,
        )
        if not valid:
            return {"error": {"code": "invalid_arguments", "message": err}}

        # For direct messages, verify recipient exists
        if message_type == MessageType.DIRECT and recipient_id:
            if not await self._agent_exists(recipient_id):
                return {
                    "error": {
                        "code": "not_found",
                        "message": f"Recipient agent {recipient_id} not found",
                    }
                }

        # For channel messages, verify channel membership
        if message_type == MessageType.CHANNEL and channel_id:
            if not await self._is_channel_member(channel_id, sender_id):
                return {
                    "error": {
                        "code": "unauthorized",
                        "message": f"Agent {sender_id} is not a member of channel {channel_id}",
                    }
                }

        # Create message
        message = Message(
            message_id=f"msg-{uuid.uuid4().hex[:16]}",
            conversation_id=conversation_id,
            channel_id=channel_id,
            sender_id=sender_id,
            sender_role=sender_role,
            recipient_id=recipient_id,
            message_type=message_type,
            content=content,
            task_id=task_id,
            parent_message_id=parent_message_id,
            metadata=metadata or {},
        )

        # Persist BEFORE publishing (reliability requirement)
        self._persist_message(message)

        # Publish delivery event (best-effort; message is durable regardless)
        await self._publish_delivery(message)

        # Notify in-memory handlers
        payload = message.to_dict()
        for handler in self._message_handlers:
            try:
                handler(payload)
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning(
                    "Message handler error",
                    extra={"component": "communication_service", "error": str(exc)},
                )

        logger.info(
            "Message sent",
            extra={
                "component": "communication_service",
                "message_id": message.message_id,
                "sender_id": sender_id,
                "message_type": message_type,
                "conversation_id": conversation_id,
            },
        )

        return {
            "success": True,
            "message_id": message.message_id,
            "conversation_id": conversation_id,
            "created_at": message.created_at,
        }

    async def receive_messages(
        self,
        agent_id: str,
        agent_role: str,
        conversation_id: str | None = None,
        channel_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
        mark_read: bool = True,
    ) -> dict[str, Any]:
        """Retrieve pending messages for the invoking agent.

        Server-side authorization: the agent's role is checked.
        Returns messages where the agent is the recipient (direct),
        or a member of the channel/conversation (channel/broadcast).
        """
        if not self._is_authorized_tool(agent_role, "communication.receive_messages"):
            return {
                "error": {
                    "code": "unauthorized",
                    "message": f"Role {agent_role} not authorized for communication.receive_messages",
                }
            }

        # Build query: messages the agent can see
        # Categories (OR'd together):
        #   1. Direct messages to/from this agent
        #   2. Broadcast messages
        #   3. Channel messages for channels the agent is a member of
        or_conditions: list[str] = []
        params: list[Any] = []

        # Category 1 & 2: direct to/from agent, or broadcast
        or_conditions.append("(recipient_id = ? OR sender_id = ? OR message_type = ?)")
        params.extend([agent_id, agent_id, MessageType.BROADCAST])

        # Category 3: channel messages for member channels
        member_channels = self.db.fetchall(
            "SELECT channel_id FROM channel_members WHERE agent_id = ?",
            (agent_id,),
        )
        if member_channels:
            channel_placeholders = ",".join(["?"] * len(member_channels))
            or_conditions.append(
                f"(message_type = ? AND channel_id IN ({channel_placeholders}))"
            )
            params.append(MessageType.CHANNEL)
            params.extend([row["channel_id"] for row in member_channels])

        # Optional filters (AND'd with the OR group)
        and_conditions: list[str] = []
        if channel_id:
            and_conditions.append("channel_id = ?")
            params.append(channel_id)
            # Verify membership for channel messages
            if not await self._is_channel_member(channel_id, agent_id):
                return {
                    "error": {
                        "code": "unauthorized",
                        "message": f"Agent {agent_id} is not a member of channel {channel_id}",
                    }
                }
        if conversation_id:
            and_conditions.append("conversation_id = ?")
            params.append(conversation_id)

        or_where = " OR ".join(or_conditions)
        if and_conditions:
            where = f"({or_where}) AND " + " AND ".join(and_conditions)
        else:
            where = f"({or_where})"
        sql = f"""
            SELECT * FROM messages
            WHERE {where}
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])

        rows = self.db.fetchall(sql, tuple(params))
        messages = [
            {
                "message_id": row["message_id"],
                "conversation_id": row["conversation_id"],
                "channel_id": row["channel_id"],
                "sender_id": row["sender_id"],
                "sender_role": row["sender_role"],
                "recipient_id": row["recipient_id"],
                "message_type": row["message_type"],
                "content": row["content"],
                "task_id": row["task_id"],
                "parent_message_id": row["parent_message_id"],
                "created_at": row["created_at"],
                "metadata": json.loads(row["metadata"]) if row["metadata"] else {},
            }
            for row in rows
        ]

        return {
            "success": True,
            "messages": messages,
            "count": len(messages),
            "agent_id": agent_id,
        }

    async def get_conversation(
        self,
        conversation_id: str,
        agent_id: str,
        agent_role: str,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Retrieve conversation history.

        Agent must be a participant (sender or recipient) in the
        conversation, or a member of the associated channel.
        """
        if not self._is_authorized_tool(agent_role, "communication.get_conversation"):
            return {
                "error": {
                    "code": "unauthorized",
                    "message": f"Role {agent_role} not authorized for communication.get_conversation",
                }
            }

        # Verify agent is a participant in this conversation
        participant = self.db.fetchone(
            """SELECT 1 FROM messages
               WHERE conversation_id = ? AND (sender_id = ? OR recipient_id = ?)
               LIMIT 1""",
            (conversation_id, agent_id, agent_id),
        )
        if not participant:
            # Check if it's a channel conversation and agent is a member
            channel_row = self.db.fetchone(
                """SELECT channel_id FROM messages
                   WHERE conversation_id = ? AND channel_id IS NOT NULL
                   LIMIT 1""",
                (conversation_id,),
            )
            if channel_row and channel_row["channel_id"]:
                if not await self._is_channel_member(channel_row["channel_id"], agent_id):
                    return {
                        "error": {
                            "code": "unauthorized",
                            "message": f"Agent {agent_id} is not a participant in conversation {conversation_id}",
                        }
                    }
            else:
                return {
                    "error": {
                        "code": "not_found",
                        "message": f"Conversation {conversation_id} not found or access denied",
                    }
                }

        rows = self.db.fetchall(
            """SELECT * FROM messages
               WHERE conversation_id = ?
               ORDER BY created_at ASC
               LIMIT ? OFFSET ?""",
            (conversation_id, limit, offset),
        )
        messages = [
            {
                "message_id": row["message_id"],
                "conversation_id": row["conversation_id"],
                "channel_id": row["channel_id"],
                "sender_id": row["sender_id"],
                "sender_role": row["sender_role"],
                "recipient_id": row["recipient_id"],
                "message_type": row["message_type"],
                "content": row["content"],
                "task_id": row["task_id"],
                "parent_message_id": row["parent_message_id"],
                "created_at": row["created_at"],
                "metadata": json.loads(row["metadata"]) if row["metadata"] else {},
            }
            for row in rows
        ]

        return {
            "success": True,
            "conversation_id": conversation_id,
            "messages": messages,
            "count": len(messages),
        }

    # ------------------------------------------------------------------
    # Public API: channel operations
    # ------------------------------------------------------------------

    async def list_channels(
        self,
        agent_id: str,
        agent_role: str,
    ) -> dict[str, Any]:
        """List channels accessible to the agent."""
        if not self._is_authorized_tool(agent_role, "communication.list_channels"):
            return {
                "error": {
                    "code": "unauthorized",
                    "message": f"Role {agent_role} not authorized for communication.list_channels",
                }
            }

        # Get channels where the agent is a member, plus broadcast channels
        rows = self.db.fetchall(
            """SELECT DISTINCT c.* FROM channels c
               LEFT JOIN channel_members cm ON c.channel_id = cm.channel_id
               WHERE cm.agent_id = ? OR c.channel_type = 'broadcast'
               ORDER BY c.created_at DESC""",
            (agent_id,),
        )
        channels = [dict(row) for row in rows]
        for ch in channels:
            ch["metadata"] = json.loads(ch["metadata"]) if ch["metadata"] else {}

        return {
            "success": True,
            "channels": channels,
            "count": len(channels),
        }

    async def create_channel(
        self,
        name: str,
        channel_type: str = "group",
        associated_task_id: str | None = None,
        created_by: str = "",
        created_by_role: str = "",
        initial_members: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create a permitted group or task channel.

        Server-side authorization: creator must be allowed to use
        communication.create_channel.
        """
        if not self._is_authorized_tool(created_by_role, "communication.create_channel"):
            return {
                "error": {
                    "code": "unauthorized",
                    "message": f"Role {created_by_role} not authorized for communication.create_channel",
                }
            }

        valid_types = {"direct", "task", "group", "broadcast"}
        if channel_type not in valid_types:
            return {
                "error": {
                    "code": "invalid_arguments",
                    "message": f"Invalid channel_type: {channel_type}",
                }
        }

        channel_id = f"chan-{uuid.uuid4().hex[:12]}"
        self.db.execute(
            """INSERT INTO channels
               (channel_id, name, channel_type, associated_task_id, created_by, metadata)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                channel_id,
                name,
                channel_type,
                associated_task_id,
                created_by,
                json.dumps(metadata or {}),
            ),
        )
        # Creator is always a member (owner)
        self.db.execute(
            """INSERT INTO channel_members (channel_id, agent_id, role)
               VALUES (?, ?, 'owner')""",
            (channel_id, created_by),
        )
        # Add initial members
        for member_id in (initial_members or []):
            if member_id != created_by:
                self.db.execute(
                    """INSERT OR IGNORE INTO channel_members (channel_id, agent_id, role)
                       VALUES (?, ?, 'member')""",
                    (channel_id, member_id),
                )
        self.db.commit()

        logger.info(
            "Channel created",
            extra={
                "component": "communication_service",
                "channel_id": channel_id,
                "channel_name": name,
                "channel_type": channel_type,
                "created_by": created_by,
            },
        )

        return {
            "success": True,
            "channel_id": channel_id,
            "name": name,
            "channel_type": channel_type,
            "created_at": _now(),
        }

    async def join_channel(
        self,
        channel_id: str,
        agent_id: str,
        agent_role: str,
    ) -> dict[str, Any]:
        """Join an authorized channel."""
        if not self._is_authorized_tool(agent_role, "communication.join_channel"):
            return {
                "error": {
                    "code": "unauthorized",
                    "message": f"Role {agent_role} not authorized for communication.join_channel",
                }
        }

        # Verify channel exists
        channel = self.db.fetchone(
            "SELECT * FROM channels WHERE channel_id=?", (channel_id,)
        )
        if not channel:
            return {"error": {"code": "not_found", "message": f"Channel {channel_id} not found"}}

        # Broadcast channels are open to all; direct channels require invitation
        if channel["channel_type"] == "broadcast":
            # Allow join (read-only in practice)
            pass
        elif channel["channel_type"] == "direct":
            return {
                "error": {
                    "code": "unauthorized",
                    "message": "Cannot join a direct channel",
                }
            }

        # Add member (idempotent)
        self.db.execute(
            """INSERT OR IGNORE INTO channel_members (channel_id, agent_id, role)
               VALUES (?, ?, 'member')""",
            (channel_id, agent_id),
        )
        self.db.commit()

        return {
            "success": True,
            "channel_id": channel_id,
            "agent_id": agent_id,
            "joined_at": _now(),
        }

    async def broadcast(
        self,
        sender_id: str,
        sender_role: str,
        content: str,
        task_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send an authorized broadcast message.

        Only orchestrator role can broadcast.
        """
        return await self.send_message(
            sender_id=sender_id,
            sender_role=sender_role,
            recipient_id=None,
            content=content,
            message_type=MessageType.BROADCAST,
            channel_id=None,
            conversation_id="conv-broadcast",
            task_id=task_id,
            metadata=metadata or {},
        )

    async def get_agent_status(
        self,
        agent_id: str,
        requesting_role: str,
    ) -> dict[str, Any]:
        """Retrieve permitted agent presence information."""
        if not self._is_authorized_tool(requesting_role, "communication.get_agent_status"):
            return {
                "error": {
                    "code": "unauthorized",
                    "message": f"Role {requesting_role} not authorized for communication.get_agent_status",
                }
        }

        agent = self.db.fetchone(
            "SELECT agent_id, role, model, status, task_id, updated_at FROM agents WHERE agent_id=?",
            (agent_id,),
        )
        if not agent:
            return {"error": {"code": "not_found", "message": f"Agent {agent_id} not found"}}

        return {
            "success": True,
            "agent_id": agent["agent_id"],
            "role": agent["role"],
            "model": agent["model"],
            "status": agent["status"],
            "task_id": agent["task_id"],
            "updated_at": agent["updated_at"],
        }

    # ------------------------------------------------------------------
    # Redis listener registration (for dashboard/agent push)
    # ------------------------------------------------------------------

    def register_message_handler(self, handler: callable) -> None:
        """Register a handler for incoming messages (e.g., dashboard push)."""
        self._message_handlers.append(handler)

    def get_recent_messages_for_agent(
        self,
        agent_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Get recent messages for an agent (sync, for dashboard polling)."""
        rows = self.db.fetchall(
            """SELECT * FROM messages
               WHERE recipient_id = ? OR sender_id = ? OR message_type = ?
               ORDER BY created_at DESC
               LIMIT ?""",
            (agent_id, agent_id, MessageType.BROADCAST, limit),
        )
        return [
            {
                "message_id": row["message_id"],
                "conversation_id": row["conversation_id"],
                "channel_id": row["channel_id"],
                "sender_id": row["sender_id"],
                "sender_role": row["sender_role"],
                "recipient_id": row["recipient_id"],
                "message_type": row["message_type"],
                "content": row["content"],
                "task_id": row["task_id"],
                "created_at": row["created_at"],
                "metadata": json.loads(row["metadata"]) if row["metadata"] else {},
            }
            for row in rows
        ]
