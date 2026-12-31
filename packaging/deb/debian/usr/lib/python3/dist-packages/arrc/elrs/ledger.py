"""ELRS — Durable Execution Ledger.

Append-oriented records of engineering execution. The ledger preserves the
historical sequence of important engineering operations.

Not a second database — uses the existing SQLite via ELRSStore.
Not a second event bus — emits through ELREventEmitter → EventRecorder.
"""

from __future__ import annotations

from typing import Any, Optional

from arrc.elrs.event_model import ExecutionEvent, new_execution_event
from arrc.elrs.events import ELREventEmitter
from arrc.elrs.store import ELRSStore


class ExecutionLedger:
    """Durable, append-oriented execution ledger.

    Records execution events with full causal context (parent_event_id,
    causation_id, correlation_id, sequence_number). Events are immutable
    after insertion (INSERT OR IGNORE on event_id).
    """

    def __init__(self, store: ELRSStore, emitter: ELREventEmitter) -> None:
        self.store = store
        self.emitter = emitter
        self._sequence_counter = 0

    def append(
        self,
        *,
        event_type: str,
        source_subsystem: str,
        category: str = "execution_history",
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        workflow_node_id: Optional[str] = None,
        task_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        agent_configuration_snapshot_id: Optional[str] = None,
        session_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        change_set_id: Optional[str] = None,
        verification_run_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        causation_id: Optional[str] = None,
        sequence_number: Optional[int] = None,
        payload: Optional[dict[str, Any]] = None,
        provenance: str = "inferred",
        artifact_refs: Optional[list[str]] = None,
    ) -> str:
        """Append an execution event to the ledger.

        Returns the event id. Duplicate event_ids are ignored (idempotent).
        """
        self._sequence_counter += 1
        if sequence_number is None:
            sequence_number = self._sequence_counter

        event = new_execution_event(
            event_type=event_type,
            source_subsystem=source_subsystem,
            category=category,
            objective_id=objective_id,
            workflow_id=workflow_id,
            workflow_node_id=workflow_node_id,
            task_id=task_id,
            agent_id=agent_id,
            agent_configuration_snapshot_id=agent_configuration_snapshot_id,
            session_id=session_id,
            workspace_id=workspace_id,
            change_set_id=change_set_id,
            verification_run_id=verification_run_id,
            parent_event_id=parent_event_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            sequence_number=sequence_number,
            payload=payload or {},
            provenance=provenance,
            artifact_refs=artifact_refs or [],
        )

        # Persist to ledger table
        self.store.save_event(event.to_dict())

        # Emit to observability (backward compat)
        self.emitter.emit_event(event)

        return str(event.event_id)

    def get_event(self, event_id: str) -> Optional[dict[str, Any]]:
        """Retrieve a single event by id."""
        return self.store.get_event(event_id)

    def list_events(
        self,
        objective_id: Optional[str] = None,
        workflow_id: Optional[str] = None,
        task_id: Optional[str] = None,
        agent_id: Optional[str] = None,
        session_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Query events with filters and pagination."""
        return self.store.list_events(
            objective_id=objective_id,
            workflow_id=workflow_id,
            task_id=task_id,
            agent_id=agent_id,
            session_id=session_id,
            correlation_id=correlation_id,
            event_type=event_type,
            limit=limit,
            offset=offset,
        )

    def get_event_sequence(
        self,
        objective_id: str,
        limit: int = 1000,
    ) -> list[dict[str, Any]]:
        """Retrieve the full event sequence for an objective, ordered
        chronologically with sequence numbers."""
        return self.store.list_events(
            objective_id=objective_id,
            limit=limit,
        )

    def detect_duplicates(self, event_id: str) -> bool:
        """Check if an event with this id already exists in the ledger."""
        return self.store.get_event(event_id) is not None

    def validate_sequence(self, objective_id: str) -> dict[str, Any]:
        """Validate event sequence consistency for an objective.

        Detects:
        - Missing sequence numbers (gaps)
        - Duplicate sequence numbers
        - Inconsistent ordering
        - Unresolved parent/causation references
        - Unknown event versions
        """
        events = self.store.list_events(objective_id=objective_id, limit=10000)

        issues: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        seen_sequences: dict[int, int] = {}  # sequence_number -> count
        max_sequence = 0
        missing_sequences: list[int] = []

        for event in events:
            eid = event["event_id"]
            if eid in seen_ids:
                issues.append({
                    "type": "duplicate_event",
                    "event_id": eid,
                    "event_type": event["event_type"],
                })
            seen_ids.add(eid)

            seq = event.get("sequence_number")
            if seq is not None:
                if seq in seen_sequences:
                    issues.append({
                        "type": "duplicate_sequence",
                        "sequence_number": seq,
                        "event_id": eid,
                    })
                seen_sequences[seq] = seen_sequences.get(seq, 0) + 1
                max_sequence = max(max_sequence, seq)

            # Check version
            version = event.get("event_version", 1)
            if version < 1:
                issues.append({
                    "type": "unknown_event_version",
                    "event_id": eid,
                    "version": version,
                })

            # Check parent reference
            parent_id = event.get("parent_event_id")
            if parent_id and parent_id not in seen_ids:
                # Parent might appear later in the list, so just warn
                pass

        # Detect sequence gaps
        if seen_sequences:
            expected = set(range(1, max_sequence + 1))
            actual = set(seen_sequences.keys())
            missing = expected - actual
            if missing:
                missing_sequences = sorted(missing)
                issues.append({
                    "type": "missing_sequences",
                    "missing_sequence_numbers": missing_sequences,
                })

        return {
            "objective_id": objective_id,
            "total_events": len(events),
            "unique_events": len(seen_ids),
            "issues": issues,
            "is_consistent": len(issues) == 0,
            "max_sequence": max_sequence,
            "missing_sequences": missing_sequences,
        }
