# ARRC Changelog

## [2.3.0] — Next Generation (NG1–NG6)

### Added

- **NG1**: Intent Engineering System (IES), Event Architecture (EventEnvelope, EventRecorder)
- **NG2**: Project Intelligence System (PIS), Agent Capability & Tool Interface System (ACTIS)
- **NG3**: Agent Workflow Engine (AWE), Agent Configuration System (ACS)
- **NG4**: M-Ma'ed Collective Engineering, Engineering Workspace & Integration System (EWIS)
- **NG5 Prompt 1**: Continuous Engineering Feedback System (CEFS)
  - Verification plans, quality gates, evidence, failure classification
  - Feedback loop, remediation, re-verification
  - SQLite persistence (migrations v59-67)
  - MCP integration (read-only tools)
- **NG5 Prompt 2**: Execution Ledger & Replay System (ELRS)
  - Execution event model with correlation/causation
  - Durable SQLite ledger (migrations v22-31)
  - Execution timeline (chronological + causal)
  - Extended checkpoints with integrity validation
  - State reconstruction with explicit uncertainty
  - Replay safety policy (5 classifications)
  - Controlled replay engine (6 modes)
  - Provenance manager, audit engine
  - MCP integration (read-only + dry-run tools)
- **NG6 Prompt 1**: Engineering Command Center (Desktop)
  - Design system (tokens, components, theme)
  - Six primary navigation areas + 2 secondary
  - Subsystem adapters (CEFS, ELRS, PIS, AWE, M-Ma'ed, EWIS)
  - Authorization center with permission prompts
  - Real backend data (no hardcoded operational data)
- **NG6 Prompt 2**: System-Wide Integration & Optimization
  - CEFS integrated into Orchestrator QA flow
  - ELRS integrated into Orchestrator event recording
  - BackendClient exposes CEFS/ELRS data and authorization methods
  - E2E validation scenarios A–O (all pass)
  - Packaging validated (wheel + sdist)

### Changed

- Orchestrator: Wired CEFOrchestratorAdapter and ELRS components
- BackendClient: Added CEFS/ELRS data retrieval and authorization methods
- BackendSignals: Added CEFS, ELRS, and authorization signals
- BackendAdapter: Added CEFS, ELRS, and authorization adapters
- modular_server.py: Added register_cefs_modules() and register_elrs_modules()
- Sidebar: Updated to six NG6 primary navigation areas
- MainWindow: Rewritten for NG6 navigation with 8 views

### Removed

- None

### Fixed

- CEFS MCP integration was missing from NG5 Prompt 1 report; added in NG6 Prompt 2
- CEFS and ELRS not integrated into Orchestrator execution flow; now wired
- BackendClient not exposing CEFS/ELRS data; now exposed
- EWIS tables not created in test fixture; migration ordering fixed

### Deprecated

- None

### Security

- Secret redaction patterns (nvapi_*, rc_live_*, sk-*, AIza*)
- Replay safety enforcement (unknown operations blocked)
- Authorization required for consequential actions
- Missing response is NOT treated as approval

### Performance

- Optimized for Intel Celeron N4120, ~8 GB RAM, eMMC storage
- 5-second Desktop refresh interval
- Bounded event feed (100 items)
- Text-only UI (no animations, icons, images)

### Test Results

- NG1–NG5: 389 tests pass (zero regressions)
- NG6 E2E (scenarios A–O): 17 tests pass
- Total: 406 tests pass

### Packaging

- Wheel: arrc-2.3.0-py3-none-any.whl
- Source: arrc-2.3.0.tar.gz
- Checksums: ARRC_2_3_0_checksums.txt
