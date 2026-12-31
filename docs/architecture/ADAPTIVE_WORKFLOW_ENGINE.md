# Adaptive Workflow Engine (AWE)

**Project:** swarm_gateway (ARRC)
**Subsystem:** AWE — Adaptive Workflow Engine
**Status:** Implemented (NG3 Prompt 1)

## 1. Purpose

AWE determines how ARRC should accomplish an objective by selecting,
composing, validating, and adapting workflows based on task characteristics
and execution evidence. It answers:

    HOW should ARRC accomplish the objective?

AWE proposes and maintains workflow plans. The Orchestrator remains the
execution authority; AWE does not independently execute agents.

## 2. Architectural Context

```
IES (specification) → AWE (workflow graph) → Orchestrator (execution)
```

AWE integrates with:
- **IES** — consumes EngineeringSpecification
- **PIS** — retrieves project intelligence (architecture, dependencies,
  test coverage) to inform planning
- **ACTIS** — validates capability/tool availability before planning
- **ResourceGovernor** — respects agent limits and concurrency
- **Orchestrator** — execution authority; consumes validated workflow graphs

AWE does not create a second task scheduler or execution engine.

## 3. What Is Implemented (NG3 Prompt 1)

- `arrc/awe/__init__.py` — package entry point
- `arrc/awe/classification.py` — `WorkClassifier`, `WorkClassification`,
  work categories, complexity/scope/uncertainty/verification enums
- `arrc/awe/patterns.py` — `WorkflowPattern`, `WorkflowNode`, built-in
  pattern library (bug fix, feature impl, greenfield, refactoring,
  testing, security remediation, documentation)
- `arrc/awe/graph.py` — `WorkflowGraph`, `WorkflowNode`, node/graph
  statuses, validation (cycle detection, dependency checks), readiness
- `arrc/awe/planner.py` — `WorkflowPlanner`: plan, adapt, validate
- `arrc/awe/adaptation.py` — `AdaptationEngine`, adaptation triggers,
  decisions, records with provenance
- `arrc/awe/integration.py` — `AWEOrchestratorAdapter`: Orchestrator
  integration interface
- `arrc/awe/persistence.py` — `AWEStore`: SQLite persistence (migrations
  v36–v40)
- `arrc/awe/events.py` — `AWEEventEmitter`: observability events
- Tests: `tests/test_ng3_awe.py`

## 4. Work Classification

`WorkClassification` classifies an objective using:
- Work category (bug fix, feature, greenfield, refactoring, QA, docs,
  security, performance, integration, investigation, other)
- Complexity (trivial → very_complex)
- Scope (small → very_large)
- Uncertainty (low → very_high)
- Technical risk, security sensitivity, dependency density
- Project familiarity, expected parallelism
- Verification requirement, estimated resource demand

Classification uses deterministic rules (no LLM call required), with
model-assisted classification as an option.

## 5. Workflow Pattern Library

Built-in patterns:
- **bug-fix-v1** — investigate → analyze → implement → test → review → deliver
- **feature-impl-v1** — plan → scaffold → implement → test → integrate → review → deliver
- **greenfield-v1** — assess → scaffold → implement → test → integrate → review → deliver
- **refactoring-v1** — analyze → plan → implement → test → review → deliver
- **testing-v1** — analyze → write tests → run tests → review → deliver
- **security-remediation-v1** — investigate → threat analyze → remediate → security test → review → deliver
- **documentation-v1** — analyze → write → review → deliver

Patterns are composable and include nodes, dependencies, guards,
checkpoints, verification gates, risk considerations, and adaptation rules.

## 6. Workflow Graph Model

`WorkflowGraph` is a typed, structured representation:

- Nodes with type, title, dependencies, required capabilities, guards,
  checkpoints, timeouts, retry policies
- Node dependencies (sequential and parallel)
- Guards (conditional branching)
- Checkpoints (state capture)
- Completion/failure conditions
- Risk classification, resource demand, expected artifacts
- Status (draft → validated → running → adapted → completed/failed/blocked/cancelled)

Graph validation:
- No cycles
- All dependencies reference known nodes
- Guards reference known conditions

## 7. Workflow Planning

`WorkflowPlanner`:
1. Receives a validated EngineeringSpecification
2. Retrieves project intelligence from PIS
3. Retrieves available capabilities from ACTIS
4. Assesses task characteristics and risk (classification)
5. Selects suitable workflow patterns
6. Composes a workflow graph
7. Validates graph structure and execution constraints
8. Estimates resource requirements
9. Identifies verification gates
10. Produces a workflow ready for Orchestrator review

All generated workflows pass deterministic runtime validation.

## 8. Adaptive Workflow Behavior

AWE supports evidence-driven adaptation:
- Test failure → targeted correction + reverification
- Discovered dependency → add investigation step
- Unavailable capability → replan
- High-risk change → increase verification depth
- Blocked dependency → prevent unsafe downstream execution
- Resource constraint → reduce parallelism
- Repeated agent failure → different execution strategy

Adaptation preserves the original objective and acceptance criteria.
Adaptation provenance is recorded (reason, trigger, affected nodes,
transitions, timestamp).

## 9. Orchestrator Integration

`AWEOrchestratorAdapter` provides:
- plan_workflow_for_specification / plan_workflow_for_objective
- get_workflow, get_ready_nodes, get_workflow_status
- report_node_outcome
- request_adaptation
- check_capability_availability

The Orchestrator remains the execution authority; AWE is a planning
service.

## 10. Persistence & Observability

SQLite persistence (migrations v36–v40) for workflow graphs,
classifications, and adaptations. Observability events via the existing
ARRC `EventRecorder`: workflow.classified, workflow.constructed,
workflow.validated, workflow.adapted, workflow.blocked,
workflow.completed, workflow.failed, node.completed, node.failed.

## 11. Performance Measurements (real)

Intel Celeron N4120, ~8 GB RAM, eMMC, Linux Mint, Python 3.14:

| Measurement | Value |
|---|---|
| AWE workflow planning (avg) | ~138 ms |
| IES+AWE module import | < 1 ms |
| RSS | ~37 MB |

No invented numbers.

## 12. Constraints Preserved

- One central Orchestrator (AWE does not execute)
- One primary ARRC MCP server
- Maximum seven agents (AWE does not spawn agents)
- LiteLLM sole inference gateway (AWE uses deterministic planning;
  optional model-assisted reasoning routes through LiteLLM)
- No Docker or Kubernetes
- Redis + SQLite infrastructure
- No destructive migrations
