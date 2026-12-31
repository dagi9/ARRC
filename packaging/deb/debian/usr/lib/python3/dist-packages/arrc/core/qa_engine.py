"""QAEngine for ARRC M9.5.1.

Independent, evidence-based Quality Assurance engine.

Central principle: an agent claiming completion is not proof of completion.
QA independently inspects deliverables, validates acceptance criteria,
executes relevant tests, and produces an evidence-backed decision.

QA is independent of the agent that produced the deliverable. Where a
separate qualified reviewer agent is available it performs semantic review;
otherwise deterministic verification is used, else NEEDS_REVIEW/BLOCKED.

Components:
- QARequest: input to QA (task, artifacts, criteria, revision snapshot).
- QAResult: output with overall status, checks, evidence, failures.
- QACheck: individual verification check result.
- QAEvidence: reference to verified evidence.
- QAStatus: PENDING/RUNNING/PASSED/FAILED/NEEDS_REVIEW/BLOCKED.
- QAFailure: classified failure.

Persistence: qa_runs, qa_checks, qa_evidence (migration v21).
Observability: qa.verification_started/completed/*, via EventRecorder.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


# ------------------------------------------------------------------
# QA statuses
# ------------------------------------------------------------------

class QAStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"


# ------------------------------------------------------------------
# Data models
# ------------------------------------------------------------------

@dataclass
class QAEvidence:
    """A piece of verified evidence referenced by a QA result."""

    evidence_id: str
    evidence_type: str  # artifact, test, criterion, semantic_review
    reference: str  # e.g. artifact_id, test_node_id, criterion_id
    content_hash: str | None = None
    description: str = ""
    verified_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "evidence_id": self.evidence_id,
            "evidence_type": self.evidence_type,
            "reference": self.reference,
            "content_hash": self.content_hash,
            "description": self.description,
            "verified_at": self.verified_at,
        }


@dataclass
class QACheck:
    """An individual verification check result."""

    check_id: str
    check_type: str  # artifact, acceptance_criterion, test_execution, semantic
    check_name: str
    status: str  # pass / fail / blocked / not_verifiable
    evidence: list[QAEvidence] = field(default_factory=list)
    explanation: str = ""
    duration_ms: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "check_type": self.check_type,
            "check_name": self.check_name,
            "status": self.status,
            "evidence": [e.to_dict() for e in self.evidence],
            "explanation": self.explanation,
            "duration_ms": self.duration_ms,
        }


@dataclass
class QAFailure:
    """A classified QA failure."""

    failure_id: str
    check_id: str
    category: str  # artifact_missing, integrity, criterion, test, permission, infrastructure
    code: str
    severity: str
    retryable: bool
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "failure_id": self.failure_id,
            "check_id": self.check_id,
            "category": self.category,
            "code": self.code,
            "severity": self.severity,
            "retryable": self.retryable,
            "description": self.description,
        }


@dataclass
class QARequest:
    """Input to QAEngine: what to verify and against what criteria."""

    task_id: str
    subtask_id: str | None = None
    builder_agent_id: str = ""
    correlation_id: str = ""
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    acceptance_criteria: list[str] = field(default_factory=list)
    revision_snapshot: dict[str, Any] = field(default_factory=dict)
    changed_files: list[str] | None = None
    test_paths: list[str] | None = None
    min_approval_score: float = 0.8
    required_criteria: list[int] | None = None  # indices of mandatory criteria

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
            "builder_agent_id": self.builder_agent_id,
            "correlation_id": self.correlation_id,
            "artifacts": self.artifacts,
            "acceptance_criteria": self.acceptance_criteria,
            "revision_snapshot": self.revision_snapshot,
            "changed_files": self.changed_files,
            "test_paths": self.test_paths,
            "min_approval_score": self.min_approval_score,
            "required_criteria": self.required_criteria,
        }


@dataclass
class QAResult:
    """Evidence-backed QA decision output."""

    run_id: str
    task_id: str
    subtask_id: str | None
    builder_agent_id: str
    reviewer_agent_id: str
    correlation_id: str
    status: str  # QAStatus
    overall_decision: str  # pass / fail / needs_review / blocked
    score: float  # 0.0-1.0
    checks: list[QACheck] = field(default_factory=list)
    evidence: list[QAEvidence] = field(default_factory=list)
    failures: list[QAFailure] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    duration_ms: float | None = None
    revision_snapshot: dict[str, Any] = field(default_factory=dict)
    evidence_lineage: str = "measured"  # measured / calculated / unavailable
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "subtask_id": self.subtask_id,
            "builder_agent_id": self.builder_agent_id,
            "reviewer_agent_id": self.reviewer_agent_id,
            "correlation_id": self.correlation_id,
            "status": self.status.value,
            "overall_decision": self.overall_decision,
            "score": self.score,
            "checks": [c.to_dict() for c in self.checks],
            "evidence": [e.to_dict() for e in self.evidence],
            "failures": [f.to_dict() for f in self.failures],
            "warnings": self.warnings,
            "duration_ms": self.duration_ms,
            "revision_snapshot": self.revision_snapshot,
            "evidence_lineage": self.evidence_lineage,
            "created_at": self.created_at,
        }


# ------------------------------------------------------------------
# QA Engine
# ------------------------------------------------------------------

class QAEngine:
    """Independent QA engine orchestrating artifact, criteria, test,
    and (optionally) semantic verification."""

    def __init__(
        self,
        *,
        db,
        artifact_verifier,
        acceptance_validator,
        test_engine,
        qa_reviewer=None,
        event_recorder=None,
        max_concurrent_qaruns: int = 1,
    ) -> None:
        self.db = db
        self.artifact_verifier = artifact_verifier
        self.acceptance_validator = acceptance_validator
        self.test_engine = test_engine
        self.qa_reviewer = qa_reviewer  # existing QAReviewer for semantic review
        self._event_recorder = event_recorder
        # Duplicate-concurrency guard: run_id -> True while a QA run is active.
        self._active_runs: dict[str, bool] = {}
        self._lock = asyncio.Lock()
        self._counter = 0

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    async def verify(
        self,
        request: QARequest,
    ) -> QAResult:
        """Run a full independent QA verification for a task revision.

        Prevents duplicate concurrent QA runs for the same task revision
        (guarded by revision_snapshot). Returns a QAResult that is
        persisted and emitted as observability events.
        """
        self._counter += 1
        run_id = _new_id("qarun")
        start = _monotonic()

        # Duplicate-concurrency guard: same task+revision already in progress?
        guard_key = f"{request.task_id}:{json.dumps(request.revision_snapshot, sort_keys=True)}"
        async with self._lock:
            if guard_key in self._active_runs:
                return QAResult(
                    run_id=run_id,
                    task_id=request.task_id,
                    subtask_id=request.subtask_id,
                    builder_agent_id=request.builder_agent_id,
                    reviewer_agent_id="",
                    correlation_id=request.correlation_id,
                    status=QAStatus.BLOCKED,
                    overall_decision="blocked",
                    score=0.0,
                    warnings=["Duplicate concurrent QA run for same task revision"],
                    duration_ms=(_monotonic() - start) * 1000.0,
                    revision_snapshot=request.revision_snapshot,
                )
            self._active_runs[guard_key] = True

        try:
            return await self._do_verify(run_id, request, start)
        finally:
            async with self._lock:
                self._active_runs.pop(guard_key, None)

    async def _do_verify(
        self,
        run_id: str,
        request: QARequest,
        start: float,
    ) -> QAResult:
        # Emit qa.verification_started.
        self._emit("qa.verification_started", request.task_id, request.correlation_id, {
            "run_id": run_id,
            "subtask_id": request.subtask_id,
            "builder_agent_id": request.builder_agent_id,
            "artifact_count": len(request.artifacts),
        })

        checks: list[QACheck] = []
        evidence: list[QAEvidence] = []
        failures: list[QAFailure] = []
        warnings: list[str] = []

        # 1. Artifact verification (independent filesystem inspection).
        artifact_result = await self._run_artifact_checks(
            run_id, request, checks, evidence, failures
        )

        # 2. Test execution (controlled, allowlisted runner).
        test_result = await self._run_test_checks(
            run_id, request, checks, evidence, failures
        )

        # 3. Acceptance criteria validation.
        criteria_result = self._run_criteria_checks(
            run_id, request, artifact_result, test_result, checks, evidence, failures
        )

        # 4. Optional semantic review by independent QA reviewer agent.
        semantic_result = await self._run_semantic_review(
            run_id, request, checks, evidence, failures, warnings
        )

        # 5. Determine overall status.
        overall, decision, score, status = self._compute_overall(
            criteria_result, artifact_result, test_result, semantic_result
        )

        duration_ms = round((_monotonic() - start) * 1000.0, 2)

        result = QAResult(
            run_id=run_id,
            task_id=request.task_id,
            subtask_id=request.subtask_id,
            builder_agent_id=request.builder_agent_id,
            reviewer_agent_id=semantic_result.get("reviewer_agent_id", ""),
            correlation_id=request.correlation_id,
            status=status,
            overall_decision=decision,
            score=score,
            checks=checks,
            evidence=evidence,
            failures=failures,
            warnings=warnings,
            duration_ms=duration_ms,
            revision_snapshot=request.revision_snapshot,
            evidence_lineage="measured",
        )

        # Persist + emit completion event.
        self._persist(result)
        self._emit("qa.verification_completed", request.task_id, request.correlation_id, {
            "run_id": run_id,
            "status": status.value,
            "decision": decision,
            "score": score,
            "duration_ms": duration_ms,
        })

        # Emit granular terminal events.
        if status == QAStatus.PASSED:
            self._emit("qa.passed", request.task_id, request.correlation_id, {"run_id": run_id, "score": score})
        elif status == QAStatus.FAILED:
            self._emit("qa.failed", request.task_id, request.correlation_id, {"run_id": run_id, "failures": [f.to_dict() for f in failures]})
        elif status == QAStatus.BLOCKED:
            self._emit("qa.blocked", request.task_id, request.correlation_id, {"run_id": run_id, "warnings": warnings})
        elif status == QAStatus.NEEDS_REVIEW:
            self._emit("qa.needs_review", request.task_id, request.correlation_id, {"run_id": run_id})

        return result

    # ------------------------------------------------------------------
    # Component checks
    # ------------------------------------------------------------------

    async def _run_artifact_checks(
        self, run_id, request, checks, evidence, failures
    ) -> dict[str, Any]:
        """Verify each artifact via ArtifactVerifier (filesystem inspection)."""
        deliverables = []
        for a in request.artifacts:
            deliverables.append({
                "path": a.get("path"),
                "artifact_id": a.get("artifact_id"),
                "expected_hash": a.get("expected_hash"),
                "required": a.get("required", True),
            })

        if not deliverables:
            checks.append(QACheck(
                check_id=_new_id("qchk"),
                check_type="artifact",
                check_name="artifact_exists",
                status="not_verifiable",
                explanation="No artifacts declared for QA verification",
            ))
            return {"overall_status": "not_verifiable", "deliverables": []}

        result = self.artifact_verifier.verify_deliverables(
            task_id=request.task_id,
            deliverables=deliverables,
        )

        for d in result["deliverables"]:
            r = d["result"]
            check = QACheck(
                check_id=_new_id("qchk"),
                check_type="artifact",
                check_name=f"artifact:{d['path']}",
                status=r["overall_status"],
                explanation=(
                    f"Artifact '{d['path']}' {r['overall_status']}: "
                    + "; ".join(c["evidence"] for c in r["checks"])
                ),
                duration_ms=None,
            )
            # Evidence references.
            if r.get("sha256"):
                evidence.append(QAEvidence(
                    evidence_id=_new_id("qev"),
                    evidence_type="artifact",
                    reference=str(d.get("artifact_id") or d["path"]),
                    content_hash=r["sha256"],
                    description=f"SHA-256 of {d['path']}",
                ))
            checks.append(check)

            if r["overall_status"] == "fail":
                failures.append(QAFailure(
                    failure_id=_new_id("qfail"),
                    check_id=check.check_id,
                    category="artifact_missing" if not r["exists"] else "integrity",
                    code="artifact_verification_failed",
                    severity="high",
                    retryable=False,
                    description=f"Artifact verification failed: {d['path']}",
                ))

        return result

    async def _run_test_checks(
        self, run_id, request, checks, evidence, failures
    ) -> dict[str, Any]:
        """Execute relevant tests via TestVerificationEngine."""
        changed = request.changed_files or []
        test_paths = request.test_paths or []

        if not changed and not test_paths:
            checks.append(QACheck(
                check_id=_new_id("qchk"),
                check_type="test_execution",
                check_name="test_execution",
                status="not_verifiable",
                explanation="No changed files or test paths provided for test execution",
            ))
            return {"overall_status": "not_verifiable", "runner_available": False}

        result = await self.test_engine.run_tests(
            changed_files=changed,
            test_paths=test_paths,
            runner="pytest",
            cwd=request.revision_snapshot.get("workspace_root") or self.artifact_verifier.workspace_root,
        )

        check = QACheck(
            check_id=_new_id("qchk"),
            check_type="test_execution",
            check_name="test_execution",
            status=result.overall_status,
            explanation=(
                f"Tests: {result.passed} passed, {result.failed} failed, "
                f"{result.skipped} skipped, {result.errors} errors "
                f"({result.tests_executed}/{result.tests_discovered} executed)"
            ),
            duration_ms=result.duration_ms,
        )
        checks.append(check)

        if result.runner_available:
            evidence.append(QAEvidence(
                evidence_id=_new_id("qev"),
                evidence_type="test",
                reference="test_execution",
                content_hash=None,
                description=f"{result.runner} execution: {result.passed} passed / {result.failed} failed",
            ))

        if result.overall_status == "fail":
            failures.append(QAFailure(
                failure_id=_new_id("qfail"),
                check_id=check.check_id,
                category="test",
                code="test_failure",
                severity="high",
                retryable=True,
                description=f"{result.failed} test(s) failed",
            ))
        elif result.overall_status == "unavailable":
            warnings.append("Test runner unavailable; test criteria not verifiable")

        return result.to_dict()

    def _run_criteria_checks(
        self, run_id, request, artifact_result, test_result, checks, evidence, failures
    ) -> dict[str, Any]:
        """Validate acceptance criteria against artifact + test evidence."""
        required = request.required_criteria or []
        result = self.acceptance_validator.validate(
            task_id=request.task_id,
            acceptance_criteria=request.acceptance_criteria,
            artifact_verification=artifact_result,
            test_results=test_result,
            required_criteria=required,
        )

        for c in result.criteria:
            check = QACheck(
                check_id=_new_id("qchk"),
                check_type="acceptance_criterion",
                check_name=f"criterion:{c.criterion_id}",
                status=c.status,
                explanation=c.explanation,
                duration_ms=None,
            )
            evidence.append(QAEvidence(
                evidence_id=_new_id("qev"),
                evidence_type="criterion",
                reference=c.criterion_id,
                content_hash=None,
                description=c.criterion_text,
            ))
            checks.append(check)

            if c.status == "fail":
                failures.append(QAFailure(
                    failure_id=_new_id("qfail"),
                    check_id=check.check_id,
                    category="criterion",
                    code="acceptance_criterion_failed",
                    severity="high",
                    retryable=True,
                    description=f"Acceptance criterion not met: {c.criterion_text}",
                ))

        return result.to_dict()

    async def _run_semantic_review(
        self, run_id, request, checks, evidence, failures, warnings
    ) -> dict[str, Any]:
        """Optional semantic review by an independent QA reviewer agent.

        If QAReviewer is available and a non-builder reviewer agent exists,
        use it. Otherwise return not_available so deterministic checks stand.
        Never downgrades independent review into self-approval.
        """
        if self.qa_reviewer is None:
            warnings.append("No independent QA reviewer available; deterministic checks only")
            return {"reviewer_agent_id": "", "available": False}

        try:
            qa_result = await self.qa_reviewer.review_task(
                task_id=request.task_id,
                builder_agent_id=request.builder_agent_id,
                task_result={
                    "status": "done",
                    "artifacts": request.artifacts,
                    "revision_snapshot": request.revision_snapshot,
                },
                acceptance_criteria=request.acceptance_criteria,
                correlation_id=request.correlation_id,
            )
        except Exception as exc:  # pragma: no cover - defensive
            warnings.append(f"Semantic review unavailable: {exc}")
            return {"reviewer_agent_id": "", "available": False}

        # Independence: reviewer must not be the builder.
        if qa_result.reviewer_agent_id == request.builder_agent_id:
            warnings.append("Semantic reviewer is the builder; ignoring semantic review for independence")
            return {"reviewer_agent_id": "", "available": False}

        check = QACheck(
            check_id=_new_id("qchk"),
            check_type="semantic",
            check_name="semantic_review",
            status="pass" if qa_result.status.value == "approved" else "fail",
            explanation=(
                f"Independent semantic review by {qa_result.reviewer_agent_id}: "
                f"{qa_result.decision.value} (score {qa_result.score})"
            ),
            duration_ms=None,
        )
        checks.append(check)

        evidence.append(QAEvidence(
            evidence_id=_new_id("qev"),
            evidence_type="semantic_review",
            reference=qa_result.review_id,
            content_hash=None,
            description=f"QA review {qa_result.review_id}: {qa_result.decision.value}",
        ))

        if qa_result.decision.value != "approve":
            failures.append(QAFailure(
                failure_id=_new_id("qfail"),
                check_id=check.check_id,
                category="criterion",
                code="semantic_review_rejected",
                severity="high",
                retryable=True,
                description=f"Semantic review rejected: {', '.join(qa_result.findings) or 'see findings'}",
            ))

        return {
            "reviewer_agent_id": qa_result.reviewer_agent_id,
            "available": True,
            "decision": qa_result.decision.value,
            "score": qa_result.score,
        }

    # ------------------------------------------------------------------
    # Overall determination
    # ------------------------------------------------------------------

    def _compute_overall(
        self,
        criteria_result: dict[str, Any],
        artifact_result: dict[str, Any],
        test_result: dict[str, Any],
        semantic_result: dict[str, Any],
    ) -> tuple[str, str, float, QAStatus]:
        """Return (overall_text, decision, score, QAStatus)."""

        criteria_ok = criteria_result["overall_status"] == "pass"
        criteria_blocked = criteria_result["overall_status"] == "blocked"
        criteria_not_verifiable = criteria_result["overall_status"] == "not_verifiable"
        criteria_failed = criteria_result["overall_status"] == "fail"
        mandatory_unverified = criteria_result["mandatory_unverified"]

        artifacts_ok = artifact_result["overall_status"] == "pass"
        artifacts_failed = artifact_result["overall_status"] == "fail"

        tests_passed = test_result["overall_status"] == "pass"
        tests_failed = test_result["overall_status"] == "fail"
        tests_unavailable = test_result["overall_status"] in ("unavailable", "not_verifiable")

        semantic_approved = semantic_result.get("available") and semantic_result.get("decision") == "approve"

        # A task cannot pass while mandatory criteria unverified or artifacts failed.
        if mandatory_unverified or artifacts_failed or criteria_failed:
            decision = "fail"
            status = QAStatus.FAILED
            overall = "fail"
            score = 0.0
        elif criteria_blocked or artifacts_ok is False and not artifacts_ok:
            # blocked (e.g. runner unavailable) -> needs_review or blocked
            if tests_unavailable and not semantic_approved:
                decision = "needs_review"
                status = QAStatus.NEEDS_REVIEW
                overall = "needs_review"
                score = 0.5
            else:
                decision = "blocked"
                status = QAStatus.BLOCKED
                overall = "blocked"
                score = 0.0
        elif criteria_ok and artifacts_ok and tests_passed and semantic_approved:
            decision = "pass"
            status = QAStatus.PASSED
            overall = "pass"
            score = 1.0
        elif criteria_ok and artifacts_ok and (tests_passed or tests_unavailable) and semantic_approved:
            # Tests unavailable but everything else passes + semantic approved -> pass with note
            decision = "pass"
            status = QAStatus.PASSED
            overall = "pass"
            score = 0.9
        elif criteria_not_verifiable and not semantic_approved:
            decision = "needs_review"
            status = QAStatus.NEEDS_REVIEW
            overall = "needs_review"
            score = 0.5
        else:
            decision = "fail"
            status = QAStatus.FAILED
            overall = "fail"
            score = 0.0

        return overall, decision, score, status

    # ------------------------------------------------------------------
    # Persistence & observability
    # ------------------------------------------------------------------

    def _persist(self, result: QAResult) -> None:
        """Persist QA run, checks, and evidence to SQLite (migration v21)."""
        try:
            self.db.execute(
                """INSERT INTO qa_runs
                   (run_id, task_id, subtask_id, builder_agent_id,
                    reviewer_agent_id, correlation_id, overall_status,
                    duration_ms, evidence_lineage, artifact_revision_snapshot)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    result.run_id,
                    result.task_id,
                    result.subtask_id,
                    result.builder_agent_id,
                    result.reviewer_agent_id,
                    result.correlation_id,
                    result.status.value,
                    result.duration_ms,
                    result.evidence_lineage,
                    json.dumps(result.revision_snapshot),
                ),
            )
            for check in result.checks:
                self.db.execute(
                    """INSERT INTO qa_checks
                       (check_id, run_id, check_type, check_name, status, evidence, explanation)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        check.check_id,
                        result.run_id,
                        check.check_type,
                        check.check_name,
                        check.status,
                        json.dumps([e.to_dict() for e in check.evidence]),
                        check.explanation,
                    ),
                )
            for ev in result.evidence:
                self.db.execute(
                    """INSERT INTO qa_evidence
                       (evidence_id, run_id, evidence_type, reference, content_hash)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        ev.evidence_id,
                        result.run_id,
                        ev.evidence_type,
                        ev.reference,
                        ev.content_hash,
                    ),
                )
            self.db.commit()
        except Exception:  # pragma: no cover - persistence must not block QA result return
            try:
                self.db.rollback()
            except Exception:
                pass

    def _emit(
        self,
        event_type: str,
        task_id: str,
        correlation_id: str,
        metadata: dict[str, Any],
    ) -> None:
        if self._event_recorder is None:
            return
        try:
            self._event_recorder.record(
                # reuse the existing task_event builder with qa.* types
                __import__("arrc.core.observability", fromlist=["task_event"]).task_event(
                    event_type,
                    task_id=task_id,
                    correlation_id=correlation_id,
                    metadata=metadata,
                )
            )
        except Exception:  # pragma: no cover - observability must not block
            pass


def _monotonic() -> float:
    import time

    return time.monotonic()
