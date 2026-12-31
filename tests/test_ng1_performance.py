"""Tests for arrc.engineering.performance — baseline methodology."""

from arrc.engineering.performance import (
    TargetEnvironment,
    Measurement,
    BenchmarkResult,
    BenchmarkRunner,
    MEASUREMENT_DIMENSIONS,
)


def test_benchmark_runner_records_measurement():
    runner = BenchmarkRunner()
    runner.measure("idle_ram_mb", 47.5, "MB", "m10.3_baseline", "real")
    result = runner.run()
    m = result.get("idle_ram_mb")
    assert m is not None
    assert m.available is True
    assert m.value == 47.5


def test_benchmark_runner_marks_unavailable():
    runner = BenchmarkRunner()
    runner.mark_unavailable(
        "inference_request_count",
        "count",
        "ng1_benchmark_run",
        "LiteLLM unavailable in this environment",
    )
    result = runner.run()
    m = result.get("inference_request_count")
    assert m is not None
    assert m.available is False
    assert m.value is None
    assert "LiteLLM" in m.notes


def test_summary_counts_available_unavailable():
    runner = BenchmarkRunner()
    runner.measure("idle_ram_mb", 47.5, "MB", "s", "n")
    runner.mark_unavailable("peak_ram_mb", "MB", "s", "reason")
    summary = runner.run().summary()
    assert summary["available_count"] == 1
    assert summary["unavailable_count"] == 1


def test_measurement_dimensions_non_empty():
    assert len(MEASUREMENT_DIMENSIONS) > 0
    assert "idle_ram_mb" in MEASUREMENT_DIMENSIONS
