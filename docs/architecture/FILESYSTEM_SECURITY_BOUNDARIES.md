# Filesystem Security Boundaries

**Project:** swarm_gateway (ARRC)
**Subsystem:** EWIS (ewis)
**Files:** `arrc/ewis/isolation.py`, `arrc/ewis/workspace.py`, `arrc/bash_exec/executor.py`, `arrc/core/artifact_manager.py`

## Overview

EWIS enforces filesystem security boundaries using canonical path
resolution — the same approach as the existing `BashExecutor` and
`ArtifactManager`. This is NOT OS-level sandboxing; it is application-level
path containment.

## Path Validation

All file paths are canonicalized via `os.path.realpath()` before access.
This resolves:
- Symbolic links
- `..` directory traversal
- Relative path components

### Blocked Attack Vectors

| Attack | Defense |
|---|---|
| Path traversal (`../../etc/passwd`) | Canonical path must be within workspace root |
| Absolute path escape (`/etc/shadow`) | Joined with workspace root before resolution |
| Symlink escape outside workspace | `realpath` resolves symlinks; result checked against workspace root |
| Workspace replacement races | Canonical path checked at access time |

### Path Validation Algorithm

1. Join the relative path with the workspace root
2. Resolve to canonical absolute path via `os.path.realpath()`
3. Verify canonical path starts with workspace root path + separator
4. Check access rules (allowed/denied/protected paths)
5. Return canonical path or raise `ValueError`

## Protected Files

Protected files are listed in the `IsolationBoundary.protected_files` list.
They are:
- **Readable** — agents can read protected files
- **Not modifiable** — write attempts raise `ValueError`

Common protected files:
- `config/secrets.yaml`
- `config/production.yml`
- Environment files (`.env`)
- Credential files
- Repository metadata (`.git/`)
- Generated artifacts (when configured)

## Secret Detection

Change sets are scanned for suspicious changes involving:
- Secrets and credentials
- Environment files
- Generated artifacts
- Binary files
- Repository metadata
- Files outside the approved workspace

Secret contents are **never** exposed in reports or logs.

## BashExecutor Security (Reused)

The existing `BashExecutor` provides:
- Canonical workspace paths
- Symlink escape prevention
- Working-directory validation within workspace
- Environment variable controls (secret redaction)
- Execution timeout
- Process-group termination on timeout
- Child-process cleanup
- Output size limits
- Role-based execution permissions

Dangerous commands are blocked by pattern:
- `rm -rf /`
- `mkfs`
- `dd if=`
- Fork bombs
- `chmod -R 777 /`
- `>/dev/(sda|hda|vda)`

## ArtifactManager Security (Reused)

The existing `ArtifactManager` provides:
- Canonical path resolution for artifact storage
- Workspace containment enforcement
- Symlink traversal prevention
- SHA-256 integrity hashes
- Artifact verification

## Design Principles

- Validate paths at access time, not just at construction time
- Use canonical paths, not string validation alone
- Never trust user-supplied paths
- Defense in depth: path validation + role permissions + dangerous command blocking
- Fail closed: any validation failure raises `ValueError` and denies access

---
