"""ELRS — Execution Audit Engine.

Provides structured investigation, accountability and historical analysis
of execution events. Read-only — does not modify execution state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from arrc.elrs.event_model import ExecutionEvent, EventCategory
from arrc.elrs.store import ELRSStore


@dataclass
class AuditFinding:
    """A single audit finding."""

    finding_id: str
    objective_id: str
    event_id: Optional[str]
    finding_type: str  # gap, inconsistency, unauthorized_action, missing_verification, etc.
    severity: str  # low, medium, high, critical
    description: str
    evidence: list[str] = field(default_factory=list)
    recommended_action: Optional[str] = None


class ExecutionAuditEngine:
    """Investigates and analyzes execution history for accountability."""

    def __init__(self, store: ELRSStore) -> None:
        self.store = store

    def audit_objective(
        self,
        objective_id: str,
    ) -> dict[str, Any]:
        """Perform a comprehensive audit of an objective's execution history.

        Returns:
        - Event summary
        - Gaps and inconsistencies
        - Missing verifications
        - Unauthorized actions
        - Provenance gaps
        - Recommendations
        """
        events = self.store.list_events(objective_id=objective_id, limit=10000)

        findings: list[AuditFinding] = []

        # Check for events without correlation IDs
        for ev in events:
            if not ev.get("correlation_id"):
                findings.append(AuditFinding(
                    finding_id=f"audit-{ev['event_id']}-no-corr",
                    objective_id=objective_id,
                    event_id=ev["event_id"],
                    finding_type="missing_correlation_id",
                    severity="medium",
                    description=f"Event {ev['event_type']} lacks a correlation ID — causal tracing is limited",
                    evidence=[ev["event_id"]],
                    recommended_action="Ensure all events carry correlation IDs for traceability",
                ))

        # Check for unverified changes
        change_events = [e for e in events if e["event_type"] in (
            "workspace.change.recorded",
            "workspace.change_set.created",
            "workspace.integration.performed",
        )]
        verified_run_ids = {
            e.get("verification_run_id") for e in events
            if e["event_type"] == "verification.quality_gate.executed"
            and e.get("verification_run_id")
        }

        for change in change_events:
            # Check if there's verification evidence for this change
            cs_id = change.get("change_set_id")
            if cs_id:
                # Check provenance for this change set linked to verification
                rows = self.store.db.fetchall(
                    """SELECT * FROM elrs_provenance
                       WHERE change_set_id = ? AND verification_evidence_id IS NOT NULL""",
                    (cs_id,),
                )
                if not rows:
                    findings.append(AuditFinding(
                        finding_id=f"audit-{change['event_id']}-no-verification",
                        objective_id=objective_id,
                        event_id=change["event_id"],
                        finding_type="missing_verification",
                        severity="high",
                        description=f"Change set {cs_id} has no linked verification evidence",
                        evidence=[change["event_id"], cs_id],
                        recommended_action="Run CEFS verification against this change set before accepting",
                    ))

        # Check for failed tasks without recovery
        failed_events = [e for e in events if e["event_type"] == "agent.failed"]
        recovery_events = [e for e in events if e["event_type"] in (
            "runtime.recovery.initiated",
            "runtime.recovery.completed",
        )]
        for failed in failed_events:
            # Check if there's a corresponding recovery
            tid = failed.get("task_id")
            has_recovery = any(
                r.get("task_id") == tid or r.get("correlation_id") == failed.get("correlation_id")
                for r in recovery_events
            )
            if not has_recovery:
                findings.append(AuditFinding(
                    finding_id=f"audit-{failed['event_id']}-no-recovery",
                    objective_id=objective_id,
                    event_id=failed["event_id"],
                    finding_type="unrecovered_failure",
                    severity="critical",
                    description=f"Task {tid} failed with no recorded recovery attempt",
                    evidence=[failed["event_id"]],
                    recommended_action="Initiate recovery or mark task as permanently failed",
                ))

        # Check for gaps in sequence
        sequences = [
            e.get("sequence_number") for e in events
            if e.get("sequence_number") is not None
        ]
        if sequences:
            max_seq = max(sequences)
            expected = set(range(1, max_seq + 1))
            actual = set(sequences)
            missing = expected - actual
            if missing:
                findings.append(AuditFinding(
                    finding_id=f"audit-{objective_id}-missing-sequences",
                    objective_id=objective_id,
                    event_id=None,
                    finding_type="missing_sequence_numbers",
                    severity="medium",
                    description=f"{len(missing)} sequence numbers are missing — event history may be incomplete",
                    evidence=[str(s) for s in sorted(missing)],
                    recommended_action="Investigate missing events and ensure all execution paths are instrumented",
                ))

        # Check for unauthorized actions
        auth_required_ops = (
            "file.write", "file.modify", "file.delete",
            "change_set.create", "change_set.integrate",
            "verification.execute", "remediation.perform",
        )
        for ev in events:
            if ev["event_type"] in auth_required_ops:
                # Check if there's an authorization event
                auth_event = any(
                    e for e in events
                    if e.get("correlation_id") == ev.get("correlation_id")
                    and e["event_type"] == "collaboration.decision.accepted"
                )
                if not auth_event:
                    findings.append(AuditFinding(
                        finding_id=f"audit-{ev['event_id']}-no-auth",
                        objective_id=objective_id,
                        event_id=ev["event_id"],
                        finding_type="missing_authorization",
                        severity="high",
                        description=f"Action {ev['event_type']} has no recorded authorization",
                        evidence=[ev["event_id"]],
                        recommended_action="Verify authorization was granted or document retroactive approval",
                    ))

        # Calculate audit score
        total_events = len(events)
        critical_findings = sum(1 for f in findings if f.severity == "critical")
        high_findings = sum(1 for f in findings if f.severity == "high")

        if critical_findings > 0:
            audit_score = 0.0
        elif high_findings > 0:
            audit_score = 0.3
        elif len(findings) > 5:
            audit_score = 0.6
        elif len(findings) > 0:
            audit_score = 0.8
        else:
            audit_score = 1.0

        return {
            "objective_id": objective_id,
            "audit_score": audit_score,
            "total_events": total_events,
            "total_findings": len(findings),
            "critical_findings": critical_findings,
            "high_findings": high_findings,
            "findings": [
                {
                    "finding_id": f.finding_id,
                    "event_id": f.event_id,
                    "finding_type": f.finding_type,
                    "severity": f.severity,
                    "description": f.description,
                    "evidence": f.evidence,
                    "recommended_action": f.recommended_action,
                }
                for f in findings
            ],
            "summary": self._generate_summary(findings, total_events),
        }

    def audit_provenance_gaps(
        self,
        objective_id: str,
    ) -> dict[str, Any]:
        """Identify provenance gaps — actions that cannot be traced to
        their origin."""
        events = self.store.list_events(objective_id=objective_id, limit=10000)

        gaps: list[dict[str, Any]] = []

        for ev in events:
            # Check if event has agent attribution
            if ev.get("agent_id") and not ev.get("agent_configuration_snapshot_id"):
                gaps.append({
                    "event_id": ev["event_id"],
                    "event_type": ev["event_type"],
                    "agent_id": ev.get("agent_id"),
                    "gap": "missing_agent_configuration_snapshot",
                    "severity": "medium",
                })

            # Check if change events have change set references
            if ev["event_type"] in (
                "workspace.change.recorded",
                "workspace.integration.performed",
            ) and not ev.get("change_set_id"):
                gaps.append({
                    "event_id": ev["event_id"],
                    "event_type": ev["event_type"],
                    "gap": "missing_change_set_reference",
                    "severity": "high",
                })

            # Check if verification events have evidence references
            if ev["event_type"] == "verification.quality_gate.executed":
                payload = self._parse_json(ev.get("payload"))
                if not payload.get("evidence_refs"):
                    gaps.append({
                        "event_id": ev["event_id"],
                        "event_type": ev["event_type"],
                        "gap": "missing_evidence_reference",
                        "severity": "high",
                    })

        return {
            "objective_id": objective_id,
            "provenance_gap_count": len(gaps),
            "gaps": gaps,
        }

    def investigate_incident(
        self,
        event_id: str,
    ) -> dict[str, Any]:
        """Investigate a specific event — trace its causes and effects.

        Returns:
        - The event itself
        - Parent/causal chain leading up to it
        - Child events caused by it
        - Related events (same correlation)
        - Timeline context
        """
        event = self.store.get_event(event_id)
        if event is None:
            return {"error": f"Event {event_id} not found"}

        # Get parent chain
        parent_chain: list[dict[str, Any]] = []
        current_parent = event.get("parent_event_id")
        while current_parent:
            parent = self.store.get_event(current_parent)
            if parent:
                parent_chain.append(parent)
                current_parent = parent.get("parent_event_id")
            else:
                break

        # Get child events
        child_events = self.store.db.fetchall(
            "SELECT * FROM elrs_execution_events WHERE parent_event_id = ?",
            (event_id,),
        )

        # Get related events (same correlation)
        related = []
        corr_id = event.get("correlation_id")
        if corr_id:
            related = self.store.list_events(
                correlation_id=corr_id,
                limit=100,
            )

        return {
            "event": event,
            "parent_chain": parent_chain[::-1],  # root first
            "child_events": [dict(r) for r in child_events],
            "related_events": related,
            "investigation_summary": {
                "event_type": event["event_type"],
                "source_subsystem": event["source_subsystem"],
                "timestamp": event["timestamp"],
                "agent_id": event.get("agent_id"),
                "task_id": event.get("task_id"),
                "has_parent": bool(event.get("parent_event_id")),
                "has_children": len(child_events) > 0,
                "correlation_id": corr_id,
            },
        }

    def _generate_summary(
        self,
        findings: list[AuditFinding],
        total_events: int,
    ) -> str:
        if not findings:
            return "No audit findings — execution history appears complete and consistent."

        critical = sum(1 for f in findings if f.severity == "critical")
        high = sum(1 for f in findings if f.severity == "high")
        medium = sum(1 for f in findings if f.severity == "medium")

        parts = []
        if critical:
            parts.append(f"{critical} critical")
        if high:
            parts.append(f"{high} high")
        if medium:
            parts.append(f"{medium} medium")

        return f"{len(findings)} finding(s) across {total_events} events: " + ", ".join(parts) + "."

    @staticmethod
    def _parse_json(value: Any) -> Any:
        if value is None or value == "":
            return {}
        if isinstance(value, dict):
            return value
        try:
            import json
            return json.loads(value)
        except (ValueError, TypeError):
            return {}
