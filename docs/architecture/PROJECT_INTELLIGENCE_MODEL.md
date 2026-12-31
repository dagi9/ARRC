# Project Intelligence Model (PIM)

**Project:** swarm_gateway (ARRC)
**Subsystem:** PIS — PIM capability
**Status:** Implemented (NG2 Prompt 1)

## 1. Purpose

PIM is the canonical structured representation of what ARRC knows about a
software project. It is not a copy of the repository tree; it is a curated
model of facts, relationships, and uncertainty.

Every meaningful PIM fact carries evidence so agents can distinguish verified
information from assumptions.

## 2. Core Model

`ProjectModel` holds:
- Project identity (project_id, project_name)
- Facts keyed by a stable lookup key
- Facts indexed by category
- Timestamps (created, updated)
- Analysis version, repository fingerprint, completeness flag

`ProjectFact` represents a single fact:
- `key` — stable lookup key within the project
- `value` — the fact content (JSON-serializable)
- `category` — structure / symbol / dependency / entry_point / config /
  test / language / risk / debt
- `provenance` — discovered / inferred / confirmed / verified / assumed
- `confidence` — 0.0–1.0
- `verification_status` — pending / passed / failed / skipped
- `source_file`, `source_location` — where the fact came from
- `discovery_method` — how it was established
- `first_observed`, `last_verified`, `freshness` — freshness tracking
- `version` — fact version (incremented on update)

## 3. Evidence and Provenance

Every fact records:
- How it was discovered (static analysis, repository discovery, API)
- Where it came from (source file/location)
- Whether it is observed, inferred, confirmed, verified, or assumed
- A confidence score

A model-generated hypothesis never silently becomes a verified project fact.

## 4. Freshness and Invalidation

Each fact carries a freshness state (`fresh` / `stale` / `unknown`) and
timestamps. Stale facts can be identified and reanalyzed. A full rescan
(reconciliation) remains available; incremental updates invalidate only
affected records.

`compute_file_fingerprint()` supports change detection by content hash +
size + mtime.

## 5. Project Snapshots

`ProjectSnapshot` is a versioned, reproducible snapshot:
- snapshot_id, project_id, repository_fingerprint, analysis_version
- created_at, fact_count, categories, completeness
- known_limitations, source_fact_ids

Snapshots are reproducible enough to explain what project state an agent used
during a task. No full Git commit is required.

## 6. Data Models

| Model | Purpose |
|---|---|
| `ProjectFact` | Single evidence-backed fact |
| `ProjectModel` | Structured project model |
| `ProjectSnapshot` | Versioned project snapshot |

## 7. Persistence

PIM facts and snapshots are persisted to SQLite via `PISStore` (additive
migrations v22–v24), layered on the existing ARRC database. Schema v21 is
preserved; no existing tables modified or dropped.

## 8. Limitations

- Freshness invalidation is heuristic (content-hash/mtime based), not
  automatic on every external change
- Snapshots capture fact state at creation time; they are not automatically
  kept in sync with later changes
