"""CEFS service adapter for Desktop integration.

Connects Desktop to the NG5 Prompt 1 CEFS (Continuous Engineering
Feedback System) subsystem. Provides read-only access to verification
plans, quality gates, evidence, failures, feedback, and remediation.

Does not duplicate CEFS verification logic — CEFS determines quality
outcomes; Desktop only displays them.
"""

from __future__ import annotations

from typing import Optional

from arrc.persistence.database import get_db
from arrc.cefs.store import CEFStore


class CEFSAdapter:
    """Read-only adapter for CEFS verification data."""

    def __init__(self) -> None:
        self._db = get_db()
        self._store = CEFStore(self._db)

    # ------------------------------------------------------------------
    # Verification plans
    # ------------------------------------------------------------------

    def list_plans(
        self,
        objective_id: Optional[str] = None,
        project_id: Optional[str] = None,
    ) -> list[dict]:
        """List verification plans."""
        try:
            return self._store.list_plans(objective_id=objective_id, project_id=project_id)
        except Exception:
            return []

    def get_plan(self, plan_id: str) -> Optional[dict]:
        """Get a verification plan by ID."""
        try:
            return self._store.get_plan(plan_id)
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Verification evidence
    # ------------------------------------------------------------------

    def list_evidence(
        self,
        run_id: Optional[str] = None,
        evidence_id: Optional[str] = None,
    ) -> list[dict]:
        """List verification evidence."""
        try:
            evidence = self._store.list_evidence(run_id=run_id)
            if evidence_id:
                evidence = [e for e in evidence if e.get("evidence_id") == evidence_id]
            return evidence
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Failures
    # ------------------------------------------------------------------

    def list_failures(self, gate_id: Optional[str] = None) -> list[dict]:
        """List classified failures."""
        try:
            return self._store.list_failures(gate_id=gate_id)
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Feedback
    # ------------------------------------------------------------------

    def list_feedback(
        self,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> list[dict]:
        """List feedback messages."""
        try:
            return self._store.list_feedback(session_id=session_id, task_id=task_id)
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Remediation
    # ------------------------------------------------------------------

    def list_remediation(self, task_id: Optional[str] = None) -> list[dict]:
        """List remediation attempts."""
        try:
            return self._store.list_remediation(task_id=task_id)
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Evidence-link verification (CEFS + ELRS integration)
    # ------------------------------------------------------------------

    def verify_evidence_for_revision(
        self,
        verification_evidence_id: str,
        change_set_id: str,
    ) -> dict:
        """Check whether verification evidence is linked to a specific
        change set (i.e., verifies that exact revision).

        Delegates to the ELRS ProvenanceManager for the actual link
        check — CEFS determines quality outcomes, ELRS preserves history.
        """
        from arrc.elrs.provenance import ProvenanceManager
        from arrc.elrs.store import ELRSStore

        try:
            elrs_store = ELRSStore(self._db)
            provenance = ProvenanceManager(elrs_store)
            return provenance.verify_evidence_link(
                verification_evidence_id=verification_evidence_id,
                change_set_id=change_set_id,
            )
        except Exception as exc:
            return {
                "evidence_id": verification_evidence_id,
                "change_set_id": change_set_id,
                "linked": False,
                "status": "error",
                "reason": str(exc),
            }
