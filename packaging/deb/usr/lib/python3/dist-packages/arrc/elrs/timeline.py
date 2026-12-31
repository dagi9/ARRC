"""ELRS — Execution Timeline and Reconstruction.

Reconstructs chronological and causal execution timelines from ledger events.

Distinguishes:
- Fully reconstructed state (all events present, consistent)
- Partially reconstructed state (some events missing)
- Inferred state (gaps filled with best-effort inference, marked as such)
- Unavailable state (insufficient data to reconstruct)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.elrs.event_model import ExecutionEvent, EventCategory
from arrc.elrs.store import ELRSStore


@dataclass
class TimelineEntry:
    """A single entry in an execution timeline."""

    event_id: str
    event_type: str
    category: str
    timestamp: str
    source_subsystem: str
    sequence_number: Optional[int]
    task_id: Optional[str]
    agent_id: Optional[str]
    objective_id: Optional[str]
    workflow_id: Optional[str]
    parent_event_id: Optional[str]
    causation_id: Optional[str]
    correlation_id: Optional[str]
    payload: dict[str, Any]
    provenance: str
    is_inferred: bool = False
    inference_reason: Optional[str] = None


@dataclass
class ReconstructionQuality:
    """Quality assessment of a reconstruction."""

    level: str  # "fully_reconstructed", "partially_reconstructed", "inferred", "unavailable"
    confidence: float  # 0.0 to 1.0
    missing_events: list[str] = field(default_factory=list)
    unresolved_references: list[str] = field(default_factory=list)
    inferred_entries: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def is_fully_reconstructed(self) -> bool:
        return self.level == "fully_reconstructed"

    def has_uncertainty(self) -> bool:
        return self.level != "fully_reconstructed"


@dataclass
class ExecutionTimeline:
    """A reconstructed execution timeline for an objective or session."""

    objective_id: str
    session_id: Optional[str]
    entries: list[TimelineEntry] = field(default_factory=list)
    quality: ReconstructionQuality = field(
        default_factory=lambda: ReconstructionQuality(
            level="unavailable", confidence=0.0
        )
    )
    causal_chains: dict[str, list[str]] = field(default_factory=dict)
    # event_id -> [child_event_ids]


class ExecutionTimelineService:
    """Builds chronological and causal execution timelines."""

    def __init__(self, store: ELRSStore) -> None:
        self.store = store

    def get_chronological_timeline(
        self,
        objective_id: str,
        limit: int = 1000,
    ) -> ExecutionTimeline:
        """Build a chronological timeline answering: 'What happened, and when?'

        Events are ordered by timestamp, then sequence_number.
        """
        events = self.store.list_events(
            objective_id=objective_id,
            limit=limit,
        )

        entries: list[TimelineEntry] = []
        for ev in events:
            entries.append(
                TimelineEntry(
                    event_id=ev["event_id"],
                    event_type=ev["event_type"],
                    category=ev.get("category", "execution_history"),
                    timestamp=ev["timestamp"],
                    source_subsystem=ev["source_subsystem"],
                    sequence_number=ev.get("sequence_number"),
                    task_id=ev.get("task_id"),
                    agent_id=ev.get("agent_id"),
                    objective_id=ev.get("objective_id"),
                    workflow_id=ev.get("workflow_id"),
                    parent_event_id=ev.get("parent_event_id"),
                    causation_id=ev.get("causation_id"),
                    correlation_id=ev.get("correlation_id"),
                    payload=self._parse_json_field(ev.get("payload")),
                    provenance=ev.get("provenance", "inferred"),
                )
            )

        session_id = entries[0].payload.get("session_id") if entries else None
        # Try to get session_id from first event's session field
        if events and events[0].get("session_id"):
            session_id = events[0]["session_id"]

        timeline = ExecutionTimeline(
            objective_id=objective_id,
            session_id=session_id,
            entries=entries,
        )

        # Assess reconstruction quality
        timeline.quality = self._assess_quality(events, entries)

        return timeline

    def get_causal_timeline(
        self,
        objective_id: str,
        limit: int = 1000,
    ) -> ExecutionTimeline:
        """Build a causal timeline answering: 'Why did this happen, and what caused it?'

        Uses parent_event_id, causation_id, and correlation_id to build
        causal chains. Does not assume timestamp order proves causality.
        """
        events = self.store.list_events(
            objective_id=objective_id,
            limit=limit,
        )

        entries: list[TimelineEntry] = []
        causal_chains: dict[str, list[str]] = {}  # parent_id -> [child_ids]
        event_by_id: dict[str, dict[str, Any]] = {}

        for ev in events:
            event_by_id[ev["event_id"]] = ev
            parent_id = ev.get("parent_event_id")
            if parent_id:
                causal_chains.setdefault(parent_id, []).append(ev["event_id"])

            entries.append(
                TimelineEntry(
                    event_id=ev["event_id"],
                    event_type=ev["event_type"],
                    category=ev.get("category", "execution_history"),
                    timestamp=ev["timestamp"],
                    source_subsystem=ev["source_subsystem"],
                    sequence_number=ev.get("sequence_number"),
                    task_id=ev.get("task_id"),
                    agent_id=ev.get("agent_id"),
                    objective_id=ev.get("objective_id"),
                    workflow_id=ev.get("workflow_id"),
                    parent_event_id=ev.get("parent_event_id"),
                    causation_id=ev.get("causation_id"),
                    correlation_id=ev.get("correlation_id"),
                    payload=self._parse_json_field(ev.get("payload")),
                    provenance=ev.get("provenance", "inferred"),
                )
            )

        session_id = events[0].get("session_id") if events else None

        timeline = ExecutionTimeline(
            objective_id=objective_id,
            session_id=session_id,
            entries=entries,
            causal_chains=causal_chains,
        )

        timeline.quality = self._assess_quality(events, entries)

        return timeline

    def reconstruct_execution_state(
        self,
        objective_id: str,
    ) -> dict[str, Any]:
        """Reconstruct the current execution state for an objective.

        Returns a structured representation identifying:
        - Completed tasks
        - In-progress tasks
        - Failed tasks
        - Verified changes
        - Unverified changes
        - Pending handoffs
        - Current workspace revisions
        - Outstanding blockers
        - Required dependencies
        - Eligible resume points

        Never fabricates missing data — returns explicit uncertainty.
        """
        events = self.store.list_events(objective_id=objective_id, limit=10000)

        completed_tasks: set[str] = set()
        in_progress_tasks: set[str] = set()
        failed_tasks: set[str] = set()
        verified_changes: list[str] = []
        unverified_changes: list[str] = []
        pending_handoffs: list[str] = []
        blockers: list[str] = []
        resume_points: list[str] = []

        for ev in events:
            etype = ev["event_type"]
            payload = self._parse_json_field(ev.get("payload"))
            tid = ev.get("task_id")

            if etype == "workflow.node.completed":
                if tid:
                    completed_tasks.add(tid)
            elif etype == "workflow.node.started":
                if tid:
                    in_progress_tasks.add(tid)
            elif etype == "agent.failed":
                if tid:
                    failed_tasks.add(tid)
                    in_progress_tasks.discard(tid)
            elif etype == "verification.quality_gate.executed":
                status = payload.get("status", "unknown")
                if status == "passed":
                    verified_changes.append(ev["event_id"])
                else:
                    unverified_changes.append(ev["event_id"])
            elif etype == "agent.handoff":
                pending_handoffs.append(ev["event_id"])
            elif etype == "workflow.blocked":
                blockers.append(ev["event_id"])
            elif etype == "checkpoint.created":
                resume_points.append(ev["event_id"])

        # Remove completed from in-progress
        in_progress_tasks -= completed_tasks

        # Assess completeness
        total_events = len(events)
        has_checkpoints = len(resume_points) > 0
        has_verification = len(verified_changes) > 0 or len(unverified_changes) > 0

        if total_events == 0:
            completeness = "unavailable"
            confidence = 0.0
        elif has_checkpoints and has_verification:
            completeness = "fully_reconstructed"
            confidence = 0.9
        elif has_checkpoints or has_verification:
            completeness = "partially_reconstructed"
            confidence = 0.6
        else:
            completeness = "inferred"
            confidence = 0.3

        return {
            "objective_id": objective_id,
            "reconstruction_quality": completeness,
            "confidence": confidence,
            "completed_tasks": sorted(completed_tasks),
            "in_progress_tasks": sorted(in_progress_tasks),
            "failed_tasks": sorted(failed_tasks),
            "verified_changes": verified_changes,
            "unverified_changes": unverified_changes,
            "pending_handoffs": pending_handoffs,
            "outstanding_blockers": blockers,
            "eligible_resume_points": resume_points,
            "total_events_recorded": total_events,
            "limitations": self._identify_limitations(events),
        }

    def _assess_quality(
        self,
        events: list[dict[str, Any]],
        entries: list[TimelineEntry],
    ) -> ReconstructionQuality:
        """Assess the quality of a reconstruction."""

        if not events:
            return ReconstructionQuality(
                level="unavailable",
                confidence=0.0,
                limitations=["No events recorded for this objective"],
            )

        missing: list[str] = []
        unresolved: list[str] = []
        inferred: list[str] = []
        limitations: list[str] = []

        # Check for unresolved parent references
        event_ids = {e["event_id"] for e in events}
        for ev in events:
            parent_id = ev.get("parent_event_id")
            if parent_id and parent_id not in event_ids:
                unresolved.append(parent_id)

        # Check for gaps in sequence numbers
        sequences = [
            e.get("sequence_number")
            for e in events
            if e.get("sequence_number") is not None
        ]
        if sequences:
            max_seq = max(sequences)
            expected = set(range(1, max_seq + 1))
            actual = set(sequences)
            missing_seqs = expected - actual
            if missing_seqs:
                missing.extend([f"sequence_{s}" for s in sorted(missing_seqs)])

        # Determine quality level
        if not missing and not unresolved:
            level = "fully_reconstructed"
            confidence = 0.95
        elif missing or unresolved:
            if len(missing) + len(unresolved) < len(events) * 0.3:
                level = "partially_reconstructed"
                confidence = 0.7
            else:
                level = "inferred"
                confidence = 0.4
                limitations.append(
                    "Significant gaps in event history — reconstruction is partially inferred"
                )
        else:
            level = "partially_reconstructed"
            confidence = 0.5

        return ReconstructionQuality(
            level=level,
            confidence=confidence,
            missing_events=missing,
            unresolved_references=unresolved,
            inferred_entries=inferred,
            limitations=limitations,
        )

    def _identify_limitations(self, events: list[dict[str, Any]]) -> list[str]:
        """Identify explicit limitations in the reconstruction."""
        limitations: list[str] = []

        # Check for events with inferred provenance
        inferred_count = sum(
            1 for e in events if e.get("provenance") == "inferred"
        )
        if inferred_count > 0:
            limitations.append(
                f"{inferred_count} events have inferred provenance (not directly observed)"
            )

        # Check for missing agent configuration snapshots
        no_config = sum(
            1 for e in events
            if e.get("agent_id") and not e.get("agent_configuration_snapshot_id")
        )
        if no_config > 0:
            limitations.append(
                f"{no_config} agent events lack configuration snapshot references"
            )

        # Check for events without correlation IDs
        no_correlation = sum(
            1 for e in events if not e.get("correlation_id")
        )
        if no_correlation > 0:
            limitations.append(
                f"{no_correlation} events lack correlation IDs (causal tracing limited)"
            )

        return limitations

    @staticmethod
    def _parse_json_field(value: Any) -> Any:
        if value is None or value == "":
            return {}
        if isinstance(value, dict):
            return value
        try:
            import json

            return json.loads(value)
        except (ValueError, TypeError):
            return {}
