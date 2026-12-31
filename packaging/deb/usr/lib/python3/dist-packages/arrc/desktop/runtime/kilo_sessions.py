"""Read-only discovery of Kilo sessions."""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def default_kilo_db() -> Path:
    return Path.home() / ".local" / "share" / "kilo" / "kilo.db"


def list_kilo_sessions(
    db_path: str | Path | None = None, limit: int = 50
) -> list[dict[str, Any]]:
    """Return recent Kilo sessions using read-only access."""
    path = Path(db_path).expanduser() if db_path else default_kilo_db()
    if not path.exists():
        return []
    try:
        uri = f"file:{path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            rows = conn.execute(
                """
                SELECT id, title, directory, time_created, time_updated
                FROM session
                WHERE directory IS NOT NULL AND directory != ''
                ORDER BY time_updated DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return []

    sessions: list[dict[str, Any]] = []
    for session_id, title, directory, created, updated in rows:
        sessions.append(
            {
                "id": str(session_id),
                "title": str(title or "Untitled session"),
                "directory": str(directory),
                "updated_at": _format_ts(updated),
                "created_at": _format_ts(created),
            }
        )
    return sessions


def _format_ts(value: Any) -> str:
    try:
        ms = int(value)
        dt = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
        return dt.isoformat()
    except (TypeError, ValueError, OSError):
        return ""
