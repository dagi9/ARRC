"""EWIS — File and resource ownership with locking.

Implements a reliable ownership model that integrates with M-Ma'ed
assignments. Tracks exclusive ownership, shared read access, controlled
shared write access, temporary reservations, and ownership transfers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID, TaskID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class OwnershipStatus(str, Enum):
    """Ownership status for a resource."""

    AVAILABLE = "available"        # no owner, can be claimed
    EXCLUSIVE = "exclusive"        # exclusively owned by one agent
    SHARED_READ = "shared_read"    # multiple agents can read
    SHARED_WRITE = "shared_write"  # multiple agents can write (requires policy)
    RESERVED = "reserved"          # temporarily reserved
    LOCKED = "locked"              # locked by system, no access
    RELEASED = "released"          # ownership released


class LockType(str, Enum):
    """Type of lock on a resource."""

    EXCLUSIVE = "exclusive"        # only owner can access
    SHARED = "shared"              # multiple readers allowed
    WRITE = "write"                # write lock, excludes others
    LEASE = "lease"                # temporary lease with expiry


@dataclass
class LockLease:
    """A lock or lease on a resource."""

    lease_id: str
    resource_id: str
    holder_agent_id: AgentID
    lock_type: LockType
    acquired_at: str = field(default_factory=_now)
    expires_at: Optional[str] = None  # None = no expiry
    renewed_at: Optional[str] = None
    task_id: Optional[TaskID] = None
    session_id: Optional[SessionID] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        try:
            expiry = datetime.fromisoformat(self.expires_at)
        except (ValueError, TypeError):
            return False
        now = datetime.now(timezone.utc)
        if expiry.tzinfo is None:
            # Treat naive datetime as UTC
            from datetime import timezone as _tz
            expiry = expiry.replace(tzinfo=_tz.utc)
        return now > expiry

    def renew(self, new_expiry: Optional[str] = None) -> None:
        self.renewed_at = _now()
        if new_expiry is not None:
            self.expires_at = new_expiry

    def to_dict(self) -> dict[str, Any]:
        return {
            "lease_id": self.lease_id,
            "resource_id": self.resource_id,
            "holder_agent_id": str(self.holder_agent_id),
            "lock_type": self.lock_type.value,
            "acquired_at": self.acquired_at,
            "expires_at": self.expires_at,
            "renewed_at": self.renewed_at,
            "task_id": str(self.task_id) if self.task_id else None,
            "session_id": str(self.session_id) if self.session_id else None,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LockLease":
        from arrc.engineering.identifiers import SessionID, TaskID

        return cls(
            lease_id=data["lease_id"],
            resource_id=data["resource_id"],
            holder_agent_id=AgentID(data["holder_agent_id"]),
            lock_type=LockType(data.get("lock_type", "exclusive")),
            acquired_at=data.get("acquired_at", _now()),
            expires_at=data.get("expires_at"),
            renewed_at=data.get("renewed_at"),
            task_id=TaskID(data["task_id"]) if data.get("task_id") else None,
            session_id=SessionID(data["session_id"]) if data.get("session_id") else None,
            metadata=data.get("metadata", {}),
        )


@dataclass
class OwnershipRecord:
    """Ownership record for a protected resource."""

    resource_id: str
    project_id: str
    resource_path: str
    resource_type: str  # file, directory, configuration, secret, etc.
    status: OwnershipStatus = OwnershipStatus.AVAILABLE
    current_owner: Optional[AgentID] = None
    owning_task: Optional[TaskID] = None
    workspace_id: Optional[str] = None
    shared_readers: list[AgentID] = field(default_factory=list)
    shared_writers: list[AgentID] = field(default_factory=list)
    ownership_history: list[dict[str, Any]] = field(default_factory=list)
    active_lease: Optional[LockLease] = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def _record_history(
        self,
        action: str,
        agent_id: Optional[AgentID],
        changed_by: str,
        details: Optional[str] = None,
    ) -> None:
        self.ownership_history.append(
            {
                "action": action,
                "agent_id": str(agent_id) if agent_id else None,
                "changed_by": changed_by,
                "timestamp": _now(),
                "details": details,
            }
        )

    def acquire_exclusive(
        self,
        agent_id: AgentID,
        task_id: TaskID,
        changed_by: str,
        workspace_id: Optional[str] = None,
        lease_ttl_seconds: Optional[float] = None,
    ) -> bool:
        """Acquire exclusive ownership. Fails if already owned by another."""
        if self.status == OwnershipStatus.EXCLUSIVE and self.current_owner != agent_id:
            return False  # double ownership prevented
        if self.status in (OwnershipStatus.LOCKED, OwnershipStatus.RESERVED):
            return False

        old_owner = self.current_owner
        self.current_owner = agent_id
        self.owning_task = task_id
        self.status = OwnershipStatus.EXCLUSIVE
        self.workspace_id = workspace_id
        self.updated_at = _now()
        self.shared_readers = []
        self.shared_writers = []
        self._record_history("acquire_exclusive", agent_id, changed_by,
                             f"transferred from {old_owner}" if old_owner else None)
        return True

    def release(
        self,
        agent_id: AgentID,
        changed_by: str,
    ) -> bool:
        """Release ownership. Only the current owner can release."""
        if self.current_owner != agent_id:
            # Allow release if agent is in shared_writers/shared_readers
            if agent_id in self.shared_writers:
                self.shared_writers.remove(agent_id)
                self._record_history("release_shared_write", agent_id, changed_by)
                return True
            if agent_id in self.shared_readers:
                self.shared_readers.remove(agent_id)
                self._record_history("release_shared_read", agent_id, changed_by)
                return True
            return False

        self.current_owner = None
        self.owning_task = None
        self.status = OwnershipStatus.RELEASED
        self.updated_at = _now()
        self._record_history("release_exclusive", agent_id, changed_by)
        return True

    def transfer(
        self,
        from_agent: AgentID,
        to_agent: AgentID,
        changed_by: str,
    ) -> bool:
        """Transfer ownership to another agent (Orchestrator-authorized)."""
        if self.current_owner != from_agent:
            return False
        self.current_owner = to_agent
        self.updated_at = _now()
        self._record_history("transfer", to_agent, changed_by,
                             f"from {from_agent}")
        return True

    def add_shared_reader(self, agent_id: AgentID, changed_by: str) -> bool:
        """Add an agent as a shared reader."""
        if self.status in (OwnershipStatus.LOCKED,):
            return False
        if agent_id not in self.shared_readers:
            self.shared_readers.append(agent_id)
        self._record_history("add_shared_reader", agent_id, changed_by)
        return True

    def add_shared_writer(self, agent_id: AgentID, changed_by: str) -> bool:
        """Add an agent as a shared writer. Requires shared_write policy."""
        if self.status not in (OwnershipStatus.AVAILABLE, OwnershipStatus.SHARED_WRITE, OwnershipStatus.EXCLUSIVE):
            return False
        if self.status == OwnershipStatus.EXCLUSIVE and self.current_owner != agent_id:
            return False
        if agent_id not in self.shared_writers:
            self.shared_writers.append(agent_id)
        if self.status == OwnershipStatus.AVAILABLE:
            self.status = OwnershipStatus.SHARED_WRITE
        self._record_history("add_shared_writer", agent_id, changed_by)
        return True

    def create_lease(
        self,
        agent_id: AgentID,
        lock_type: LockType,
        task_id: Optional[TaskID] = None,
        session_id: Optional[SessionID] = None,
        ttl_seconds: Optional[float] = None,
    ) -> Optional[LockLease]:
        """Create a lock lease on the resource."""
        import uuid
        from datetime import timedelta

        expires_at = None
        if ttl_seconds is not None:
            expires_at = (
                datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
            ).isoformat()

        lease = LockLease(
            lease_id=f"lease-{uuid.uuid4().hex[:12]}",
            resource_id=self.resource_id,
            holder_agent_id=agent_id,
            lock_type=lock_type,
            expires_at=expires_at,
            task_id=task_id,
            session_id=session_id,
        )
        self.active_lease = lease
        self.updated_at = _now()
        return lease

    def release_lease(self, lease_id: str, agent_id: AgentID) -> bool:
        """Release a lock lease."""
        if self.active_lease is None:
            return False
        if self.active_lease.lease_id != lease_id:
            return False
        if self.active_lease.holder_agent_id != agent_id:
            return False
        self.active_lease = None
        self.updated_at = _now()
        return True

    def renew_lease(self, lease_id: str, agent_id: AgentID, new_ttl_seconds: Optional[float] = None) -> bool:
        """Renew a lock lease."""
        if self.active_lease is None:
            return False
        if self.active_lease.lease_id != lease_id:
            return False
        if self.active_lease.holder_agent_id != agent_id:
            return False
        from datetime import timedelta

        new_expiry = None
        if new_ttl_seconds is not None:
            new_expiry = (
                datetime.now(timezone.utc) + timedelta(seconds=new_ttl_seconds)
            ).isoformat()
        self.active_lease.renew(new_expiry)
        self.updated_at = _now()
        return True

    def is_owned_by(self, agent_id: AgentID) -> bool:
        return self.current_owner == agent_id

    def is_expired(self) -> bool:
        if self.active_lease is None:
            return False
        return self.active_lease.is_expired()

    def cleanup_expired_leases(self) -> bool:
        """Release expired leases. Returns True if a lease was released."""
        if self.active_lease is not None and self.active_lease.is_expired():
            self.active_lease = None
            self.updated_at = _now()
            return True
        return False

    def to_dict(self) -> dict[str, Any]:
        return {
            "resource_id": self.resource_id,
            "project_id": self.project_id,
            "resource_path": self.resource_path,
            "resource_type": self.resource_type,
            "status": self.status.value,
            "current_owner": str(self.current_owner) if self.current_owner else None,
            "owning_task": str(self.owning_task) if self.owning_task else None,
            "workspace_id": self.workspace_id,
            "shared_readers": [str(a) for a in self.shared_readers],
            "shared_writers": [str(a) for a in self.shared_writers],
            "ownership_history": self.ownership_history,
            "active_lease": self.active_lease.to_dict() if self.active_lease else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OwnershipRecord":
        from arrc.engineering.identifiers import SessionID, TaskID

        record = cls(
            resource_id=data["resource_id"],
            project_id=data["project_id"],
            resource_path=data["resource_path"],
            resource_type=data["resource_type"],
            status=OwnershipStatus(data.get("status", "available")),
            current_owner=AgentID(data["current_owner"]) if data.get("current_owner") else None,
            owning_task=TaskID(data["owning_task"]) if data.get("owning_task") else None,
            workspace_id=data.get("workspace_id"),
            shared_readers=[AgentID(a) for a in data.get("shared_readers", [])],
            shared_writers=[AgentID(a) for a in data.get("shared_writers", [])],
            ownership_history=list(data.get("ownership_history", [])),
            created_at=data.get("created_at", _now()),
            updated_at=data.get("updated_at", _now()),
            metadata=data.get("metadata", {}),
        )
        if data.get("active_lease"):
            record.active_lease = LockLease.from_dict(data["active_lease"])
        return record


class ResourceOwnership:
    """Manages file and resource ownership with locking.

    Prevents double ownership, enables explicit reassignment, and tracks
    full ownership history. Integrates with M-Ma'ed task assignments.
    """

    def __init__(self) -> None:
        self._resources: dict[str, OwnershipRecord] = {}

    def register_resource(
        self,
        resource_id: str,
        project_id: str,
        resource_path: str,
        resource_type: str = "file",
    ) -> OwnershipRecord:
        """Register a new protected resource."""
        record = OwnershipRecord(
            resource_id=resource_id,
            project_id=project_id,
            resource_path=resource_path,
            resource_type=resource_type,
        )
        self._resources[resource_id] = record
        return record

    def get_record(self, resource_id: str) -> Optional[OwnershipRecord]:
        return self._resources.get(resource_id)

    def list_resources(self) -> list[OwnershipRecord]:
        return list(self._resources.values())

    def acquire_exclusive(
        self,
        resource_id: str,
        agent_id: AgentID,
        task_id: TaskID,
        changed_by: str,
        workspace_id: Optional[str] = None,
        lease_ttl_seconds: Optional[float] = None,
    ) -> bool:
        """Acquire exclusive ownership of a resource."""
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.acquire_exclusive(
            agent_id, task_id, changed_by, workspace_id, lease_ttl_seconds
        )

    def release(
        self,
        resource_id: str,
        agent_id: AgentID,
        changed_by: str,
    ) -> bool:
        """Release ownership of a resource."""
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.release(agent_id, changed_by)

    def transfer(
        self,
        resource_id: str,
        from_agent: AgentID,
        to_agent: AgentID,
        changed_by: str,
    ) -> bool:
        """Transfer ownership (Orchestrator-authorized)."""
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.transfer(from_agent, to_agent, changed_by)

    def add_shared_reader(
        self,
        resource_id: str,
        agent_id: AgentID,
        changed_by: str,
    ) -> bool:
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.add_shared_reader(agent_id, changed_by)

    def add_shared_writer(
        self,
        resource_id: str,
        agent_id: AgentID,
        changed_by: str,
    ) -> bool:
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.add_shared_writer(agent_id, changed_by)

    def create_lease(
        self,
        resource_id: str,
        agent_id: AgentID,
        lock_type: LockType,
        task_id: Optional[TaskID] = None,
        session_id: Optional[SessionID] = None,
        ttl_seconds: Optional[float] = None,
    ) -> Optional[LockLease]:
        record = self.get_record(resource_id)
        if record is None:
            return None
        return record.create_lease(agent_id, lock_type, task_id, session_id, ttl_seconds)

    def release_lease(
        self,
        resource_id: str,
        lease_id: str,
        agent_id: AgentID,
    ) -> bool:
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.release_lease(lease_id, agent_id)

    def renew_lease(
        self,
        resource_id: str,
        lease_id: str,
        agent_id: AgentID,
        new_ttl_seconds: Optional[float] = None,
    ) -> bool:
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.renew_lease(lease_id, agent_id, new_ttl_seconds)

    def is_owned_by(self, resource_id: str, agent_id: AgentID) -> bool:
        record = self.get_record(resource_id)
        if record is None:
            return False
        return record.is_owned_by(agent_id)

    def cleanup_expired_leases(self) -> list[str]:
        """Release all expired leases. Returns list of affected resource IDs."""
        affected = []
        for rid, record in self._resources.items():
            if record.cleanup_expired_leases():
                affected.append(rid)
        return affected

    def get_resources_by_owner(self, agent_id: AgentID) -> list[OwnershipRecord]:
        return [r for r in self._resources.values() if r.is_owned_by(agent_id)]

    def get_available_resources(self) -> list[OwnershipRecord]:
        return [r for r in self._resources.values() if r.status == OwnershipStatus.AVAILABLE]

    def to_dict(self) -> dict[str, Any]:
        return {
            rid: r.to_dict() for rid, r in self._resources.items()
        }
