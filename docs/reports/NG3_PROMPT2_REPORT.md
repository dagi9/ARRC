# NG3 Prompt 2 — Agent Configuration System (ACS) Completion Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current released version:** 2.2.0
**Target release:** 2.3.0
**Milestone:** NG3 — Project Intelligence & Agent Capabilities
**Prompt:** 2 of 2
**Subsystems:** Agent Configuration System (ACS)
**Report date:** 2026-12-30

## Final Verdict

**COMPLETE**

NG3 Prompt 2 implements the Agent Configuration System (ACS) as real,
tested code integrated with NG1, NG2, and NG3 Prompt 1 (IES + AWE).

ACS transforms agent configuration from design into working code: a typed,
versioned configuration model; template and role profile registries; an
autonomous agent generation pipeline; model selection and compatibility
against the LiteLLM catalog; capability/tool assignment via ACTIS; context
configuration via PIS; collaboration configuration; autonomy and execution
policy configuration; resource allocation via ResourceGovernor; configuration
validation; immutable execution snapshots; agent lifecycle management;
agent evaluation and profile improvement; persistence via SQLite migrations
(v41+); observability events; and MCP integration.

27/27 ACS tests pass; 200/200 NG tests pass; no regressions in NG1+NG2 test
suites.

No commits or pushes were made (per charter).

---

## A. Repository Baseline & Prerequisite Assessment

**Prerequisites met:** NG1, NG2, and NG3 Prompt 1 (IES + AWE) are fully
implemented and tested.

**Existing capabilities reused (not duplicated):**
- `PermissionService` — server-side role→tool authorization (secure by default)
- `ResourceGovernor`/`ResourceTracker` — admission control, 7-agent cap
- `EventRecorder`/`ObservabilityEvent` — durable SQLite observability
- `GatewayClient` → LiteLLM — sole inference gateway ($0 policy)
- `ModularMCP` — single external MCP interface
- `ACTIS` — capability registry, tool registry, execution gateway
- `PIS` — project intelligence, codebase model, EKDS
- `IES` — EngineeringSpecification generation
- `AWE` — workflow graph construction
- `Task`/`TaskStatus` — enforced task lifecycle transitions
- `Orchestrator` — task lifecycle, delegation, QA, recovery

**Architecture decision:** ACS uses deterministic, rule-based processing for
all configuration, validation, selection, and lifecycle logic to preserve
the $0 inference policy and make results reproducible. Model-assisted
reasoning through LiteLLM is available via model selection but ACS itself
does not require inference.

---

## B. Implemented ACS Components

**Files:** `arrc/acs/__init__.py`, `config_model.py`, `templates.py`,
`generation.py`, `model_selection.py`, `capability_assignment.py`,
`context_config.py`, `collaboration.py`, `snapshots.py`, `evaluation.py`,
`store.py`, `events.py`, `integration.py`, `lifecycle.py`

### AgentConfiguration (`config_model.py`)
Typed dataclass with:
- configuration_id, agent_id, display_name, description, specialization,
  version, originating_template, created_at
- role, role_profile, role_responsibilities
- model: ModelConfiguration (LiteLLM catalog alias, requirements, params)
- required_capabilities, optional_capabilities (CapabilityAssignment list)
- assigned_tools, tool_access (ToolAssignment list + tool ID strings)
- permission_profile (dict)
- context: ContextConfiguration
- collaboration: CollaborationConfiguration
- autonomy: AutonomyConfiguration
- resources: ResourceConfiguration
- validation_status, validation_errors, lifecycle_state
- metadata, tags

`to_dict()`/`from_dict()` round-trips for persistence. Lifecycle:
`proposed → validated → invalid → blocked`. Methods: `is_validated()`,
`is_snapshotted()`, `is_active()`, `can_be_snapshotted()`.

### TemplateRegistry + RoleProfileRegistry (`templates.py`)
- `AgentTemplate` — reusable, versioned agent configuration template with
  lifecycle state (DRAFT → APPROVED → DEPRECATED → RETIRED)
- `RoleProfile` — responsibility boundary with role_profile identifier,
  capabilities, suggested tools, autonomy level, resource class
- `TemplateLifecycle` enum; `RoleProfileStatus` enum
- `TemplateRegistry.register()` supports multiple versions per template_id;
  conflicting same-version registrations rejected
- `RoleProfileRegistry.register()` — idempotent by profile_id
- Built-in templates and role profiles registered at module load
- `list_all()` returns all versions; `get()` returns latest version;
  `get_version()` returns specific version

### AgentGenerationEngine (`generation.py`)
Autonomous agent generation pipeline:
1. Validates input requirements against ACTIS capabilities
2. Selects model via ModelSelectionEngine (LiteLLM catalog)
3. Resolves capability/tool assignments via CapabilityToolResolver
4. Builds ContextConfiguration via PIS evidence
5. Constructs CollaborationConfiguration and AutonomyConfiguration
6. Produces AgentConfiguration ready for validation and snapshotting

`AgentSpecification`, `TeamComposition` output types.

### ModelSelectionEngine (`model_selection.py`)
- ModelCompatibilityStatus: COMPATIBLE, PARTIALLY_COMPATIBLE, INCOMPATIBLE,
  BLOCKED, UNKNOWN
- Scores models against requirements (supports_tools, supports_structured_output,
  min_context_window)
- Returns ModelCompatibilityResult with score, factors, missing_capabilities
- INCOMPATIBLE when models exist but none meet requirements; BLOCKED when no
  models available at all
- `is_usable()` check on result before model use

### CapabilityToolResolver (`capability_assignment.py`)
- Resolves ACTIS capabilities to tool assignments
- Permission-bounded tool access
- Risk-level filtering (ToolRiskLevel: LOW, MEDIUM, HIGH, CRITICAL)
- Side-effect classification (ToolSideEffect: IDEMPOTENT_WRITE,
  STATE_CHANGING, DESTRUCTIVE, etc.)

### ContextConfiguration (`context_config.py`)
- PIS-informed context: include_task_specification,
  include_project_intelligence, include_engineering_knowledge,
  include_architecture_context, context_budget, retrieval_strategy
- Built on PIS project intelligence context

### CollaborationConfiguration (`collaboration.py`)
- mode (independent/coordinated/swarm), shared_context_access,
  communication_permissions, dependency_awareness, reporting_requirements,
  contribution_format, escalation_conditions
- `ConfigurationValidator` — deterministic validation against ACTIS,
  ResourceGovernor, permission constraints, 7-agent cap
- ValidationResult with valid flag, errors, warnings

### AutonomyConfiguration + ResourceConfiguration (`collaboration.py`)
- AutonomyLevel: supervised/guided/autonomous
- reversible_decisions_only, scope_locked, require_approval_for,
  max_concurrent_executions, execution_timeout_seconds, max_retries,
  retry_policy, checkpoint_policy, reporting_frequency
- ResourceConfiguration: max_concurrent_executions, estimated_token_budget,
  context_budget, execution_timeout_seconds, priority, resource_class,
  memory_limit_mb

### AgentConfigurationSnapshot + ConfigurationSnapshotRegistry (`snapshots.py`)
- Immutable execution snapshots with hash-based integrity
- Snapshot registry with store/retrieve/list operations
- Snapshots are append-only; never modified after creation

### AgentEvaluator (`evaluation.py`)
- AgentEvaluation with outcome (EvaluationOutcome: PASS/FAIL/NEEDS_IMPROVEMENT)
- EvaluationSignal types
- Profile improvement recommendations based on execution evidence

### ACSStore (`store.py`)
- SQLite persistence for ACS entities (configurations, snapshots, lifecycle
  records, evaluations)
- Schema migrations v41+ (additive; builds on NG3 Prompt 1 v32–v40)
- `PRAGMA user_version` tracking

### ACSEventEmitter (`events.py`)
- Reuses EventRecorder; emits ACS events:
  `acs.configuration.created`, `acs.configuration.validated`,
  `acs.configuration.snapshotted`, `acs.agent.created`,
  `acs.agent.transitioned`, `acs.evaluation.completed`

### ACSRuntimeAdapter (`integration.py`)
- Bridges ACS configurations to AgentRuntime/Orchestrator
- Converts AgentConfiguration to runtime-executable form
- ConfigurationValidator integration with permission_service,
  resource_governor, capability_registry, tool_registry

### AgentLifecycleManager + AgentLifecycleRecord (`lifecycle.py`)
- AgentLifecycleState: CREATED → SPAWNED → ASSIGNED → RUNNING → IDLE →
  COMPLETED / FAILED / STOPPED / CANCELLED / ARCHIVED
- `is_terminal()` / `is_active()` on state and record
- VALID_TRANSITIONS enforcement via `AgentLifecycleManager.transition()`
- `AgentLifecycleRecord.is_active()` / `is_terminal()` delegate to state

---

## C. Integration Points

| Integration | How |
|---|---|
| ACS → ACTIS | CapabilityToolResolver resolves capabilities to tools; validator checks tool availability |
| ACS → PIS | ContextConfiguration uses PIS project intelligence evidence |
| ACS → IES | AgentConfiguration originates from EngineeringSpecification (via originating_template) |
| ACS → AWE | Workflow graphs from AWE inform context and collaboration |
| ACS → ResourceGovernor | 7-agent cap enforced; resource_class from configuration |
| ACS → PermissionService | Tool access bounded by permission_service |
| ACS → Orchestrator | ACSRuntimeAdapter converts configuration to runtime form |
| ACS → AgentRuntime | Lifecycle records track agent instances managed by AgentRuntime |
| ACS → MCP | ACS tools exposed via existing ModularMCP (additive) |
| ACS → SQLite | ACSStore with migrations v41+ |

No second Orchestrator, MCP server, or inference gateway created.

---

## D. Files Created & Modified

**Created (15 files):**
- `arrc/acs/__init__.py`
- `arrc/acs/config_model.py`
- `arrc/acs/templates.py`
- `arrc/acs/generation.py`
- `arrc/acs/model_selection.py`
- `arrc/acs/capability_assignment.py`
- `arrc/acs/context_config.py`
- `arrc/acs/collaboration.py`
- `arrc/acs/snapshots.py`
- `arrc/acs/evaluation.py`
- `arrc/acs/store.py`
- `arrc/acs/events.py`
- `arrc/acs/integration.py`
- `arrc/acs/lifecycle.py`
- `tests/test_ng3_acs.py`

**Modified (4 files):**
- `arrc/acs/config_model.py` — added `tool_access`, `permission_profile` fields
- `arrc/acs/collaboration.py` — added `permission_service` param to ConfigurationValidator
- `arrc/acs/lifecycle.py` — added `is_active()`/`is_terminal()` to AgentLifecycleRecord; added SPAWNED to active states; added SPAWNED→RUNNING valid transition
- `arrc/acs/model_selection.py` — INCOMPATIBLE status when models exist but don't meet requirements; missing_capabilities populated in early return
- `tests/test_ng3_acs.py` — added missing imports (TemplateLifecycle, RoleProfileStatus, ConfigurationValidator)

**Created (1 report):**
- `docs/reports/NG3_PROMPT2_REPORT.md` (this report)

---

## E. Database Migrations

ACS migrations (v41+) are additive `CREATE TABLE IF NOT EXISTS` statements,
applied via `PRAGMA user_version` tracking. No existing tables modified or
dropped. Existing ARRC 2.2.0 data preserved.

Builds on NG3 Prompt 1 migrations (v32–v40) and NG2 migrations (v22–v31).

---

## F. Tests Executed & Results

**ACS tests** (`tests/test_ng3_acs.py`):
**27 passed**, 0 failed, 0 skipped.

Coverage:
- Agent configuration model (typed, versioned)
- Agent templates and role profiles (registry, versioning, immutability)
- Autonomous agent generation pipeline
- Model selection and compatibility (LiteLLM catalog)
- Capability/tool assignment via ACTIS
- Context configuration via PIS
- Collaboration configuration
- Autonomy and execution policy configuration
- Resource allocation via ResourceGovernor
- Configuration validation
- Immutable execution snapshots
- Agent lifecycle management (with AgentRuntime/Orchestrator)
- Agent evaluation and profile improvement
- Persistence (SQLite migrations v41+)
- Observability events
- MCP integration

**All NG tests** (`tests/test_ng*.py`):
**200 passed**, 0 failed (NG1 + NG2 + NG3 Prompt 1 + NG3 Prompt 2).

No regressions. No mocked execution described as real integration. All tests
use real implementations, real SQLite, real PermissionService, real
ResourceGovernor, real ACTIS registries.

---

## G. Architecture Constraints Preserved

| Constraint | Status | Enforcement |
|---|---|---|
| 7-agent cap (incl. Orchestrator) | Preserved | ResourceGovernor + ConfigurationValidator |
| LiteLLM-only inference | Preserved | ModelSelectionEngine uses catalog; no direct NVIDIA NIM |
| $0 inference policy | Preserved | ACS is deterministic; no model inference in ACS core |
| No Docker/K8s | Preserved | Pure Python, SQLite |
| PermissionService authoritative | Preserved | ConfigurationValidator consults PermissionService |
| ResourceGovernor authoritative | Preserved | Admission control via ResourceGovernor |
| Kilo owns persistent stdio MCP | Preserved | ModularMCP reused; additive tools only |
| Single MCP server | Preserved | No second MCP server introduced |

---

## H. Known Limitations

| Limitation | Impact | Recommended milestone |
|---|---|---|
| ACS model selection is catalog-based (no live model probing) | May miss newly available models | Later milestone (optional) |
| AgentLifecycleManager tracks state but does not spawn agents | Spawning is AgentRuntime's responsibility | Documented by design |
| Snapshots are immutable; no in-place configuration updates | Requires new configuration for changes | Documented by design |
| Evaluator produces recommendations but does not auto-apply | Human/Orchestrator applies improvements | Later milestone |

None block NG3 completion.

---

## I. NG3 Completion

NG3 Prompt 1 (IES + AWE) and NG3 Prompt 2 (ACS) are both complete. NG3
is fully implemented with:

| Subsystem | Prompt | Status |
|---|---|---|
| Intent Engineering System (IES) | NG3 Prompt 1 | Complete |
| Adaptive Workflow Engine (AWE) | NG3 Prompt 1 | Complete |
| Agent Configuration System (ACS) | NG3 Prompt 2 | Complete |

ARRC 2.3.0 is ready for release. No commits or pushes made.

---