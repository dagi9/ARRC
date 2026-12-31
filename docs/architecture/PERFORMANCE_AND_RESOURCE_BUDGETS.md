# Performance & Resource Budgets — ARRC 2.3.0

**Project:** swarm_gateway (ARRC)
**Milestone:** NG6 — Engineering Command Center & Complete Desktop Experience
**Prompt:** 2 of 2

## Target Hardware

| Component | Specification |
|-----------|---------------|
| CPU | Intel Celeron N4120 (4 cores, 4 threads) |
| RAM | Approximately 8 GB |
| Storage | eMMC |
| OS | Linux Mint |
| Inference | LiteLLM (local) |
| Coordination | Redis (local) |
| Database | SQLite (local) |

## Performance Baselines

### Measured Baselines

| Metric | Value | Conditions |
|--------|-------|------------|
| NG test suite | 406 tests pass | 2.15s (E2E) + 6.47s (NG) |
| Orchestrator import | <1s | Cold import |
| ELRS migration | <1s | Fresh database |
| CEFS migration | <1s | Fresh database |
| Package install | <5s | Wheel install |

### Unmeasured Metrics

The following metrics require production workloads to measure:

- Time from objective submission to verified deliverable
- Time spent waiting for inference
- Time spent waiting for tools
- Workflow execution duration
- Agent startup and shutdown duration
- Recovery duration
- Useful work per agent-hour
- Agent utilization
- Idle time
- Duplicate work
- Failed assignments
- Coordination overhead
- Handoff latency
- Requests per verified deliverable
- Tokens per verified deliverable
- Retry frequency
- Rate-limit frequency
- Model response latency
- Provider failure rate
- Integration conflicts
- Rework frequency
- Verification coverage
- Failed verification cycles
- Recovery work lost
- Successful remediation rate
- Peak RAM
- Average RAM
- CPU utilization
- Storage growth
- Disk I/O
- SQLite performance
- Redis memory
- Startup duration
- Application startup
- Navigation responsiveness
- Data loading latency
- Refresh overhead
- UI freezes
- Background task behavior

## Resource Budgets

### Agent Budget

| Resource | Budget | Enforced By |
|----------|--------|-------------|
| Max agents | 7 (including Orchestrator) | ResourceGovernor |
| Max worker agents | 6 | ResourceGovernor |
| Max concurrent model requests | 7 | ResourceGovernor |
| Max concurrent tool executions | 5 | ResourceGovernor |

### Inference Budget

| Resource | Budget | Policy |
|----------|--------|--------|
| Max RPM | 100 | ResourceGovernor |
| Inference gateway | LiteLLM only | $0 policy |
| Paid fallback | None | Strict policy |
| Direct NVIDIA NIM | None | Strict policy |

### Storage Budget

| Resource | Budget | Policy |
|----------|--------|--------|
| Event feed | Bounded to 100 items | Desktop UI |
| Metadata | 2000 char limit | EventRecorder |
| Artifacts in ledger | References only | No inline storage |
| Checkpoints | Bounded frequency | ELRS |

### Desktop Budget

| Resource | Budget | Policy |
|----------|--------|--------|
| Refresh interval | 5 seconds | Polling |
| Event feed | 100 items max | ActivityFeed |
| UI thread | No blocking operations | Async workers |
| Animations | None | Static interface |
| Icons/images | None | Text-only |

## Optimization Targets

### Agent Execution Optimization

- Smallest effective team for each objective
- Agent-to-task matching via capability registry
- Model-to-task matching via routing engine
- Context allocation via ContextManager (20 messages, bounded tokens)
- Parallel execution for independent tasks
- Idle agent detection and cleanup
- Stalled agent detection and recovery
- Redundant agent detection

### Inference Optimization

- Task-aware model selection
- Context budgeting
- Token budgeting
- Request scheduling
- Bounded concurrency
- Retry policies
- Provider failure handling
- Rate-limit handling
- Model compatibility checks
- Request deduplication where safe

### Project Intelligence Optimization

- Incremental repository indexing
- Change-aware invalidation
- Symbol and dependency lookup
- Project-model refresh
- Knowledge retrieval
- Context caching
- Context freshness
- Retrieval prioritization
- Context size control

### Workflow Optimization

- Workflow selection optimization
- Dependency analysis
- Parallelizable task detection
- Critical-path awareness
- Workflow adaptation
- Checkpoint placement
- Failure transitions
- Verification scheduling

### Collaboration Optimization

- Agent communication overhead minimization
- Shared-context retrieval optimization
- Duplicate task detection
- Handoff efficiency
- Decision propagation
- Blocker detection
- Deadlock detection
- Contribution tracking

### Workspace & Integration Optimization

- Workspace creation and cleanup optimization
- Ownership management efficiency
- Change-set generation optimization
- Conflict detection efficiency
- Integration throughput optimization
- Rollback safety preservation

### Verification Optimization

- Risk-based test selection
- Relevant test discovery
- Incremental verification
- Reuse of valid verification evidence
- Failure classification efficiency
- Remediation efficiency
- Re-verification optimization

### Execution History Optimization

- Event persistence optimization
- Checkpoint frequency optimization
- Timeline retrieval optimization
- State reconstruction optimization
- Replay preparation optimization
- Retention policy enforcement
- SQLite write volume minimization

## Performance Monitoring

All performance metrics should be measured under reproducible test conditions
on the available hardware. Before claiming optimization gains, comparable
before-and-after measurements must be provided.
