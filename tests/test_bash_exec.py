"""Tests for Bash execution subsystem (Milestone 5).

Tests real Linux Mint commands and verifies:
- Simple commands
- Commands with arguments
- Working-directory changes
- Environment propagation
- stdout/stderr capture
- Exit codes
- Timeouts
- Async execution
- Failure recovery
- Security restrictions
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.bash_exec.executor import BashExecutor


async def test_simple_command():
    """Simple command execution."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("echo", ["hello world"])
    assert result.status == "success"
    assert result.exit_code == 0
    assert "hello world" in result.stdout
    assert result.duration_ms > 0
    print("PASS: test_simple_command")


async def test_command_with_args():
    """Command with multiple arguments."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("printf", ["%s %s", "foo", "bar"])
    assert result.status == "success"
    assert result.exit_code == 0
    assert "foo bar" in result.stdout
    print("PASS: test_command_with_args")


async def test_working_directory():
    """Working directory is respected."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("pwd", [], cwd=str(Path(__file__).resolve().parent.parent))
    assert result.status == "success"
    assert result.exit_code == 0
    assert "swarm_gateway" in result.stdout.strip()
    print("PASS: test_working_directory")


async def test_environment_propagation():
    """Environment variables are propagated to child process."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("sh", ["-c", "echo $MY_TEST_VAR"], env={"MY_TEST_VAR": "hello-env"})
    assert result.status == "success"
    assert "hello-env" in result.stdout
    print("PASS: test_environment_propagation")


async def test_exit_code_non_zero():
    """Non-zero exit codes are captured."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("false", [])
    assert result.status == "failed"
    assert result.exit_code != 0
    print("PASS: test_exit_code_non_zero")


async def test_stderr_capture():
    """stderr is captured separately."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("sh", ["-c", "echo to-stderr >&2"])
    assert result.status == "success"
    assert "to-stderr" in result.stderr
    print("PASS: test_stderr_capture")


async def test_timeout():
    """Command timeout works."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("sleep", ["10"], timeout=1.0)
    assert result.status == "timed_out"
    assert result.exit_code == -1
    assert "timeout" in result.failure_details.lower() or "timeout" in result.stderr.lower()
    print("PASS: test_timeout")


async def test_async_execution():
    """Async execution returns immediately."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("sleep", ["0.1"], async_mode=True)
    assert result.status == "running"
    assert result.exit_code is None
    # Poll for completion
    await asyncio.sleep(0.5)
    polled = await ex.poll(result.execution_id)
    assert polled is not None
    assert polled.status == "success"
    print("PASS: test_async_execution")


async def test_command_not_found():
    """Non-existent command returns error."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("nonexistent-command-xyz", [])
    assert result.status == "error"
    assert result.exit_code == -1
    assert "not found" in result.stderr.lower()
    print("PASS: test_command_not_found")


async def test_dangerous_command_blocked():
    """Dangerous commands are blocked."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("rm", ["-rf", "/"])
    assert result.status == "error"
    assert result.exit_code == -1
    print("PASS: test_dangerous_command_blocked")


async def test_workspace_restriction():
    """Working directory outside workspace is blocked."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("pwd", [], cwd="/etc")
    assert result.status == "error"
    assert result.exit_code == -1
    print("PASS: test_workspace_restriction")


async def test_exit_code_capture():
    """Exit codes are correctly captured."""
    ex = BashExecutor("agent-1")
    result = await ex.execute("sh", ["-c", "exit 42"])
    assert result.status == "failed"
    assert result.exit_code == 42
    print("PASS: test_exit_code_capture")


async def main():
    print("Running Bash execution tests (Milestone 5)...")
    await test_simple_command()
    await test_command_with_args()
    await test_working_directory()
    await test_environment_propagation()
    await test_exit_code_non_zero()
    await test_stderr_capture()
    await test_timeout()
    await test_async_execution()
    await test_command_not_found()
    await test_dangerous_command_blocked()
    await test_workspace_restriction()
    await test_exit_code_capture()
    print("All Milestone 5 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
