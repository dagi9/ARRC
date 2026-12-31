# CEFS Verification Execution

**Project:** swarm_gateway (ARRC)
**Module:** `arrc/cefs/verification_execution.py`

## Purpose

`VerificationExecutor` executes quality gates through `VerificationTool`
adapters. Tools run via the ACTIS execution gateway with workspace-contained
execution.

## VerificationTool

Tool adapters map quality gates to executable commands:

| Tool | Command | Gate |
|------|---------|------|
| python_compile | `python -m py_compile` | syntax_validation |
| pytest | `pytest` | test_execution |
| flake8 | `flake8` | code_review |
| bandit | `bandit` | security_scan |
| mypy | `mypy` | type_checking |
| eslint | `eslint` | security_scan (JS/TS) |

Each tool has: `tool_name`, `command`, `available` flag, `version`.

## VerificationExecutor

Methods:
- `execute_tool(tool_name, args, workspace_path)` → `VerificationExecutionResult`
- `execute_gate(gate, artifact_path)` → `VerificationExecutionResult`
- `discover_tools()` → list of available tools

## VerificationExecutionResult

Fields:
- `tool_name` — tool that was executed
- `tool_available` — whether the tool exists
- `overall_status` — pass/fail/blocked/error
- `execution_duration_ms` — execution time
- `stdout`, `stderr` — command output
- `exit_code` — process exit code
- `error` — error message if execution failed

## Integration

Tool execution goes through ACTIS `execution_gateway.py`. Results feed into
`CEFStore` table `cefs_tool_results`. Evidence is created from results via
`evidence.py`.
