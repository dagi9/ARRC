# Project Intelligence System (PIS)

**Project:** swarm_gateway (ARRC)
**Milestone:** NG2 — Project Intelligence & Agent Capabilities (Prompt 1 of 2)
**Subsystem:** PIS (short name: `pis`)
**Status:** Implemented and tested (NG2 Prompt 1)

## 1. Purpose

PIS gives ARRC an evidence-backed understanding of software projects. Instead
of agents searching through files blindly, ARRC develops a structured model of
what a project contains, how it is organized, where functionality lives, how
components depend on each other, which interfaces a change affects, which tests
are relevant, which conventions the project follows, and which technical
decisions have already been made.

This knowledge is reusable across engineering tasks and is a foundational
intelligence subsystem for the future M-Ma'ed collective engineering system.

PIS comprises three coordinated capabilities within one subsystem (not three
independent databases):

| Capability | Responsibility |
|---|---|
| CIS — Codebase Intelligence | Repository discovery, static analysis, dependency analysis, repository maps |
| PIM — Project Intelligence Model | Structured, evidence-backed project model with provenance, confidence, freshness, snapshots |
| EKDS — Engineering Knowledge & Decision System | Architectural decisions, project conventions, known limitations, lessons, reusable patterns, with lifecycle and conflict management |

## 2. Architectural Context

```
                    PROJECT INTELLIGENCE SYSTEM
                                |
              +-----------------+-----------------+
              |                 |                 |
              v                 v                 v
             CIS               PIM              EKDS
        Code Discovery     Project Model     Knowledge & Decisions
              |                 |                 |
              +-----------------+-----------------+
                                |
                                v
                     PROJECT INTELLIGENCE API
                                |
               +----------------+----------------+
               |                |                |
               v                v                v
          Orchestrator        AWE             Agents
          Integration      Integration      Integration
```

- The existing ARRC Core Orchestrator remains the central execution and
  coordination authority. PIS is a read-mostly intelligence service consulted
  by the Orchestrator, AWE, and agents.
- No second Orchestrator, MCP server, or inference gateway is introduced.
- LiteLLM remains the sole inference gateway ($0 policy). PIS does not require
  an LLM call for deterministic repository discovery.
- Kilo owns the persistent stdio MCP connection; PIS does not launch an MCP
  process.
- Redis and SQLite remain the infrastructure foundations. PIS durable state
  lives in SQLite.

## 3. What Is Implemented (NG2 Prompt 1)

- `arrc/intelligence/__init__.py` — package entry point
- `arrc/intelligence/cis.py` — Codebase Intelligence: discovery, safety,
  Python AST analysis, partial JS/TS analysis, dependency analysis,
  repository maps, scanner orchestrator
- `arrc/intelligence/pim.py` — Project Intelligence Model: `ProjectFact`,
  `ProjectModel`, `ProjectSnapshot`, provenance, confidence, freshness
- `arrc/intelligence/ekds.py` — Engineering Knowledge & Decision System:
  `KnowledgeRecord`, lifecycle, conflict management, bounded retrieval
- `arrc/intelligence/store.py` — SQLite persistence (additive migrations
  v22–v26) layered on the existing ARRC database (schema v21 preserved)
- `arrc/intelligence/api.py` — Project Intelligence API: discovery, analysis,
  structure queries, impact analysis, PIM facts, EKDS knowledge, task-relevant
  context retrieval, event emission
- Tests: `tests/test_ng2_pis.py` (real temporary repositories, real SQLite)

## 4. What Is NOT Implemented (deferred to later milestones)

- ACTIS, ACS, IES, AWE, M-Ma'ed, EWIS, CEFS, ELRS replay
- Full semantic compiler for every language
- Vector database or external embedding service
- Full continuous verification orchestration
- Execution replay engine
- Complete next-generation Desktop

## 5. Constraints Preserved

- One central Orchestrator
- One primary ARRC MCP server
- Maximum seven agents (6 workers + Orchestrator)
- LiteLLM sole inference gateway; no paid fallback; no direct NVIDIA NIM calls
- No Docker or Kubernetes
- Redis + SQLite infrastructure; no second database
- No destructive database migrations; existing ARRC 2.2.0 data preserved
- No commits or pushes
