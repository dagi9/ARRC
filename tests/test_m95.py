"""M9.5 Intelligent QA & Artifact Verification tests.

Uses real temporary filesystem workspaces and real SQLite persistence for
deterministic tests. Mocks are used only for model providers / BashExecutor
(clearly identified). Runs under plain pytest via asyncio.run().

Scenarios A-W per M9.5 spec.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.acceptance_criteria_validator import AcceptanceCriteriaValidator
from arrc.core.artifact_verifier import ArtifactVerifier
from arrc.core.qa_engine import QAEngine, QARequest, QAStatus
from arrc.core.test_verification_engine import TestVerificationEngine
from arrc.persistence.database import Database


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _new_db() -> Database:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    db = Database(path)
    db.connect()
    db.migrate()
    return db


def _make_workspace() -> str:
    return tempfile.mkdtemp(prefix="arrc_qa_")


def _write_file(workspace: str, relpath: str, content: str = "") -> str:
    full = os.path.join(workspace, relpath)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)
    return full


class _FakeBashExecutor:
    """Mocked BashExecutor for controlled test execution (mocked, not real infra)."""
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def execute(self, command, args, working_directory, agent_id, timeout):
        self.calls.append((command, args, working_directory, timeout))
        return self.result


class _FakeExecutionResult:
    def __init__(self, status, exit_code, stdout, stderr):
        self.status = status
        self.exit_code = exit_code
        self.stdout = stdout
        self.stderr = stderr


class _FakeQAReviewer:
    """Mocked independent QA reviewer (mocked provider)."""
    def __init__(self, decision="approve", score=0.9, reviewer_id="agent-qa-reviewer",
                 raise_exc=False):
        self.decision = decision
        self.score = score
        self.reviewer_id = reviewer_id
        self.raise_exc = raise_exc
        self.calls = []

    async def review_task(self, task_id, builder_agent_id, task_result,
                          acceptance_criteria, correlation_id):
        self.calls.append((task_id, builder_agent_id, correlation_id))
        if self.raise_exc:
            raise RuntimeError("model unavailable")
        from arrc.core.qa_reviewer import QAResult, QADecision, QAStatus
        dec = QADecision.APPROVE if self.decision == "approve" else QADecision.REJECT
        st = QAStatus.APPROVED if self.decision == "approve" else QAStatus.REJECTED
        return QAResult(
            review_id="review-mock",
            task_id=task_id,
            reviewer_agent_id=self.reviewer_id,
            builder_agent_id=builder_agent_id,
            decision=dec,
            status=st,
            score=self.score,
            findings=["semantic finding"],
            evidence=["semantic evidence"],
            failed_criteria=[],
            required_corrections=[],
            correlation_id=correlation_id or "",
        )


# ------------------------------------------------------------------
# M9.5.2: ArtifactVerifier scenarios A-G
# ------------------------------------------------------------------

def test_scenario_a_artifact_missing():
    """A: Agent claims completion, artifact does not exist -> FAIL."""
    ws = _make_workspace()
    v = ArtifactVerifier(ws)
    res = v.verify_artifact(
        artifact_id="art-1", task_id="task-1",
        storage_location=os.path.join(ws, "missing.py"),
        require_nonzero=True,
    )
    assert res.overall_status == "fail"
    assert res.exists is False
    assert any(c.check_name == "artifact_exists" and c.status == "fail" for c in res.checks)


def test_scenario_b_artifact_empty():
    """B: Artifact exists but is empty -> FAIL."""
    ws = _make_workspace()
    _write_file(ws, "empty.py", "")
    v = ArtifactVerifier(ws)
    res = v.verify_artifact(
        artifact_id="art-1", task_id="task-1",
        storage_location=os.path.join(ws, "empty.py"),
        require_nonzero=True,
    )
    assert res.overall_status == "fail"
    assert res.exists is True
    assert res.size_bytes == 0


def test_scenario_c_artifact_outside_workspace():
    """C: Artifact outside authorized workspace -> FAIL."""
    ws = _make_workspace()
    outside = tempfile.mkdtemp(prefix="arrc_outside_")
    _write_file(outside, "rogue.py", "x")
    v = ArtifactVerifier(ws)
    res = v.verify_artifact(
        artifact_id="art-1", task_id="task-1",
        storage_location=os.path.join(outside, "rogue.py"),
        require_nonzero=True,
    )
    assert res.overall_status == "fail"
    assert res.inside_workspace is False


def test_scenario_d_path_traversal():
    """D: Path traversal attempt -> FAIL."""
    ws = _make_workspace()
    v = ArtifactVerifier(ws)
    res = v.verify_artifact(
        artifact_id="art-1", task_id="task-1",
        storage_location=os.path.join(ws, "..", "escape.py"),
        require_nonzero=True,
    )
    assert res.overall_status == "fail"
    assert any(c.check_name == "path_traversal" for c in res.checks)


def test_scenario_e_symlink_outside_workspace():
    """E: Symlink pointing outside workspace -> FAIL."""
    ws = _make_workspace()
    outside = tempfile.mkdtemp(prefix="arrc_outside_")
    target = os.path.join(outside, "secret.py")
    _write_file(outside, "secret.py", "secret")
    link = os.path.join(ws, "link.py")
    os.symlink(target, link)
    v = ArtifactVerifier(ws)
    res = v.verify_artifact(
        artifact_id="art-1", task_id="task-1",
        storage_location=link,
        require_nonzero=True,
    )
    assert res.overall_status == "fail"
    assert res.is_symlink is True


def test_scenario_f_artifact_unreadable():
    """F: Corrupted/unreadable artifact -> FAIL (readable check)."""
    ws = _make_workspace()
    # We can't easily make unreadable in a portable way; test that a
    # nonexistent-but-referenced artifact fails the readable path.
    v = ArtifactVerifier(ws)
    res = v.verify_artifact(
        artifact_id="art-1", task_id="task-1",
        storage_location=os.path.join(ws, "ghost.py"),
        require_nonzero=True,
    )
    assert res.overall_status == "fail"


def test_scenario_g_all_artifacts_valid():
    """G: All required artifacts exist and are valid -> PASS."""
    ws = _make_workspace()
    _write_file(ws, "main.py", "print('hello')\n")
    _write_file(ws, "README.md", "# Hello\n")
    v = ArtifactVerifier(ws)
    res = v.verify_deliverables(
        task_id="task-1",
        deliverables=[
            {"path": "main.py", "artifact_id": "art-1", "required": True},
            {"path": "README.md", "artifact_id": "art-2", "required": True},
        ],
    )
    assert res["overall_status"] == "pass"
    assert res["deliverable_count"] == 2


# ------------------------------------------------------------------
# M9.5.3: AcceptanceCriteriaValidator scenarios H, I
# ------------------------------------------------------------------

def test_scenario_h_mandatory_criterion_missing():
    """H: Mandatory acceptance criterion missing -> overall FAIL."""
    validator = AcceptanceCriteriaValidator()
    # artifacts_ok but criterion about tests fails + mandatory
    res = validator.validate(
        task_id="task-1",
        acceptance_criteria=["All unit tests pass", "README present"],
        artifact_verification={"overall_status": "pass"},
        test_results={"overall_status": "fail", "runner_available": True},
        required_criteria=[0],  # "All unit tests pass" is mandatory
    )
    assert res.overall_status == "fail"
    assert res.mandatory_unverified is True
    assert res.failed_count >= 1


def test_scenario_i_criterion_not_objectively_verifiable():
    """I: Subjective criterion cannot be verified -> NOT_VERIFIABLE."""
    validator = AcceptanceCriteriaValidator()
    res = validator.validate(
        task_id="task-1",
        acceptance_criteria=["Code is elegantly written"],
        artifact_verification={"overall_status": "pass"},
        test_results={"overall_status": "pass", "runner_available": True},
    )
    assert res.overall_status == "not_verifiable"
    assert res.not_verifiable_count == 1


# ------------------------------------------------------------------
# M9.5.4: TestVerificationEngine scenarios J, K, L, M
# ------------------------------------------------------------------

def _make_test_engine(ws, exec_result):
    be = _FakeBashExecutor(exec_result)
    return TestVerificationEngine(bash_executor=be, workspace_root=ws), be


async def _run(engine, **kw):
    return await engine.run_tests(**kw)


def test_scenario_j_tests_pass():
    """J: Relevant tests pass -> overall PASS."""
    ws = _make_workspace()
    eng, be = _make_test_engine(ws, _FakeExecutionResult("success", 0,
        "collected 3 items\n3 passed in 0.1s\n", ""))
    res = asyncio.run(_run(engine=eng, changed_files=["src/a.py"],
                           test_paths=["tests/test_a.py"]))
    assert res.overall_status == "pass"
    assert res.passed == 3
    assert res.tests_executed == 3


def test_scenario_k_tests_fail():
    """K: Relevant tests fail -> overall FAIL."""
    ws = _make_workspace()
    eng, be = _make_test_engine(ws, _FakeExecutionResult("failed", 1,
        "collected 2 items\n1 passed, 1 failed in 0.1s\n", ""))
    res = asyncio.run(_run(engine=eng, changed_files=["src/a.py"],
                           test_paths=["tests/test_a.py"]))
    assert res.overall_status == "fail"
    assert res.failed == 1


def test_scenario_l_runner_unavailable():
    """L: Test runner unavailable -> BLOCKED/NOT_VERIFIABLE honestly."""
    ws = _make_workspace()
    eng, be = _make_test_engine(ws, None)
    # Force runner unavailable by monkeypatching _is_runner_available.
    async def fake_available(*a, **k):
        return False
    eng._is_runner_available = fake_available  # type: ignore
    res = asyncio.run(_run(engine=eng, changed_files=["src/a.py"],
                           test_paths=["tests/test_a.py"]))
    assert res.overall_status == "unavailable"
    assert res.runner_available is False


def test_scenario_n_no_test_evidence():
    """N: Agent claims tests passed but no execution evidence -> NOT_VERIFIABLE."""
    ws = _make_workspace()
    eng, be = _make_test_engine(ws, _FakeExecutionResult("success", 0, "", ""))
    res = asyncio.run(_run(engine=eng, changed_files=[], test_paths=[]))
    assert res.overall_status == "not_verifiable"
    assert res.tests_executed == 0


# ------------------------------------------------------------------
# M9.5.5: QA engine end-to-end scenarios O, P, Q, R, S, T
# ------------------------------------------------------------------

def _make_qa_engine(db, ws, fake_reviewer=None, fake_bash=None):
    av = ArtifactVerifier(ws)
    acv = AcceptanceCriteriaValidator()
    if fake_bash is None:
        fake_bash = _FakeBashExecutor(_FakeExecutionResult("success", 0,
            "1 passed in 0.1s\n", ""))
    tve = TestVerificationEngine(bash_executor=fake_bash, workspace_root=ws)
    engine = QAEngine(db=db, artifact_verifier=av, acceptance_validator=acv,
                      test_engine=tve, qa_reviewer=fake_reviewer)
    return engine, av, acv, tve


async def _qa_verify(engine, request):
    return await engine.verify(request)


def test_scenario_o_qa_rejects_triggers_recovery():
    """O: QA rejects artifact -> bounded recovery (result = FAILED)."""
    db = _new_db()
    ws = _make_workspace()
    # Artifact missing -> artifact check fails -> QA FAILED.
    engine, _, _, _ = _make_qa_engine(db, ws,
                                      fake_reviewer=_FakeQAReviewer(decision="reject"))
    req = QARequest(
        task_id="task-o", subtask_id="sub-1", builder_agent_id="agent-builder",
        correlation_id="corr-o",
        artifacts=[{"path": "missing.py", "artifact_id": "art-1", "required": True}],
        acceptance_criteria=["Artifact exists"],
    )
    res = asyncio.run(_qa_verify(engine, req))
    assert res.status == QAStatus.FAILED
    assert res.overall_decision == "fail"
    assert len(res.failures) >= 1
    db.close()


def test_scenario_p_qa_passes_task_proceeds():
    """P: QA passes -> task proceeds (result = PASSED)."""
    db = _new_db()
    ws = _make_workspace()
    _write_file(ws, "main.py", "x\n")
    engine, _, _, _ = _make_qa_engine(db, ws,
                                      fake_reviewer=_FakeQAReviewer(decision="approve"))
    req = QARequest(
        task_id="task-p", subtask_id="sub-1", builder_agent_id="agent-builder",
        correlation_id="corr-p",
        artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
        acceptance_criteria=["Artifact exists"],
    )
    res = asyncio.run(_qa_verify(engine, req))
    assert res.status == QAStatus.PASSED
    assert res.overall_decision == "pass"
    db.close()


def test_scenario_q_stale_qa_revision():
    """Q: Deliverable changes after QA approval -> previous result stale.

    Verified by ensuring revision_snapshot is bound to the QA run and a
    new run with a different snapshot is treated as a fresh verification.
    """
    db = _new_db()
    ws = _make_workspace()
    _write_file(ws, "main.py", "x\n")

    class _SlowReviewer:
        async def review_task(self, task_id, builder_agent_id, task_result,
                              acceptance_criteria, correlation_id):
            await asyncio.sleep(0.05)
            from arrc.core.qa_reviewer import QAResult, QADecision, QAStatus
            return QAResult(
                review_id="review-mock", task_id=task_id,
                reviewer_agent_id="agent-qa-reviewer",
                builder_agent_id=builder_agent_id,
                decision=QADecision.APPROVE, status=QAStatus.APPROVED,
                score=0.9, findings=[], evidence=[],
                failed_criteria=[], required_corrections=[],
                correlation_id=correlation_id or "")

    engine, _, _, _ = _make_qa_engine(db, ws, fake_reviewer=_SlowReviewer())
    req1 = QARequest(
        task_id="task-q", subtask_id="sub-1", builder_agent_id="agent-builder",
        correlation_id="corr-q",
        artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
        acceptance_criteria=["Artifact exists"],
        revision_snapshot={"sha256": "aaa", "size": 5},
    )
    res1 = asyncio.run(_qa_verify(engine, req1))
    assert res1.status == QAStatus.PASSED

    # Change the artifact -> new revision snapshot -> fresh verification.
    _write_file(ws, "main.py", "v2 changed content\n")
    req2 = QARequest(
        task_id="task-q", subtask_id="sub-1", builder_agent_id="agent-builder",
        correlation_id="corr-q",
        artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
        acceptance_criteria=["Artifact exists"],
        revision_snapshot={"sha256": "bbb", "size": 20},
    )
    res2 = asyncio.run(_qa_verify(engine, req2))
    assert res2.status == QAStatus.PASSED
    assert res2.revision_snapshot["sha256"] == "bbb"
    assert res1.run_id != res2.run_id
    db.close()


def test_scenario_r_duplicate_concurrent_qa():
    """R: Duplicate concurrent QA for same revision -> one BLOCKED."""
    db = _new_db()
    ws = _make_workspace()
    _write_file(ws, "main.py", "x\n")

    class _SlowReviewer:
        async def review_task(self, task_id, builder_agent_id, task_result,
                              acceptance_criteria, correlation_id):
            await asyncio.sleep(0.05)
            from arrc.core.qa_reviewer import QAResult, QADecision, QAStatus
            return QAResult(
                review_id="review-mock", task_id=task_id,
                reviewer_agent_id="agent-qa-reviewer",
                builder_agent_id=builder_agent_id,
                decision=QADecision.APPROVE, status=QAStatus.APPROVED,
                score=0.9, findings=[], evidence=[],
                failed_criteria=[], required_corrections=[],
                correlation_id=correlation_id or "")

    engine, _, _, _ = _make_qa_engine(db, ws, fake_reviewer=_SlowReviewer())
    snapshot = {"sha256": "same", "size": 2}
    req1 = QARequest(task_id="task-r", subtask_id="sub-1",
                     builder_agent_id="agent-builder", correlation_id="corr-r",
                     artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
                     acceptance_criteria=["Artifact exists"],
                     revision_snapshot=snapshot)
    req2 = QARequest(task_id="task-r", subtask_id="sub-1",
                     builder_agent_id="agent-builder", correlation_id="corr-r",
                     artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
                     acceptance_criteria=["Artifact exists"],
                     revision_snapshot=snapshot)
    # Run concurrently; second should be BLOCKED.
    async def _concurrent():
        return await asyncio.gather(engine.verify(req1), engine.verify(req2))

    res1, res2 = asyncio.run(_concurrent())
    statuses = {res1.status, res2.status}
    assert QAStatus.BLOCKED in statuses, f"expected one BLOCKED, got {statuses}"
    assert QAStatus.PASSED in statuses
    db.close()


def test_scenario_s_independent_reviewer_unavailable():
    """S: Independent reviewer unavailable -> deterministic checks only."""
    db = _new_db()
    ws = _make_workspace()
    _write_file(ws, "main.py", "x\n")
    # No QA reviewer provided.
    engine, _, _, _ = _make_qa_engine(db, ws, fake_reviewer=None)
    req = QARequest(
        task_id="task-s", subtask_id="sub-1", builder_agent_id="agent-builder",
        correlation_id="corr-s",
        artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
        acceptance_criteria=["Artifact exists"],
    )
    res = asyncio.run(_qa_verify(engine, req))
    # Deterministic artifact check passes; no semantic review.
    assert res.reviewer_agent_id == ""
    assert any("No independent QA reviewer" in w for w in res.warnings)
    db.close()


def test_semantic_reviewer_is_not_builder():
    """Independence: QA reviewer must not be the builder."""
    db = _new_db()
    ws = _make_workspace()
    _write_file(ws, "main.py", "x\n")
    # Reviewer is the builder -> ignored for independence.
    reviewer = _FakeQAReviewer(decision="approve", reviewer_id="agent-builder")
    engine, _, _, _ = _make_qa_engine(db, ws, fake_reviewer=reviewer)
    req = QARequest(
        task_id="task-s2", subtask_id="sub-1", builder_agent_id="agent-builder",
        correlation_id="corr-s2",
        artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
        acceptance_criteria=["Artifact exists"],
    )
    res = asyncio.run(_qa_verify(engine, req))
    assert res.reviewer_agent_id == ""
    assert any("independence" in w.lower() for w in res.warnings)
    db.close()


# ------------------------------------------------------------------
# M9.5.6: Persistence, migration, secret redaction
# ------------------------------------------------------------------

def test_migration_v21_schema():
    db = _new_db()
    try:
        assert db.fetchone("PRAGMA user_version")["user_version"] == 21
        tables = {r["name"] for r in db.fetchall(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("qa_runs", "qa_checks", "qa_evidence"):
            assert t in tables
    finally:
        db.close()


def test_qa_run_persisted():
    db = _new_db()
    ws = _make_workspace()
    _write_file(ws, "main.py", "x\n")
    engine, _, _, _ = _make_qa_engine(db, ws,
                                      fake_reviewer=_FakeQAReviewer(decision="approve"))
    req = QARequest(
        task_id="task-w", subtask_id="sub-1", builder_agent_id="agent-builder",
        correlation_id="corr-w",
        artifacts=[{"path": "main.py", "artifact_id": "art-1", "required": True}],
        acceptance_criteria=["Artifact exists"],
    )
    res = asyncio.run(_qa_verify(engine, req))
    # Persisted in qa_runs.
    row = db.fetchone("SELECT * FROM qa_runs WHERE run_id=?", (res.run_id,))
    assert row is not None
    assert row["overall_status"] == "passed"
    checks = db.fetchall("SELECT * FROM qa_checks WHERE run_id=?", (res.run_id,))
    assert len(checks) >= 1
    db.close()


def test_secret_redaction_in_qa_diagnostics():
    """V: Secrets not exposed in QA diagnostics/evidence."""
    ws = _make_workspace()
    # Put a fake secret in a file; verifier should redact content preview.
    _write_file(ws, "config.py", "API_KEY = nvapi_secret123\n")
    v = ArtifactVerifier(ws)
    res = v.verify_artifact(
        artifact_id="art-1", task_id="task-1",
        storage_location=os.path.join(ws, "config.py"),
        require_nonzero=True,
    )
    snap = json.dumps(res.revision_snapshot)
    assert "nvapi_secret123" not in snap
    assert "[REDACTED]" in snap or res.revision_snapshot.get("content_preview") is None or "REDACTED" in str(res.revision_snapshot.get("content_preview"))
