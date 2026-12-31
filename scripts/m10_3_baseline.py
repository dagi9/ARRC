"""ARRC M10.3 performance baseline measurement.

Measures real application behavior (no invented numbers):
- Import / startup time
- Orchestrator initialization time
- SQLite connection + migration time
- Agent registry spawn time
- Task creation time
- Memory usage (tracemalloc + RSS)

Results are printed to stdout and appended to the M10.3 report.
"""

from __future__ import annotations

import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import resource

try:
    import psutil  # type: ignore

    _HAS_PSUTIL = True
except Exception:  # pragma: no cover
    _HAS_PSUTIL = False


def rss_mb() -> float:
    if _HAS_PSUTIL:
        return psutil.Process().memory_info().rss / (1024 * 1024)
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def cpu_seconds() -> float:
    ru = resource.getrusage(resource.RUSAGE_SELF)
    return ru.ru_utime + ru.ru_stime


def main() -> None:
    from arrc.core.config import ARRCConfig, load_config
    from arrc.core.agent_registry import AgentRegistry, AgentRole
    from arrc.persistence.database import Database
    import tempfile

    results: list[str] = []
    cpu_start = cpu_seconds()

    def note(label: str, start: float) -> None:
        elapsed = (time.monotonic() - start) * 1000.0
        results.append(f"{label}: {elapsed:.2f} ms")

    # 1. Import/startup time (already imported above; measure config load)
    t0 = time.monotonic()
    cfg = load_config()
    note("Config load (ARRCConfig)", t0)

    # 2. SQLite connect + migrate (isolated temp DB)
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    t0 = time.monotonic()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    note("SQLite connect + migrate", t0)

    # 3. Agent registry creation + spawn
    t0 = time.monotonic()
    reg = AgentRegistry(max_agents=7)
    note("AgentRegistry creation", t0)
    t0 = time.monotonic()
    import asyncio

    async def _spawn():
        return await reg.spawn(
            agent_id="agent-bench-001",
            role=AgentRole.BACKEND_BUILDER,
            model="nim/nemotron-3.5-super-vl-120b-a12b",
        )

    asyncio.run(_spawn())
    note("Agent spawn (1 agent)", t0)

    # 4. Orchestrator initialization (no config -> defaults)
    from arrc.core.orchestrator import Orchestrator

    t0 = time.monotonic()
    orch = Orchestrator(config=None, db=db)
    note("Orchestrator init (no config)", t0)

    # 5. Task creation
    t0 = time.monotonic()
    import asyncio as _a

    async def _create_task():
        return await orch.create_task(
            title="Baseline task",
            description="Measure task creation latency",
            priority=50,
        )

    task = _a.run(_create_task())
    note("Task creation", t0)

    # 6. Memory snapshot
    current, peak = tracemalloc.get_traced_memory() if tracemalloc.is_tracing() else (0, 0)
    results.append(f"Memory RSS: {rss_mb():.2f} MB")
    results.append(f"Tracemalloc current: {current / 1024:.2f} KB, peak: {peak / 1024:.2f} KB")
    results.append(f"CPU time (process): {cpu_seconds() - cpu_start:.3f} s")

    db.close()
    try:
        os.unlink(tmp.name)
    except OSError:
        pass

    print("=== ARRC M10.3 Performance Baseline ===")
    for r in results:
        print(r)
    print("=======================================")


if __name__ == "__main__":
    tracemalloc.start()
    main()
