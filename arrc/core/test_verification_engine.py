"""TestVerificationEngine for ARRC M9.5.4.

When a task modifies code, QA inspects actual changes and executes relevant
tests where safe and supported.

Security:
- Never executes arbitrary agent-provided shell commands.
- Uses allowlisted test runners with validated arguments.
- Respects workspace boundaries and execution permissions.
- Applies execution timeouts.
- Bounds output size.
- Does not expose environment variables or credentials.
- Does not execute tests outside the authorized workspace.
- Does not silently interpret missing test infrastructure as a pass.

Supports Python/pytest first; design is extensible.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import asyncio
from dataclasses import dataclass, field
from typing import Any


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class TestRunner(str):
    PYTEST = "pytest"
    UNITTEST = "unittest"


class TestResultStatus(str):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    UNAVAILABLE = "unavailable"
    ERROR = "error"


@dataclass
class TestCaseResult:
    """Result of a single test case."""

    node_id: str
    file: str
    status: str
    duration_ms: float | None = None
    message: str | None = None
    traceback: str | None = None


@dataclass
class TestExecutionResult:
    """Result of executing a test suite."""

    runner: str
    command: list[str]
    working_directory: str
    exit_code: int | None
    overall_status: str  # pass / fail / blocked / not_verifiable / unavailable
    tests_discovered: int
    tests_executed: int
    passed: int
    failed: int
    skipped: int
    errors: int
    duration_ms: float
    stdout: str
    stderr: str
    test_cases: list[TestCaseResult] = field(default_factory=list)
    runner_available: bool = False
    timeout_occurred: bool = False
    executed_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "runner": self.runner,
            "command": self.command,
            "working_directory": self.working_directory,
            "exit_code": self.exit_code,
            "overall_status": self.overall_status,
            "tests_discovered": self.tests_discovered,
            "tests_executed": self.tests_executed,
            "passed": self.passed,
            "failed": self.failed,
            "skipped": self.skipped,
            "errors": self.errors,
            "duration_ms": self.duration_ms,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "test_cases": [tc.__dict__ for tc in self.test_cases],
            "runner_available": self.runner_available,
            "timeout_occurred": self.timeout_occurred,
            "executed_at": self.executed_at,
        }


class TestVerificationEngine:
    """Executes relevant tests through the existing authorized BashExecutor.

    Discovers changed files via Git metadata, identifies relevant test files,
    runs them, and records pass/fail/skip/unavailable with bounded output.
    """

    # Allowlisted test runners and their base commands.
    ALLOWED_RUNNERS: dict[str, list[str]] = {
        TestRunner.PYTEST: ["pytest"],
        TestRunner.UNITTEST: ["python", "-m", "unittest"],
    }

    # Test file discovery patterns.
    TEST_FILE_PATTERNS = [
        re.compile(r"test_.*\.py$"),
        re.compile(r".*_test\.py$"),
        re.compile(r"tests/.*\.py$"),
    ]

    # Max output bytes for stdout/stderr.
    MAX_OUTPUT_BYTES = 1_048_576

    # Default timeout seconds.
    DEFAULT_TIMEOUT_SECONDS = 120

    def __init__(
        self,
        bash_executor,
        workspace_root: str,
        agent_id: str = "arrc-qa",
        timeout_seconds: float | None = None,
    ) -> None:
        self.bash_executor = bash_executor
        self.workspace_root = os.path.realpath(workspace_root)
        self.agent_id = agent_id
        self.timeout_seconds = timeout_seconds or self.DEFAULT_TIMEOUT_SECONDS

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def run_tests(
        self,
        *,
        changed_files: list[str] | None = None,
        test_paths: list[str] | None = None,
        runner: str = TestRunner.PYTEST,
        additional_args: list[str] | None = None,
        cwd: str | None = None,
    ) -> TestExecutionResult:
        """Run relevant tests and return a structured result.

        changed_files: files modified by the task (from Git metadata).
        test_paths: explicit test paths to run (overrides discovery).
        runner: test runner name (allowlisted).
        additional_args: validated extra arguments for the runner.
        cwd: working directory (must be inside workspace).
        """
        cwd = cwd or self.workspace_root
        cwd = os.path.realpath(cwd)

        # Validate runner is allowlisted.
        if runner not in self.ALLOWED_RUNNERS:
            return TestExecutionResult(
                runner=runner,
                command=[],
                working_directory=cwd,
                exit_code=None,
                overall_status="blocked",
                tests_discovered=0,
                tests_executed=0,
                passed=0,
                failed=0,
                skipped=0,
                errors=0,
                duration_ms=0.0,
                stdout="",
                stderr=f"Test runner not allowlisted: {runner}",
                runner_available=False,
            )

        # Validate cwd is inside workspace.
        if not self._is_inside_workspace(cwd):
            return TestExecutionResult(
                runner=runner,
                command=[],
                working_directory=cwd,
                exit_code=None,
                overall_status="blocked",
                tests_discovered=0,
                tests_executed=0,
                passed=0,
                failed=0,
                skipped=0,
                errors=0,
                duration_ms=0.0,
                stdout="",
                stderr="Working directory outside authorized workspace",
                runner_available=False,
            )

        # Determine which test paths to run.
        paths_to_run = list(test_paths or [])
        if not paths_to_run and changed_files:
            paths_to_run = self._discover_relevant_tests(changed_files, cwd)

        # Build the command (allowlisted runner + validated args).
        base_cmd = list(self.ALLOWED_RUNNERS[runner])
        args = self._validate_args(additional_args or [])
        command = base_cmd + args + paths_to_run

        # Check runner availability early (cheap importlib check).
        runner_available = await self._is_runner_available(base_cmd, cwd)

        # Nothing to test -> not verifiable (do not silently pass).
        if not paths_to_run:
            return TestExecutionResult(
                runner=runner,
                command=command,
                working_directory=cwd,
                exit_code=None,
                overall_status="not_verifiable",
                tests_discovered=0,
                tests_executed=0,
                passed=0,
                failed=0,
                skipped=0,
                errors=0,
                duration_ms=0.0,
                stdout="",
                stderr="No test files discovered or provided",
                runner_available=runner_available,
            )

        if not runner_available:
            return TestExecutionResult(
                runner=runner,
                command=command,
                working_directory=cwd,
                exit_code=None,
                overall_status="unavailable",
                tests_discovered=0,
                tests_executed=0,
                passed=0,
                failed=0,
                skipped=0,
                errors=0,
                duration_ms=0.0,
                stdout="",
                stderr=f"Test runner not available: {' '.join(base_cmd)}",
                runner_available=False,
            )

        # Execute via BashExecutor.
        import time

        start = time.monotonic()
        try:
            exec_result = await self.bash_executor.execute(
                command=command[0],
                args=command[1:],
                working_directory=cwd,
                agent_id=self.agent_id,
                timeout=self.timeout_seconds,
            )
        except Exception as exc:  # pragma: no cover - defensive
            duration_ms = (time.monotonic() - start) * 1000.0
            return TestExecutionResult(
                runner=runner,
                command=command,
                working_directory=cwd,
                exit_code=None,
                overall_status="error",
                tests_discovered=0,
                tests_executed=0,
                passed=0,
                failed=0,
                skipped=0,
                errors=1,
                duration_ms=duration_ms,
                stdout="",
                stderr=f"Test execution error: {exc}",
                runner_available=True,
                timeout_occurred=False,
            )
        duration_ms = (time.monotonic() - start) * 1000.0

        stdout = self._bound(exec_result.stdout or "")
        stderr = self._bound(exec_result.stderr or "")
        exit_code = exec_result.exit_code
        timeout_occurred = exec_result.status == "timed_out"

        # Parse results.
        parsed = self._parse_test_output(
            runner, stdout, stderr, exit_code, paths_to_run
        )

        overall = self._overall_status(
            exit_code, timeout_occurred, parsed["failed"], parsed["errors"]
        )

        return TestExecutionResult(
            runner=runner,
            command=command,
            working_directory=cwd,
            exit_code=exit_code,
            overall_status=overall,
            tests_discovered=parsed["discovered"],
            tests_executed=parsed["executed"],
            passed=parsed["passed"],
            failed=parsed["failed"],
            skipped=parsed["skipped"],
            errors=parsed["errors"],
            duration_ms=round(duration_ms, 2),
            stdout=stdout,
            stderr=stderr,
            test_cases=parsed["test_cases"],
            runner_available=True,
            timeout_occurred=timeout_occurred,
        )

    # ------------------------------------------------------------------
    # Git metadata: changed files
    # ------------------------------------------------------------------

    def get_changed_files(self, cwd: str | None = None) -> list[str]:
        """Identify changed files using Git metadata where available.

        Returns a list of modified/added file paths relative to cwd.
        Never fails hard; returns empty list if Git is unavailable.
        """
        cwd = cwd or self.workspace_root
        try:
            proc = subprocess.run(
                ["git", "-C", cwd, "diff", "--name-only", "HEAD"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if proc.returncode != 0:
                # Try unstaged changes.
                proc = subprocess.run(
                    ["git", "-C", cwd, "diff", "--name-only"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
            if proc.returncode != 0:
                return []
            files = [line for line in proc.stdout.splitlines() if line.strip()]
            return files
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
            return []

    # ------------------------------------------------------------------
    # Test discovery
    # ------------------------------------------------------------------

    def _discover_relevant_tests(
        self, changed_files: list[str], cwd: str
    ) -> list[str]:
        """Map changed source files to relevant test files."""
        relevant: set[str] = set()
        for changed in changed_files:
            base = os.path.basename(changed)
            name_no_ext = os.path.splitext(base)[0]
            # Direct test file candidates.
            candidates = [
                f"test_{base}",
                f"{name_no_ext}_test.py",
                f"test_{name_no_ext}.py",
            ]
            changed_dir = os.path.dirname(changed)
            for cand in candidates:
                for loc in (
                    os.path.join(changed_dir, cand),
                    os.path.join("tests", cand),
                    os.path.join(changed_dir, "tests", cand),
                ):
                    full = os.path.join(cwd, loc)
                    if os.path.isfile(full):
                        relevant.add(loc)
        return sorted(relevant)

    # ------------------------------------------------------------------
    # Security helpers
    # ------------------------------------------------------------------

    def _is_inside_workspace(self, path: str) -> bool:
        return (
            path == self.workspace_root
            or path.startswith(self.workspace_root + os.sep)
        )

    def _validate_args(self, args: list[str]) -> list[str]:
        """Validate additional args: reject dangerous shell metacharacters
        and unbounded options. Only short, safe flags allowed."""
        safe = []
        for arg in args:
            if not isinstance(arg, str):
                continue
            # Reject shell metacharacters and redirection.
            if any(ch in arg for ch in ";|&`$<>(){}[]\\"):
                continue
            # Reject absolute paths outside workspace and env var references.
            if arg.startswith("$") or arg.startswith("/"):
                continue
            safe.append(arg)
        return safe[:20]  # bound argument count

    def _bound(self, text: str) -> str:
        """Bound output size and redact secrets."""
        if len(text) > self.MAX_OUTPUT_BYTES:
            text = text[: self.MAX_OUTPUT_BYTES] + "\n[... output truncated ...]"
        return _redact_secrets(text)

    async def _is_runner_available(self, base_cmd: list[str], cwd: str) -> bool:
        """Check whether the test runner is importable/available.

        Uses importlib (no subprocess) so it works whether the runner is a
        standalone binary or a Python module (e.g. ``pytest``).
        """
        import importlib.util

        module_name = base_cmd[0]
        if module_name == "pytest":
            return importlib.util.find_spec("pytest") is not None
        if module_name == "python":
            # e.g. ["python", "-m", "unittest"]
            return (
                len(base_cmd) > 1
                and base_cmd[1] == "-m"
                and importlib.util.find_spec(base_cmd[2]) is not None
                if len(base_cmd) > 2
                else importlib.util.find_spec("unittest") is not None
            )
        import shutil

        return shutil.which(module_name) is not None

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def _parse_test_output(
        self,
        runner: str,
        stdout: str,
        stderr: str,
        exit_code: int | None,
        paths: list[str],
    ) -> dict[str, Any]:
        """Parse pytest/unittest output into structured results.

        Distinguishes tests discovered from tests actually executed.
        """
        discovered = len(paths)
        executed = 0
        passed = failed = skipped = errors = 0
        test_cases: list[TestCaseResult] = []

        # Try to parse pytest summary line: "N passed, M failed, ..." in N seconds
        summary_re = re.search(
            r"(\d+) passed(?:, (\d+) failed)?(?:, (\d+) skipped)?(?:, (\d+) error)?",
            stdout,
        )
        if summary_re:
            passed = int(summary_re.group(1))
            failed = int(summary_re.group(2) or 0)
            skipped = int(summary_re.group(3) or 0)
            errors = int(summary_re.group(4) or 0)
            executed = passed + failed + skipped + errors

        # Fallback: count PASS/FAIL lines from unittest verbose output.
        if executed == 0:
            for line in stdout.splitlines():
                if "OK" in line and "FAIL" not in line:
                    pass
            # Count test method results.
            passed += len(re.findall(r"\.\s*$", stdout, re.MULTILINE))
            failed += len(re.findall(r"F\s*$", stdout, re.MULTILINE))
            skipped += len(re.findall(r"s\s*$", stdout, re.MULTILINE))
            errors += len(re.findall(r"E\s*$", stdout, re.MULTILINE))
            executed = passed + failed + skipped + errors

        if exit_code == 0 and executed == 0 and not stdout.strip():
            # No tests collected.
            discovered = 0
            overall_note = "no tests collected"
        else:
            overall_note = ""

        return {
            "discovered": discovered,
            "executed": executed,
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
            "errors": errors,
            "test_cases": test_cases,
            "note": overall_note,
        }

    def _overall_status(
        self,
        exit_code: int | None,
        timeout_occurred: bool,
        failed: int,
        errors: int,
    ) -> str:
        if timeout_occurred:
            return "blocked"
        if exit_code is None:
            return "error"
        if failed > 0 or errors > 0:
            return "fail"
        if exit_code == 0:
            return "pass"
        return "fail"


def _redact_secrets(value: str) -> str:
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
