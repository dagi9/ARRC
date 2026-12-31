"""M-Ma'ed — Coordination intelligence.

Detects coordination problems and provides actionable signals to the
Orchestrator. Recommends or reports — never executes changes autonomously.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.engineering.identifiers import AgentID, SessionID, TaskID


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class CoordinationIssueType(str, Enum):
    """Types of coordination issues detected by M-Ma'ed."""

    STALLED_ASSIGNMENT = "stalled_assignment"
    MISSING_HANDOFF = "missing_handoff"
    UNRESOLVED_BLOCKER = "unresolved_blocker"
    CONTRADICTORY_FINDINGS = "contradictory_findings"
    DEPENDENCY_DEADLOCK = "dependency_deadlock"
    DUPLICATED_EFFORT = "duplicated_effort"
    MISSING_CONTEXT = "missing_context"
    EXCESSIVE_COMMUNICATION = "excessive_communication"
    ABANDONED_ASSIGNMENT = "abandoned_assignment"
    UNBALANCED_WORKLOAD = "unbalanced_workload"


class CoordinationSeverity(str, Enum):
    """Severity of a coordination issue."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class CoordinationIssue:
    """A detected coordination issue."""

    issue_id: str
    session_id: SessionID
    issue_type: CoordinationIssueType
    severity: CoordinationSeverity
    description: str
    affected_agents: list[AgentID] = field(default_factory=list)
    affected_tasks: list[TaskID] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    detected_at: str = field(default_factory=_now)
    acknowledged: bool = False
    resolved: bool = False
    resolution_notes: Optional[str] = None


@dataclass
class CoordinationSignal:
    """A coordination recommendation or report to the Orchestrator."""

    signal_id: str
    session_id: SessionID
    signal_type: str  # e.g., "reassign", "notify", "clarify", "reduce_parallelism", "escalate"
    target_agent: Optional[AgentID] = None
    target_task: Optional[TaskID] = None
    description: str = ""
    rationale: str = ""
    priority: int = 5  # 1-10
    requires_orchestrator_action: bool = True
    created_at: str = field(default_factory=_now)
    acknowledged: bool = False


class CoordinationIntelligence:
    """Analyzes session state to detect coordination problems.

    Operates on session data (ownership records, communication, context,
    decisions) and produces structured signals for the Orchestrator.
    """

    def __init__(self, session_id: SessionID) -> None:
        self.session_id = session_id
        self._issues: dict[str, CoordinationIssue] = {}
        self._signals: dict[str, CoordinationSignal] = {}

    def detect_stalled_assignments(
        self,
        ownership_records: dict[str, Any],
        max_stall_seconds: float = 3600.0,
    ) -> list[CoordinationSignal]:
        """Detect assignments that have been in a non-terminal state too long."""
        signals = []
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        for tid, record in ownership_records.items():
            state = record.get("state", "")
            if state in ("completed", "failed", "cancelled"):
                continue
            updated_at = record.get("updated_at", "")
            if not updated_at:
                continue
            try:
                updated = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                continue
            age_seconds = (now - updated).total_seconds()
            if age_seconds > max_stall_seconds:
                signal = CoordinationSignal(
                    signal_id=f"signal-stalled-{tid}",
                    session_id=self.session_id,
                    signal_type="reassign",
                    target_agent=AgentID(record.get("primary_owner", "")) if record.get("primary_owner") else None,
                    target_task=TaskID(tid),
                    description=f"Task {tid} stalled in {state} for {age_seconds:.0f}s",
                    rationale="No progress detected within stall threshold",
                    priority=7,
                    requires_orchestrator_action=True,
                )
                signals.append(signal)
                self._signals[signal.signal_id] = signal
        return signals

    def detect_dependency_deadlocks(
        self,
        ownership_records: dict[str, Any],
    ) -> list[CoordinationSignal]:
        """Detect circular or unresolvable dependency chains."""
        signals = []
        # Build dependency graph
        deps: dict[str, list[str]] = {}
        for tid, record in ownership_records.items():
            task_deps = record.get("dependencies", [])
            deps[tid] = task_deps

        # Simple cycle detection via DFS
        visited: set[str] = set()
        rec_stack: set[str] = set()

        def has_cycle(node: str) -> bool:
            visited.add(node)
            rec_stack.add(node)
            for dep in deps.get(node, []):
                if dep not in visited:
                    if has_cycle(dep):
                        return True
                elif dep in rec_stack:
                    return True
            rec_stack.discard(node)
            return False

        for tid in deps:
            if tid not in visited:
                if has_cycle(tid):
                    signal = CoordinationSignal(
                        signal_id=f"signal-deadlock-{tid}",
                        session_id=self.session_id,
                        signal_type="escalate",
                        target_task=TaskID(tid),
                        description=f"Dependency deadlock detected involving task {tid}",
                        rationale="Circular dependency chain prevents progress",
                        priority=9,
                        requires_orchestrator_action=True,
                    )
                    signals.append(signal)
                    self._signals[signal.signal_id] = signal
                    break  # report one deadlock at a time
        return signals

    def detect_unresolved_blockers(
        self,
        ownership_records: dict[str, Any],
    ) -> list[CoordinationSignal]:
        """Detect tasks that are blocked with no clear resolution path."""
        signals = []
        for tid, record in ownership_records.items():
            if record.get("state") != "blocked":
                continue
            signal = CoordinationSignal(
                signal_id=f"signal-blocked-{tid}",
                session_id=self.session_id,
                signal_type="notify",
                target_agent=AgentID(record.get("primary_owner", "")) if record.get("primary_owner") else None,
                target_task=TaskID(tid),
                description=f"Task {tid} is blocked",
                rationale="Task has been blocked; dependency or external resolution needed",
                priority=6,
                requires_orchestrator_action=True,
            )
            signals.append(signal)
            self._signals[signal.signal_id] = signal
        return signals

    def detect_contradictory_findings(
        self,
        context_entries: dict[str, Any],
    ) -> list[CoordinationSignal]:
        """Detect conflicting context entries on the same key."""
        signals = []
        # Group by key, look for contradictory verification statuses
        by_key: dict[str, list[dict[str, Any]]] = {}
        for eid, entry in context_entries.items():
            key = entry.get("key", "")
            by_key.setdefault(key, []).append(entry)

        for key, entries in by_key.items():
            verified = [e for e in entries if e.get("verification_status") == "verified"]
            rejected = [e for e in entries if e.get("verification_status") == "rejected"]
            if verified and rejected:
                signal = CoordinationSignal(
                    signal_id=f"signal-conflict-{key}",
                    session_id=self.session_id,
                    signal_type="clarify",
                    description=f"Contradictory findings for context key '{key}'",
                    rationale="Verified and rejected entries exist for the same key",
                    priority=8,
                    requires_orchestrator_action=True,
                )
                signals.append(signal)
                self._signals[signal.signal_id] = signal
        return signals

    def detect_duplicated_effort(
        self,
        ownership_records: dict[str, Any],
    ) -> list[CoordinationSignal]:
        """Detect multiple agents assigned to the same responsibility."""
        signals = []
        responsibility_owners: dict[str, list[str]] = {}
        for tid, record in ownership_records.items():
            resp = record.get("responsibility", "")
            owner = record.get("primary_owner")
            if resp and owner:
                responsibility_owners.setdefault(resp, []).append((tid, owner))

        for resp, assignments in responsibility_owners.items():
            if len(assignments) > 1:
                tids = [a[0] for a in assignments]
                signal = CoordinationSignal(
                    signal_id=f"signal-duplicate-{resp[:20]}",
                    session_id=self.session_id,
                    signal_type="reduce_parallelism",
                    description=f"Duplicated effort: responsibility '{resp}' assigned to {len(assignments)} tasks",
                    rationale="Multiple agents may be working on the same responsibility",
                    priority=5,
                    requires_orchestrator_action=True,
                )
                signals.append(signal)
                self._signals[signal.signal_id] = signal
        return signals

    def detect_unbalanced_workload(
        self,
        ownership_records: dict[str, Any],
    ) -> list[CoordinationSignal]:
        """Detect agents with significantly more or fewer active tasks."""
        signals = []
        agent_task_count: dict[str, int] = {}
        for record in ownership_records.values():
            owner = record.get("primary_owner")
            state = record.get("state", "")
            if owner and state in ("assigned", "accepted", "in_progress"):
                agent_task_count[owner] = agent_task_count.get(owner, 0) + 1

        if not agent_task_count:
            return signals

        max_tasks = max(agent_task_count.values())
        min_tasks = min(agent_task_count.values())

        if max_tasks > min_tasks + 2 and max_tasks > 3:
            overloaded = [a for a, c in agent_task_count.items() if c == max_tasks]
            underloaded = [a for a, c in agent_task_count.items() if c == min_tasks]
            signal = CoordinationSignal(
                signal_id=f"signal-workload-{self.session_id}",
                session_id=self.session_id,
                signal_type="rebalance",
                description=f"Unbalanced workload: max {max_tasks} tasks vs min {min_tasks}",
                rationale="Some agents may be overloaded while others have capacity",
                priority=4,
                requires_orchestrator_action=True,
            )
            signals.append(signal)
            self._signals[signal.signal_id] = signal
        return signals

    def analyze_all(
        self,
        ownership_records: dict[str, Any],
        context_entries: Optional[dict[str, Any]] = None,
        max_stall_seconds: float = 3600.0,
    ) -> list[CoordinationSignal]:
        """Run all coordination analyses and return all signals."""
        signals = []
        signals.extend(self.detect_stalled_assignments(ownership_records, max_stall_seconds))
        signals.extend(self.detect_dependency_deadlocks(ownership_records))
        signals.extend(self.detect_unresolved_blockers(ownership_records))
        signals.extend(self.detect_duplicated_effort(ownership_records))
        signals.extend(self.detect_unbalanced_workload(ownership_records))
        if context_entries:
            signals.extend(self.detect_contradictory_findings(context_entries))
        return signals

    def get_issues(self) -> list[CoordinationIssue]:
        return list(self._issues.values())

    def get_signals(self) -> list[CoordinationSignal]:
        return list(self._signals.values())

    def acknowledge_signal(self, signal_id: str) -> bool:
        signal = self._signals.get(signal_id)
        if signal is None:
            return False
        signal.acknowledged = True
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": str(self.session_id),
            "issues": [i.__dict__ for i in self._issues.values()],
            "signals": [s.__dict__ for s in self._signals.values()],
            "signal_count": len(self._signals),
        }
