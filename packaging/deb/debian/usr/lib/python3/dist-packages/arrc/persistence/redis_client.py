"""Minimal async Redis client using raw TCP RESP protocol.

Implements the subset of Redis commands needed by ARRC:
  PING, GET, SET, SETEX, DEL, EXISTS, INCR, EXPIRE, KEYS, FLUSHDB,
  SET NX (for distributed locks), PUBLISH, SUBSCRIBE, UNSUBSCRIBE.

No external `redis` package required. Falls back gracefully if Redis
is unavailable — operations return None/False and errors are logged.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from arrc.core.logging import logger


class RedisError(Exception):
    pass


class RedisClient:
    """Async Redis client over TCP using the RESP protocol."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 6379,
        db: int = 0,
        password: str | None = None,
        socket_timeout: float = 5.0,
        socket_connect_timeout: float = 5.0,
    ) -> None:
        self.host = host
        self.port = port
        self.db = db
        self.password = password
        self.socket_timeout = socket_timeout
        self.socket_connect_timeout = socket_connect_timeout
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._connected = False
        self._lock = asyncio.Lock()

    async def connect(self) -> None:
        """Open a connection to Redis and select the database."""
        try:
            self._reader, self._writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port),
                timeout=self.socket_connect_timeout,
            )
            if self.password:
                await self._send_command("AUTH", self.password)
            if self.db != 0:
                await self._send_command("SELECT", str(self.db))
            self._connected = True
            logger.info(
                "Redis connected",
                extra={"component": "redis", "host": self.host, "port": self.port},
            )
        except (OSError, asyncio.TimeoutError) as exc:
            self._connected = False
            logger.warning(
                "Redis connection failed",
                extra={"component": "redis", "error": str(exc)},
            )
            raise

    async def disconnect(self) -> None:
        """Close the Redis connection."""
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        self._reader = None
        self._writer = None
        self._connected = False
        logger.info("Redis disconnected", extra={"component": "redis"})

    @property
    def connected(self) -> bool:
        return self._connected and self._writer is not None

    async def _send_command(self, *args: str) -> Any:
        """Send a RESP command and parse the response."""
        if not self.connected:
            raise RedisError("Redis not connected")

        # Build RESP array
        parts = [f"*{len(args)}\r\n"]
        for arg in args:
            encoded = str(arg).encode()
            parts.append(f"${len(encoded)}\r\n".encode())
            parts.append(encoded + b"\r\n")

        data = b"".join(p.encode() if isinstance(p, str) else p for p in parts)

        try:
            self._writer.write(data)
            await self._writer.drain()
            return await self._read_response()
        except (ConnectionError, OSError, asyncio.IncompleteReadError) as exc:
            self._connected = False
            logger.warning(
                "Redis connection lost",
                extra={"component": "redis", "error": str(exc)},
            )
            raise

    async def _read_response(self) -> Any:
        """Parse a single RESP response."""
        assert self._reader is not None
        line = await self._reader.readline()
        if not line:
            raise RedisError("Connection closed by Redis")

        prefix = line[:1]
        content = line[1:].strip()

        if prefix == b"+":  # Simple string
            return content.decode()
        elif prefix == b"-":  # Error
            raise RedisError(content.decode())
        elif prefix == b":":  # Integer
            return int(content)
        elif prefix == b"$":  # Bulk string
            length = int(content)
            if length == -1:
                return None
            data = await self._reader.readexactly(length + 2)  # include \r\n
            return data[:length].decode()
        elif prefix == b"*":  # Array
            count = int(content)
            if count == -1:
                return None
            return [await self._read_response() for _ in range(count)]
        else:
            raise RedisError(f"Unknown RESP prefix: {prefix}")

    # ------------------------------------------------------------------
    # Commands
    # ------------------------------------------------------------------

    async def ping(self) -> bool:
        """Return True if Redis responds to PING."""
        try:
            result = await self._send_command("PING")
            return result == "PONG"
        except Exception:
            return False

    async def get(self, key: str) -> str | None:
        return await self._send_command("GET", key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        args = ["SET", key, value]
        if ex is not None:
            args.extend(["EX", str(ex)])
        result = await self._send_command(*args)
        return result == "OK"

    async def setex(self, key: str, ttl: int, value: str) -> bool:
        return await self.set(key, value, ex=ttl)

    async def delete(self, *keys: str) -> int:
        result = await self._send_command("DEL", *keys)
        return int(result) if isinstance(result, int) else 0

    async def exists(self, key: str) -> bool:
        result = await self._send_command("EXISTS", key)
        return int(result) > 0 if isinstance(result, int) else False

    async def expire(self, key: str, ttl: int) -> bool:
        result = await self._send_command("EXPIRE", key, str(ttl))
        return result == 1

    async def incr(self, key: str, amount: int = 1) -> int:
        if amount == 1:
            result = await self._send_command("INCR", key)
        else:
            result = await self._send_command("INCRBY", key, str(amount))
        return int(result) if isinstance(result, int) else 0

    async def keys(self, pattern: str) -> list[str]:
        result = await self._send_command("KEYS", pattern)
        return list(result) if isinstance(result, list) else []

    async def flushdb(self) -> bool:
        result = await self._send_command("FLUSHDB")
        return result == "OK"

    async def set_nx(self, key: str, value: str, ex: int | None = None) -> bool:
        """SET IF NOT EXISTS — used for distributed locks."""
        args = ["SET", key, value, "NX"]
        if ex is not None:
            args.extend(["EX", str(ex)])
        result = await self._send_command(*args)
        return result == "OK"

    async def publish(self, channel: str, message: str) -> int:
        result = await self._send_command("PUBLISH", channel, message)
        return int(result) if isinstance(result, int) else 0

    async def subscribe(self, *channels: str) -> None:
        """Subscribe to channels. Must be followed by read_messages()."""
        await self._send_command("SUBSCRIBE", *channels)

    async def unsubscribe(self, *channels: str) -> None:
        await self._send_command("UNSUBSCRIBE", *channels)

    async def read_message(self) -> dict[str, Any] | None:
        """Read a single pub/sub message. Returns None if no message."""
        if not self._reader:
            return None
        try:
            line = await asyncio.wait_for(self._reader.readline(), timeout=1.0)
        except asyncio.TimeoutError:
            return None
        if not line:
            return None
        prefix = line[:1]
        if prefix != b"*":
            return None
        count = int(line[1:].strip())
        message_type = await self._read_response()
        channel = await self._read_response()
        payload = await self._read_response()
        # Parse JSON payload
        try:
            payload = json.loads(payload) if isinstance(payload, str) else payload
        except (json.JSONDecodeError, TypeError):
            pass
        return {
            "type": message_type,
            "channel": channel,
            "payload": payload,
        }


# Module-level singleton
_redis: RedisClient | None = None


async def get_redis(
    host: str = "localhost",
    port: int = 6379,
    db: int = 0,
    password: str | None = None,
) -> RedisClient:
    """Get or create the module-level Redis client."""
    global _redis
    if _redis is None:
        _redis = RedisClient(host=host, port=port, db=db, password=password)
        await _redis.connect()
    return _redis


async def close_redis() -> None:
    """Close the module-level Redis client."""
    global _redis
    if _redis is not None:
        await _redis.disconnect()
        _redis = None
