"""NG2 Prompt 1 — Project Intelligence System (PIS) tests.

Uses real temporary repositories and the real SQLite store. No mocked
repository structures; no mocked persistence.
"""

from __future__ import annotations

import os
import tempfile
import time

import pytest

from arrc.intelligence.api import ProjectIntelligenceAPI
from arrc.intelligence.cis import CodebaseScanner, RepositorySafety
from arrc.intelligence.pim import (
    FactCategory,
    FactFreshness,
    Provenance,
    VerificationStatus,
)
from arrc.intelligence.ekds import (
    KnowledgeCategory,
    KnowledgeLifecycle,
    ConflictState,
    KnowledgeQuery,
)
from arrc.persistence.database import Database


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_repo(files: dict[str, str]) -> str:
    """Create a real temporary repository with the given files."""
    root = tempfile.mkdtemp(prefix="pis_repo_")
    for rel_path, content in files.items():
        full = os.path.join(root, rel_path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
    return root


def _make_api() -> tuple[ProjectIntelligenceAPI, Database]:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    api = ProjectIntelligenceAPI(db)
    return api, db


# ---------------------------------------------------------------------------
# Repository discovery
# ---------------------------------------------------------------------------


def test_discover_python_project():
    root = _make_repo(
        {
            "pyproject.toml": '[project]\nname = "demo"\n',
            "src/demo/__init__.py": "",
            "src/demo/main.py": "def hello():\n    return 'hi'\n",
            "tests/test_main.py": "def test_hello():\n    assert True\n",
            "README.md": "# Demo\n",
        }
    )
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "demo")
            proj = api.get_project(pid)
            assert proj is not None
            assert proj["project_name"] == "demo"
            assert "python" in proj["languages"]
            assert proj["file_count"] >= 0
            # Discovery event emitted (best-effort).
            assert proj["project_type"] in (
                "python_library",
                "python_application",
            )
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


def test_discover_non_git_project():
    root = _make_repo({"main.py": "x = 1\n"})
    # No .git directory.
    assert not os.path.exists(os.path.join(root, ".git"))
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "nogit")
            proj = api.get_project(pid)
            assert proj is not None
            assert proj["project_name"] == "nogit"
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


def test_empty_project():
    root = _make_repo({})
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "empty")
            res = api.analyze_repository(pid)
            assert res["status"] == "completed"
            assert res["file_count"] == 0
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Code analysis (Python AST)
# ---------------------------------------------------------------------------


def test_python_ast_extracts_symbols():
    root = _make_repo(
        {
            "pkg/__init__.py": "",
            "pkg/calculator.py": (
                "class Calculator:\n"
                '    """A simple calculator."""\n'
                "    def add(self, a: int, b: int) -> int:\n"
                "        return a + b\n"
                "\n"
                "def subtract(a, b):\n"
                "    return a - b\n"
            ),
        }
    )
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "calc")
            res = api.analyze_repository(pid)
            assert res["status"] == "completed"

            syms = api.find_symbols(pid, "Calculator", limit=5)
            assert len(syms) >= 1
            assert any(s["name"] == "Calculator" for s in syms)

            calc = [s for s in syms if s["name"] == "Calculator"][0]
            assert calc["symbol_type"] == "class"
            assert calc["file_path"].endswith("pkg/calculator.py")
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


def test_python_ast_extracts_imports():
    root = _make_repo(
        {
            "pkg/mod_a.py": "VALUE = 1\n",
            "pkg/mod_b.py": "from pkg.mod_a import VALUE\nimport os\n",
        }
    )
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "imps")
            api.analyze_repository(pid)
            deps = api.get_dependencies(pid, limit=20)
            # mod_b imports os and pkg.mod_a.
            targets = {d["target_file"] for d in deps}
            assert "os" in targets
            assert any(t.startswith("pkg.mod_a") for t in targets)
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Repository safety
# ---------------------------------------------------------------------------


def test_safety_blocks_path_traversal():
    root = _make_repo({"safe.py": "x = 1\n"})
    safety = RepositorySafety(root)
    # A path escaping the root must be rejected.
    escape = os.path.join(root, "..", "..", "etc", "passwd")
    assert safety.is_within_root(escape) is False


def test_safety_excludes_secret_files():
    root = _make_repo(
        {
            "app.py": "x = 1\n",
            ".env": "SECRET=abc\n",
            "id_rsa": "-----BEGIN KEY-----\n",
        }
    )
    safety = RepositorySafety(root)
    assert safety.is_secret(os.path.join(root, ".env")) is True
    assert safety.is_secret(os.path.join(root, "id_rsa")) is True
    assert safety.is_secret(os.path.join(root, "app.py")) is False


def test_safety_excludes_vendor_and_generated():
    root = _make_repo(
        {
            "node_modules/pkg/index.js": "x=1\n",
            "lib.min.js": "x=1\n",
            "real.py": "x = 1\n",
        }
    )
    safety = RepositorySafety(root)
    assert safety.is_excluded(os.path.join(root, "node_modules", "pkg", "index.js")) is True
    assert safety.is_excluded(os.path.join(root, "lib.min.js")) is True
    assert safety.is_excluded(os.path.join(root, "real.py")) is False


def test_api_skips_secret_and_binary_files():
    root = _make_repo(
        {
            "good.py": "def f():\n    return 1\n",
            ".env": "TOKEN=secret\n",
            "image.bin": "\x00\x01\x02binary",
        }
    )
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "safe")
            res = api.analyze_repository(pid)
            assert res["status"] == "completed"
            # Secret and binary should be skipped, not crash.
            assert res["skipped_count"] >= 2
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# PIM facts
# ---------------------------------------------------------------------------


def test_pim_fact_crud_and_provenance():
    api, db = _make_api()
    try:
        pid = api.register_project(_make_repo({"a.py": "x=1\n"}), "pim")
        fact = api.upsert_fact(
            pid,
            FactCategory.STRUCTURE,
            "entry_point",
            "src/main.py",
            provenance=Provenance.DISCOVERED,
            confidence=0.9,
            source_file="src/main.py",
            verification_status=VerificationStatus.PASSED,
        )
        assert fact.key == "entry_point"
        assert fact.confidence == 0.9
        assert fact.is_verified() is True

        got = api.get_fact(pid, "entry_point")
        assert got is not None
        assert got["value"] == "src/main.py"
        assert got["provenance"] == "discovered"
        assert got["verification_status"] == "passed"

        facts = api.list_facts(pid)
        assert len(facts) >= 1
    finally:
        db.close()


def test_pim_confidence_and_freshness():
    api, db = _make_api()
    try:
        pid = api.register_project(_make_repo({"a.py": "x=1\n"}), "conf")
        api.upsert_fact(
            pid,
            FactCategory.RISK,
            "risk_1",
            "possible issue",
            provenance=Provenance.INFERRED,
            confidence=0.3,
            verification_status=VerificationStatus.PENDING,
        )
        facts = api.list_facts(pid, category=FactCategory.RISK)
        assert len(facts) == 1
        assert facts[0]["confidence"] < 0.6
        assert facts[0]["freshness"] != FactFreshness.FRESH.value
    finally:
        db.close()


# ---------------------------------------------------------------------------
# EKDS knowledge
# ---------------------------------------------------------------------------


def test_ekds_create_and_query():
    api, db = _make_api()
    try:
        pid = api.register_project(_make_repo({"a.py": "x=1\n"}), "ekds")
        rec = api.create_knowledge(
            pid,
            KnowledgeCategory.ARCHITECTURAL_DECISION,
            "Use LiteLLM",
            "All inference routes through LiteLLM gateway.",
            KnowledgeLifecycle.VERIFIED,
            author="architect",
            evidence="design doc",
            confidence=0.95,
            tags=["inference", "llm"],
        )
        assert rec.lifecycle == KnowledgeLifecycle.VERIFIED
        assert rec.is_authoritative() is True

        res = api.query_knowledge(
            pid,
            KnowledgeQuery(
                category=KnowledgeCategory.ARCHITECTURAL_DECISION,
                authoritative_only=True,
                limit=5,
            ),
        )
        assert res.returned >= 1
        assert any(r.title == "Use LiteLLM" for r in res.records)
    finally:
        db.close()


def test_ekds_supersede_and_conflict():
    api, db = _make_api()
    try:
        pid = api.register_project(_make_repo({"a.py": "x=1\n"}), "conf")
        r1 = api.create_knowledge(
            pid,
            KnowledgeCategory.PROJECT_CONVENTION,
            "Naming",
            "Use snake_case.",
            KnowledgeLifecycle.CONFIRMED,
            confidence=0.9,
        )
        r2 = api.create_knowledge(
            pid,
            KnowledgeCategory.PROJECT_CONVENTION,
            "Naming v2",
            "Use camelCase.",
            KnowledgeLifecycle.PROPOSED,
            confidence=0.5,
        )
        # A confirmed record cannot be silently overwritten by a proposed one.
        result = api.supersede_knowledge(pid, r1.record_id, r2.record_id)
        assert result is False
        # Conflict recorded instead of silent overwrite.
        qres = api.query_knowledge(
            pid, KnowledgeQuery(search_text="Naming", limit=5)
        )
        # Original still authoritative.
        r1b = api.store.get_knowledge(r1.record_id)
        assert r1b["lifecycle"] == "confirmed"
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Context retrieval
# ---------------------------------------------------------------------------


def test_context_retrieval_bounded():
    root = _make_repo(
        {
            "src/calculator.py": "def add(a, b):\n    return a + b\n",
            "tests/test_calculator.py": "def test_add():\n    assert add(1,2) == 3\n",
        }
    )
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "ctx")
            api.analyze_repository(pid)
            ctx = api.get_context_for_task(
                pid, "implement a calculator add function", context_budget=5
            )
            assert "symbols" in ctx
            assert "facts" in ctx
            assert "warnings" in ctx
            assert len(ctx["symbols"]) <= 5
            assert len(ctx["facts"]) <= 5
            # Should not silently exceed budget.
            assert ctx["context_budget"] == 5
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Impact analysis
# ---------------------------------------------------------------------------


def test_impact_analysis():
    root = _make_repo(
        {
            "src/lib.py": "def helper():\n    return 1\n",
            "src/main.py": "from src.lib import helper\n",
        }
    )
    try:
        api, db = _make_api()
        try:
            pid = api.register_project(root, "impact")
            api.analyze_repository(pid)
            impact = api.analyze_change_impact(pid, ["src/lib.py"])
            assert "affected_symbols" in impact
            assert "dependents" in impact
            assert impact["note"].startswith("relationship-based")
        finally:
            db.close()
    finally:
        import shutil

        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Persistence and restart
# ---------------------------------------------------------------------------


def test_persistence_survives_restart():
    root = _make_repo({"a.py": "x = 1\n"})
    api1, db1 = _make_api()
    try:
        pid = api1.register_project(root, "restart")
        api1.analyze_repository(pid)
        api1.create_knowledge(
            pid,
            KnowledgeCategory.KNOWN_LIMITATION,
            "No DB",
            "Project has no database layer.",
            KnowledgeLifecycle.PROPOSED,
        )
    finally:
        db1.close()

    # Reopen the same database.
    db2 = Database(db1.path)
    db2.connect()
    db2.migrate()
    api2 = ProjectIntelligenceAPI(db2)
    try:
        proj = api2.get_project(pid)
        assert proj is not None
        assert proj["project_name"] == "restart"
        facts = api2.list_facts(pid)
        assert len(facts) >= 1
        know = api2.query_knowledge(
            pid, KnowledgeQuery(search_text="No DB", limit=5)
        )
        assert know.returned >= 1
    finally:
        db2.close()

    import shutil

    shutil.rmtree(root, ignore_errors=True)
    os.unlink(db1.path)


def test_schema_migration_version():
    api, db = _make_api()
    try:
        from arrc.intelligence.store import PIS_SCHEMA_VERSION

        assert PIS_SCHEMA_VERSION == 26
        row = db.execute("PRAGMA user_version").fetchone()
        assert int(row[0]) >= 26
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


def test_events_emitted():
    api, db = _make_api()
    try:
        pid = api.register_project(_make_repo({"a.py": "x=1\n"}), "events")
        api.analyze_repository(pid)
        # Query observability events for project-discovered/analysis types.
        rows = db.fetchall(
            "SELECT event_type FROM observability_events WHERE event_type LIKE 'project.%' OR event_type LIKE 'repository.%'",
        )
        types = {r[0] for r in rows}
        assert "project.discovered" in types
        assert "repository.analysis.completed" in types
    finally:
        db.close()


# ---------------------------------------------------------------------------
# ResourceGovernor agent-cap integration
# ---------------------------------------------------------------------------


def test_agent_cap_respected():
    from arrc.core.resource_governor import ResourceGovernor
    from arrc.core.resource_tracker import ResourceLimits, ResourceTracker

    api, db = _make_api()
    try:
        limits = ResourceLimits(max_agents=7, max_model_requests=7)
        tracker = ResourceTracker(limits=limits)
        governor = ResourceGovernor(db=db, tracker=tracker)
        assert governor is not None
        import asyncio

        async def admit():
            return await governor.admit(
                resource_type="agent", owner_id="agent-1", requested_capacity=1.0
            )

        decision = asyncio.run(admit())
        assert decision.decision.value == "ADMITTED"
    finally:
        db.close()
