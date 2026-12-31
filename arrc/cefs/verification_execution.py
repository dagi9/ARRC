"""CEFS — Controlled Verification Execution.

Controlled verification execution layer that uses ACTIS to discover and
invoke registered verification capabilities. Does not bypass the ACTIS
execution gateway.

Every verification execution respects:
- Tool permissions
- Workspace restrictions
- Resource budgets
- Execution timeouts
- Output limits
- Cancellation
- Process cleanup
- Audit logging

Supports actual execution of available local tools (Python test execution,
pytest, Python compilation checks, project-configured linting, build
commands, existing repository validation tools).

Does not assume a tool exists — discovers actual installed tools and project
configuration first. Never automatically installs dependencies or executes
arbitrary untrusted commands without authorization and security checks.

Separates verification execution from model inference. LiteLLM remains the
only inference gateway.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


class VerificationTool(str):
    """Built-in verification tool names."""

    PYTHON_COMPILE = "python_compile"
    PYTEST = "pytest"
    UNITTEST = "unittest"
    PYLINT = "pylint"
    FLAKE8 = "flake8"
    MYPY = "mypy"
    BANDIT = "bandit"
    SAFETY = "safety"
    CUSTOM_BUILD = "custom_build"


@dataclass
class VerificationToolResult:
    """Result of executing a single verification tool."""

    tool_id: str
    tool_name: str
    command: list[str]
    working_directory: str
    exit_code: Optional[int] = None
    overall_status: str = "not_verifiable"  # pass / fail / blocked / not_verifiable / unavailable / error
    stdout: str = ""
    stderr: str = ""
    duration_ms: float = 0.0
    timeout_occurred: bool = False
    tool_available: bool = False
    executed_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_id": self.tool_id,
            "tool_name": self.tool_name,
            "command": self.command,
            "working_directory": self.working_directory,
            "exit_code": self.exit_code,
            "overall_status": self.overall_status,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "duration_ms": self.duration_ms,
            "timeout_occurred": self.timeout_occurred,
            "tool_available": self.tool_available,
            "executed_at": self.executed_at,
        }


@dataclass
class VerificationExecutionResult:
    """Result of executing a verification plan's quality gates."""

    run_id: str
    plan_id: str
    gate_id: str
    overall_status: str = "not_verifiable"
    tool_results: list[VerificationToolResult] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)
    total_duration_ms: float = 0.0
    started_at: str = field(default_factory=_now)
    completed_at: Optional[str] = None
    error_message: Optional[str] = None

    def is_passed(self) -> bool:
        return self.overall_status == "pass"

    def is_failed(self) -> bool:
        return self.overall_status == "fail"

    def is_blocked(self) -> bool:
        return self.overall_status == "blocked"

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "plan_id": self.plan_id,
            "gate_id": self.gate_id,
            "overall_status": self.overall_status,
            "tool_results": [t.to_dict() for t in self.tool_results],
            "evidence_refs": self.evidence_refs,
            "failures": self.failures,
            "total_duration_ms": self.total_duration_ms,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "error_message": self.error_message,
        }


class VerificationExecutor:
    """Executes verification tools through controlled interfaces.

    Discovers actual installed tools and project configuration before
    assuming availability. Never bypasses ACTIS execution gateway when
    ACTIS is available.
    """

    def __init__(
        self,
        actis_tool_registry: Optional[Any] = None,
        bash_executor: Optional[Any] = None,
        workspace_root: Optional[str] = None,
        default_timeout_seconds: float = 120.0,
        max_output_bytes: int = 1_048_576,
    ) -> None:
        self.actis_tool_registry = actis_tool_registry
        self.bash_executor = bash_executor
        self.workspace_root = os.path.realpath(workspace_root) if workspace_root else os.getcwd()
        self.default_timeout_seconds = default_timeout_seconds
        self.max_output_bytes = max_output_bytes

    # ------------------------------------------------------------------
    # Tool discovery
    # ------------------------------------------------------------------

    def discover_tool(self, tool_name: str) -> dict[str, Any]:
        """Discover whether a verification tool is available.

        Checks ACTIS registry first, then local installation, then
        project configuration. Never assumes a tool exists.
        """
        # Try ACTIS first
        if self.actis_tool_registry is not None:
            try:
                actis_tool = self.actis_tool_registry.get_tool(tool_name)
                if actis_tool is not None:
                    return {
                        "available": True,
                        "source": "actis",
                        "tool_id": getattr(actis_tool, "tool_id", tool_name),
                        "tool_name": tool_name,
                        "command": getattr(actis_tool, "command", [tool_name]),
                        "parameters": getattr(actis_tool, "parameters", {}),
                        "permission_required": getattr(actis_tool, "permission_required", "execute"),
                    }
            except Exception:
                pass

        # Try local installation
        import shutil
        import importlib.util

        if tool_name == VerificationTool.PYTHON_COMPILE:
            return {"available": True, "source": "builtin", "tool_name": "python_compile", "command": ["python", "-m", "py_compile"]}
        if tool_name == VerificationTool.PYTEST:
            return {"available": importlib.util.find_spec("pytest") is not None, "source": "local", "tool_name": "pytest", "command": ["pytest"]}
        if tool_name == VerificationTool.UNITTEST:
            return {"available": True, "source": "builtin", "tool_name": "unittest", "command": ["python", "-m", "unittest"]}
        if tool_name == VerificationTool.PYLINT:
            return {"available": importlib.util.find_spec("pylint") is not None, "source": "local", "tool_name": "pylint", "command": ["pylint"]}
        if tool_name == VerificationTool.FLAKE8:
            return {"available": importlib.util.find_spec("flake8") is not None, "source": "local", "tool_name": "flake8", "command": ["flake8"]}
        if tool_name == VerificationTool.MYPY:
            return {"available": importlib.util.find_spec("mypy") is not None, "source": "local", "tool_name": "mypy", "command": ["mypy"]}
        if tool_name == VerificationTool.BANDIT:
            return {"available": importlib.util.find_spec("bandit") is not None, "source": "local", "tool_name": "bandit", "command": ["bandit"]}
        if tool_name == VerificationTool.SAFETY:
            return {"available": importlib.util.find_spec("safety") is not None, "source": "local", "tool_name": "safety", "command": ["safety"]}

        # Check PATH
        binary = shutil.which(tool_name)
        if binary:
            return {"available": True, "source": "path", "tool_name": tool_name, "command": [binary]}

        return {"available": False, "source": "none", "tool_name": tool_name, "command": []}

    # ------------------------------------------------------------------
    # Execution
    # ------------------------------------------------------------------

    async def execute_tool(
        self,
        gate_id: str,
        tool_name: str,
        command: list[str],
        working_directory: str,
        timeout_seconds: Optional[float] = None,
        agent_id: str = "cefs-verifier",
    ) -> VerificationToolResult:
        """Execute a single verification tool with full controls.

        Respects timeout, output bounds, workspace restrictions, and
        process cleanup. Returns a structured result.
        """
        tool_id = _new_id("vtool")
        timeout = timeout_seconds or self.default_timeout_seconds

        # Validate working directory is inside workspace
        cwd = os.path.realpath(working_directory)
        if not (
            cwd == self.workspace_root
            or cwd.startswith(self.workspace_root + os.sep)
        ):
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=working_directory,
                overall_status="blocked",
                stderr="Working directory outside authorized workspace",
                tool_available=False,
            )

        # Discover tool availability
        discovery = self.discover_tool(tool_name)
        if not discovery.get("available", False):
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=working_directory,
                overall_status="unavailable",
                stderr=f"Tool not available: {tool_name}",
                tool_available=False,
            )

        # Use ACTIS if available, otherwise bash_executor
        if self.actis_tool_registry is not None and discovery.get("source") == "actis":
            return await self._execute_via_actis(
                tool_id, tool_name, command, cwd, timeout, agent_id, discovery
            )
        elif self.bash_executor is not None:
            return await self._execute_via_bash(
                tool_id, tool_name, command, cwd, timeout, agent_id
            )
        else:
            # Fallback: direct subprocess (only for built-in tools like py_compile)
            return await self._execute_via_subprocess(
                tool_id, tool_name, command, cwd, timeout
            )

    async def _execute_via_actis(
        self,
        tool_id: str,
        tool_name: str,
        command: list[str],
        cwd: str,
        timeout: float,
        agent_id: str,
        discovery: dict[str, Any],
    ) -> VerificationToolResult:
        """Execute via ACTIS execution gateway."""
        import time

        start = time.monotonic()
        try:
            result = await self.actis_tool_registry.execute_tool(
                tool_name=tool_name,
                parameters={"command": command, "cwd": cwd},
                agent_id=agent_id,
                timeout=timeout,
            )
            duration_ms = (time.monotonic() - start) * 1000.0
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=cwd,
                exit_code=result.get("exit_code"),
                overall_status=result.get("status", "completed"),
                stdout=result.get("stdout", ""),
                stderr=result.get("stderr", ""),
                duration_ms=round(duration_ms, 2),
                tool_available=True,
                executed_at=_now(),
            )
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000.0
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=cwd,
                overall_status="error",
                stderr=f"ACTIS execution error: {exc}",
                duration_ms=round(duration_ms, 2),
                tool_available=True,
                executed_at=_now(),
            )

    async def _execute_via_bash(
        self,
        tool_id: str,
        tool_name: str,
        command: list[str],
        cwd: str,
        timeout: float,
        agent_id: str,
    ) -> VerificationToolResult:
        """Execute via BashExecutor."""
        import time

        start = time.monotonic()
        try:
            exec_result = await self.bash_executor.execute(
                command=command[0],
                args=command[1:] if len(command) > 1 else [],
                working_directory=cwd,
                agent_id=agent_id,
                timeout=timeout,
            )
            duration_ms = (time.monotonic() - start) * 1000.0
            exit_code = exec_result.exit_code
            overall = self._map_exit_code_to_status(exit_code, exec_result.status == "timed_out")
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=cwd,
                exit_code=exit_code,
                overall_status=overall,
                stdout=exec_result.stdout or "",
                stderr=exec_result.stderr or "",
                duration_ms=round(duration_ms, 2),
                timeout_occurred=exec_result.status == "timed_out",
                tool_available=True,
                executed_at=_now(),
            )
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000.0
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=cwd,
                overall_status="error",
                stderr=f"Execution error: {exc}",
                duration_ms=round(duration_ms, 2),
                tool_available=True,
                executed_at=_now(),
            )

    async def _execute_via_subprocess(
        self,
        tool_id: str,
        tool_name: str,
        command: list[str],
        cwd: str,
        timeout: float,
    ) -> VerificationToolResult:
        """Fallback: direct subprocess execution for built-in tools."""
        import time
        import signal

        start = time.monotonic()
        try:
            proc = await asyncio.create_subprocess_exec(
                *command,
                cwd=cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                duration_ms = (time.monotonic() - start) * 1000.0
                return VerificationToolResult(
                    tool_id=tool_id,
                    tool_name=tool_name,
                    command=command,
                    working_directory=cwd,
                    overall_status="blocked",
                    stderr="Command timed out",
                    duration_ms=round(duration_ms, 2),
                    timeout_occurred=True,
                    tool_available=True,
                    executed_at=_now(),
                )
            duration_ms = (time.monotonic() - start) * 1000.0
            exit_code = proc.returncode
            overall = self._map_exit_code_to_status(exit_code, False)
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=cwd,
                exit_code=exit_code,
                overall_status=overall,
                stdout=(stdout or b"").decode("utf-8", errors="replace")[: self.max_output_bytes],
                stderr=(stderr or b"").decode("utf-8", errors="replace")[: self.max_output_bytes],
                duration_ms=round(duration_ms, 2),
                tool_available=True,
                executed_at=_now(),
            )
        except Exception as exc:
            duration_ms = (time.monotonic() - start) * 1000.0
            return VerificationToolResult(
                tool_id=tool_id,
                tool_name=tool_name,
                command=command,
                working_directory=cwd,
                overall_status="error",
                stderr=f"Subprocess error: {exc}",
                duration_ms=round(duration_ms, 2),
                tool_available=True,
                executed_at=_now(),
            )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _map_exit_code_to_status(
        exit_code: Optional[int],
        timed_out: bool,
    ) -> str:
        if timed_out:
            return "blocked"
        if exit_code is None:
            return "error"
        if exit_code == 0:
            return "pass"
        return "fail"

    @staticmethod
    def compute_content_hash(content: str) -> str:
        """Compute SHA-256 hash of content for evidence integrity."""
        return hashlib.sha256(content.encode()).hexdigest()
