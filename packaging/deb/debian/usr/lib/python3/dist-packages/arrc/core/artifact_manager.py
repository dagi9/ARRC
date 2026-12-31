"""Artifact Management for ARRC 2.1.

Agents produce real outputs (source files, documents, reports, test results)
rather than only textual claims. Each artifact is stored as a file on disk
with metadata and integrity hash in SQLite.

Security: All artifact paths are canonicalized and checked for workspace
containment. Symlink traversal is prevented.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Artifact:
    """An artifact produced by an agent during task execution."""

    artifact_id: str
    task_id: str
    producing_agent_id: str
    artifact_type: str  # source_file, document, report, test_result, json, etc.
    storage_location: str  # Absolute path within workspace
    integrity_hash: str  # SHA-256 of file contents
    verification_status: str = "unverified"  # unverified, verified, failed
    created_at: str = field(default_factory=_now)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "task_id": self.task_id,
            "producing_agent_id": self.producing_agent_id,
            "artifact_type": self.artifact_type,
            "storage_location": self.storage_location,
            "integrity_hash": self.integrity_hash,
            "verification_status": self.verification_status,
            "created_at": self.created_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Artifact":
        return cls(
            artifact_id=data["artifact_id"],
            task_id=data["task_id"],
            producing_agent_id=data["producing_agent_id"],
            artifact_type=data["artifact_type"],
            storage_location=data["storage_location"],
            integrity_hash=data["integrity_hash"],
            verification_status=data.get("verification_status", "unverified"),
            created_at=data.get("created_at", _now()),
            metadata=data.get("metadata", {}),
        )


def _compute_sha256(file_path: str) -> str:
    """Compute SHA-256 hash of a file's contents."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


class ArtifactManager:
    """Manages artifact creation, retrieval, verification, and handoff.

    Artifacts are stored as files on disk within the workspace. Metadata
    (including integrity hash) is persisted in SQLite.
    """

    def __init__(
        self,
        db,
        workspace_root: str = _DEFAULT_WORKSPACE_ROOT,
    ) -> None:
        self.db = db
        self.workspace_root = os.path.realpath(workspace_root)
        os.makedirs(self.workspace_root, exist_ok=True)

    # ------------------------------------------------------------------
    # Workspace security
    # ------------------------------------------------------------------

    def _canonicalize_path(self, path: str) -> str:
        """Resolve a path to its absolute canonical form within the workspace.

        Raises ValueError if the resolved path escapes the workspace.
        """
        # Join with workspace root
        full_path = os.path.join(self.workspace_root, path)
        # Resolve to absolute canonical path (resolves symlinks, .., etc.)
        canonical = os.path.realpath(full_path)
        # Ensure the canonical path is within the workspace
        if not canonical.startswith(self.workspace_root + os.sep) and canonical != self.workspace_root:
            raise ValueError(
                f"Path escapes workspace: {path} resolves to {canonical}"
            )
        return canonical

    # ------------------------------------------------------------------
    # Artifact CRUD
    # ------------------------------------------------------------------

    def create_artifact(
        self,
        task_id: str,
        producing_agent_id: str,
        artifact_type: str,
        relative_path: str,
        content: str | bytes,
        metadata: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> Artifact:
        """Create a new artifact file and record metadata in SQLite.

        Args:
            task_id: The task that produced this artifact.
            producing_agent_id: The agent that created it.
            artifact_type: Type of artifact (source_file, document, etc.)
            relative_path: Path relative to workspace root.
            content: File content (string or bytes).
            metadata: Additional metadata.
            overwrite: If True, overwrite an existing file at the path
                instead of raising. Used when a tool has just written the
                file and the artifact record must follow.

        Returns:
            The created Artifact object.

        Raises:
            ValueError: If the path escapes the workspace or artifact
                already exists (unless overwrite=True).
        """
        storage_location = self._canonicalize_path(relative_path)

        # Check if artifact already exists at this path
        if os.path.exists(storage_location) and not overwrite:
            raise ValueError(f"Artifact already exists at {relative_path}")

        # Ensure parent directory exists
        os.makedirs(os.path.dirname(storage_location), exist_ok=True)

        # Write content to file
        if isinstance(content, str):
            with open(storage_location, "w", encoding="utf-8") as f:
                f.write(content)
            content_bytes = content.encode("utf-8")
        else:
            content_bytes = content
            with open(storage_location, "wb") as f:
                f.write(content_bytes)

        # Compute integrity hash
        integrity_hash = _compute_sha256(storage_location)

        # Create artifact record
        artifact_id = f"art-{uuid.uuid4().hex[:12]}"
        artifact = Artifact(
            artifact_id=artifact_id,
            task_id=task_id,
            producing_agent_id=producing_agent_id,
            artifact_type=artifact_type,
            storage_location=storage_location,
            integrity_hash=integrity_hash,
            verification_status="unverified",
            metadata=metadata or {},
        )

        # Persist metadata to SQLite
        self.db.execute(
            """INSERT INTO artifacts
               (artifact_id, task_id, producing_agent_id, artifact_type,
                storage_location, integrity_hash, verification_status,
                created_at, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                artifact.artifact_id,
                artifact.task_id,
                artifact.producing_agent_id,
                artifact.artifact_type,
                artifact.storage_location,
                artifact.integrity_hash,
                artifact.verification_status,
                artifact.created_at,
                json.dumps(artifact.metadata),
            ),
        )
        self.db.commit()

        return artifact

    def get_artifact(self, artifact_id: str) -> Artifact | None:
        """Retrieve an artifact's metadata by ID."""
        row = self.db.fetchone(
            "SELECT * FROM artifacts WHERE artifact_id=?", (artifact_id,)
        )
        if row is None:
            return None
        return Artifact(
            artifact_id=row["artifact_id"],
            task_id=row["task_id"],
            producing_agent_id=row["producing_agent_id"],
            artifact_type=row["artifact_type"],
            storage_location=row["storage_location"],
            integrity_hash=row["integrity_hash"],
            verification_status=row["verification_status"],
            created_at=row["created_at"],
            metadata=json.loads(row["metadata"] or "{}"),
        )

    def read_artifact_content(self, artifact_id: str) -> str | None:
        """Read the contents of an artifact file.

        Returns None if the artifact doesn't exist or the file is missing.
        """
        artifact = self.get_artifact(artifact_id)
        if artifact is None:
            return None
        if not os.path.exists(artifact.storage_location):
            return None
        with open(artifact.storage_location, "r", encoding="utf-8") as f:
            return f.read()

    def verify_artifact(self, artifact_id: str) -> bool:
        """Verify an artifact's integrity hash against its file contents.

        Updates the verification_status in SQLite.

        Returns True if the hash matches, False otherwise.
        """
        artifact = self.get_artifact(artifact_id)
        if artifact is None:
            return False
        if not os.path.exists(artifact.storage_location):
            self.db.execute(
                "UPDATE artifacts SET verification_status='failed' WHERE artifact_id=?",
                (artifact_id,),
            )
            self.db.commit()
            return False

        current_hash = _compute_sha256(artifact.storage_location)
        verified = current_hash == artifact.integrity_hash

        self.db.execute(
            """UPDATE artifacts SET verification_status=?
               WHERE artifact_id=?""",
            ("verified" if verified else "failed", artifact_id),
        )
        self.db.commit()
        return verified

    def list_artifacts_for_task(self, task_id: str) -> list[Artifact]:
        """List all artifacts for a given task."""
        rows = self.db.fetchall(
            "SELECT * FROM artifacts WHERE task_id=? ORDER BY created_at",
            (task_id,),
        )
        return [
            Artifact(
                artifact_id=row["artifact_id"],
                task_id=row["task_id"],
                producing_agent_id=row["producing_agent_id"],
                artifact_type=row["artifact_type"],
                storage_location=row["storage_location"],
                integrity_hash=row["integrity_hash"],
                verification_status=row["verification_status"],
                created_at=row["created_at"],
                metadata=json.loads(row["metadata"] or "{}"),
            )
            for row in rows
        ]

    def list_artifacts_for_agent(self, agent_id: str) -> list[Artifact]:
        """List all artifacts produced by a given agent."""
        rows = self.db.fetchall(
            "SELECT * FROM artifacts WHERE producing_agent_id=? ORDER BY created_at",
            (agent_id,),
        )
        return [
            Artifact(
                artifact_id=row["artifact_id"],
                task_id=row["task_id"],
                producing_agent_id=row["producing_agent_id"],
                artifact_type=row["artifact_type"],
                storage_location=row["storage_location"],
                integrity_hash=row["integrity_hash"],
                verification_status=row["verification_status"],
                created_at=row["created_at"],
                metadata=json.loads(row["metadata"] or "{}"),
            )
            for row in rows
        ]

    def handoff_artifact(
        self,
        artifact_id: str,
        from_agent_id: str,
        to_agent_id: str,
        to_task_id: str,
    ) -> bool:
        """Record an artifact handoff between agents/tasks.

        Records the handoff in the artifact's metadata. The producing
        agent remains the original creator for accountability.
        """
        artifact = self.get_artifact(artifact_id)
        if artifact is None:
            return False

        # Update metadata with handoff info
        artifact.metadata["handoffs"] = artifact.metadata.get("handoffs", [])
        artifact.metadata["handoffs"].append(
            {
                "from_agent": from_agent_id,
                "to_agent": to_agent_id,
                "to_task": to_task_id,
                "handoff_at": _now(),
            }
        )

        self.db.execute(
            """UPDATE artifacts SET metadata=?
               WHERE artifact_id=?""",
            (json.dumps(artifact.metadata), artifact_id),
        )
        self.db.commit()
        return True
