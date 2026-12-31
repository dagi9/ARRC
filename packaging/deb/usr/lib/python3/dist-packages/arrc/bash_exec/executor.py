"""Native Bash execution subsystem for ARRC.

Supports explicit executable resolution, correct working directory,
environment propagation, stdout/stderr capture, exit-code capture,
execution timeouts, process termination, cleanup, and asynchronous
execution.

Security (R5): Workspace containment is enforced via canonical path
resolution and symlink escape prevention. This is NOT OS-level
sandboxing — bubblewrap availability on Linux Mint should be checked
separately if stronger isolation is required.

Never simulates command execution. Never reports success on failure.
"""

from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
import signal
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from pathlib import Path

_DEFAULT_WORKSPACE_ROOT = os.environ.get(
    "ARRC_WORKSPACE_ROOT",
    str(Path(__file__).resolve().parent.parent.parent),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# Maximum output size in bytes (1 MB)
MAX_OUTPUT_BYTES = 1_048_576

# Environment variables that should be redacted from logs/tool results
SENSITIVE_ENV_VARS = {
    "NVIDIA_API_KEY",
    "ARRC_LITELLM_API_KEY",
    "ARRC_REDIS_PASSWORD",
    "API_KEY",
    "SECRET_KEY",
    "PASSWORD",
    "TOKEN",
}


@dataclass
class ExecutionResult:
    """Result of a bash command execution."""

    execution_id: str
    agent_id: str
    command: str
    args: list[str]
    working_directory: str
    status: str  # success, failed, timed_out, error, blocked
    stdout: str
    stderr: str
    exit_code: int | None
    duration_ms: float
    failure_details: str | None = None


class BashExecutor:
    """Executes bash commands with full capture and safety controls.

    Security boundaries:
    - Canonical workspace paths (os.path.realpath)
    - Symlink escape prevention
    - Working-directory validation within workspace
    - Environment variable controls (secret redaction)
    - Execution timeout
    - Process-group termination on timeout
    - Child-process cleanup
    - Output size limits (truncation)
    - Role-based execution permissions
    """

    # Commands that are never allowed (blocked by pattern)
    DANGEROUS_PATTERNS = [
        r"rm\s+-rf\s+/",
        r"mkfs",
        r"dd\s+if=",
        r":\(\}\)\s*:\s*\|:\s*&",
        r"chmod\s+-R\s+777\s+/",
        r">\s*/dev/(sda|hda|vda)",
    ]

    def __init__(
        self,
        agent_id: str,
        workspace: str | None = None,
        agent_role: str | None = None,
    ) -> None:
        self.agent_id = agent_id
        self.agent_role = agent_role or "backend_builder"
        self.workspace = os.path.realpath(
            workspace or _DEFAULT_WORKSPACE_ROOT
        )
        self._counter = 0
        self._running: dict[str, asyncio.subprocess.Process] = {}
        self._role_permissions = self._get_role_permissions()

    def _next_id(self) -> str:
        self._counter += 1
        return f"exec-{self._counter:06d}"

    def _get_role_permissions(self) -> set[str]:
        """Get allowed commands for the agent's role.

        Role-based execution permissions. Agents cannot execute commands
        outside their role's allowed set.
        """
        base_permissions = {
            "echo", "cat", "ls", "pwd", "find", "grep", "sed", "awk",
            "sort", "uniq", "wc", "head", "tail", "cp", "mv", "mkdir",
            "touch", "file", "diff", "python3", "python", "pip",
            "git", "curl", "wget", "tar", "gzip", "gunzip", "zip",
            "unzip", "jq", "date", "whoami", "hostname", "ps",
            "printf", "sh", "bash", "sleep", "chmod", "chown", "ln",
            "rm", "rmdir", "true", "false",
        }
        role_extras = {
            "orchestrator": {"git", "python3"},
            "planner": {"python3", "jq"},
            "researcher": {"python3", "curl", "wget", "jq"},
            "frontend_builder": {"python3", "node", "npm", "git"},
            "backend_builder": {"python3", "pip", "git", "curl"},
            "specialized_builder": {"python3", "pip", "git"},
            "qa_reviewer": {"python3", "python", "git", "diff"},
            "auditor": {"python3", "grep", "find", "cat"},
            "innovation_analyst": {"python3", "jq"},
        }
        return base_permissions | role_extras.get(self.agent_role, set())

    def _is_command_allowed(self, command: str) -> bool:
        """Check if the command is allowed for the agent's role."""
        # Extract the base command name
        base_cmd = command.split()[0] if command.split() else ""
        return base_cmd in self._role_permissions

    def _is_command_dangerous(self, command: str, args: list[str]) -> str | None:
        """Check if the command matches dangerous patterns."""
        full_cmd = command + " " + " ".join(args)
        for pattern in self.DANGEROUS_PATTERNS:
            if re.search(pattern, full_cmd, re.IGNORECASE):
                return f"Dangerous command blocked: pattern '{pattern}'"
        return None

    def _canonicalize_path(self, path: str) -> str:
        """Resolve a path to its absolute canonical form within the workspace.

        Raises ValueError if the resolved path escapes the workspace
        or if it involves symlink traversal outside the workspace.
        """
        # Join with workspace root
        full_path = os.path.join(self.workspace, path)
        # Resolve to absolute canonical path (resolves symlinks, .., etc.)
        canonical = os.path.realpath(full_path)
        # Ensure the canonical path is within the workspace
        if not canonical.startswith(self.workspace + os.sep) and canonical != self.workspace:
            raise ValueError(
                f"Path escapes workspace: {path} resolves to {canonical}"
            )
        return canonical

    def _validate_workdir(self, cwd: str) -> str | None:
        """Validate working directory is within workspace using canonical paths."""
        try:
            canonical = self._canonicalize_path(cwd)
        except ValueError as exc:
            return str(exc)
        return None

    def _redact_env(self, env: dict[str, str]) -> dict[str, str]:
        """Redact sensitive environment variables."""
        redacted = {}
        for key, value in env.items():
            if key.upper() in SENSITIVE_ENV_VARS:
                redacted[key] = "[REDACTED]"
            else:
                redacted[key] = value
        return redacted

    def _truncate_output(self, text: str) -> str:
        """Truncate output to MAX_OUTPUT_BYTES."""
        if len(text.encode("utf-8")) <= MAX_OUTPUT_BYTES:
            return text
        # Truncate and add notice
        truncated = text.encode("utf-8")[:MAX_OUTPUT_BYTES]
        return truncated.decode("utf-8", errors="replace") + "\n[OUTPUT TRUNCATED]"

    async def execute(
        self,
        command: str,
        args: list[str] | None = None,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout: float | None = 30.0,
        async_mode: bool = False,
    ) -> ExecutionResult:
        """Execute a bash command with security controls.

        Args:
            command: The executable name or path.
            args: Command-line arguments.
            cwd: Working directory (must be within workspace).
            env: Additional environment variables.
            timeout: Execution timeout in seconds.
            async_mode: If True, return immediately with a pending result.

        Returns:
            ExecutionResult with stdout, stderr, exit code, etc.
        """
        args = args or []
        cwd = cwd or self.workspace

        # Dangerous command check (before any other checks)
        cmd_error = self._is_command_dangerous(command, args)
        if cmd_error:
            return ExecutionResult(
                execution_id=self._next_id(),
                agent_id=self.agent_id,
                command=command,
                args=args,
                working_directory=cwd,
                status="error",
                stdout="",
                stderr=cmd_error,
                exit_code=-1,
                duration_ms=0.0,
                failure_details=cmd_error,
            )

        # Resolve executable first (before permission check)
        resolved = shutil.which(command)
        if resolved is None:
            return ExecutionResult(
                execution_id=self._next_id(),
                agent_id=self.agent_id,
                command=command,
                args=args,
                working_directory=cwd,
                status="error",
                stdout="",
                stderr=f"Executable not found: {command}",
                exit_code=-1,
                duration_ms=0.0,
                failure_details=f"Executable not found: {command}",
            )

        # Role-based permission check (only for existing commands)
        if not self._is_command_allowed(command):
            return ExecutionResult(
                execution_id=self._next_id(),
                agent_id=self.agent_id,
                command=command,
                args=args,
                working_directory=cwd,
                status="blocked",
                stdout="",
                stderr=f"Command '{command}' not allowed for role '{self.agent_role}'",
                exit_code=-1,
                duration_ms=0.0,
                failure_details=f"Role '{self.agent_role}' not authorized for '{command}'",
            )

        # Validate working directory with canonical path resolution
        cwd_error = self._validate_workdir(cwd)
        if cwd_error:
            return ExecutionResult(
                execution_id=self._next_id(),
                agent_id=self.agent_id,
                command=command,
                args=args,
                working_directory=cwd,
                status="error",
                stdout="",
                stderr=cwd_error,
                exit_code=-1,
                duration_ms=0.0,
                failure_details=cwd_error,
            )

        # Resolve canonical cwd for actual execution
        canonical_cwd = self._canonicalize_path(cwd)

        # Build environment with secret redaction
        full_env = dict(os.environ)
        if env:
            full_env.update(env)
        # Redact sensitive variables from the environment passed to the child
        for key in SENSITIVE_ENV_VARS:
            if key in full_env:
                full_env[key] = "[REDACTED]"

        # Build command
        cmd_parts = [resolved] + args

        execution_id = self._next_id()
        start = __import__("time").monotonic()

        try:
            if async_mode:
                # Fire and forget — return a pending result
                proc = await asyncio.create_subprocess_exec(
                    *cmd_parts,
                    cwd=canonical_cwd,
                    env=full_env,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    start_new_session=True,  # Process group for termination
                )
                self._running[execution_id] = proc
                return ExecutionResult(
                    execution_id=execution_id,
                    agent_id=self.agent_id,
                    command=command,
                    args=args,
                    working_directory=cwd,
                    status="running",
                    stdout="",
                    stderr="",
                    exit_code=None,
                    duration_ms=0.0,
                )

            proc = await asyncio.wait_for(
                asyncio.create_subprocess_exec(
                    *cmd_parts,
                    cwd=canonical_cwd,
                    env=full_env,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    start_new_session=True,  # Process group for termination
                ),
                timeout=timeout,
            )

            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                # Process group termination
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                await proc.wait()
                duration_ms = (__import__("time").monotonic() - start) * 1000
                return ExecutionResult(
                    execution_id=execution_id,
                    agent_id=self.agent_id,
                    command=command,
                    args=args,
                    working_directory=cwd,
                    status="timed_out",
                    stdout="",
                    stderr=f"Command timed out after {timeout}s",
                    exit_code=-1,
                    duration_ms=duration_ms,
                    failure_details=f"Timeout after {timeout}s",
                )

            duration_ms = (__import__("time").monotonic() - start) * 1000
            stdout_text = stdout.decode("utf-8", errors="replace") if stdout else ""
            stderr_text = stderr.decode("utf-8", errors="replace") if stderr else ""

            # Truncate output if too large
            stdout_text = self._truncate_output(stdout_text)
            stderr_text = self._truncate_output(stderr_text)

            if proc.returncode == 0:
                status = "success"
            else:
                status = "failed"

            return ExecutionResult(
                execution_id=execution_id,
                agent_id=self.agent_id,
                command=command,
                args=args,
                working_directory=cwd,
                status=status,
                stdout=stdout_text,
                stderr=stderr_text,
                exit_code=proc.returncode,
                duration_ms=round(duration_ms, 2),
            )

        except asyncio.TimeoutError:
            duration_ms = (__import__("time").monotonic() - start) * 1000
            return ExecutionResult(
                execution_id=execution_id,
                agent_id=self.agent_id,
                command=command,
                args=args,
                working_directory=cwd,
                status="timed_out",
                stdout="",
                stderr=f"Command timed out after {timeout}s",
                exit_code=-1,
                duration_ms=round(duration_ms, 2),
                failure_details=f"Timeout after {timeout}s",
            )
        except Exception as exc:
            duration_ms = (__import__("time").monotonic() - start) * 1000
            return ExecutionResult(
                execution_id=execution_id,
                agent_id=self.agent_id,
                command=command,
                args=args,
                working_directory=cwd,
                status="error",
                stdout="",
                stderr=str(exc),
                exit_code=-1,
                duration_ms=round(duration_ms, 2),
                failure_details=str(exc),
            )

    async def terminate(self, execution_id: str) -> bool:
        """Terminate a running async execution (process group)."""
        proc = self._running.get(execution_id)
        if proc:
            try:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                except Exception:
                    proc.kill()
                await proc.wait()
                del self._running[execution_id]
                return True
            except Exception:
                return False
        return False

    async def poll(self, execution_id: str) -> ExecutionResult | None:
        """Poll a running async execution for completion."""
        proc = self._running.get(execution_id)
        if not proc:
            return None
        if proc.returncode is not None:
            stdout, stderr = await proc.communicate()
            duration_ms = 0.0  # not tracked for async
            stdout_text = stdout.decode("utf-8", errors="replace") if stdout else ""
            stderr_text = stderr.decode("utf-8", errors="replace") if stderr else ""
            # Truncate output
            stdout_text = self._truncate_output(stdout_text)
            stderr_text = self._truncate_output(stderr_text)
            del self._running[execution_id]
            return ExecutionResult(
                execution_id=execution_id,
                agent_id=self.agent_id,
                command="",
                args=[],
                working_directory=self.workspace,
                status="success" if proc.returncode == 0 else "failed",
                stdout=stdout_text,
                stderr=stderr_text,
                exit_code=proc.returncode,
                duration_ms=duration_ms,
            )
        return None
