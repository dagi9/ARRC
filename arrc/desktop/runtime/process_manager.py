"""Process manager for the ARRC Desktop Runtime Supervisor.

Handles spawning, monitoring, and stopping OS processes for infrastructure
services. All operations are synchronous and designed to be called from
a background thread — never from the Qt GUI thread.

The process manager tracks processes it spawns so they can be stopped
later. It does not touch processes it did not start.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ManagedProcess:
    """Information about a process managed by ProcessManager.

    Attributes:
        name: Human-readable process name
        proc: The subprocess.Popen object, if running
        pid: Process ID
        cmd: Command used to start the process
        cwd: Working directory
        env: Environment variables
        started_at: Timestamp when the process was started
        stopped_at: Timestamp when the process was stopped
        return_code: Process return code, if it has exited
        owned: Whether ProcessManager owns this process
    """

    name: str
    proc: subprocess.Popen | None = None
    pid: int | None = None
    cmd: str = ""
    cwd: str | None = None
    env: dict[str, str] | None = None
    started_at: str = ""
    stopped_at: str = ""
    return_code: int | None = None
    owned: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def is_running(self) -> bool:
        """Return True if the process is still running."""
        if self.proc is None:
            return False
        return self.proc.poll() is None

    def to_dict(self) -> dict[str, Any]:
        """Return a plain dictionary representation."""
        return {
            "name": self.name,
            "pid": self.pid,
            "cmd": self.cmd,
            "cwd": self.cwd,
            "started_at": self.started_at,
            "stopped_at": self.stopped_at,
            "return_code": self.return_code,
            "owned": self.owned,
            "is_running": self.is_running(),
            "metadata": self.metadata,
        }


def _now_iso() -> str:
    """Return the current UTC time as an ISO 8601 string."""
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


class ProcessManager:
    """Manages OS processes for infrastructure services.

    Provides methods to start, stop, and check processes. All methods
    are thread-safe and designed to be called from a background thread.

    The ProcessManager only tracks processes it explicitly spawns.
    It does not attempt to manage processes started externally.
    """

    def __init__(self) -> None:
        self._processes: dict[str, ManagedProcess] = {}
        self._lock = threading.Lock()

    def start(
        self,
        name: str,
        cmd: list[str],
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        stdout_path: str | None = None,
        stderr_path: str | None = None,
        owned: bool = True,
    ) -> ManagedProcess:
        """Start a new process and register it for management.

        Args:
            name: Human-readable process name
            cmd: Command and arguments as a list of strings
            cwd: Working directory
            env: Environment variables (merged with current environment)
            stdout_path: Optional file path for stdout redirection
            stderr_path: Optional file path for stderr redirection
            owned: Whether ProcessManager owns this process (can stop it)

        Returns:
            ManagedProcess object

        Raises:
            RuntimeError: If a process with the same name already exists
        """
        with self._lock:
            if name in self._processes:
                existing = self._processes[name]
                if existing.is_running():
                    raise RuntimeError(
                        f"Process '{name}' is already running (PID {existing.pid})"
                    )
                # Remove dead process entry
                del self._processes[name]

            # Build environment
            full_env = dict(os.environ)
            if env:
                full_env.update(env)

            # Open log files if specified
            stdout_file = None
            stderr_file = None
            if stdout_path:
                stdout_file = open(stdout_path, "ab")
            if stderr_path:
                stderr_file = open(stderr_path, "ab")

            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=cwd,
                    env=full_env,
                    stdout=stdout_file,
                    stderr=stderr_file,
                    start_new_session=True,
                )
            except Exception:
                if stdout_file:
                    stdout_file.close()
                if stderr_file:
                    stderr_file.close()
                raise

            mp = ManagedProcess(
                name=name,
                proc=proc,
                pid=proc.pid,
                cmd=" ".join(cmd),
                cwd=cwd,
                env=full_env,
                started_at=_now_iso(),
                owned=owned,
            )
            self._processes[name] = mp
            return mp

    def stop(self, name: str, timeout: float = 10.0) -> bool:
        """Stop a managed process by name.

        Sends SIGTERM, waits for the process to exit, then falls back
        to SIGKILL if it doesn't respond within the timeout.

        Args:
            name: Process name
            timeout: Timeout in seconds for graceful shutdown

        Returns:
            True if the process was stopped, False if it wasn't found
            or wasn't owned by ProcessManager
        """
        with self._lock:
            mp = self._processes.get(name)
            if mp is None:
                return False
            if not mp.owned:
                return False
            if not mp.is_running():
                mp.stopped_at = _now_iso()
                mp.return_code = mp.proc.returncode if mp.proc else None
                return True

        # Stop outside the lock to avoid blocking during wait
        proc = mp.proc
        if proc is None:
            with self._lock:
                mp.stopped_at = _now_iso()
                mp.return_code = mp.proc.returncode if mp.proc else None
            return True

        try:
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                proc.send_signal(signal.SIGKILL)
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                pass  # Process may be a zombie; we've done our best
            except OSError:
                pass
        except OSError:
            pass

        with self._lock:
            mp.stopped_at = _now_iso()
            mp.return_code = proc.returncode
        return True

    def stop_all(self, timeout: float = 10.0) -> dict[str, bool]:
        """Stop all owned managed processes.

        Args:
            timeout: Timeout in seconds per process

        Returns:
            Dictionary mapping process name to stop result
        """
        results: dict[str, bool] = {}
        with self._lock:
            names = list(self._processes.keys())

        for name in names:
            results[name] = self.stop(name, timeout=timeout)
        return results

    def is_running(self, name: str) -> bool:
        """Return True if a managed process with the given name is running."""
        with self._lock:
            mp = self._processes.get(name)
            if mp is None:
                return False
            return mp.is_running()

    def get_process(self, name: str) -> ManagedProcess | None:
        """Return the ManagedProcess for the given name, or None."""
        with self._lock:
            return self._processes.get(name)

    def list_processes(self) -> list[ManagedProcess]:
        """Return a list of all managed processes."""
        with self._lock:
            return list(self._processes.values())

    def remove(self, name: str) -> bool:
        """Remove a process from tracking (does not stop it).

        Args:
            name: Process name

        Returns:
            True if the process was removed, False if not found
        """
        with self._lock:
            if name in self._processes:
                del self._processes[name]
                return True
            return False

    def cleanup_dead(self) -> list[str]:
        """Remove dead processes from tracking and return their names."""
        dead: list[str] = []
        with self._lock:
            for name, mp in list(self._processes.items()):
                if not mp.is_running() and mp.stopped_at == "":
                    mp.stopped_at = _now_iso()
                    mp.return_code = mp.proc.returncode if mp.proc else None
                    dead.append(name)
                    del self._processes[name]
        return dead
