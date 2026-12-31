# Agent Communication Protocol

**Project:** swarm_gateway (ARRC)
**Subsystem:** M-Ma'ed (mmaed)
**File:** `arrc/mmaed/communication.py`

## Overview

Typed communication protocol that replaces unrestricted conversational
messaging. Messages are categorized, routed, and permission-bounded.

## MessageCategory

| Category | Purpose |
|---|---|
| task_update | Report task progress |
| finding | Share a discovery or finding |
| question | Ask a question |
| clarification_request | Request clarification |
| decision_proposal | Propose a technical decision |
| decision_response | Respond to a decision proposal |
| dependency_notification | Notify of dependency status |
| blocker | Report a blocker |
| handoff | Hand off work to another agent |
| review_request | Request review of work |
| review_feedback | Provide review feedback |
| completion_report | Report task completion |
| escalation | Escalate to Orchestrator |

## MessageAudience

| Audience | Description |
|---|---|
| DIRECT | To a specific agent |
| TEAM | To all session members |
| SESSION | Session-wide announcement |
| ORCHESTRATOR | To the Orchestrator |

## MessageStatus

| Status | Description |
|---|---|
| SUBMITTED | Message submitted |
| DELIVERED | Message delivered |
| READ | Message read |
| ACKNOWLEDGED | Message acknowledged |
| EXPIRED | Message expired |
| BLOCKED | Message blocked |

## CollectiveMessage

| Field | Type | Description |
|---|---|---|
| message_id | str | Unique message ID |
| session_id | SessionID | Owning session |
| sender_agent_id | AgentID | Sender |
| recipient_agent_id | AgentID | Direct recipient (nullable) |
| audience | MessageAudience | Who should receive |
| message_type | MessageCategory | Message category |
| associated_task | str | Related task ID (nullable) |
| content | str | Message content |
| evidence_references | list[str] | Evidence references |
| priority | int | Priority 1–10 (higher = more urgent) |
| timestamp | str | ISO-8601 timestamp |
| correlation_id | str | Correlation ID for tracing |
| status | MessageStatus | Message status |
| metadata | dict | Additional metadata |

## CommunicationProtocol

### Limits

| Limit | Value |
|---|---|
| MAX_MESSAGE_SIZE | 4,096 characters |
| MAX_MESSAGE_RATE | 30 messages/minute per agent |
| RATE_WINDOW_SECONDS | 60 |
| MAX_HISTORY_RETRIEVAL | 100 messages |

### Methods

| Method | Description |
|---|---|
| submit(sender, recipient, audience, type, content, ...) | Submit a message (enforces limits) |
| get_message(message_id) | Retrieve a message |
| get_messages_for_agent(agent_id, limit) | Get messages for an agent |
| get_messages_for_task(task_id, limit) | Get messages for a task |
| mark_delivered(message_id) | Mark as delivered |
| mark_acknowledged(message_id) | Mark as acknowledged |
| count_by_category() | Count messages by category |
| count_by_agent(agent_id) | Count messages from an agent |

### Enforcement

- Size limit: messages > 4,096 chars are rejected
- Rate limit: > 30 messages/minute per agent are rejected
- Duplicate detection: identical content is rejected
- Bounded retrieval: max 100 messages per query
- Agents cannot broadcast every message to everyone

### Routing Rules

- DIRECT: only sender and recipient see it
- TEAM: all active session members see it
- SESSION: all session members see it
- ORCHESTRATOR: only the Orchestrator sees it

---
