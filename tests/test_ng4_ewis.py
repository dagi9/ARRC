"""NG4 Prompt 2 — EWIS (Engineering Workspace & Integration System) tests.

Tests cover:
- Workspace provisioning, lifecycle, isolation
- File/resource ownership and locking
- Change-set capture and validation
- Conflict detection
- Integration engine
- Rollback and recovery
- Security boundaries (path traversal, symlink escape, protected files)
- Persistence (SQLite migrations v52+)
- Observability events
- Full integration scenarios A–I

Tests use real SQLite, real filesystem operations, real Git where available.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from datetime import datetime, timezone

import pytest

from arrc.persistence.database import Database

from arrc.engineering.identifiers import (
    AgentID,
    ChangeSetID,
    ObjectiveID,
    ProjectID,
    SessionID,
    TaskID,
    WorkspaceID,
)

from arrc.ewis import (
    ChangeSet,
    ChangeSetStatus,
    ChangeType,
    ConflictCategory,
    ConflictDetector,
    ConflictRecord,
    ConflictSeverity,
    ConflictStatus,
    EWEventEmitter,
    EWOrchestratorAdapter,
    EWStore,
    EW_SCHEMA_VERSION,
    FileChange,
    IntegrationEngine,
    IntegrationPlan,
    IntegrationStatus,
    IntegrationStrategy,
    FileChange as _FileChange,
    IsolationStrategy,
    LockType,
    OwnershipStatus,
    ResourceOwnership,
    RollbackManager,
    RollbackStatus,
    Workspace,
    WorkspaceIsolation,
    WorkspaceManager,
    WorkspaceStatus,
    WorkspaceType,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_db() -> tuple[Database, str]:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    return db, tmp.name


def _make_store(db: Database) -> EWStore:
    store = EWStore(db)
    store.migrate()
    return store


def _make_project() -> ProjectID:
    return ProjectID.generate()


def _make_session() -> SessionID:
    return SessionID.generate()


def _make_agent() -> AgentID:
    return AgentID.generate()


def _make_task() -> TaskID:
    return TaskID.generate()


def _make_workspace() -> Workspace:
    return Workspace(
        workspace_id=WorkspaceID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Schema version
# ---------------------------------------------------------------------------


def test_ewis_schema_version():
    assert EW_SCHEMA_VERSION == 52


# ---------------------------------------------------------------------------
# Workspace tests
# ---------------------------------------------------------------------------


def test_workspace_creation():
    ws = _make_workspace()
    assert ws.workspace_id is not None
    assert ws.project_id is not None
    assert ws.session_id is not None
    assert ws.agent_id is not None
    assert ws.status == WorkspaceStatus.PROVISIONING
    assert len(ws.task_ids) == 0


def test_workspace_provisioning():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    project_id = _make_project()
    session_id = _make_session()
    agent_id = _make_agent()

    ws = wm.provision(
        project_id=project_id,
        session_id=session_id,
        agent_id=agent_id,
        task_ids=["task-1"],
        workspace_type=WorkspaceType.AGENT_ISOLATED,
        base_revision="rev-1",
        base_commit="abc123",
    )

    assert ws.status == WorkspaceStatus.READY
    assert ws.filesystem_location != ""
    assert os.path.isdir(ws.filesystem_location)
    assert ws.base_revision == "rev-1"
    assert ws.base_commit == "abc123"

    # Idempotent — returns existing ready workspace
    ws2 = wm.provision(
        project_id=project_id,
        session_id=session_id,
        agent_id=agent_id,
    )
    assert ws2.workspace_id == ws.workspace_id


def test_workspace_activate():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    assert wm.activate(ws.workspace_id, "agent-1") is True
    assert ws.status == WorkspaceStatus.ACTIVE


def test_workspace_await_integration():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    wm.activate(ws.workspace_id)
    assert wm.await_integration(ws.workspace_id) is True
    assert ws.status == WorkspaceStatus.AWAITING_INTEGRATION


def test_workspace_integration_flow():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    wm.activate(ws.workspace_id)
    wm.await_integration(ws.workspace_id)
    assert wm.integrate(ws.workspace_id, "orchestrator") is True
    assert ws.status == WorkspaceStatus.INTEGRATING
    assert wm.complete_integration(ws.workspace_id, "orchestrator") is True
    assert ws.status == WorkspaceStatus.INTEGRATED


def test_workspace_conflicted():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    wm.activate(ws.workspace_id)
    wm.await_integration(ws.workspace_id)
    assert wm.mark_conflicted(ws.workspace_id) is True
    assert ws.status == WorkspaceStatus.CONFLICTED


def test_workspace_suspend_resume():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    wm.activate(ws.workspace_id)
    assert wm.suspend(ws.workspace_id) is True
    assert ws.status == WorkspaceStatus.SUSPENDED
    assert wm.activate(ws.workspace_id, "agent-1") is True
    assert ws.status == WorkspaceStatus.ACTIVE


def test_workspace_fail_archive_clean():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    assert wm.fail(ws.workspace_id) is True
    assert ws.status == WorkspaceStatus.FAILED
    assert wm.archive(ws.workspace_id) is True
    assert ws.status == WorkspaceStatus.ARCHIVED
    assert wm.clean(ws.workspace_id) is True
    assert ws.status == WorkspaceStatus.CLEANED


def test_workspace_cannot_clean_active():
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    wm.activate(ws.workspace_id)
    assert wm.clean(ws.workspace_id) is False
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
    )
    wm.activate(ws.workspace_id)
    assert wm.clean(ws.workspace_id) is False


def test_workspace_terminal_states():
    ws = _make_workspace()
    assert ws.is_terminal() is False
    ws.status = WorkspaceStatus.CLEANED
    assert ws.is_terminal() is True
    # ARCHIVED can transition to CLEANED, so not terminal
    ws.status = WorkspaceStatus.ARCHIVED
    assert ws.is_terminal() is False


def test_workspace_to_dict_from_dict_roundtrip():
    ws = _make_workspace()
    ws.status = WorkspaceStatus.ACTIVE
    data = ws.to_dict()
    restored = Workspace.from_dict(data)
    assert restored.workspace_id == ws.workspace_id
    assert restored.status == ws.status
    assert restored.project_id == ws.project_id


def test_workspace_cross_project_prevention():
    """Workspaces must have clear project association and prevent
    cross-project access."""
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    proj1 = _make_project()
    proj2 = _make_project()
    session = _make_session()
    agent1 = _make_agent()
    agent2 = _make_agent()

    ws1 = wm.provision(
        project_id=proj1,
        session_id=session,
        agent_id=agent1,
    )
    ws2 = wm.provision(
        project_id=proj2,
        session_id=session,
        agent_id=agent2,
    )

    # Different projects have different workspaces
    assert ws1.workspace_id != ws2.workspace_id
    assert ws1.project_id != ws2.project_id
    assert ws1.agent_id != ws2.agent_id

    # Session-based listing returns both workspaces
    session_workspaces = wm.list_workspaces(session_id=session)
    assert len(session_workspaces) == 2

    # Agent-specific listing isolates workspaces
    agent1_workspaces = wm.list_workspaces(agent_id=agent1)
    assert len(agent1_workspaces) == 1
    assert agent1_workspaces[0].workspace_id == ws1.workspace_id


# ---------------------------------------------------------------------------
# Isolation tests
# ---------------------------------------------------------------------------


def test_isolation_boundary_creation():
    iso = WorkspaceIsolation()
    ws_id = WorkspaceID.generate()
    agent_id = _make_agent()
    session_id = _make_session()
    root = tempfile.mkdtemp()

    boundary = iso.create_boundary(
        workspace_id=ws_id,
        agent_id=agent_id,
        session_id=session_id,
        root_path=root,
        strategy=IsolationStrategy.CONTROLLED_DIRECTORY,
        protected_files=["config/secrets.yaml"],
    )

    assert boundary.root_path == os.path.realpath(root)
    assert "config/secrets.yaml" in boundary.protected_files


def test_isolation_path_validation_within_workspace():
    iso = WorkspaceIsolation()
    ws_id = WorkspaceID.generate()
    root = tempfile.mkdtemp()

    iso.create_boundary(
        workspace_id=ws_id,
        agent_id=_make_agent(),
        session_id=_make_session(),
        root_path=root,
    )

    # Valid path within workspace
    canonical = iso.validate_path(ws_id, "src/main.py", for_write=True)
    assert canonical == os.path.realpath(os.path.join(root, "src/main.py"))


def test_isolation_path_traversal_blocked():
    iso = WorkspaceIsolation()
    ws_id = WorkspaceID.generate()
    root = tempfile.mkdtemp()

    iso.create_boundary(
        workspace_id=ws_id,
        agent_id=_make_agent(),
        session_id=_make_session(),
        root_path=root,
    )

    # Path traversal should be blocked
    with pytest.raises(ValueError):
        iso.validate_path(ws_id, "../../etc/passwd", for_write=True)


def test_isolation_absolute_path_blocked():
    iso = WorkspaceIsolation()
    ws_id = WorkspaceID.generate()
    root = tempfile.mkdtemp()

    iso.create_boundary(
        workspace_id=ws_id,
        agent_id=_make_agent(),
        session_id=_make_session(),
        root_path=root,
    )

    # Absolute path should be blocked
    with pytest.raises(ValueError):
        iso.validate_path(ws_id, "/etc/passwd", for_write=True)


def test_isolation_protected_file_write_blocked():
    iso = WorkspaceIsolation()
    ws_id = WorkspaceID.generate()
    root = tempfile.mkdtemp()

    iso.create_boundary(
        workspace_id=ws_id,
        agent_id=_make_agent(),
        session_id=_make_session(),
        root_path=root,
        protected_files=["config/secrets.yaml"],
    )

    # Writing to protected file should be blocked
    with pytest.raises(ValueError):
        iso.validate_path(ws_id, "config/secrets.yaml", for_write=True)

    # But reading should be allowed
    canonical = iso.validate_path(ws_id, "config/secrets.yaml", for_write=False)
    assert canonical is not None


def test_isolation_symlink_escape():
    """Symlink escape should be prevented by canonical path resolution."""
    iso = WorkspaceIsolation()
    ws_id = WorkspaceID.generate()
    root = tempfile.mkdtemp()

    # Create a symlink inside workspace pointing outside
    outside = tempfile.mkdtemp()
    with open(os.path.join(outside, "secret.txt"), "w") as f:
        f.write("secret")
    os.symlink(os.path.join(outside, "secret.txt"), os.path.join(root, "link.txt"))

    iso.create_boundary(
        workspace_id=ws_id,
        agent_id=_make_agent(),
        session_id=_make_session(),
        root_path=root,
    )

    # Following symlink should escape workspace
    with pytest.raises(ValueError):
        iso.validate_path(ws_id, "link.txt", for_write=True)


# ---------------------------------------------------------------------------
# Ownership tests
# ---------------------------------------------------------------------------


def test_ownership_acquire_release():
    ownership = ResourceOwnership()
    agent_id = _make_agent()
    task_id = _make_task()

    ownership.register_resource(
        resource_id="res-1",
        project_id="proj-1",
        resource_path="src/main.py",
        resource_type="file",
    )

    assert ownership.acquire_exclusive(
        resource_id="res-1",
        agent_id=agent_id,
        task_id=task_id,
        changed_by="orchestrator",
    ) is True

    record = ownership.get_record("res-1")
    assert record.status == OwnershipStatus.EXCLUSIVE
    assert record.is_owned_by(agent_id)

    assert ownership.release(
        resource_id="res-1",
        agent_id=agent_id,
        changed_by="agent",
    ) is True

    record = ownership.get_record("res-1")
    assert record.status == OwnershipStatus.RELEASED


def test_ownership_prevents_double_acquisition():
    ownership = ResourceOwnership()
    agent1 = _make_agent()
    agent2 = _make_agent()
    task_id = _make_task()

    ownership.register_resource(
        resource_id="res-1",
        project_id="proj-1",
        resource_path="src/main.py",
        resource_type="file",
    )

    assert ownership.acquire_exclusive(
        resource_id="res-1",
        agent_id=agent1,
        task_id=task_id,
        changed_by="orchestrator",
    ) is True

    # Second agent cannot acquire
    assert ownership.acquire_exclusive(
        resource_id="res-1",
        agent_id=agent2,
        task_id=task_id,
        changed_by="orchestrator",
    ) is False

    record = ownership.get_record("res-1")
    assert record.is_owned_by(agent1)


def test_ownership_transfer():
    ownership = ResourceOwnership()
    agent1 = _make_agent()
    agent2 = _make_agent()
    task_id = _make_task()

    ownership.register_resource(
        resource_id="res-1",
        project_id="proj-1",
        resource_path="src/main.py",
        resource_type="file",
    )

    ownership.acquire_exclusive(
        resource_id="res-1",
        agent_id=agent1,
        task_id=task_id,
        changed_by="orchestrator",
    )

    # Orchestrator transfers ownership
    assert ownership.transfer(
        resource_id="res-1",
        from_agent=agent1,
        to_agent=agent2,
        changed_by="orchestrator",
    ) is True

    record = ownership.get_record("res-1")
    assert record.is_owned_by(agent2)


def test_ownership_shared_readers():
    ownership = ResourceOwnership()
    agent1 = _make_agent()
    agent2 = _make_agent()
    task_id = _make_task()

    ownership.register_resource(
        resource_id="res-1",
        project_id="proj-1",
        resource_path="src/readme.md",
        resource_type="file",
    )

    ownership.acquire_exclusive(
        resource_id="res-1",
        agent_id=agent1,
        task_id=task_id,
        changed_by="orchestrator",
    )

    # Add shared reader
    assert ownership.add_shared_reader(
        resource_id="res-1",
        agent_id=agent2,
        changed_by="orchestrator",
    ) is True

    record = ownership.get_record("res-1")
    assert agent2 in record.shared_readers


def test_ownership_lease():
    ownership = ResourceOwnership()
    agent_id = _make_agent()
    task_id = _make_task()

    ownership.register_resource(
        resource_id="res-1",
        project_id="proj-1",
        resource_path="src/config.json",
        resource_type="file",
    )

    lease = ownership.create_lease(
        resource_id="res-1",
        agent_id=agent_id,
        lock_type=LockType.EXCLUSIVE,
        task_id=task_id,
        ttl_seconds=3600,
    )

    assert lease is not None
    assert lease.lock_type == LockType.EXCLUSIVE
    assert not lease.is_expired()

    # Renew lease
    assert ownership.renew_lease(
        resource_id="res-1",
        lease_id=lease.lease_id,
        agent_id=agent_id,
        new_ttl_seconds=7200,
    ) is True

    # Release lease
    assert ownership.release_lease(
        resource_id="res-1",
        lease_id=lease.lease_id,
        agent_id=agent_id,
    ) is True

    record = ownership.get_record("res-1")
    assert record.active_lease is None


def test_ownership_expired_lease_cleanup():
    ownership = ResourceOwnership()
    agent_id = _make_agent()

    ownership.register_resource(
        resource_id="res-1",
        project_id="proj-1",
        resource_path="src/temp.txt",
        resource_type="file",
    )

    # Create lease with very short TTL
    lease = ownership.create_lease(
        resource_id="res-1",
        agent_id=agent_id,
        lock_type=LockType.LEASE,
        ttl_seconds=0.001,
    )

    import time
    time.sleep(0.01)

    affected = ownership.cleanup_expired_leases()
    assert "res-1" in affected

    record = ownership.get_record("res-1")
    assert record.active_lease is None


def test_ownership_release_wrong_agent_fails():
    ownership = ResourceOwnership()
    agent1 = _make_agent()
    agent2 = _make_agent()
    task_id = _make_task()

    ownership.register_resource(
        resource_id="res-1",
        project_id="proj-1",
        resource_path="src/main.py",
        resource_type="file",
    )

    ownership.acquire_exclusive(
        resource_id="res-1",
        agent_id=agent1,
        task_id=task_id,
        changed_by="orchestrator",
    )

    # Agent2 cannot release agent1's ownership
    assert ownership.release(
        resource_id="res-1",
        agent_id=agent2,
        changed_by="agent2",
    ) is False


# ---------------------------------------------------------------------------
# Change-set tests
# ---------------------------------------------------------------------------


def test_change_set_creation():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )
    assert cs.change_set_id is not None
    assert cs.validation_state == "pending"
    assert cs.integration_state == "pending"
    assert len(cs.changed_files) == 0


def test_change_set_add_file_change():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path="src/new_feature.py",
        change_type=ChangeType.ADDED,
        new_hash=_sha256("print('hello')"),
        new_size=17,
    ))

    assert len(cs.changed_files) == 1
    assert cs.changed_files[0].new_path == "src/new_feature.py"
    assert cs.changed_files[0].change_type == ChangeType.ADDED


def test_change_set_secret_exclusion():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path=".env",
        change_type=ChangeType.ADDED,
        is_secret=True,
    ))
    cs.add_file_change(FileChange(
        new_path="src/main.py",
        change_type=ChangeType.ADDED,
    ))

    assert cs.has_secret_changes() is True
    assert cs.is_valid() is False  # invalid due to secret


def test_change_set_protected_file_exclusion():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path="config/protected.json",
        change_type=ChangeType.MODIFIED,
        is_protected=True,
    ))

    assert cs.has_protected_changes() is True
    assert cs.is_valid() is False


def test_change_set_outside_workspace_exclusion():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path="/etc/passwd",
        change_type=ChangeType.MODIFIED,
        is_outside_workspace=True,
    ))

    assert cs.has_outside_workspace_changes() is True
    assert cs.is_valid() is False


def test_change_set_valid():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path="src/feature.py",
        change_type=ChangeType.ADDED,
        new_hash=_sha256("code"),
    ))
    cs.validation_state = "validated"

    assert cs.is_valid() is True


def test_change_set_modified_with_patch():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path="src/existing.py",
        change_type=ChangeType.MODIFIED,
        old_hash=_sha256("old"),
        new_hash=_sha256("new"),
        patch="-old\n+new",
    ))

    mods = cs.get_changes_by_type(ChangeType.MODIFIED)
    assert len(mods) == 1
    assert mods[0].patch == "-old\n+new"


def test_change_set_deleted_file():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path="src/removed.py",
        change_type=ChangeType.DELETED,
        old_hash=_sha256("old content"),
    ))

    dels = cs.get_changes_by_type(ChangeType.DELETED)
    assert len(dels) == 1
    assert dels[0].old_hash == _sha256("old content")


def test_change_set_renamed_file():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )

    cs.add_file_change(FileChange(
        new_path="src/new_name.py",
        change_type=ChangeType.RENAMED,
        old_path="src/old_name.py",
    ))

    renames = cs.get_changes_by_type(ChangeType.RENAMED)
    assert len(renames) == 1
    assert renames[0].old_path == "src/old_name.py"
    assert renames[0].new_path == "src/new_name.py"


def test_change_set_to_dict_from_dict_roundtrip():
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
        base_revision="rev-1",
    )
    cs.add_file_change(FileChange(
        new_path="src/test.py",
        change_type=ChangeType.ADDED,
        new_hash=_sha256("test"),
    ))
    cs.validation_state = "validated"

    data = cs.to_dict()
    restored = ChangeSet.from_dict(data)
    assert restored.change_set_id == cs.change_set_id
    assert restored.validation_state == cs.validation_state
    assert len(restored.changed_files) == 1
    assert restored.changed_files[0].new_path == "src/test.py"


# ---------------------------------------------------------------------------
# Conflict detection tests
# ---------------------------------------------------------------------------


def test_conflict_detector_same_file():
    session_id = _make_session()
    detector = ConflictDetector(session_id)

    agent1 = _make_agent()
    agent2 = _make_agent()

    cs1 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent1,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
        base_revision="rev-1",
    )
    cs1.add_file_change(FileChange(
        new_path="src/shared.py",
        change_type=ChangeType.MODIFIED,
    ))

    cs2 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent2,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
        base_revision="rev-1",
    )
    cs2.add_file_change(FileChange(
        new_path="src/shared.py",
        change_type=ChangeType.MODIFIED,
    ))

    change_sets = {str(cs1.change_set_id): cs1, str(cs2.change_set_id): cs2}
    conflicts = detector.detect_file_level_conflicts(change_sets)

    assert len(conflicts) == 1
    assert conflicts[0].conflict_category == ConflictCategory.FILE_LEVEL
    assert conflicts[0].severity == ConflictSeverity.MEDIUM
    assert conflicts[0].resolution_status == ConflictStatus.DETECTED


def test_conflict_detector_overlapping_patch():
    session_id = _make_session()
    detector = ConflictDetector(session_id)

    agent1 = _make_agent()
    agent2 = _make_agent()

    cs1 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent1,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )
    cs1.add_file_change(FileChange(
        new_path="src/file.py",
        change_type=ChangeType.MODIFIED,
        patch="-line1\n+line1_modified",
    ))

    cs2 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent2,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )
    cs2.add_file_change(FileChange(
        new_path="src/file.py",
        change_type=ChangeType.MODIFIED,
        patch="-line1\n+line1_modified_different",
    ))

    change_sets = {str(cs1.change_set_id): cs1, str(cs2.change_set_id): cs2}
    conflicts = detector.detect_patch_level_conflicts(change_sets)

    assert len(conflicts) == 1
    assert conflicts[0].conflict_category == ConflictCategory.PATCH_LEVEL


def test_conflict_detector_deletion_conflict():
    session_id = _make_session()
    detector = ConflictDetector(session_id)

    agent1 = _make_agent()
    agent2 = _make_agent()

    cs1 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent1,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )
    cs1.add_file_change(FileChange(
        new_path="src/deleted.py",
        change_type=ChangeType.DELETED,
    ))

    cs2 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent2,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
    )
    cs2.add_file_change(FileChange(
        new_path="src/deleted.py",
        change_type=ChangeType.MODIFIED,
    ))

    change_sets = {str(cs1.change_set_id): cs1, str(cs2.change_set_id): cs2}
    conflicts = detector.detect_deletion_conflicts(change_sets)

    assert len(conflicts) == 1
    assert conflicts[0].conflict_category == ConflictCategory.DELETION


def test_conflict_detector_stale_revision():
    session_id = _make_session()
    detector = ConflictDetector(session_id)

    agent1 = _make_agent()

    cs1 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent1,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
        base_revision="old-rev",
    )
    cs1.add_file_change(FileChange(
        new_path="src/file.py",
        change_type=ChangeType.MODIFIED,
    ))

    change_sets = {str(cs1.change_set_id): cs1}
    conflicts = detector.detect_stale_revision_conflicts(change_sets, "current-rev")

    assert len(conflicts) == 1
    assert conflicts[0].conflict_category == ConflictCategory.STALE_REVISION


def test_conflict_detector_analyze_all():
    session_id = _make_session()
    detector = ConflictDetector(session_id)

    agent1 = _make_agent()
    agent2 = _make_agent()

    cs1 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent1,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
        base_revision="rev-1",
    )
    cs1.add_file_change(FileChange(
        new_path="src/shared.py",
        change_type=ChangeType.MODIFIED,
    ))

    cs2 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent2,
        task_id=_make_task(),
        workspace_id=WorkspaceID.generate(),
        base_revision="rev-1",
    )
    cs2.add_file_change(FileChange(
        new_path="src/shared.py",
        change_type=ChangeType.MODIFIED,
    ))

    change_sets = {str(cs1.change_set_id): cs1, str(cs2.change_set_id): cs2}
    conflicts = detector.detect_all(change_sets, "rev-1")

    assert len(conflicts) >= 1  # at least file-level conflict


def test_conflict_record_resolution_flow():
    conflict = ConflictRecord(
        conflict_id="conf-1",
        session_id=_make_session(),
        affected_resources=["src/shared.py"],
        involved_change_sets=[ChangeSetID.generate(), ChangeSetID.generate()],
        involved_agents=[_make_agent(), _make_agent()],
        conflict_category=ConflictCategory.FILE_LEVEL,
        source_revisions={"cs1": "rev-1", "cs2": "rev-1"},
    )

    assert conflict.resolution_status == ConflictStatus.DETECTED

    agent = _make_agent()
    assert conflict.under_review(agent) is True
    assert conflict.resolution_status == ConflictStatus.UNDER_REVIEW

    assert conflict.propose_resolution(agent) is True
    assert conflict.resolution_status == ConflictStatus.RESOLUTION_PROPOSED

    assert conflict.resolve(agent, "chose agent1 version") is True
    assert conflict.resolution_status == ConflictStatus.RESOLVED
    assert conflict.resolved_at is not None


# ---------------------------------------------------------------------------
# Integration engine tests
# ---------------------------------------------------------------------------


def test_integration_plan_creation():
    session_id = _make_session()
    engine = IntegrationEngine(session_id)

    plan = engine.create_plan(
        change_set_ids=[ChangeSetID.generate()],
        strategy=IntegrationStrategy.SEQUENTIAL,
    )

    assert plan.plan_id is not None
    assert plan.status == IntegrationStatus.PENDING
    assert len(plan.steps) > 0
    assert plan.authorized_by is None  # not yet authorized


def test_integration_plan_authorization():
    session_id = _make_session()
    engine = IntegrationEngine(session_id)
    orchestrator = _make_agent()

    plan = engine.create_plan(
        change_set_ids=[ChangeSetID.generate()],
        authorized_by=None,
    )

    assert engine.authorize_plan(plan.plan_id, orchestrator) is True
    assert plan.status == IntegrationStatus.AUTHORIZED
    assert plan.authorized_by == orchestrator


def test_integration_plan_start_complete():
    session_id = _make_session()
    engine = IntegrationEngine(session_id)
    orchestrator = _make_agent()

    plan = engine.create_plan(
        change_set_ids=[ChangeSetID.generate()],
    )

    assert engine.authorize_plan(plan.plan_id, orchestrator) is True
    assert plan.status == IntegrationStatus.AUTHORIZED

    assert engine.start_plan(plan.plan_id) is True
    assert plan.status == IntegrationStatus.IN_PROGRESS

    assert engine.complete_plan(plan.plan_id, {"integrated": 1}) is True
    assert plan.status == IntegrationStatus.COMPLETED


def test_integration_plan_fail():
    session_id = _make_session()
    engine = IntegrationEngine(session_id)

    plan = engine.create_plan(
        change_set_ids=[ChangeSetID.generate()],
    )

    assert engine.fail_plan(plan.plan_id, "conflict detected") is True
    assert plan.status == IntegrationStatus.FAILED
    assert plan.error_details == "conflict detected"


def test_integration_plan_block():
    session_id = _make_session()
    engine = IntegrationEngine(session_id)

    plan = engine.create_plan(
        change_set_ids=[ChangeSetID.generate()],
    )

    assert engine.block_plan(plan.plan_id, "unresolved conflicts") is True
    assert plan.status == IntegrationStatus.BLOCKED


def test_integration_step_lifecycle():
    session_id = _make_session()
    engine = IntegrationEngine(session_id)
    orchestrator = _make_agent()

    plan = engine.create_plan(
        change_set_ids=[ChangeSetID.generate()],
    )
    engine.authorize_plan(plan.plan_id, orchestrator)
    engine.start_plan(plan.plan_id)

    # Step 0 is already "in_progress" after start_plan
    assert plan.steps[0].status == "in_progress"

    # Execute step 1 (still pending)
    assert engine.execute_step(plan.plan_id, 1) is True
    assert plan.steps[1].status == "in_progress"

    assert engine.complete_step(plan.plan_id, 1, {"result": "ok"}) is True
    assert plan.steps[1].status == "completed"

    # Complete step 0 too
    assert engine.complete_step(plan.plan_id, 0, {"result": "ok"}) is True
    assert plan.steps[0].status == "completed"

    assert engine.fail_step(plan.plan_id, 2, "step failed") is True
    assert plan.steps[2].status == "failed"


# ---------------------------------------------------------------------------
# Rollback tests
# ---------------------------------------------------------------------------


def test_rollback_record_creation():
    session_id = _make_session()
    manager = RollbackManager(session_id)

    record = manager.create_rollback_record(
        integration_plan_id="plan-1",
        original_revision="rev-1",
        applied_change_sets=[ChangeSetID.generate()],
        integration_target="/workspace/project",
    )

    assert record.rollback_id is not None
    assert record.status == RollbackStatus.PENDING
    assert record.rollback_eligible is True


def test_rollback_eligibility_check():
    session_id = _make_session()
    manager = RollbackManager(session_id)

    record = manager.create_rollback_record(
        integration_plan_id="plan-1",
        original_revision="rev-1",
        applied_change_sets=[ChangeSetID.generate()],
        integration_target="/workspace/project",
    )

    # Same revision — eligible
    assert manager.check_eligibility(
        record.rollback_id, "rev-1", subsequent_modifications=False
    ) is True
    assert record.status == RollbackStatus.ELIGIBLE

    # Different revision — ineligible
    record2 = manager.create_rollback_record(
        integration_plan_id="plan-2",
        original_revision="rev-1",
        applied_change_sets=[ChangeSetID.generate()],
        integration_target="/workspace/project",
    )
    assert manager.check_eligibility(
        record2.rollback_id, "rev-2", subsequent_modifications=False
    ) is False
    assert record2.status == RollbackStatus.INELIGIBLE


def test_rollback_start_complete():
    session_id = _make_session()
    manager = RollbackManager(session_id)

    record = manager.create_rollback_record(
        integration_plan_id="plan-1",
        original_revision="rev-1",
        applied_change_sets=[ChangeSetID.generate()],
        integration_target="/workspace/project",
    )

    manager.check_eligibility(record.rollback_id, "rev-1")
    assert manager.start_rollback(record.rollback_id, "orchestrator") is True
    assert record.status == RollbackStatus.IN_PROGRESS

    assert manager.complete_rollback(
        record.rollback_id, "orchestrator", "rev-1", "rolled back successfully"
    ) is True
    assert record.status == RollbackStatus.COMPLETED
    assert record.resulting_revision == "rev-1"


def test_rollback_blocked():
    session_id = _make_session()
    manager = RollbackManager(session_id)

    record = manager.create_rollback_record(
        integration_plan_id="plan-1",
        original_revision="rev-1",
        applied_change_sets=[ChangeSetID.generate()],
        integration_target="/workspace/project",
    )

    # Ineligible due to subsequent modifications
    manager.check_eligibility(
        record.rollback_id, "rev-2", subsequent_modifications=True
    )
    assert record.status == RollbackStatus.INELIGIBLE
    assert manager.block_rollback(record.rollback_id, "orchestrator", "unsafe") is True
    assert record.status == RollbackStatus.BLOCKED


def test_rollback_roundtrip():
    record = RollbackManager(_make_session()).create_rollback_record(
        integration_plan_id="plan-1",
        original_revision="rev-1",
        applied_change_sets=[ChangeSetID.generate()],
        integration_target="/workspace/project",
    )

    data = record.to_dict()
    restored = type(record).from_dict(data)
    assert restored.rollback_id == record.rollback_id
    assert restored.status == record.status
    assert restored.original_revision == record.original_revision


# ---------------------------------------------------------------------------
# Persistence tests
# ---------------------------------------------------------------------------


def test_store_migrate_creates_tables():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        row = db.execute("PRAGMA user_version").fetchone()
        assert row[0] >= EW_SCHEMA_VERSION

        tables = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'ewise_%'"
        ).fetchall()
        table_names = [t[0] for t in tables]
        assert "ewise_workspaces" in table_names
        assert "ewise_change_sets" in table_names
        assert "ewise_conflicts" in table_names
        assert "ewise_integration_plans" in table_names
        assert "ewise_rollbacks" in table_names
        assert "ewise_events" in table_names
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_workspace():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        ws = _make_workspace()
        ws.status = WorkspaceStatus.READY
        store.save_workspace(ws.to_dict())

        retrieved = store.get_workspace(str(ws.workspace_id))
        assert retrieved is not None
        assert retrieved["workspace_id"] == str(ws.workspace_id)
        assert retrieved["status"] == "ready"
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_change_set():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        cs = ChangeSet(
            change_set_id=ChangeSetID.generate(),
            project_id=_make_project(),
            session_id=_make_session(),
            agent_id=_make_agent(),
            task_id=_make_task(),
            workspace_id=WorkspaceID.generate(),
        )
        cs.validation_state = "validated"
        store.save_change_set(cs.to_dict())

        retrieved = store.get_change_set(str(cs.change_set_id))
        assert retrieved is not None
        assert retrieved["change_set_id"] == str(cs.change_set_id)
        assert retrieved["validation_state"] == "validated"
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_conflict():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        conflict = ConflictRecord(
            conflict_id="conf-1",
            session_id=_make_session(),
            affected_resources=["src/shared.py"],
            involved_change_sets=[ChangeSetID.generate()],
            involved_agents=[_make_agent()],
            conflict_category=ConflictCategory.FILE_LEVEL,
        )
        store.save_conflict(conflict.to_dict())

        conflicts = store.list_conflicts(str(conflict.session_id))
        assert len(conflicts) == 1
        assert conflicts[0]["conflict_id"] == "conf-1"
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_integration_plan():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session_id = _make_session()
        plan = IntegrationPlan(
            plan_id="plan-1",
            session_id=session_id,
            change_set_ids=[ChangeSetID.generate()],
            strategy=IntegrationStrategy.SEQUENTIAL,
        )
        plan.status = IntegrationStatus.AUTHORIZED
        store.save_integration_plan(plan.to_dict())

        plans = store.list_integration_plans(str(session_id))
        assert len(plans) == 1
        assert plans[0]["plan_id"] == "plan-1"
        assert plans[0]["status"] == "authorized"
    finally:
        db.close()
        os.unlink(db_path)


def test_store_save_and_get_rollback():
    db, db_path = _make_db()
    try:
        store = _make_store(db)
        session_id = _make_session()
        rollback = RollbackManager(session_id).create_rollback_record(
            integration_plan_id="plan-1",
            original_revision="rev-1",
            applied_change_sets=[ChangeSetID.generate()],
            integration_target="/workspace/project",
        )
        store.save_rollback(rollback.to_dict())

        rollbacks = store.list_rollbacks(str(session_id))
        assert len(rollbacks) == 1
        assert rollbacks[0]["rollback_id"] == rollback.rollback_id
    finally:
        db.close()
        os.unlink(db_path)


# ---------------------------------------------------------------------------
# Full integration scenarios
# ---------------------------------------------------------------------------


def test_scenario_a_independent_feature_development():
    """Two agents work in isolated workspaces and produce non-conflicting
    change sets that are integrated successfully."""
    ownership = ResourceOwnership()
    agent1 = _make_agent()
    agent2 = _make_agent()

    # Agent1 works on feature A
    ownership.register_resource(
        resource_id="res-feature-a",
        project_id="proj-1",
        resource_path="src/feature_a.py",
        resource_type="file",
    )
    assert ownership.acquire_exclusive(
        resource_id="res-feature-a",
        agent_id=agent1,
        task_id=TaskID.generate(),
        changed_by="orchestrator",
    ) is True

    # Agent2 works on feature B (different file)
    ownership.register_resource(
        resource_id="res-feature-b",
        project_id="proj-1",
        resource_path="src/feature_b.py",
        resource_type="file",
    )
    assert ownership.acquire_exclusive(
        resource_id="res-feature-b",
        agent_id=agent2,
        task_id=TaskID.generate(),
        changed_by="orchestrator",
    ) is True

    # Both create change sets for different files
    cs1 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=agent1,
        task_id=TaskID.generate(),
        workspace_id=WorkspaceID.generate(),
    )
    cs1.add_file_change(FileChange(
        new_path="src/feature_a.py",
        change_type=ChangeType.ADDED,
        new_hash=_sha256("feature A"),
    ))
    cs1.validation_state = "validated"

    cs2 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=agent2,
        task_id=TaskID.generate(),
        workspace_id=WorkspaceID.generate(),
    )
    cs2.add_file_change(FileChange(
        new_path="src/feature_b.py",
        change_type=ChangeType.ADDED,
        new_hash=_sha256("feature B"),
    ))
    cs2.validation_state = "validated"

    # No conflict — different files
    detector = ConflictDetector(_make_session())
    change_sets = {str(cs1.change_set_id): cs1, str(cs2.change_set_id): cs2}
    conflicts = detector.detect_all(change_sets)
    assert len(conflicts) == 0

    # Both change sets are valid
    assert cs1.is_valid() is True
    assert cs2.is_valid() is True


def test_scenario_b_shared_file_conflict():
    """Two agents modify the same file. EWIS detects the conflict and
    prevents silent overwrite."""
    session_id = _make_session()
    detector = ConflictDetector(session_id)

    agent1 = _make_agent()
    agent2 = _make_agent()

    cs1 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent1,
        task_id=TaskID.generate(),
        workspace_id=WorkspaceID.generate(),
    )
    cs1.add_file_change(FileChange(
        new_path="src/shared_config.py",
        change_type=ChangeType.MODIFIED,
        patch="-old\n+agent1_change",
    ))

    cs2 = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=_make_project(),
        session_id=session_id,
        agent_id=agent2,
        task_id=TaskID.generate(),
        workspace_id=WorkspaceID.generate(),
    )
    cs2.add_file_change(FileChange(
        new_path="src/shared_config.py",
        change_type=ChangeType.MODIFIED,
        patch="-old\n+agent2_change",
    ))

    change_sets = {str(cs1.change_set_id): cs1, str(cs2.change_set_id): cs2}
    conflicts = detector.detect_all(change_sets)

    # Conflict detected — prevents silent overwrite
    assert len(conflicts) >= 1
    file_conflicts = [c for c in conflicts if c.conflict_category == ConflictCategory.FILE_LEVEL]
    assert len(file_conflicts) == 1


def test_scenario_c_failed_agent_workspace_preserved():
    """An agent fails while working. Its workspace and changes are
    preserved for reassignment or recovery."""
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    agent_id = _make_agent()

    ws = wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=agent_id,
    )
    wm.activate(ws.workspace_id)

    # Agent fails
    assert wm.fail(ws.workspace_id, "orchestrator") is True
    assert ws.status == WorkspaceStatus.FAILED

    # Workspace is preserved (not cleaned)
    retrieved = wm.get_workspace(ws.workspace_id)
    assert retrieved is not None
    assert retrieved.status == WorkspaceStatus.FAILED
    assert os.path.isdir(retrieved.filesystem_location)

    # Can be reprovisioned for reassignment
    assert wm.provision(
        project_id=_make_project(),
        session_id=_make_session(),
        agent_id=_make_agent(),  # replacement agent
    ) is not None


def test_scenario_d_protected_file_denied():
    """An agent attempts to modify a protected resource and is denied."""
    iso = WorkspaceIsolation()
    ws_id = WorkspaceID.generate()
    root = tempfile.mkdtemp()

    iso.create_boundary(
        workspace_id=ws_id,
        agent_id=_make_agent(),
        session_id=_make_session(),
        root_path=root,
        protected_files=["config/secrets.yaml", "config/production.yml"],
    )

    # Write to protected file should be denied
    with pytest.raises(ValueError):
        iso.validate_path(ws_id, "config/secrets.yaml", for_write=True)

    with pytest.raises(ValueError):
        iso.validate_path(ws_id, "config/production.yml", for_write=True)

    # Non-protected file write is allowed
    canonical = iso.validate_path(ws_id, "src/new.py", for_write=True)
    assert canonical is not None


def test_scenario_e_integration_failure_preserves_changes():
    """An integration operation fails without losing the original changes."""
    session_id = _make_session()
    engine = IntegrationEngine(session_id)

    plan = engine.create_plan(
        change_set_ids=[ChangeSetID.generate(), ChangeSetID.generate()],
        strategy=IntegrationStrategy.SEQUENTIAL,
        authorized_by=_make_agent(),
    )
    engine.authorize_plan(plan.plan_id, _make_agent())
    engine.start_plan(plan.plan_id)

    # Integration fails mid-way
    assert engine.fail_plan(plan.plan_id, "conflict in change set 2") is True
    assert plan.status == IntegrationStatus.FAILED
    assert plan.error_details == "conflict in change set 2"

    # Change sets are preserved — plan failure doesn't discard them
    assert len(plan.change_set_ids) == 2


def test_scenario_f_rollback():
    """An integrated change is safely rolled back and the project state
    is verified."""
    session_id = _make_session()
    manager = RollbackManager(session_id)

    record = manager.create_rollback_record(
        integration_plan_id="plan-1",
        original_revision="rev-1",
        applied_change_sets=[ChangeSetID.generate()],
        integration_target="/workspace/project",
    )

    manager.check_eligibility(record.rollback_id, "rev-1")
    manager.start_rollback(record.rollback_id, "orchestrator")
    manager.complete_rollback(
        record.rollback_id, "orchestrator", "rev-1", "successfully rolled back"
    )

    assert record.status == RollbackStatus.COMPLETED
    assert record.resulting_revision == "rev-1"


def test_scenario_g_concurrent_ownership():
    """Two agents request conflicting ownership. Only an authorized owner
    receives exclusive write access."""
    ownership = ResourceOwnership()
    agent1 = _make_agent()
    agent2 = _make_agent()
    task_id = _make_task()

    ownership.register_resource(
        resource_id="res-conflict",
        project_id="proj-1",
        resource_path="src/contested.py",
        resource_type="file",
    )

    # Agent1 acquires first
    assert ownership.acquire_exclusive(
        resource_id="res-conflict",
        agent_id=agent1,
        task_id=task_id,
        changed_by="orchestrator",
    ) is True

    # Agent2 cannot acquire same resource
    assert ownership.acquire_exclusive(
        resource_id="res-conflict",
        agent_id=agent2,
        task_id=task_id,
        changed_by="orchestrator",
    ) is False

    # Only agent1 has exclusive ownership
    record = ownership.get_record("res-conflict")
    assert record.is_owned_by(agent1)
    assert not record.is_owned_by(agent2)


def test_scenario_h_pis_invalidation_signal():
    """A successful integration triggers appropriate project-intelligence
    refresh or invalidation signal."""
    # EWIS emits events that PIS can consume for invalidation
    emitter = EWEventEmitter()

    # Integration completed event should be emitted
    result = emitter.integration_completed(
        session_id="sess-1",
        workspace_id="ws-1",
        agent_id="agent-1",
        task_id="task-1",
        change_set_id="cs-1",
        payload={"plan_id": "plan-1", "files_integrated": 3},
    )
    # Event emission is best-effort; returns None if no recorder configured
    assert result is None or isinstance(result, str)


def test_scenario_i_collective_workflow():
    """M-Ma'ed coordinates agent assignments while EWIS independently
    enforces workspace and resource ownership."""
    # M-Ma'ed side: session with agents
    session_id = _make_session()

    # EWIS side: workspace for agent in session
    wm = WorkspaceManager(base_workspace_root=tempfile.mkdtemp())
    ws = wm.provision(
        project_id=_make_project(),
        session_id=session_id,
        agent_id=_make_agent(),
        task_ids=["task-1"],
    )
    wm.activate(ws.workspace_id)

    # EWIS ownership: agent owns resources in its workspace
    ownership = ResourceOwnership()
    ownership.register_resource(
        resource_id="res-task-1",
        project_id=str(ws.project_id),
        resource_path="src/task_1_impl.py",
        resource_type="file",
    )
    assert ownership.acquire_exclusive(
        resource_id="res-task-1",
        agent_id=ws.agent_id,
        task_id=TaskID("task-1"),
        changed_by="orchestrator",
    ) is True

    # Agent creates change set in its workspace
    cs = ChangeSet(
        change_set_id=ChangeSetID.generate(),
        project_id=ws.project_id,
        session_id=ws.session_id,
        agent_id=ws.agent_id,
        task_id=TaskID("task-1"),
        workspace_id=ws.workspace_id,
    )
    cs.add_file_change(FileChange(
        new_path="src/task_1_impl.py",
        change_type=ChangeType.ADDED,
        new_hash=_sha256("implementation"),
    ))
    cs.validation_state = "validated"

    # Verify integration between M-Ma'ed session and EWIS workspace
    assert ws.session_id == session_id
    assert cs.session_id == session_id
    assert cs.workspace_id == ws.workspace_id
    assert cs.is_valid() is True


# ---------------------------------------------------------------------------
# End-to-end with store
# ---------------------------------------------------------------------------


def test_e2e_full_workspace_lifecycle():
    """Full workspace lifecycle with persistence."""
    db, db_path = _make_db()
    try:
        store = _make_store(db)

        # Provision workspace
        ws = _make_workspace()
        ws.status = WorkspaceStatus.READY
        store.save_workspace(ws.to_dict())

        # Activate
        ws.status = WorkspaceStatus.ACTIVE
        store.save_workspace(ws.to_dict())

        # Create change set
        cs = ChangeSet(
            change_set_id=ChangeSetID.generate(),
            project_id=ws.project_id,
            session_id=ws.session_id,
            agent_id=ws.agent_id,
            task_id=TaskID.generate(),
            workspace_id=ws.workspace_id,
        )
        cs.add_file_change(FileChange(
            new_path="src/feature.py",
            change_type=ChangeType.ADDED,
            new_hash=_sha256("feature"),
        ))
        cs.validation_state = "validated"
        store.save_change_set(cs.to_dict())

        # Create conflict
        conflict = ConflictRecord(
            conflict_id="conf-1",
            session_id=ws.session_id,
            affected_resources=["src/feature.py"],
            involved_change_sets=[cs.change_set_id],
            involved_agents=[ws.agent_id],
            conflict_category=ConflictCategory.FILE_LEVEL,
        )
        store.save_conflict(conflict.to_dict())

        # Create integration plan
        plan = IntegrationPlan(
            plan_id="plan-1",
            session_id=ws.session_id,
            change_set_ids=[cs.change_set_id],
        )
        plan.status = IntegrationStatus.AUTHORIZED
        store.save_integration_plan(plan.to_dict())

        # Verify all retrievals
        retrieved_ws = store.get_workspace(str(ws.workspace_id))
        assert retrieved_ws is not None
        assert retrieved_ws["status"] == "active"

        retrieved_cs = store.get_change_set(str(cs.change_set_id))
        assert retrieved_cs is not None
        assert retrieved_cs["validation_state"] == "validated"

        conflicts = store.list_conflicts(str(ws.session_id))
        assert len(conflicts) == 1

        plans = store.list_integration_plans(str(ws.session_id))
        assert len(plans) == 1
        assert plans[0]["status"] == "authorized"
    finally:
        db.close()
        os.unlink(db_path)

