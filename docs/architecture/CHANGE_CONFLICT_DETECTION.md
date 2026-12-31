# Change Conflict Detection

**Project:** swarm_gateway (ARRC)
**Subsystem:** EWIS (ewis)
**File:** `arrc/ewis/conflict.py`

## Overview

Detects conflicts between change sets before integration. Distinguishes
file-level, patch-level, structural, dependency, and semantic conflicts.

Conflict detection is **advisory** — M-Ma'ed recommends or reports; the
Orchestrator authorizes resolution. EWIS never automatically chooses one
agent's work as the winner.

## ConflictCategory

| Category | Description |
|---|---|
| FILE_LEVEL | Multiple change sets modify the same file |
| PATCH_LEVEL | Overlapping patches on the same file |
| DELETION | Incompatible deletions (delete vs modify) |
| RENAME | Rename conflicts |
| STALE_REVISION | Base revision no longer current |
| DEPENDENCY | Dependency or interface conflicts |
| SEMANTIC | Requires engineering review |

## ConflictSeverity

| Level | Description |
|---|---|
| LOW | Minor coordination issue |
| MEDIUM | Moderate impact on progress |
| HIGH | Significant impact on progress |
| CRITICAL | Blocks progress entirely |

## ConflictStatus

| State | Description |
|---|---|
| DETECTED | Conflict identified |
| UNDER_REVIEW | Under review by engineers |
| RESOLUTION_PROPOSED | Resolution proposed |
| RESOLVED | Conflict resolved |
| REJECTED | Conflict rejected |
| ESCALATED | Escalated to higher authority |

Terminal states: RESOLVED, REJECTED.

## ConflictRecord Fields

| Field | Type | Description |
|---|---|---|
| conflict_id | str | Unique conflict ID |
| session_id | SessionID | Owning session |
| affected_resources | list[str] | File paths affected |
| involved_change_sets | list[ChangeSetID] | Change sets in conflict |
| involved_agents | list[AgentID] | Agents involved |
| conflict_category | ConflictCategory | Type of conflict |
| source_revisions | dict[str, str] | change_set_id → base_revision |
| evidence | list[ConflictEvidence] | Supporting evidence |
| severity | ConflictSeverity | Conflict severity |
| resolution_status | ConflictStatus | Resolution state |
| resolution_history | list[dict] | Resolution action history |
| detected_at | str | Detection timestamp |
| resolved_at | str | Resolution timestamp (nullable) |
| resolution_notes | str | Resolution notes (nullable) |

## ConflictEvidence Fields

| Field | Type | Description |
|---|---|---|
| evidence_id | str | Unique evidence ID |
| description | str | Evidence description |
| source | str | Source (git diff, file comparison, etc.) |
| confidence | float | Confidence score (0.0–1.0) |
| created_at | str | Creation timestamp |

## Detection Methods

| Method | Detects |
|---|---|
| detect_file_level_conflicts() | Multiple change sets modify same file |
| detect_patch_level_conflicts() | Overlapping patches on same file |
| detect_deletion_conflicts() | Delete vs modify on same file |
| detect_stale_revision_conflicts() | Change set based on stale revision |
| detect_all() | Run all detectors |

## Resolution Flow

DETECTED → UNDER_REVIEW → RESOLUTION_PROPOSED → RESOLVED / REJECTED / ESCALATED

- `under_review(changed_by)` — mark as under review
- `propose_resolution(changed_by, notes)` — propose a resolution
- `resolve(changed_by, notes)` — resolve the conflict
- `reject(changed_by, notes)` — reject the conflict
- `escalate(changed_by, notes)` — escalate to higher authority

## Design Principles

- M-Ma'ed recommends or reports — never executes changes autonomously
- Orchestrator authorizes execution changes
- No competing autonomous scheduler
- Evidence-based — signals backed by actual session state
- No arbitrary majority voting — conflicts resolved by evidence and authority
- Semantic conflict detection requires model-assisted analysis, advisory only

---
