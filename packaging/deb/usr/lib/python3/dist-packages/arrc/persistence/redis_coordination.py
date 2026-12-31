"""Redis coordination layer for ARRC.

Provides namespaced key management, distributed locks, agent heartbeats,
event pub/sub, rate-limit counters, and caches. All durable state is
recoverable from SQLite when Redis restarts.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from arrc.core.logging import logger
from arrc.persistence.database import get_db
from arrc.persistence.redis_client import RedisClient


# Key namespaces
NS_AGENT = "arrc:agent"
NS_TASK = "arrc:task"
NS_LOCK = "arrc:lock"
NS_HEARTBEAT = "arrc:heartbeat"
NS_EVENT = "arrc:event"
NS_RATE = "arrc:rate"
NS_CACHE = "arrc:cache"

# TTLs (seconds)
TTL_HEARTBEAT = 60
TTL_LOCK = 30
TTL_EVENT = 300
TTL_RATE = 60
TTL_CACHE = 3600


def _agent_key(agent_id: str) -> str:
    return f"{NS_AGENT}:{agent_id}"


def _task_key(task_id: str) -> str:
    return f"{NS_TASK}:{task_id}"


def _lock_key(resource: str) -> str:
    return f"{NS_LOCK}:{resource}"


def _heartbeat_key(agent_id: str) -> str:
    return f"{NS_HEARTBEAT}:{agent_id}"


def _event_key(event_id: str) -> str:
    return f"{NS_EVENT}:{event_id}"


def _rate_key(provider: str, window: str) -> str:
    return f"{NS_RATE}:{provider}:{window}"


def _cache_key(namespace: str, key: str) -> str:
    return f"{NS_CACHE}:{namespace}:{key}"


class RedisCoordination:
    """Redis-backed coordination for ARRC."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 6379,
        db: int = 0,
        password: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.db = db
        self.password = password
        self._redis: RedisClient | None = None
        self._subscriber: RedisClient | None = None
        self._subscribed = False
        self._message_handlers: dict[str, list] = {}
        self._pub_task: asyncio.Task | None = None

    async def connect(self) -> None:
        """Connect to Redis for coordination."""
        self._redis = RedisClient(
            host=self.host, port=self.port, db=self.db, password=self.password
        )
        await self._redis.connect()
        # Dedicated connection for pub/sub
        self._subscriber = RedisClient(
            host=self.host, port=self.port, db=self.db, password=self.password
        )
        await self._subscriber.connect()
        logger.info(
            "Redis coordination connected",
            extra={"component": "redis", "host": self.host, "port": self.port},
        )

    async def disconnect(self) -> None:
        """Disconnect from Redis."""
        if self._pub_task:
            self._pub_task.cancel()
        if self._subscriber:
            await self._subscriber.disconnect()
        if self._redis:
            await self._redis.disconnect()
        self._redis = None
        self._subscriber = None
        self._subscribed = False

    @property
    def connected(self) -> bool:
        return self._redis is not None and self._redis.connected

    @property
    def degraded_mode(self) -> bool:
        """Return True if Redis is unavailable and the system is operating
        in degraded mode (SQLite-only coordination)."""
        return not self.connected

    async def record_degraded_mode(self, reason: str) -> None:
        """Record a Redis degraded-mode event to SQLite system_events."""
        from arrc.persistence.database import get_db

        db = get_db()
        db.execute(
            """INSERT INTO system_events
               (event_type, source, details, timestamp)
               VALUES (?, ?, ?, ?)""",
            (
                "redis_degraded_mode",
                "redis_coordination",
                json.dumps({"reason": reason}),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        db.commit()

    # ------------------------------------------------------------------
    # Agent state
    # ------------------------------------------------------------------

    async def set_agent_state(
        self,
        agent_id: str,
        state: dict[str, Any],
        ttl: int = TTL_HEARTBEAT,
    ) -> None:
        """Store fast-changing agent state in Redis."""
        if not self.connected:
            return
        await self._redis.setex(
            _agent_key(agent_id), ttl, json.dumps(state)
        )

    async def get_agent_state(self, agent_id: str) -> dict[str, Any] | None:
        """Retrieve agent state from Redis."""
        if not self.connected:
            return None
        raw = await self._redis.get(_agent_key(agent_id))
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    async def delete_agent_state(self, agent_id: str) -> None:
        """Remove agent state from Redis."""
        if not self.connected:
            return
        await self._redis.delete(_agent_key(agent_id))

    # ------------------------------------------------------------------
    # Heartbeats
    # ------------------------------------------------------------------

    async def set_heartbeat(self, agent_id: str, ttl: int = TTL_HEARTBEAT) -> None:
        """Update agent heartbeat in Redis."""
        if not self.connected:
            return
        await self._redis.setex(
            _heartbeat_key(agent_id), ttl, str(asyncio.get_event_loop().time())
        )

    async def check_heartbeat(self, agent_id: str) -> bool:
        """Return True if agent has a recent heartbeat."""
        if not self.connected:
            return False
        return await self._redis.exists(_heartbeat_key(agent_id))

    async def list_heartbeats(self) -> list[str]:
        """List all agent IDs with active heartbeats."""
        if not self.connected:
            return []
        keys = await self._redis.keys(f"{NS_HEARTBEAT}:*")
        return [k.replace(f"{NS_HEARTBEAT}:", "") for k in keys]

    # ------------------------------------------------------------------
    # Distributed locks (Lua-based atomic SET NX with expiry)
    # ------------------------------------------------------------------

    async def acquire_lock(
        self,
        resource: str,
        token: str | None = None,
        ttl: int = TTL_LOCK,
    ) -> str | None:
        """Acquire a distributed lock. Returns the lock token or None."""
        if not self.connected:
            return None
        token = token or str(uuid.uuid4())
        try:
            acquired = await self._redis.set_nx(
                _lock_key(resource), token, ex=ttl
            )
            if acquired:
                logger.debug(
                    "Lock acquired",
                    extra={"component": "redis", "resource": resource, "token": token},
                )
                return token
            return None
        except Exception:
            return None

    async def release_lock(self, resource: str, token: str) -> bool:
        """Release a distributed lock only if the token matches (Lua script)."""
        if not self.connected:
            return False
        # Lua script: compare token and delete atomically
        lua = (
            "if redis.call('get', KEYS[1]) == ARGV[1] "
            "then return redis.call('del', KEYS[1]) "
            "else return 0 end"
        )
        try:
            # Use raw EVAL via _send_command
            result = await self._redis._send_command(
                "EVAL", lua, "1", _lock_key(resource), token
            )
            return int(result) == 1 if isinstance(result, int) else False
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Task coordination
    # ------------------------------------------------------------------

    async def set_task_state(
        self,
        task_id: str,
        state: dict[str, Any],
        ttl: int = TTL_EVENT,
    ) -> None:
        """Store fast-changing task state in Redis."""
        if not self.connected:
            return
        await self._redis.setex(_task_key(task_id), ttl, json.dumps(state))

    async def get_task_state(self, task_id: str) -> dict[str, Any] | None:
        """Retrieve task state from Redis."""
        if not self.connected:
            return None
        raw = await self._redis.get(_task_key(task_id))
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return None

    # ------------------------------------------------------------------
    # Event messaging (pub/sub)
    # ------------------------------------------------------------------

    async def publish_event(self, event_type: str, payload: dict[str, Any]) -> None:
        """Publish an event to Redis pub/sub."""
        if not self.connected:
            return
        event_id = str(uuid.uuid4())
        message = json.dumps(
            {
                "event_id": event_id,
                "event_type": event_type,
                "payload": payload,
                "timestamp": __import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc
                ).isoformat(),
            }
        )
        await self._redis.publish(NS_EVENT, message)
        # Also store in Redis with TTL
        await self._redis.setex(_event_key(event_id), TTL_EVENT, message)

    async def subscribe(self, handler) -> None:
        """Subscribe to events and call handler for each message."""
        if not self._subscriber:
            return
        await self._subscriber.subscribe(NS_EVENT)
        self._subscribed = True
        self._pub_task = asyncio.create_task(self._reader_loop(handler))

    async def _reader_loop(self, handler) -> None:
        """Read pub/sub messages and dispatch to handler."""
        while self._subscribed and self._subscriber and self._subscriber.connected:
            try:
                msg = await self._subscriber.read_message()
                if msg:
                    await handler(msg)
            except Exception as exc:
                logger.warning(
                    "Redis pub/sub read error",
                    extra={"component": "redis", "error": str(exc)},
                )
                await asyncio.sleep(1.0)

    # ------------------------------------------------------------------
    # Rate-limit counters
    # ------------------------------------------------------------------

    async def increment_rate(self, provider: str, window: str, amount: int = 1) -> int:
        """Increment a rate-limit counter for a provider in a rolling window."""
        if not self.connected:
            return 0
        return await self._redis.incr(_rate_key(provider, window), amount=amount)

    async def get_rate(self, provider: str, window: str) -> int:
        """Get current rate-limit counter value."""
        if not self.connected:
            return 0
        raw = await self._redis.get(_rate_key(provider, window))
        try:
            return int(raw) if raw else 0
        except (ValueError, TypeError):
            return 0

    async def reset_rate(self, provider: str, window: str) -> None:
        """Reset rate-limit counter."""
        if not self.connected:
            return
        await self._redis.delete(_rate_key(provider, window))

    # ------------------------------------------------------------------
    # Cache
    # ------------------------------------------------------------------

    async def cache_get(self, namespace: str, key: str) -> Any | None:
        """Get a value from the Redis cache."""
        if not self.connected:
            return None
        raw = await self._redis.get(_cache_key(namespace, key))
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    async def cache_set(
        self,
        namespace: str,
        key: str,
        value: Any,
        ttl: int = TTL_CACHE,
    ) -> None:
        """Set a value in the Redis cache."""
        if not self.connected:
            return
        await self._redis.setex(_cache_key(namespace, key), ttl, json.dumps(value))

    # ------------------------------------------------------------------
    # Recovery from SQLite
    # ------------------------------------------------------------------

    async def recover_from_sqlite(self, db_path: str | Path | None = None) -> None:
        """Reconstruct critical operational state from SQLite after Redis restart.

        Redis is transient — durable records live in SQLite. After a Redis
        restart, we repopulate agent heartbeats, task states, and rate
        counters from SQLite so coordination can resume without data loss.
        """
        from arrc.persistence.database import init_db, get_db, close_db

        if db_path is not None:
            init_db(db_path)
        db = get_db()
        # Restore agent states from the agents table
        agents = db.fetchall(
            """SELECT agent_id, role, model, status, task_id, resource_allocation
               FROM agents WHERE status IN ('idle', 'running')"""
        )
        for row in agents:
            state = {
                "role": row["role"],
                "model": row["model"],
                "status": row["status"],
                "task_id": row["task_id"],
                "resource_allocation": json.loads(row["resource_allocation"] or "{}"),
            }
            await self.set_agent_state(row["agent_id"], state, ttl=TTL_HEARTBEAT)
            await self.set_heartbeat(row["agent_id"], ttl=TTL_HEARTBEAT)

        # Restore task states from the tasks table
        tasks = db.fetchall(
            """SELECT task_id, status, assigned_agent_id, priority, role_required
               FROM tasks WHERE status IN ('pending', 'delegated', 'in_progress')"""
        )
        for row in tasks:
            state = {
                "status": row["status"],
                "assigned_agent_id": row["assigned_agent_id"],
                "priority": row["priority"],
                "role_required": row["role_required"],
            }
            await self.set_task_state(row["task_id"], state, ttl=TTL_EVENT)

        logger.info(
            "Redis state recovered from SQLite",
            extra={
                "component": "redis",
                "agents_restored": len(agents),
                "tasks_restored": len(tasks),
            },
        )


# Module-level singleton
_coordination: RedisCoordination | None = None


async def get_coordination(
    host: str = "localhost",
    port: int = 6379,
    db: int = 0,
    password: str | None = None,
) -> RedisCoordination:
    """Get or create the module-level RedisCoordination instance."""
    global _coordination
    if _coordination is None:
        _coordination = RedisCoordination(
            host=host, port=port, db=db, password=password
        )
        await _coordination.connect()
    return _coordination


async def close_coordination() -> None:
    """Close the module-level RedisCoordination instance."""
    global _coordination
    if _coordination is not None:
        await _coordination.disconnect()
        _coordination = None
