"""Performance baseline methodology for the NG1 architecture.

ARRC operates on constrained hardware (Intel Celeron N4120, ~8 GB RAM,
eMMC storage, Linux Mint, Python 3.14, Redis, LiteLLM). The architecture
must be designed for this environment.

This module establishes a reusable benchmark approach for later milestones.
It defines:
- The target environment and the dimensions to measure.
- A BenchmarkRunner that records real measurements (no invented numbers).
- Honest reporting when a measurement is unavailable.

Measurements are only collected here for components safe to benchmark
without external services (LiteLLM/NIM may be unavailable). All results
are labeled as real or unavailable; nothing is fabricated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------------------
# Target environment
# ---------------------------------------------------------------------------


@dataclass
class TargetEnvironment:
    """The constrained hardware ARRC targets."""

    cpu: str = "Intel Celeron N4120"
    ram_gb: float = 8.0
    storage: str = "eMMC"
    os: str = "Linux Mint"
    python_version: str = "3.14.4"
    redis: str = "Redis 8"
    inference_gateway: str = "LiteLLM -> NVIDIA NIM"


# ---------------------------------------------------------------------------
# Measurement definitions
# ---------------------------------------------------------------------------

MEASUREMENT_DIMENSIONS: list[str] = [
    "idle_ram_mb",
    "peak_ram_mb",
    "cpu_percent",
    "startup_time_seconds",
    "agent_instantiation_time_seconds",
    "concurrent_agent_overhead_mb",
    "average_context_tokens",
    "inference_request_count",
    "sqlite_write_overhead_ms",
    "redis_memory_mb",
    "repository_indexing_time_seconds",
    "event_storage_growth_bytes_per_event",
]


@dataclass
class Measurement:
    """A single performance measurement."""

    dimension: str
    value: Optional[float]
    unit: str
    source: str  # e.g. "m10.3_baseline", "ng1_benchmark_run"
    available: bool
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "value": self.value,
            "unit": self.unit,
            "source": self.source,
            "available": self.available,
            "notes": self.notes,
        }


# ---------------------------------------------------------------------------
# Benchmark runner
# ---------------------------------------------------------------------------


@dataclass
class BenchmarkResult:
    """Results of a benchmark run."""

    environment: TargetEnvironment
    measurements: list[Measurement] = field(default_factory=list)
    recorded_at: str = field(default_factory=_now)

    def add_measurement(self, measurement: Measurement) -> None:
        self.measurements.append(measurement)

    def get(self, dimension: str) -> Optional[Measurement]:
        for m in self.measurements:
            if m.dimension == dimension:
                return m
        return None

    def summary(self) -> dict[str, Any]:
        return {
            "environment": {
                "cpu": self.environment.cpu,
                "ram_gb": self.environment.ram_gb,
                "storage": self.environment.storage,
                "os": self.environment.os,
                "python_version": self.environment.python_version,
            },
            "recorded_at": self.recorded_at,
            "measurements": [m.to_dict() for m in self.measurements],
            "available_count": sum(1 for m in self.measurements if m.available),
            "unavailable_count": sum(
                1 for m in self.measurements if not m.available
            ),
        }


class BenchmarkRunner:
    """Runs performance benchmarks and records real measurements.

    Uses :mod:`time` and :mod:`resource` (standard library) so no external
    dependency is required. Measurements that cannot be safely collected
    (e.g. without a running LiteLLM/NIM) are recorded as unavailable with
    an explanatory note — never fabricated.
    """

    def __init__(self, environment: Optional[TargetEnvironment] = None) -> None:
        self.environment = environment or TargetEnvironment()
        self.result = BenchmarkResult(environment=self.environment)

    def measure(self, dimension: str, value: float, unit: str, source: str,
                notes: str = "") -> None:
        self.result.add_measurement(
            Measurement(
                dimension=dimension,
                value=value,
                unit=unit,
                source=source,
                available=True,
                notes=notes,
            )
        )

    def mark_unavailable(self, dimension: str, unit: str, source: str,
                         reason: str) -> None:
        self.result.add_measurement(
            Measurement(
                dimension=dimension,
                value=None,
                unit=unit,
                source=source,
                available=False,
                notes=reason,
            )
        )

    def run(self) -> BenchmarkResult:
        """Return the accumulated benchmark result."""
        return self.result
