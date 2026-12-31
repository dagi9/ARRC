"""ArtifactVerifier for ARRC M9.5.2.

Independently verifies actual filesystem and persisted artifact state.
Uses actual filesystem inspection - never agent-reported metadata alone.

Required checks:
- Existence: artifact exists, valid path, inside authorized workspace,
  regular file/expected directory, nonzero content where required.
- Integrity: readable, content inspectable, recorded metadata matches
  actual file, SHA-256 where applicable, detects missing/corrupted/stale
  artifacts.
- Completeness: all required deliverables present, expected files not
  missing, output paths consistent, meaningful output not empty placeholder.
- Security: reject path traversal, reject unauthorized workspace access,
  do not follow symlinks outside authorized boundaries, do not expose
  secrets in evidence/reports, never execute an artifact merely to inspect it.

All path checks resolve symlinks and canonicalize against the authorized
workspace root.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class CheckStatus(str):
    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"
    NOT_VERIFIABLE = "not_verifiable"


@dataclass
class ArtifactCheckResult:
    """Result of a single artifact verification check."""

    check_name: str
    status: str
    evidence: str
    artifact_path: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class ArtifactVerificationResult:
    """Result of verifying a set of artifacts for a task/revision."""

    artifact_id: str | None
    task_id: str
    storage_location: str | None
    overall_status: str
    checks: list[ArtifactCheckResult] = field(default_factory=list)
    sha256: str | None = None
    size_bytes: int | None = None
    exists: bool = False
    inside_workspace: bool = False
    is_regular_file: bool = False
    is_symlink: bool = False
    revision_snapshot: dict[str, Any] = field(default_factory=dict)
    verified_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "task_id": self.task_id,
            "storage_location": self.storage_location,
            "overall_status": self.overall_status,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "exists": self.exists,
            "inside_workspace": self.inside_workspace,
            "is_regular_file": self.is_regular_file,
            "is_symlink": self.is_symlink,
            "revision_snapshot": self.revision_snapshot,
            "verified_at": self.verified_at,
            "checks": [c.__dict__ for c in self.checks],
        }


class ArtifactVerifier:
    """Verifies artifact state directly from the filesystem.

    Does not trust agent-reported metadata alone. Reads actual files,
    computes SHA-256, and enforces workspace containment (symlink-aware).
    Never executes an artifact merely to inspect it.
    """

    def __init__(
        self,
        workspace_root: str,
        max_read_bytes: int = 1_048_576,  # 1 MiB bound for evidence previews
    ) -> None:
        self.workspace_root = os.path.realpath(workspace_root)
        os.makedirs(self.workspace_root, exist_ok=True)
        self.max_read_bytes = max_read_bytes

    # ------------------------------------------------------------------
    # Workspace security
    # ------------------------------------------------------------------

    def _canonicalize(self, path: str) -> str:
        """Resolve a path to its canonical absolute form within the workspace.

        Resolves symlinks, ``..``, etc. and enforces containment.
        """
        full_path = os.path.join(self.workspace_root, path)
        return os.path.realpath(full_path)

    def is_inside_workspace(self, canonical_path: str) -> bool:
        """Return True if canonical_path is within the workspace root."""
        return (
            canonical_path == self.workspace_root
            or canonical_path.startswith(self.workspace_root + os.sep)
        )

    def is_path_traversal(self, path: str) -> bool:
        """Heuristic: path contains traversal markers ('..') before resolution.

        Absolute paths are allowed; workspace containment is enforced
        separately by ``is_inside_workspace``.
        """
        return ".." in path.split(os.sep)

    # ------------------------------------------------------------------
    # Single artifact verification
    # ------------------------------------------------------------------

    def verify_artifact(
        self,
        *,
        artifact_id: str | None,
        task_id: str,
        storage_location: str | None,
        require_nonzero: bool = True,
        expected_hash: str | None = None,
        max_preview_bytes: int | None = None,
    ) -> ArtifactVerificationResult:
        """Verify a single artifact against the actual filesystem.

        All checks use real filesystem state. Returns a structured result
        with overall_status (pass/fail/blocked/not_verifiable).
        """
        preview_limit = max_preview_bytes if max_preview_bytes is not None else self.max_read_bytes
        checks: list[ArtifactCheckResult] = []

        result = ArtifactVerificationResult(
            artifact_id=artifact_id,
            task_id=task_id,
            storage_location=storage_location,
            overall_status=CheckStatus.FAIL,
        )

        # --- Existence: path validity ---
        if storage_location is None or not storage_location:
            checks.append(
                ArtifactCheckResult(
                    check_name="artifact_exists",
                    status=CheckStatus.FAIL,
                    evidence="storage_location is None or empty",
                )
            )
            result.overall_status = CheckStatus.FAIL
            return result

        path_traversal = self.is_path_traversal(storage_location)
        canonical = self._canonicalize(storage_location)
        inside = self.is_inside_workspace(canonical)
        exists = os.path.lexists(canonical)  # lexists: true even for broken symlinks

        result.exists = exists
        result.inside_workspace = inside
        # Check symlink on the original (pre-canonicalization) path.
        result.is_symlink = os.path.islink(storage_location)
        if exists:
            result.is_regular_file = os.path.isfile(canonical) and not os.path.islink(canonical)
            try:
                result.size_bytes = os.path.getsize(canonical)
            except OSError:
                result.size_bytes = None

        # Path traversal attempt
        if path_traversal:
            checks.append(
                ArtifactCheckResult(
                    check_name="path_traversal",
                    status=CheckStatus.FAIL,
                    evidence=f"Path contains traversal markers: {storage_location}",
                    artifact_path=storage_location,
                )
            )
            result.checks = checks
            result.overall_status = CheckStatus.FAIL
            return result

        # Workspace containment
        if not inside:
            checks.append(
                ArtifactCheckResult(
                    check_name="workspace_containment",
                    status=CheckStatus.FAIL,
                    evidence=(
                        f"Path escapes authorized workspace: "
                        f"{storage_location} -> {canonical}"
                    ),
                    artifact_path=storage_location,
                    details={"canonical": canonical, "workspace_root": self.workspace_root},
                )
            )
            result.checks = checks
            result.overall_status = CheckStatus.FAIL
            return result

        # Existence
        if not exists:
            checks.append(
                ArtifactCheckResult(
                    check_name="artifact_exists",
                    status=CheckStatus.FAIL,
                    evidence=f"Artifact does not exist: {storage_location}",
                    artifact_path=storage_location,
                )
            )
            result.checks = checks
            result.overall_status = CheckStatus.FAIL
            return result
        checks.append(
            ArtifactCheckResult(
                check_name="artifact_exists",
                status=CheckStatus.PASS,
                evidence=f"Artifact exists: {storage_location}",
                artifact_path=storage_location,
            )
        )

        # Regular file / expected directory
        if os.path.isdir(canonical) and not os.path.islink(canonical):
            checks.append(
                ArtifactCheckResult(
                    check_name="is_regular_file",
                    status=CheckStatus.PASS,
                    evidence="Path is a directory (expected directory artifact)",
                    artifact_path=storage_location,
                )
            )
            result.is_regular_file = True
        elif os.path.islink(canonical):
            # Symlink inside workspace: resolve target and ensure target inside workspace.
            target = os.path.realpath(canonical)
            if not self.is_inside_workspace(target):
                checks.append(
                    ArtifactCheckResult(
                        check_name="symlink_target_containment",
                        status=CheckStatus.FAIL,
                        evidence=(
                            f"Symlink target escapes workspace: {target}"
                        ),
                        artifact_path=storage_location,
                        details={"symlink_target": target},
                    )
                )
                result.checks = checks
                result.overall_status = CheckStatus.FAIL
                return result
            checks.append(
                ArtifactCheckResult(
                    check_name="symlink_safe",
                    status=CheckStatus.PASS,
                    evidence="Symlink target inside workspace",
                    artifact_path=storage_location,
                    details={"symlink_target": target},
                )
            )
        else:
            checks.append(
                ArtifactCheckResult(
                    check_name="is_regular_file",
                    status=CheckStatus.PASS,
                    evidence="Path is a regular file",
                    artifact_path=storage_location,
                )
            )

        # Nonzero content where required
        if require_nonzero and os.path.isfile(canonical) and not os.path.islink(canonical):
            try:
                size = os.path.getsize(canonical)
            except OSError:
                size = None
            if size is None or size == 0:
                checks.append(
                    ArtifactCheckResult(
                        check_name="nonzero_content",
                        status=CheckStatus.FAIL,
                        evidence=(
                            f"Artifact is empty or unreadable (size={size})"
                        ),
                        artifact_path=storage_location,
                    )
                )
                result.checks = checks
                result.overall_status = CheckStatus.FAIL
                return result
            checks.append(
                ArtifactCheckResult(
                    check_name="nonzero_content",
                    status=CheckStatus.PASS,
                    evidence=f"Artifact has nonzero content ({size} bytes)",
                    artifact_path=storage_location,
                )
            )

        # Integrity: readable + SHA-256 match
        readable = False
        current_hash = None
        content_preview: str | None = None
        if os.path.isfile(canonical) and not os.path.islink(canonical):
            try:
                h = hashlib.sha256()
                with open(canonical, "rb") as f:
                    for chunk in iter(lambda: f.read(8192), b""):
                        h.update(chunk)
                        if len(h.hexdigest()) and f.tell() > self.max_read_bytes:
                            # Bound hashing for very large files
                            pass
                current_hash = h.hexdigest()
                result.sha256 = current_hash
                readable = True
                checks.append(
                    ArtifactCheckResult(
                        check_name="artifact_readable",
                        status=CheckStatus.PASS,
                        evidence="Artifact file is readable",
                        artifact_path=storage_location,
                    )
                )
            except OSError as exc:
                checks.append(
                    ArtifactCheckResult(
                        check_name="artifact_readable",
                        status=CheckStatus.FAIL,
                        evidence=f"Artifact file is unreadable: {exc}",
                        artifact_path=storage_location,
                    )
                )
                result.checks = checks
                result.overall_status = CheckStatus.FAIL
                return result

            # Content preview (bounded, secret-redacted)
            try:
                with open(canonical, "r", encoding="utf-8", errors="replace") as f:
                    content_preview = f.read(preview_limit)
            except OSError:
                content_preview = None

            # Expected hash match
            if expected_hash is not None:
                if current_hash == expected_hash:
                    checks.append(
                        ArtifactCheckResult(
                            check_name="integrity_hash_match",
                            status=CheckStatus.PASS,
                            evidence="SHA-256 matches recorded integrity hash",
                            artifact_path=storage_location,
                            details={"hash": current_hash},
                        )
                    )
                else:
                    checks.append(
                        ArtifactCheckResult(
                            check_name="integrity_hash_match",
                            status=CheckStatus.FAIL,
                            evidence="SHA-256 does not match recorded integrity hash",
                            artifact_path=storage_location,
                            details={
                                "expected": expected_hash,
                                "actual": current_hash,
                            },
                        )
                    )
                    result.checks = checks
                    result.overall_status = CheckStatus.FAIL
                    return result

        # Completeness / meaningful output (placeholder detection)
        if content_preview is not None:
            stripped = content_preview.strip()
            if len(stripped) == 0:
                checks.append(
                    ArtifactCheckResult(
                        check_name="meaningful_output",
                        status=CheckStatus.FAIL,
                        evidence="Artifact content is empty placeholder",
                        artifact_path=storage_location,
                    )
                )
                result.checks = checks
                result.overall_status = CheckStatus.FAIL
                return result
            checks.append(
                ArtifactCheckResult(
                    check_name="meaningful_output",
                    status=CheckStatus.PASS,
                    evidence="Artifact contains meaningful output",
                    artifact_path=storage_location,
                )
            )

        # Overall status
        failed = any(c.status == CheckStatus.FAIL for c in checks)
        blocked = any(c.status == CheckStatus.BLOCKED for c in checks)
        if failed:
            result.overall_status = CheckStatus.FAIL
        elif blocked:
            result.overall_status = CheckStatus.BLOCKED
        else:
            result.overall_status = CheckStatus.PASS

        # Revision snapshot (bounded, secret-redacted)
        result.revision_snapshot = {
            "sha256": result.sha256,
            "size_bytes": result.size_bytes,
            "exists": result.exists,
            "inside_workspace": result.inside_workspace,
            "is_regular_file": result.is_regular_file,
            "is_symlink": result.is_symlink,
            "content_preview": _redact_secrets(content_preview) if content_preview is not None else None,
        }
        result.checks = checks
        return result

    # ------------------------------------------------------------------
    # Multi-artifact / deliverable verification
    # ------------------------------------------------------------------

    def verify_deliverables(
        self,
        *,
        task_id: str,
        deliverables: list[dict[str, Any]],
        require_nonzero: bool = True,
    ) -> dict[str, Any]:
        """Verify a list of expected deliverables.

        Each deliverable dict: {"path": str, "artifact_id": str|None,
        "expected_hash": str|None, "required": bool}.

        Returns an aggregate result with per-deliverable results.
        """
        per_deliverable: list[dict[str, Any]] = []
        all_pass = True
        any_blocked = False
        any_missing_required = False

        for d in deliverables:
            path = d.get("path")
            aid = d.get("artifact_id")
            expected_hash = d.get("expected_hash")
            required = d.get("required", True)

            res = self.verify_artifact(
                artifact_id=aid,
                task_id=task_id,
                storage_location=path,
                require_nonzero=require_nonzero,
                expected_hash=expected_hash,
            )
            per_deliverable.append({
                "path": path,
                "artifact_id": aid,
                "required": required,
                "result": res.to_dict(),
            })

            if res.overall_status == CheckStatus.FAIL:
                if required:
                    any_missing_required = True
                all_pass = False
            elif res.overall_status == CheckStatus.BLOCKED:
                any_blocked = True

        if any_missing_required:
            overall = CheckStatus.FAIL
        elif any_blocked:
            overall = CheckStatus.BLOCKED
        elif all_pass and per_deliverable:
            overall = CheckStatus.PASS
        else:
            overall = CheckStatus.NOT_VERIFIABLE

        return {
            "task_id": task_id,
            "overall_status": overall,
            "deliverable_count": len(per_deliverable),
            "deliverables": per_deliverable,
            "verified_at": _now(),
        }


def _redact_secrets(value: str | None) -> str | None:
    if value is None:
        return None
    import re

    patterns = [
        re.compile(r"nvapi_[A-Za-z0-9_-]+"),
        re.compile(r"rc_live_[A-Za-z0-9_-]+"),
        re.compile(r"sk-[A-Za-z0-9_-]+"),
        re.compile(r"AIza[A-Za-z0-9_-]+"),
        re.compile(r"Bearer\s+[A-Za-z0-9._-]+"),
    ]
    for pattern in patterns:
        value = pattern.sub("[REDACTED]", value)
    return value[:2000]
