# Workflow Pattern Library

**Project:** swarm_gateway (ARRC)
**Subsystem:** AWE — Adaptive Workflow Engine
**Status:** Implemented (NG3 Prompt 1)

## 1. Purpose

Workflow patterns are reusable, versioned templates that define how a class
of objectives should be executed. AWE instantiates patterns into concrete
WorkflowGraphs for specific objectives.

Patterns are **composable** — a complex objective may require combining
several patterns.

## 2. Built-in Patterns

| Pattern ID | Name | Description | Best For |
|---|---|---|---|
| bug-fix-v1 | Bug Fix | Investigate → analyze → implement → test → review → deliver | Defect correction |
| feature-impl-v1 | Feature Implementation | Plan → scaffold → implement → test → integrate → review → deliver | New features |
| greenfield-v1 | Greenfield Development | Assess → scaffold → implement → test → integrate → review → deliver | New applications |
| refactoring-v1 | Refactoring | Analyze → plan → implement → test → review → deliver | Code restructuring |
| testing-v1 | Testing | Analyze → write tests → run tests → review → deliver | Test creation |
| security-remediation-v1 | Security Remediation | Investigate → threat analyze → remediate → security test → review → deliver | Security fixes |
| documentation-v1 | Documentation | Analyze → write → review → deliver | Documentation work |

## 3. Pattern Structure

Each pattern defines:
- purpose — what the pattern achieves
- applicability_conditions — when to use it
- required_inputs / expected_outputs — input/output contracts
- dependencies — prerequisite capabilities
- verification_gates — quality gates
- risk_considerations — risks to watch
- resource_expectations — agent/parallelism estimates
- adaptation_rules — how to adapt when things change
- nodes — template workflow nodes
- node_dependencies — node dependency graph

## 4. Pattern Selection

`patterns_for_category(category)` returns patterns applicable to a work
category. The planner selects the best match based on available
capabilities and classification.

## 5. Extensibility

New patterns can be added by creating `WorkflowPattern` instances and
registering them. Patterns are versioned to support evolution.
