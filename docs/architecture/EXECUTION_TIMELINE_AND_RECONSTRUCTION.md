# ELRS Execution Timeline & Reconstruction

**Project:** swarm_gateway (ARRC)
**Modules:** `arrc/elrs/timeline.py`, `arrc/elrs/reconstruction.py`

## Purpose

Reconstructs what happened during an engineering objective from recorded
execution events and checkpoints. Provides two views:

- **Chronological**: "What happened, and when?" — events ordered by timestamp
- **Causal**: "Why did this happen, and what caused it?" — uses parent_event_id,
  causation_id, and correlation_id

## ExecutionTimelineService

Builds timelines from `elrs_execution_events` table entries.

### get_chronological_timeline(objective_id, limit)

Returns events ordered by timestamp ASC, then sequence_number ASC. Each entry
includes event type, category, timestamp, source subsystem, sequence number,
task/agent/objective/workflow references, parent/causation/correlation IDs,
payload, and provenance.

### get_causal_timeline(objective_id, limit)

Builds causal chains using parent_event_id → child_event_id mappings. Does not
assume timestamp order proves causality.

### reconstruct_execution_state(objective_id)

Produces a structured state representation identifying:
- Completed / in-progress / failed / blocked tasks
- Verified / unverified changes
- Pending handoffs and outstanding blockers
- Eligible resume points

## Reconstruction Quality Levels

| Level | Confidence | Meaning |
|-------|-----------|---------|
| fully_reconstructed | 0.9+ | All events present, checkpoint + verification available |
| partially_reconstructed | 0.5-0.9 | Some events missing but core state recoverable |
| inferred | 0.3-0.5 | Significant gaps — state is partially inferred |
| unavailable | 0.0 | No events recorded |

## StateReconstructionEngine

### reconstruct(objective_id)

Uses latest valid checkpoint as baseline, then applies subsequent events to
advance state. Never fabricates missing data — returns explicit uncertainty.

### reconstruct_from_checkpoint(checkpoint_id)

Replays events after the checkpoint's creation timestamp to advance state
beyond the checkpoint baseline.

### get_resume_plan(objective_id)

Identifies where to resume from, what still needs to be done, what can be
skipped, what needs re-verification, and what is unsafe to resume.

## Uncertainty Principles

- Never present an inferred historical state as a verified fact
- If reconstruction is incomplete, return explicit uncertainty and limitations
- Do not reconstruct agent internal reasoning that was never durably recorded
- Do not fabricate missing historical data
