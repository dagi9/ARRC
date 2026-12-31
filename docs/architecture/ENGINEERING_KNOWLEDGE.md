# Engineering Knowledge & Decision System (EKDS)

**Project:** swarm_gateway (ARRC)
**Subsystem:** PIS — EKDS capability
**Status:** Implemented (NG2 Prompt 1)

## 1. Purpose

EKDS preserves engineering information that cannot be reliably rediscovered
from source code alone: architectural decisions, project conventions, known
limitations, engineering lessons, and reusable patterns.

Knowledge does not become authoritative merely because an agent wrote it.
Records require explicit verification/confirmation before they are treated as
project guidance.

## 2. Knowledge Categories

| Category | Purpose |
|---|---|
| `architectural_decision` | Decision, context, alternatives, rationale, consequences |
| `project_convention` | Coding conventions, naming, directory organization |
| `known_limitation` | Technical debt, known bugs, compatibility constraints |
| `engineering_lesson` | Previous failure, root cause, resolution, evidence |
| `reusable_pattern` | Established implementation patterns, approved approaches |

## 3. Knowledge Lifecycle

`KnowledgeLifecycle` states:
- `proposed` — newly created, not yet authoritative
- `verified` — independently verified
- `confirmed` — human/architect confirmed
- `superseded` — replaced by a newer record
- `deprecated` — still present but outdated
- `rejected` — explicitly rejected

Only `verified` and `confirmed` are authoritative.

## 4. Provenance

`KnowledgeProvenance` records:
- Author (agent_id or human)
- Source task and source execution
- Supporting evidence
- Creation time, verification time
- Confidence, applicable scope

Every record is traceable to the engineering work that produced it.

## 5. Conflict Management

Conflicting knowledge is never silently overwritten:
- A confirmed/verified record cannot be overwritten by a merely proposed one
- Conflicts are recorded as `KnowledgeConflict` (pending / resolved /
  irreconcilable) with a description
- `supersede_knowledge()` replaces a record only when the new record may
  overwrite the old (`can_be_overwritten_by`); otherwise a conflict is
  recorded and the original stays authoritative

## 6. Retrieval

`KnowledgeQuery` supports bounded retrieval:
- Filter by project, category, lifecycle, tags, search text
- `authoritative_only` to return only verified/confirmed records
- Configurable limit (default 20); truncation reported

Results are ranked by insertion order (most recent first); relevance ranking
can be added in a later milestone.

## 7. Data Models

| Model | Purpose |
|---|---|
| `KnowledgeRecord` | Single engineering knowledge record |
| `KnowledgeProvenance` | Where a record came from |
| `KnowledgeConflict` | Detected conflict between two records |
| `KnowledgeQuery` | Bounded retrieval query |
| `KnowledgeResult` | Bounded retrieval result |

## 8. Persistence

Knowledge records and conflicts are persisted to SQLite via `PISStore`
(additive migrations v25), layered on the existing ARRC database.

## 9. Limitations

- Retrieval uses keyword/field matching, not semantic search
- No vector database or external embedding service
- Conflict resolution requires manual/intervention (pending state)
