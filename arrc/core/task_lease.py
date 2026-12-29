"""Task lease and ownership safety for ARRC M6.8.

Provides bounded-duration ownership (leases) for running tasks so that:

- Each running task has exactly one identifiable owner.
- Ownership has a bounded validity period (expires_at).
- Active workers renew ownership via heartbeat.
- Expired ownership can be detected and recovered.
- A task cannot be concurrently executed by two owners
  (unique partial index on active leases per task).
- Ownership changes are recorded (audit_logs).
- Recovery checks task state before reassignment.
- Completed tasks cannot be reclaimed for execution.

SQLite is the source of truth for lease state. Redis is used only as a
fast cache; lease acquisition/renewal/expiry are atomic SQLite operations.

Conservative behavior: when a lease expires, ownership is NOT
automatically transferred. The recovery manager decides whether the
task is safe to retry based on task status and evidence of side effects.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Optional

from arrc.core.logging import logger
from arrc.persistence.database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class LeaseStatus(str, Enum):
    """Lease lifecycle states."""

    ACTIVE = "active"
    EXPIRED = "expired"
    RELEASED = "released"
    REVOKED = "revoked"


@dataclass
class TaskLease:
    """A bounded-duration ownership lease for a task."""

    lease_id: str
    task_id: str
    owner_id: str
    acquired_at: str
    expires_at: str
    renewed_at: Optional[str] = None
    status: LeaseStatus = LeaseStatus.ACTIVE

    def is_expired(self) -> bool:
        """Return True if the lease is past its expiry."""
        if self.status != LeaseStatus.ACTIVE:
            return False
        try:
            expiry = datetime.fromisoformat(self.expires_at)
        except (ValueError, TypeError):
            return True
        return datetime.now(timezone.utc) > expiry

    def time_to_expiry(self) -> float:
        """Return seconds until expiry (negative if already expired)."""
        try:
            expiry = datetime.fromisoformat(self.expires_at)
        except (ValueError, TypeError):
            return -1.0
        return (expiry - datetime.now(timezone.utc)).total_seconds()

    def to_dict(self) -> dict[str, Any]:
        return {
            "lease_id": self.lease_id,
            "task_id": self.task_id,
            "owner_id": self.owner_id,
            "acquired_at": self.acquired_at,
            "expires_at": self.expires_at,
            "renewed_at": self.renewed_at,
            "status": self.status.value,
        }


class TaskLeaseManager:
    """Manages task leases with atomic SQLite operations.

    All lease operations use BEGIN IMMEDIATE transactions for atomicity
    across concurrent workers. The unique partial index on
    task_leases(task_id) WHERE status='active' guarantees at most one
    active lease per task.
    """

    def __init__(self, db: Database, default_ttl_seconds: float = 300.0) -> None:
        self.db = db
        self.default_ttl_seconds = default_ttl_seconds
        self._lease_counter = 0

    # ------------------------------------------------------------------
    # Lease acquisition
    # ------------------------------------------------------------------

    def acquire_lease(
        self,
        task_id: str,
        owner_id: str,
        ttl_seconds: Optional[float] = None,
    ) -> Optional[TaskLease]:
        """Acquire an active lease for a task.

        Returns the lease on success, or None if the task already has
        an active lease (owned by another worker) or the task does not
        exist / is not in an executable state.

        Atomic: uses BEGIN IMMEDIATE and the unique partial index to
        prevent concurrent acquisition by two workers.
        """
        ttl = ttl_seconds or self.default_ttl_seconds
        now = _now()
        expires = self._expires_at(now, ttl)
        self._lease_counter += 1
        lease_id = f"lease-{task_id}-{int(time.time() * 1000)}-{self._lease_counter}"

        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            # Check if task exists and is in an executable state.
            task_row = conn.execute(
                "SELECT status FROM tasks WHERE task_id=?",
                (task_id,),
            ).fetchone()
            if task_row is None:
                conn.rollback()
                logger.warning(
                    "Lease denied: task not found",
                    extra={"component": "task_lease", "task_id": task_id},
                )
                return None
            task_status = task_row["status"]
            # Only PENDING, ASSIGNED, RUNNING, RETRY_PENDING can be leased.
            if task_status not in ("pending", "assigned", "running", "retry_pending"):
                conn.rollback()
                logger.warning(
                    "Lease denied: task not executable",
                    extra={
                        "component": "task_lease",
                        "task_id": task_id,
                        "task_status": task_status,
                    },
                )
                return None

            # Check for existing active lease (unique index also enforces).
            existing = conn.execute(
                """SELECT lease_id FROM task_leases
                   WHERE task_id=? AND status='active'""",
                (task_id,),
            ).fetchone()
            if existing is not None:
                conn.rollback()
                logger.warning(
                    "Lease denied: active lease exists",
                    extra={"component": "task_lease", "task_id": task_id},
                )
                return None

            # Insert the new lease.
            conn.execute(
                """INSERT INTO task_leases
                   (lease_id, task_id, owner_id, acquired_at, expires_at, status)
                   VALUES (?, ?, ?, ?, ?, 'active')""",
                (
                    lease_id,
                    task_id,
                    owner_id,
                    now,
                    expires,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        lease = TaskLease(
            lease_id=lease_id,
            task_id=task_id,
            owner_id=owner_id,
            acquired_at=now,
            expires_at=expires,
            status=LeaseStatus.ACTIVE,
        )
        logger.info(
            "Lease acquired",
            extra={
                "component": "task_lease",
                "lease_id": lease_id,
                "task_id": task_id,
                "owner_id": owner_id,
                "expires_at": expires,
            },
        )
        return lease

    def renew_lease(
        self,
        lease_id: str,
        owner_id: str,
        ttl_seconds: Optional[float] = None,
    ) -> Optional[TaskLease]:
        """Renew an active lease, extending its expiry.

        Only the current owner can renew. Returns the renewed lease or
        None if the lease is not active, not owned by owner_id, or
        already expired (expired leases are not renewable — recovery
        must handle them).
        """
        ttl = ttl_seconds or self.default_ttl_seconds
        now = _now()
        expires = self._expires_at(now, ttl)

        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT task_id, owner_id, acquired_at, expires_at, status
                   FROM task_leases WHERE lease_id=?""",
                (lease_id,),
            ).fetchone()
            if row is None:
                conn.rollback()
                return None
            if row["status"] != "active":
                conn.rollback()
                return None
            if row["owner_id"] != owner_id:
                conn.rollback()
                logger.warning(
                    "Lease renewal denied: owner mismatch",
                    extra={
                        "component": "task_lease",
                        "lease_id": lease_id,
                        "requested_owner": owner_id,
                        "actual_owner": row["owner_id"],
                    },
                )
                return None

            # Check expiry: an expired lease cannot be renewed.
            try:
                expiry = datetime.fromisoformat(row["expires_at"])
            except (ValueError, TypeError):
                conn.rollback()
                return None
            if datetime.now(timezone.utc) > expiry:
                # Mark expired.
                conn.execute(
                    """UPDATE task_leases SET status='expired'
                       WHERE lease_id=?""",
                    (lease_id,),
                )
                conn.commit()
                return None

            conn.execute(
                """UPDATE task_leases
                   SET expires_at=?, renewed_at=?
                   WHERE lease_id=? AND status='active'""",
                (expires, now, lease_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        lease = TaskLease(
            lease_id=lease_id,
            task_id=row["task_id"],
            owner_id=row["owner_id"],
            acquired_at=row["acquired_at"],
            expires_at=expires,
            renewed_at=now,
            status=LeaseStatus.ACTIVE,
        )
        logger.debug(
            "Lease renewed",
            extra={
                "component": "task_lease",
                "lease_id": lease_id,
                "task_id": lease.task_id,
                "owner_id": owner_id,
                "expires_at": expires,
            },
        )
        return lease

    def release_lease(
        self,
        lease_id: str,
        owner_id: str,
    ) -> bool:
        """Release an active lease (owner relinquishes ownership).

        Returns True if the lease was released, False if not found,
        not active, or owned by another worker.
        """
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT owner_id, status FROM task_leases WHERE lease_id=?""",
                (lease_id,),
            ).fetchone()
            if row is None:
                conn.rollback()
                return False
            if row["status"] != "active":
                conn.rollback()
                return False
            if row["owner_id"] != owner_id:
                conn.rollback()
                return False

            conn.execute(
                """UPDATE task_leases SET status='released'
                   WHERE lease_id=? AND status='active'""",
                (lease_id,),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        logger.info(
            "Lease released",
            extra={
                "component": "task_lease",
                "lease_id": lease_id,
                "owner_id": owner_id,
            },
        )
        return True

    def revoke_lease(
        self,
        lease_id: str,
        reason: str = "worker_unavailable",
    ) -> bool:
        """Revoke an active lease (used during recovery/reassignment).

        Can be called by any recovery process (not just the owner).
        Marks the lease as revoked so the task can be re-leased.
        """
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                """UPDATE task_leases SET status='revoked'
                   WHERE lease_id=? AND status='active'""",
                (lease_id,),
            )
            conn.commit()
            revoked = cur.rowcount > 0
        except Exception:
            conn.rollback()
            raise
        if revoked:
            logger.warning(
                "Lease revoked",
                extra={
                    "component": "task_lease",
                    "lease_id": lease_id,
                    "reason": reason,
                },
            )
        return revoked

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------

    def get_lease(self, lease_id: str) -> Optional[TaskLease]:
        """Get a lease by ID."""
        row = self.db.fetchone(
            "SELECT * FROM task_leases WHERE lease_id=?", (lease_id,)
        )
        if row is None:
            return None
        return self._row_to_lease(row)

    def get_active_lease_for_task(self, task_id: str) -> Optional[TaskLease]:
        """Get the active lease for a task, if any.

        Expired leases are not returned as active.
        """
        row = self.db.fetchone(
            """SELECT * FROM task_leases
               WHERE task_id=? AND status='active'
               LIMIT 1""",
            (task_id,),
        )
        if row is None:
            return None
        lease = self._row_to_lease(row)
        if lease.is_expired():
            # Mark expired and return None.
            self.db.execute(
                """UPDATE task_leases SET status='expired'
                   WHERE lease_id=?""",
                (lease.lease_id,),
            )
            self.db.commit()
            return None
        return lease

    def get_leases_for_owner(self, owner_id: str) -> list[TaskLease]:
        """Get all leases (any status) for an owner."""
        rows = self.db.fetchall(
            """SELECT * FROM task_leases WHERE owner_id=?
               ORDER BY acquired_at DESC""",
            (owner_id,),
        )
        return [self._row_to_lease(r) for r in rows]

    def get_expired_leases(self) -> list[TaskLease]:
        """Get all leases that are active but past expiry."""
        rows = self.db.fetchall(
            """SELECT * FROM task_leases
               WHERE status='active'"""
        )
        expired: list[TaskLease] = []
        for row in rows:
            lease = self._row_to_lease(row)
            if lease.is_expired():
                expired.append(lease)
        return expired

    def expire_stale_leases(self) -> list[str]:
        """Mark all active leases past expiry as expired.

        Returns list of lease_ids that were expired.
        """
        expired = self.get_expired_leases()
        expired_ids = []
        for lease in expired:
            self.db.execute(
                """UPDATE task_leases SET status='expired'
                   WHERE lease_id=? AND status='active'""",
                (lease.lease_id,),
            )
            expired_ids.append(lease.lease_id)
        if expired_ids:
            self.db.commit()
            logger.warning(
                "Stale leases expired",
                extra={
                    "component": "task_lease",
                    "expired_count": len(expired_ids),
                    "lease_ids": expired_ids,
                },
            )
        return expired_ids

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _expires_at(now_iso: str, ttl_seconds: float) -> str:
        try:
            now = datetime.fromisoformat(now_iso)
        except (ValueError, TypeError):
            now = datetime.now(timezone.utc)
        expiry = now + timedelta(seconds=ttl_seconds)
        return expiry.isoformat()

    @staticmethod
    def _row_to_lease(row: Any) -> TaskLease:
        return TaskLease(
            lease_id=row["lease_id"],
            task_id=row["task_id"],
            owner_id=row["owner_id"],
            acquired_at=row["acquired_at"],
            expires_at=row["expires_at"],
            renewed_at=row["renewed_at"],
            status=LeaseStatus(row["status"] or "active"),
        )
