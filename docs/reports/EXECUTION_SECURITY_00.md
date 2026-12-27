# ARRC 2.1 — Execution Security Documentation

## Overview

ARRC 2.1 implements a hardened Bash execution subsystem with multiple security
boundaries. This document describes the security model and its limitations.

## Security Boundaries (R5)

### Workspace Containment vs OS-Level Isolation

**Important**: Workspace containment is NOT OS-level sandboxing. Bubblewrap
availability on Linux Mint 27 has not been verified. Do not claim arbitrary Bash
execution is sandboxed unless isolation is actually implemented and tested.

### Security Controls Implemented

| Control | Implementation |
|---------|---------------|
| Path canonicalization | `os.path.realpath()` resolves symlinks and `..` |
| Workspace restriction | Canonical path must start with workspace prefix |
| Symlink escape prevention | `realpath()` follows symlinks; target must be in workspace |
| Dangerous command blocking | Pattern matching against `rm -rf /`, `mkfs`, `dd if=`, fork bombs, etc. |
| Role-based permissions | Each agent role has an allowed command set |
| Output size limits | 1 MB max stdout/stderr; truncation with notice |
| Process-group termination | `start_new_session=True` + `os.killpg(SIGTERM)` on timeout |
| Child-process cleanup | `proc.wait()` after termination |
| Environment protection | Sensitive vars redacted (`NVIDIA_API_KEY`, etc.) |
| Execution timeout | Configurable per-command timeout |

## BashExecutor Security Methods

### `_canonicalize_path(path)`
Resolves a path to its absolute canonical form. Raises `ValueError` if the
resolved path escapes the workspace.

### `_validate_workdir(cwd)`
Validates working directory is within workspace using canonical paths.

### `_is_command_dangerous(command, args)`
Checks command against dangerous pattern list. Returns error message if
dangerous pattern matched.

### `_is_command_allowed(command)`
Checks if command is in the agent's role-based permission set.

### `_redact_env(env)`
Redacts sensitive environment variables from the child process environment.

### `_truncate_output(text)`
Truncates output to 1 MB maximum.

## Dangerous Command Patterns

| Pattern | Description |
|---------|-------------|
| `rm -rf /` | Recursive root deletion |
| `mkfs` | Filesystem formatting |
| `dd if=` | Disk imaging |
| Fork bomb `:(){ :\|:& };:` | Process exhaustion |
| `chmod -R 777 /` | Permission escalation |
| `> /dev/sd*` | Direct disk write |

## Role-Based Permissions

| Role | Allowed Commands |
|------|-----------------|
| orchestrator | base + git, python3 |
| planner | base + python3, jq |
| researcher | base + python3, curl, wget, jq |
| frontend_builder | base + python3, node, npm, git |
| backend_builder | base + python3, pip, git, curl |
| specialized_builder | base + python3, pip, git |
| qa_reviewer | base + python3, python, git, diff |
| auditor | base + python3, grep, find, cat |
| innovation_analyst | base + python3, jq |

Base permissions: echo, cat, ls, pwd, find, grep, sed, awk, sort, uniq, wc, head, tail, cp, mv, mkdir, touch, file, diff, python3, python, pip, git, curl, wget, tar, gzip, gunzip, zip, unzip, jq, date, whoami, hostname, ps, printf, sh, bash, sleep, chmod, chown, ln, rm, rmdir, true, false

## Limitations

1. **No OS-level sandboxing**: Commands run as the same user as the ARRC process
2. **No bubblewrap**: Not verified available on Linux Mint 27
3. **Shell metacharacters**: Commands run via `create_subprocess_exec` (no shell), so shell features like pipes, redirects, globbing are not available unless explicitly invoked via `sh -c`
4. **Environment variables**: Sensitive vars are redacted but not removed from environment

## Test Coverage

All tests in `tests/test_bash_exec.py`:
- Simple command execution
- Commands with arguments
- Working directory changes
- Environment propagation
- Exit code capture (zero and non-zero)
- stderr capture
- Timeout handling
- Async execution
- Command not found
- Dangerous command blocking
- Workspace restriction
- Exit code verification
