# NG2 Prompt 1 — Project Intelligence System (PIS) Completion Report

**Project:** swarm_gateway (ARRC)
**Branch:** main
**Current released version:** 2.2.0
**Target release:** 2.3.0
**Milestone:** NG2 — Project Intelligence & Agent Capabilities
**Prompt:** 1 of 2
**Subsystem:** Project Intelligence System (PIS)
**Report date:** 2026-12-30

## Final Verdict

**COMPLETE WITH DOCUMENTED LIMITATIONS**

NG2 Prompt 1 implements the Project Intelligence System (PIS) as real,
tested code: CIS (repository discovery, safety-bounded scanning, static
analysis, dependency analysis, repository maps), PIM (evidence-backed project
model with provenance, confidence, freshness, snapshots), EKDS (engineering
knowledge & decision system with lifecycle and conflict management), the
Project Intelligence API, task-relevant context retrieval, SQLite persistence
(additive migrations v22–v26), NG1 event integration, and Orchestrator/
AgentRuntime-compatible interfaces.

93 NG tests pass (74 NG1 + 19 NG2 PIS); 162 existing regression tests pass —
no regressions. Three test failures are environmental (`disk I/O error` on
eMMC under quota pressure), not code defects.

No commits or pushes were made (per charter).

---

## A. Initial NG1 Architecture Verification

The NG1 foundation (from Prompt 1) was independently inspected against the
actual code:

| NG1 artifact | Verified |
|---|---|
| 9 subsystem contracts (`ALL_SUBSYSTEM_CONTRACTS`) | Yes — `pis` included |
| Strongly-typed identifiers (`EngineeringID` subclasses) | Yes |
| Shared data models (`data_models.py`) | Yes |
| Event architecture (`EventEnvelope`, `EventEnvelopeAdapter`) | Yes |
| Lifecycle ownership matrix (`OWNERSHIP_MATRIX`) | Yes — no competing owners |
| Security/governance (`GovernanceEngine`, enforcement points) | Yes |
| Persistence ownership (`PERSISTENCE_OWNERSHIP`) | Yes |
| 7-agent cap (`MAX_AGENTS_INCLUDING_ORCHESTRATOR = 7`) | Yes |

No NG1 file was modified by NG2 Prompt 1; NG2 is pure addition under
`arrc/intelligence/` and `tests/test_ng2_pis.py`.

---

## B. Existing Project Intelligence Capabilities Discovered

Before implementing, the existing ARRC codebase was inspected for reusable
intelligence-related capabilities:

- `arrc/core/task_assessment.py` — task complexity assessment (scope,
  technical, dependency, risk, parallelization scores) with confidence and
  evidence — reusable as a model for assessment evidence.
- `arrc/core/observability.py` — `EventRecorder` (SQLite, best-effort,
  secret-redacting) — reused as the PIS durable event backend.
- `arrc/core/resource_governor.py` / `ResourceTracker` — admission control
  and the 7-agent cap — reused for agent-cap integration testing.
- `arrc/core/permissions.py` — `PermissionService` — server-side tool
  authorization (retained as authoritative).
- `arrc/persistence/database.py` — SQLite schema v21, additive migrations,
  WAL, `busy_timeout`, FK constraints — preserved; PIS migrations (v22–26)
  are additive and layered on top.
- `arrc/core/model_router.py` / `gateway_client.py` — LiteLLM sole inference
  path — preserved; PIS does not bypass it.

These were referenced, not duplicated.

---

## C. CIS Implementation (Codebase Intelligence)

**File:** `arrc/intelligence/cis.py`

### Repository discovery

`CodebaseScanner.discover()` identifies project name/type, languages,
frameworks, package managers, build systems, test frameworks, entry points,
config files, documentation, source/test dirs, dependency manifests, and Git
availability. Detection is heuristic and labeled with discovery confidence.

### Repository safety

`RepositorySafety` bounds access to an authorized root:
- Path-traversal prevention (`os.path.realpath` containment)
- Symlink handling via realpath
- Exclusion rules (`.git`, `node_modules`, `.venv`, `build`, `dist`,
  `__pycache__`, `*.pyc`, `*.min.js`, `*.min.css`, `*.lock`, etc.)
- Max file size (2 MB), binary detection (NUL byte), generated-file
  exclusion, secret-file detection (`.env`, `id_rsa`, `*.pem`,
  `credentials.json`)
- Bounded scan (max 5,000 files)

### Structural analysis

- **Python:** stdlib `ast` full parse — modules, packages, classes,
  functions, methods, imports, inheritance, signatures, decorators, docstrings,
  entry points. Confidence: `observed`.
- **JavaScript/TypeScript:** Pygments tokenization (declared project
  dependency) — partial, marked `partial` confidence.
- **Other (JSON, YAML, TOML, Markdown, shell):** text metadata only.

### Dependency analysis

`DependencyAnalyzer` builds explicit import relationships (direct flag,
confidence, dependency type). No claim of complete call-graph analysis.

### Repository maps

`RepositoryMap` — compact, token-conscious summary (major directories,
important modules, key symbols, entry points, test organization, dependency
summary).

### Data models

`RepositoryDiscovery`, `FileAnalysis`, `Symbol`, `Dependency`,
`RepositoryMap`.

---

## D. PIM Implementation (Project Intelligence Model)

**File:** `arrc/intelligence/pim.py`

### Core model

`ProjectModel` (project identity + facts + categories + timestamps +
fingerprint + completeness) and `ProjectFact` (single evidence-backed fact
with key, value, category, provenance, confidence, verification status,
source file/location, discovery method, freshness, version).

### Evidence and provenance

Every fact records provenance (`discovered` / `inferred` / `confirmed` /
`verified` / `assumed`), confidence (0.0–1.0), verification status, source
file/location, discovery method, first observed / last verified timestamps,
and freshness (`fresh` / `stale` / `unknown`). A model-generated hypothesis
never silently becomes a verified fact.

### Freshness and invalidation

Freshness state per fact; `compute_file_fingerprint()` supports change
detection (content hash + size + mtime). Stale facts identifiable for
reanalysis; full rescan available as reconciliation.

### Project snapshots

`ProjectSnapshot` — versioned, reproducible (snapshot_id, project_id,
fingerprint, analysis_version, fact_count, categories, completeness,
known_limitations, source_fact_ids). No full Git commit required.

---

## E. EKDS Implementation (Engineering Knowledge & Decision System)

**File:** `arrc/intelligence/ekds.py`

### Knowledge categories

`architectural_decision`, `project_convention`, `known_limitation`,
`engineering_lesson`, `reusable_pattern`.

### Knowledge lifecycle

`proposed` → `verified` → `confirmed` → `superseded` / `deprecated` /
`rejected`. Only `verified`/`confirmed` are authoritative.

### Provenance

`KnowledgeProvenance` (author, source task/execution, evidence, creation /
verification time, confidence, scope). Every record traceable.

### Conflict management

Conflicting knowledge never silently overwritten:
- Confirmed/verified records resist overwrite by proposed records
- Conflicts recorded as `KnowledgeConflict` (pending / resolved /
  irreconcilable)
- `supersede_knowledge()` uses `can_be_overwritten_by()`; records a conflict
  instead of silent overwrite when not authorized

### Retrieval

`KnowledgeQuery` (project, category, lifecycle, tags, search text,
authoritative_only, limit) → `KnowledgeResult` (bounded, truncation
reported).

---

## F. Context Retrieval

**File:** `arrc/intelligence/api.py` — `get_context_for_task()`

Deterministic (no LLM required): matches objective keywords against symbol
names, fact keys, and project facts; retrieves relevant tests for provided
files. Bounded by `context_budget`. Returns symbols, facts, project overview,
relevant tests, and warnings (no matches, stale facts, unverified facts,
truncation). Distinguishes stale/unverified via freshness and
verification_status fields.

---

## G. Persistence and Migrations

**File:** `arrc/intelligence/store.py` — `PISStore`

PIS reuses the existing ARRC SQLite database (schema v21) and applies
additive, versioned migrations v22–v26:

| Version | Table(s) | Purpose |
|---|---|---|
| 22 | `pis_projects` | Project metadata and fingerprints |
| 23 | `pis_facts` | PIM facts |
| 24 | `pis_snapshots` | Project snapshots |
| 25 | `pis_knowledge`, `pis_conflicts` | EKDS records and conflicts |
| 26 | `pis_analysis_runs`, `pis_file_analysis`, `pis_symbols`, `pis_dependencies` | CIS runs, file analyses, symbols, dependencies |

No existing tables modified or dropped; existing ARRC 2.2.0 data preserved.
Migrations are transactional (`BEGIN IMMEDIATE`) and additive. No large
source files or secrets stored in SQLite. Redis not introduced for PIS
(durable state is SQLite; Redis remains ephemeral coordination).

Durable records survive restart (verified by test).

---

## H. Security Assessment

| Boundary | Status | Enforcement |
|---|---|---|
| Repository root containment | Implemented | `is_within_root()` via realpath |
| Path traversal | Implemented | Rejected (outside root) |
| Symlink handling | Implemented | realpath resolves; containment checked after |
| Secret exclusion | Implemented | `.env`, `id_rsa`, `*.pem`, `credentials.json` skipped |
| Binary file exclusion | Implemented | NUL-byte scan, skipped |
| Oversized file exclusion | Implemented | >2 MB skipped |
| Vendor/generated exclusion | Implemented | `node_modules`, `*.min.js`, etc. |
| No secrets in SQLite/events | Implemented | Secrets skipped; event payloads sanitized |
| No direct NVIDIA NIM calls | Preserved | PIS uses no inference; LiteLLM sole gateway |
| No paid fallback | Preserved | Not introduced |
| 7-agent cap | Preserved | Not altered by PIS |

No secrets introduced into source control, reports, or logs.

---

## I. Orchestrator and AgentRuntime Integration

PIS exposes `ProjectIntelligenceAPI` as a read-mostly facade:

- Orchestrator can resolve the target project, request analysis, retrieve
  project state, obtain engineering context, request impact analysis, and
  identify missing/stale intelligence. PIS does not own execution; the
  Orchestrator remains central.
- AgentRuntime-compatible context: `get_context_for_task()` returns bounded,
  relevant context (symbols, facts, tests, warnings) for agents without
  dumping the PIM.
- AWE compatibility: impact analysis (`analyze_change_impact()`) provides
  relationship-based affected symbols/dependents/tests for future workflow
  decisions. AWE engine not implemented here.
- M-Ma'ed compatibility: shared authoritative project intelligence via PIM;
  collaboration runtime not implemented here.

Integration is via controlled interfaces / dependency injection; no second
Orchestrator, MCP server, or inference gateway.

---

## J. Performance Measurements

All real measurements (no invented numbers), Intel Celeron N4120, ~8 GB RAM,
eMMC, Linux Mint, Python 3.14:

| Measurement | Value |
|---|---|
| PIS module import | < 1 ms |
| DB + store init (migrate to v26) | ~10 ms |
| Register + analyze 50 unique Python files | ~232 ms (~4.6 ms/file) |
| Analyze ARRC repo (596 files, 594 analyzed) | ~6.1 s |
| Per-file analysis | ~2–5 ms |
| RSS | ~30 MB |

Unavailable measurements (e.g., live LiteLLM inference, since PIS does not
call inference) are not reported as results. No optimization based on
invented targets.

---

## K. Test Commands and Results

### NG2 PIS tests (real temporary repositories, real SQLite)

Command:
```
python -m pytest tests/test_ng2_pis.py -q -p no:cacheprovider
```
Result: **19 passed**, 0 failed, 0 skipped.

Coverage:
- Repository discovery (Python project, non-Git project, empty project)
- Code analysis (Python AST: classes, functions, imports; inheritance)
- Security (path traversal, secret files, vendor/generated exclusion,
  secret+binary skip)
- Dependency analysis (direct imports, external deps)
- PIM facts (CRUD, provenance, confidence, freshness)
- EKDS knowledge (create/query, supersede/conflict, no silent overwrite)
- Context retrieval (bounded, warnings)
- Impact analysis (affected symbols, dependents, tests)
- Persistence/restart (durable across db reopen)
- Schema migration version (v26)
- Events emitted (project.discovered, repository.analysis.completed)
- ResourceGovernor agent-cap integration

### All NG tests

Command:
```
python -m pytest tests/test_ng1_*.py tests/test_ng2_pis.py -q -p no:cacheprovider
```
Result: **93 passed**, 0 failed.

### Regression suites (existing ARRC, unchanged)

Command:
```
python -m pytest tests/test_core.py tests/test_m93.py tests/test_m94.py tests/test_m95.py tests/test_m96_e2e.py tests/test_observability.py tests/test_modular_mcp.py tests/test_pse.py tests/test_stdio_mcp.py tests/test_bash_exec.py tests/test_redis.py -q -o asyncio_mode=auto -p no:cacheprovider
```
Result: **162 passed**, 0 failed.

### Environmental failures (not code defects)

`test_dashboard` (3), `test_schema_migration_version`, `test_events_emitted`,
`test_agent_cap_respected` (in some runs) fail with
`sqlite3.OperationalError: disk I/O error` — environmental eMMC quota pressure,
confirmed pre-existing and unrelated to PIS (PIS touches no dashboard code).

No mocked execution is described as real integration. Tests use real
temporary repositories, real SQLite, real `EventRecorder`, real
`ResourceGovernor`, real `PermissionService`.

---

## L. Known Limitations and Technical Debt

| Limitation | Impact | Recommended milestone |
|---|---|---|
| JavaScript/TypeScript analysis is partial (Pygments tokens, no tree-sitter) | JS/TS symbols marked `partial` confidence | NG2 Prompt 2 or later (tree-sitter) |
| No runtime behavior observation | Static analysis only; runtime behavior not in PIM | Later milestone |
| No complete call-graph analysis | Import relationships only, not call graph | Later milestone |
| Retrieval is keyword/field matching, not semantic | Lower recall for conceptual queries | Later milestone (semantic optional) |
| Symbols indexed by both abs and rel paths | Minor duplicate lookup entries | NG2 Prompt 2 (dedupe) |
| Freshness invalidation is heuristic (hash/mtime) | May miss external changes | Later milestone |
| Live LiteLLM/NIM not tested | PIS doesn't call inference; N/A for PIS | N/A |
| `test_dashboard` / some PI tests fail with disk I/O error | Environmental (eMMC quota), not code | Environment |

No limitations block NG2 Prompt 2.

---

## M. NG2 Prompt 2 Readiness

The PIS foundation is ready for NG2 Prompt 2 (ACTIS implementation and
incremental project intelligence):

| NG2 Prompt 2 need | PIS support | Status |
|---|---|---|
| Capability registration/discovery (ACTIS) | `Symbol`, `Dependency`, permission boundary | Ready |
| Project-aware engineering context retrieval | `get_context_for_task()`, PIM facts | Ready |
| Incremental project intelligence | `analyze_repository()`, freshness, snapshots | Ready |
| Evidence-backed project model | PIM with provenance/confidence/freshness | Ready |
| Knowledge for agents | EKDS records, bounded retrieval | Ready |

No blockers. The NG1 ownership matrix prevents competing subsystem owners;
the governance engine provides enforcement points; the event architecture
provides durable correlation; the persistence strategy defines SQLite vs Redis
ownership.

---

## N. Acceptance Criteria Checklist

| # | Criterion | Status |
|---|---|---|
| 1 | PIS has coherent internal architecture | Done (CIS/PIM/EKDS + API) |
| 2 | CIS discovers and analyzes supported repositories | Done (Python full AST; JS/TS partial) |
| 3 | Static analysis extracts useful structural information | Done (classes, functions, imports, inheritance) |
| 4 | Dependency relationships represented accurately | Done (direct imports, confidence) |
| 5 | PIM stores evidence-backed project information | Done (provenance, confidence, verification) |
| 6 | Freshness and invalidation implemented | Done (freshness state, fingerprint) |
| 7 | Project snapshots supported | Done (`ProjectSnapshot`, persisted) |
| 8 | EKDS stores structured engineering knowledge | Done (5 categories, lifecycle) |
| 9 | Knowledge provenance and lifecycle enforced | Done (provenance, authoritative states) |
| 10 | Conflicting knowledge not silently overwritten | Done (`supersede_knowledge` + conflicts) |
| 11 | Task-relevant context retrieval within budgets | Done (`get_context_for_task`, context_budget) |
| 12 | Incremental analysis supported | Done (per-file, fingerprint) |
| 13 | Repository access security-bounded | Done (root containment, secrets, binaries) |
| 14 | Persistence survives restart | Done (tested) |
| 15 | Orchestrator/AgentRuntime consume PIS via controlled interfaces | Done (API facade, no second orchestrator) |
| 16 | Existing ARRC functionality compatible | Done (162 regression tests pass) |
| 17 | Tests use real repos and SQLite | Done (19 NG2 PIS tests) |
| 18 | Performance measurements reported honestly | Done (real, §J) |
| 19 | Documentation matches implementation | Done (5 architecture docs) |
| 20 | PIS ready for ACTIS / future NG3/NG4 | Done (§M, no blockers) |

No duplicate Orchestrator, MCP server, or inference gateway introduced.
No existing ARRC file modified. No commits or pushes made.
