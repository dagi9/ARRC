# Capability Compatibility (ACTIS)

**Project:** swarm_gateway (ARRC)
**Subsystem:** ACTIS — compatibility engine
**Status:** Implemented (NG2 Prompt 2)

## 1. Purpose

`CompatibilityEngine` evaluates whether a capability can be assigned to /
executed by an agent, producing explainable structured results.

## 2. Statuses

| Status | Meaning |
|---|---|
| COMPATIBLE | All checks pass; capability executable by agent |
| PARTIALLY_COMPATIBLE | Some non-blocking gaps |
| INCOMPATIBLE | Blocking gaps (missing tools/permissions/model) |
| BLOCKED | Blocking factor present (e.g., lifecycle not executable) |
| UNKNOWN | Capability not registered |

`UNKNOWN` is never silently treated as `COMPATIBLE`.

## 3. Evaluated Factors

- Capability lifecycle (must be available/degraded).
- Required tools present, registered, available.
- Required permissions allowed for the agent role (via PermissionService).
- Model compatibility (tool-calling, structured output) via model catalog.
- Capability dependencies executable.
- Resource headroom (via ResourceGovernor).

## 4. Model Compatibility

Model compatibility does not mean model strength alone. An agent may be
technically capable but lack permission or a required tool. Consults the
existing model catalog; no direct NVIDIA NIM calls; no paid fallback.

## 5. Output

`CompatibilityResult` includes status, score (0.0–1.0), factors, missing
tools, missing permissions, model gaps, missing resources, and notes.
