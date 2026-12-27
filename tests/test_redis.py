"""Tests for Redis coordination layer (Milestone 2).

Verifies:
- Redis connection and health
- Namespaced key operations (agent state, task state)
- Distributed locks (acquire/release)
- Heartbeats
- Event pub/sub
- Rate-limit counters
- Cache
- Recovery from SQLite
- Redis restart does not destroy durable SQLite records
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.persistence.redis_coordination import RedisCoordination
from arrc.persistence.database import Database, init_db, close_db, get_db


async def test_redis_connect():
    """Redis client can connect and respond to PING."""
    coord = RedisCoordination()
    await coord.connect()
    assert coord.connected is True
    ping = await coord._redis.ping()
    assert ping is True
    await coord.disconnect()
    print("PASS: test_redis_connect")


async def test_agent_state():
    """Agent state can be stored and retrieved from Redis."""
    coord = RedisCoordination()
    await coord.connect()
    await coord.set_agent_state("agent-1", {"role": "builder", "status": "running"})
    state = await coord.get_agent_state("agent-1")
    assert state is not None
    assert state["role"] == "builder"
    assert state["status"] == "running"
    await coord.delete_agent_state("agent-1")
    state = await coord.get_agent_state("agent-1")
    assert state is None
    await coord.disconnect()
    print("PASS: test_agent_state")


async def test_distributed_lock():
    """Distributed locks can be acquired and released."""
    coord = RedisCoordination()
    await coord.connect()
    token = await coord.acquire_lock("resource-1", ttl=30)
    assert token is not None
    # Same resource should not be lockable again
    token2 = await coord.acquire_lock("resource-1", ttl=30)
    assert token2 is None
    # Release with correct token
    released = await coord.release_lock("resource-1", token)
    assert released is True
    # Release with wrong token should fail
    token3 = await coord.acquire_lock("resource-1", ttl=30)
    assert token3 is not None
    wrong = await coord.release_lock("resource-1", "wrong-token")
    assert wrong is False
    await coord.release_lock("resource-1", token3)
    await coord.disconnect()
    print("PASS: test_distributed_lock")


async def test_heartbeat():
    """Heartbeats can be set and checked."""
    coord = RedisCoordination()
    await coord.connect()
    await coord._redis.flushdb()
    assert await coord.check_heartbeat("agent-hb") is False
    await coord.set_heartbeat("agent-hb", ttl=60)
    assert await coord.check_heartbeat("agent-hb") is True
    hbs = await coord.list_heartbeats()
    assert "agent-hb" in hbs
    await coord.disconnect()
    print("PASS: test_heartbeat")


async def test_event_pubsub():
    """Events can be published and received via pub/sub."""
    coord = RedisCoordination()
    await coord.connect()
    await coord._redis.flushdb()
    received = []

    async def handler(msg):
        received.append(msg)

    await coord.subscribe(handler)
    await asyncio.sleep(0.5)  # Let subscription establish
    await coord.publish_event("task_completed", {"task_id": "task-1", "result": "ok"})
    await asyncio.sleep(2.0)  # Let message be delivered
    # Filter for actual message events (not subscribe confirmations)
    messages = [m for m in received if m.get("type") == "message"]
    assert len(messages) >= 1, f"Expected at least 1 message event, got {len(received)}"
    assert messages[0]["payload"]["payload"]["task_id"] == "task-1"
    await coord.disconnect()
    print("PASS: test_event_pubsub")


async def test_rate_limits():
    """Rate-limit counters can be incremented and read."""
    coord = RedisCoordination()
    await coord.connect()
    await coord.reset_rate("nim", "window-1")
    assert await coord.get_rate("nim", "window-1") == 0
    val1 = await coord.increment_rate("nim", "window-1", 5)
    assert val1 == 5
    val2 = await coord.increment_rate("nim", "window-1", 3)
    assert val2 == 8
    assert await coord.get_rate("nim", "window-1") == 8
    await coord.reset_rate("nim", "window-1")
    assert await coord.get_rate("nim", "window-1") == 0
    await coord.disconnect()
    print("PASS: test_rate_limits")


async def test_cache():
    """Cache operations work correctly."""
    coord = RedisCoordination()
    await coord.connect()
    await coord.cache_set("models", "llama-3.1", {"available": True, "latency": 120})
    val = await coord.cache_get("models", "llama-3.1")
    assert val is not None
    assert val["available"] is True
    assert val["latency"] == 120
    assert await coord.cache_get("models", "nonexistent") is None
    await coord.disconnect()
    print("PASS: test_cache")


async def test_sqlite_durable():
    """Durable records remain in SQLite even when Redis is flushed."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()

    # Write to SQLite directly
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    db.execute(
        """INSERT INTO agents (agent_id, role, model, status, task_id, resource_allocation)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("agent-durable", "builder", "nim/llama-3.1-8b-instruct", "running", "task-1", '{"model": "nim/llama-3.1-8b-instruct"}'),
    )
    db.execute(
        """INSERT INTO tasks (task_id, title, description, status, priority, correlation_id)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("task-1", "Durable task", "A task", "completed", 50, "corr-1"),
    )
    db.execute(
        """INSERT INTO task_history (task_id, from_status, to_status, changed_by, details)
           VALUES (?, ?, ?, ?, ?)""",
        ("task-1", None, "completed", "system", "{}"),
    )
    db.commit()
    db.close()

    # Redis can be flushed — SQLite records survive
    coord = RedisCoordination()
    await coord.connect()
    await coord._redis.flushdb()
    # Verify Redis is empty
    assert await coord._redis.exists("arrc:agent:agent-durable") is False
    await coord.disconnect()

    # Reopen SQLite — records are intact
    db2 = Database(tmp.name)
    db2.connect()
    row = db2.fetchone("SELECT * FROM agents WHERE agent_id=?", ("agent-durable",))
    assert row is not None
    assert row["role"] == "builder"
    task_row = db2.fetchone("SELECT * FROM tasks WHERE task_id=?", ("task-1",))
    assert task_row is not None
    assert task_row["status"] == "completed"
    db2.close()

    os.unlink(tmp.name)
    print("PASS: test_sqlite_durable")


async def test_sqlite_recovery():
    """Redis state can be recovered from SQLite after restart."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()

    db = Database(tmp.name)
    db.connect()
    db.migrate()
    db.execute(
        """INSERT INTO agents (agent_id, role, model, status, task_id, resource_allocation)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("agent-recover", "researcher", "nim/llama-3.1-8b-instruct", "idle", None, '{"model": "nim/llama-3.1-8b-instruct"}'),
    )
    db.execute(
        """INSERT INTO tasks (task_id, title, description, status, priority, role_required, assigned_agent_id, correlation_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        ("task-recover", "Recovery task", "Test", "delegated", 75, "researcher", "agent-recover", "corr-2"),
    )
    db.commit()
    db.close()

    coord = RedisCoordination()
    await coord.connect()
    # Flush Redis first
    await coord._redis.flushdb()
    assert await coord.get_agent_state("agent-recover") is None
    assert await coord.get_task_state("task-recover") is None

    # Recover from SQLite
    # Use a fresh DB instance pointing to the same file
    from arrc.persistence.database import init_db
    init_db(tmp.name)
    await coord.recover_from_sqlite()

    state = await coord.get_agent_state("agent-recover")
    assert state is not None
    assert state["role"] == "researcher"
    assert state["status"] == "idle"

    task_state = await coord.get_task_state("task-recover")
    assert task_state is not None
    assert task_state["status"] == "delegated"
    assert task_state["assigned_agent_id"] == "agent-recover"

    await coord.disconnect()
    os.unlink(tmp.name)
    print("PASS: test_sqlite_recovery")


async def main():
    print("Running Redis coordination tests (Milestone 2)...")
    await test_redis_connect()
    await test_agent_state()
    await test_distributed_lock()
    await test_heartbeat()
    await test_event_pubsub()
    await test_rate_limits()
    await test_cache()
    await test_sqlite_durable()
    await test_sqlite_recovery()
    print("All Milestone 2 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
