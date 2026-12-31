# CEFS Quality Gates

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/cefs/quality_gates.py`

## Purpose

`QualityGate` defines a deterministic quality check that runs against an
artifact. `QualityGateManager` registers gates, selects applicable gates for a
plan's scope/profile, and evaluates results.

## BUILTIN_QUALITY_GATES

| Gate ID | Category | Mandatory | Scope |
|---------|----------|-----------|-------|
| qgate-1 | static | Yes | INDIVIDUAL_TASK |
| qgate-2 | static | Yes | INDIVIDUAL_TASK |
| qgate-3 | dynamic | Yes | INDIVIDUAL_TASK |
| qgate-4 | static | No | INDIVIDUAL_TASK |
| qgate-5 | static | No | CHANGE_SET |
| qgate-6 | static | No | CHANGE_SET |
| qgate-7 | static | No | INTEGRATION |
| qgate-8 | dynamic | No | RELEASE |
| qgate-9 | static | No | INTEGRATION |

Gate details:
- `syntax_validation` — Python syntax check via `python_compile`
- `type_checking` — Type checking via `mypy`
- `test_execution` — Test execution via `pytest`
- `code_review` — Peer code review (static)
- `security_scan` — Security scanning via `bandit`/`eslint`
- `artifact_integrity` — SHA-256 integrity verification
- `dependency_license_check` — Dependency license compliance
- `performance_regression` — Performance regression detection
- `documentation_completeness` — Documentation coverage check

## QualityGate Fields

- `gate_id` (`QualityGateID`, `qgate-*`) — unique identifier
- `name` — human-readable name
- `category` — `static` or `dynamic`
- `applicable_scopes` — list of `VerificationScope` values
- `mandatory` — whether failure blocks verification
- `weight` — importance weight (0.0–1.0)
- `timeout_ms` — execution timeout
- `retry_policy` — retry configuration

## QualityGateManager

Methods:
- `register_gate(gate)` → None
- `get_gate(gate_id)` → `QualityGate | None`
- `select_gates_for_scope(scope, profile)` → list of gates
- `evaluate_gate(gate_id, result)` → gate result status

## Integration

Gate results are stored in `cefs_quality_gate_results`. Tool execution
delegates to `VerificationExecutor`.
