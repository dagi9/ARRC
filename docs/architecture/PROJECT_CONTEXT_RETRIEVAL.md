# Project Context Retrieval

**Project:** swarm_gateway (ARRC)
**Subsystem:** PIS — context retrieval
**Status:** Implemented (NG2 Prompt 1)

## 1. Purpose

`get_context_for_task()` provides the right project context for an
engineering task, within a configurable budget. It prioritizes useful
evidence over maximum information volume and never dumps the whole PIM into
agent context.

## 2. Input

| Field | Description |
|---|---|
| project_id | Target project |
| objective | Engineering task description |
| context_budget | Max results per category (default 8, max 50) |
| relevant_files | Files already known to be relevant |
| relevant_symbols | Symbols already known to be relevant |

## 3. Output

| Field | Description |
|---|---|
| symbols | Matched symbols (name, type, file, line, confidence, relevance) |
| facts | Matched project facts (key, category, value, verification, freshness) |
| project_overview | Bounded project facts |
| relevant_tests | Test files related to provided files |
| relevant_files | Echo of provided relevant files |
| warnings | Uncertainty/stale-data warnings |
| context_budget | The applied budget |
| truncated | Whether results were truncated |

## 4. Method (deterministic, no LLM required)

- Matches objective keywords against symbol names, fact keys, and project
  facts
- Retrieves relevant tests for provided files (basename matching)
- Returns bounded results within `context_budget`
- Emits warnings when nothing matches, facts are stale, or facts are
  unverified

No model inference is required for basic context retrieval. Model inference
is used only where it provides measurable value, through the existing
LiteLLM gateway.

## 5. Design Principles

- Bounded outputs (pagination/explicit limits)
- No unrestricted filesystem access through PIS
- Distinguishes current state, historical state, unavailable data, stale
  data, unverified data (via freshness + verification_status fields)
- Deterministic; reproducible for the same inputs

## 6. Limitations

- Keyword matching, not semantic retrieval
- Relevance ranking is basic; can be improved later
