"""M-Ma'ed service adapter for Desktop integration.

Connects Desktop to NG4 M-Ma'ed (Collective Engineering). Provides
read-only access to collective sessions, decisions, communications,
ownership changes, and contribution history.
"""

from __future__ import annotations

from typing import Optional

from arrc.persistence.database import get_db


class MMaedAdapter:
    """Read-only adapter for M-Ma'ed collaboration data."""

    def __init__(self) -> None:
        self._db = get_db()

    # ------------------------------------------------------------------
    # Collective sessions
    # ------------------------------------------------------------------

    def list_sessions(self, objective_id: Optional[str] = None) -> list[dict]:
        """List collective sessions."""
        try:
            if objective_id:
                rows = self._db.fetchall(
                    "SELECT * FROM collective_sessions WHERE objective_id = ?",
                    (objective_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM collective_sessions")
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_session(self, session_id: str) -> Optional[dict]:
        """Get a collective session by ID."""
        try:
            row = self._db.fetchone(
                "SELECT * FROM collective_sessions WHERE session_id = ?",
                (session_id,),
            )
            return dict(row) if row else None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Messages and findings
    # ------------------------------------------------------------------

    def get_messages(self, session_id: str) -> list[dict]:
        """Get messages for a collective session."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM collaboration_messages WHERE session_id = ? ORDER BY timestamp",
                (session_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_findings(self, session_id: str) -> list[dict]:
        """Get published findings for a session."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM collaboration_findings WHERE session_id = ?",
                (session_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------

    def get_decisions(self, session_id: Optional[str] = None) -> list[dict]:
        """Get collective decisions."""
        try:
            if session_id:
                rows = self._db.fetchall(
                    "SELECT * FROM collaboration_decisions WHERE session_id = ?",
                    (session_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM collaboration_decisions")
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Ownership
    # ------------------------------------------------------------------

    def get_ownership_history(self, objective_id: str) -> list[dict]:
        """Get ownership change history for an objective."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM ownership_history WHERE objective_id = ? ORDER BY changed_at",
                (objective_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Contribution history
    # ------------------------------------------------------------------

    def get_contributions(self, agent_id: Optional[str] = None) -> list[dict]:
        """Get agent contribution history."""
        try:
            if agent_id:
                rows = self._db.fetchall(
                    "SELECT * FROM agent_contributions WHERE agent_id = ?",
                    (agent_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM agent_contributions")
            return [dict(r) for r in rows]
        except Exception:
            return []
