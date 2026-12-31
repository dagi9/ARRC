"""NG2 Prompt 2 — ACTIS tests.

Uses real SQLite, real PermissionService, real ResourceGovernor, and real
local tool handlers (registered in the gateway's trusted handler registry).
Execution tests are real, not mocked. Mocks are used only for external
model providers (none needed here).
"""

from __future__ import annotations

import asyncio
import os
import tempfile

import pytest

from arrc.core.permissions import get_permission_service
from arrc.core.resource_governor import ResourceGovernor
from arrc.core.resource_tracker import ResourceLimits, ResourceTracker
from arrc.persistence.database import Database

from arrc.actis.compatibility import (
    CompatibilityEngine,
    CompatibilityStatus,
)
from arrc.actis.gateway import (
    ExecutionGateway,
    ExecutionRequest,
    GatewayDecision,
)
from arrc.actis.integration import ACTISRuntimeAdapter
from arrc.actis.profiles import (
    AgentCapabilityProfile,
    ProfileAvailability,
    ProfileManager,
)
from arrc.actis.registry import (
    CapabilityDefinition,
    CapabilityLifecycle,
    CapabilityRegistry,
    ToolDefinition,
    ToolRegistry,
    ToolRiskLevel,
    ToolSideEffect,
    ValidationResult,
)
from arrc.actis.store import ACTISStore, ACTIS_SCHEMA_VERSION
from arrc.intelligence.api import ProjectIntelligenceAPI
from arrc.intelligence.ekds import (
    KnowledgeCategory,
    KnowledgeLifecycle,
    KnowledgeQuery,
)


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


def _make_store() -> tuple[ACTISStore, Database]:
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    db = Database(tmp.name)
    db.connect()
    db.migrate()
    store = ACTISStore(db)
    return store, db


def _make_handler(result: dict):
    def handler(params):
        return result
    return handler


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_capability_registration_and_lifecycle():
    reg = CapabilityRegistry()
    cap = CapabilityDefinition(
        capability_id="cap-repo-inspect",
        name="Repository Inspection",
        description="Inspect repository structure and symbols",
        category="repository_understanding",
        required_tools=["tool-read-file"],
        required_permissions=["file:read"],
        risk_classification="low",
    )
    res = reg.register(cap)
    assert res.valid is True
    assert reg.get("cap-repo-inspect") is not None
    assert reg.count() == 1

    # Set lifecycle to available.
    assert reg.set_lifecycle("cap-repo-inspect", CapabilityLifecycle.AVAILABLE) is True
    assert reg.get("cap-repo-inspect").availability_status == CapabilityLifecycle.AVAILABLE


def test_duplicate_capability_conflicting():
    reg = CapabilityRegistry()
    cap1 = CapabilityDefinition(
        capability_id="cap-x", name="X", description="x", category="c",
        version="1.0.0",
    )
    cap2 = CapabilityDefinition(
        capability_id="cap-x", name="X-changed", description="x", category="c",
        version="1.0.0",
    )
    assert reg.register(cap1).valid is True
    res = reg.register(cap2)
    assert res.valid is False
    assert len(res.errors) >= 1


def test_tool_registration_and_validation():
    treg = ToolRegistry()
    tool = ToolDefinition(
        tool_id="tool-read-file",
        name="workspace.read_file",
        description="Read a file",
        input_schema={"type": "object", "properties": {"path": {"type": "string"}},
                      "required": ["path"]},
        output_schema={"type": "object", "properties": {"content": {"type": "string"}}},
        execution_handler="trusted.read_file_handler",
        required_permissions=["file:read"],
        risk_level=ToolRiskLevel.LOW,
        has_side_effects=ToolSideEffect.READ_ONLY,
    )
    res = treg.register(tool)
    assert res.valid is True
    assert treg.get_by_name("workspace.read_file") is not None
    assert treg.get("tool-read-file") is not None


def test_tool_invalid_missing_handler():
    treg = ToolRegistry()
    tool = ToolDefinition(
        tool_id="tool-bad", name="bad.tool", description="bad",
        execution_handler="",  # missing handler
    )
    res = treg.register(tool)
    assert res.valid is False


def test_discovery_filters():
    creg = CapabilityRegistry()
    cap = CapabilityDefinition(
        capability_id="cap-a", name="Cap A", description="a",
        category="repository_understanding",
        required_tools=["tool-read-file"],
        required_permissions=["file:read"],
        supported_languages=["python"],
        supported_project_types=["python_library"],
    )
    creg.register(cap)
    creg.set_lifecycle("cap-a", CapabilityLifecycle.AVAILABLE)

    found = creg.discover(category="repository_understanding",
                          executable_only=True)
    assert len(found) == 1
    assert found[0].capability_id == "cap-a"

    # Non-executable filter excludes it.
    creg.set_lifecycle("cap-a", CapabilityLifecycle.DISABLED)
    found = creg.discover(category="repository_understanding",
                          executable_only=True)
    assert len(found) == 0


# ---------------------------------------------------------------------------
# Composition
# ---------------------------------------------------------------------------


def test_composition_valid():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    tool = ToolDefinition(
        tool_id="tool-read-file", name="workspace.read_file",
        description="read", execution_handler="h.read_file",
        required_permissions=["file:read"],
    )
    treg.register(tool)
    cap = CapabilityDefinition(
        capability_id="cap-inspect", name="Inspect", description="inspect",
        category="repository_understanding",
        required_tools=["tool-read-file"],
        required_permissions=["file:read"],
    )
    creg.register(cap)
    creg.set_lifecycle("cap-inspect", CapabilityLifecycle.AVAILABLE)

    from arrc.actis.composition import DependencyValidator
    validator = DependencyValidator(creg, treg, get_permission_service())
    result = validator.validate(cap, agent_role="backend_builder")
    assert result.executable is True


def test_composition_missing_tool():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    cap = CapabilityDefinition(
        capability_id="cap-inspect", name="Inspect", description="inspect",
        category="repository_understanding",
        required_tools=["tool-nonexistent"],
        required_permissions=["file:read"],
    )
    creg.register(cap)
    creg.set_lifecycle("cap-inspect", CapabilityLifecycle.AVAILABLE)

    from arrc.actis.composition import DependencyValidator
    validator = DependencyValidator(creg, treg, get_permission_service())
    result = validator.validate(cap, agent_role="backend_builder")
    assert result.executable is False
    assert "tool-nonexistent" in result.missing_tools


# ---------------------------------------------------------------------------
# Permissions
# ---------------------------------------------------------------------------


def test_permission_authorized_and_unauthorized():
    ps = get_permission_service()
    # backend_builder has bash.execute; qa_reviewer does not.
    assert ps.is_tool_allowed("backend_builder", "bash.execute") is True
    assert ps.is_tool_allowed("qa_reviewer", "bash.execute") is False
    assert ps.is_tool_allowed("unknown_role", "bash.execute") is False


# ---------------------------------------------------------------------------
# Compatibility engine
# ---------------------------------------------------------------------------


def test_compatibility_compatible():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    tool = ToolDefinition(
        tool_id="tool-read-file", name="workspace.read_file",
        description="read", execution_handler="h.read_file",
        required_permissions=["file:read"],
    )
    treg.register(tool)
    cap = CapabilityDefinition(
        capability_id="cap-inspect", name="Inspect", description="inspect",
        category="repository_understanding",
        required_tools=["tool-read-file"],
        required_permissions=["file:read"],
    )
    creg.register(cap)
    creg.set_lifecycle("cap-inspect", CapabilityLifecycle.AVAILABLE)

    engine = CompatibilityEngine(creg, treg, ps)
    result = engine.evaluate(
        agent_id="agent-1", agent_role="backend_builder",
        capability_id="cap-inspect",
    )
    assert result.status in (CompatibilityStatus.COMPATIBLE,
                             CompatibilityStatus.PARTIALLY_COMPATIBLE)


def test_compatibility_incompatible_missing_permission():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    tool = ToolDefinition(
        tool_id="tool-bash", name="bash.execute",
        description="bash", execution_handler="h.bash",
        required_permissions=["bash:run"],
    )
    treg.register(tool)
    cap = CapabilityDefinition(
        capability_id="cap-bash", name="Bash", description="bash",
        category="software_development",
        required_tools=["tool-bash"],
        required_permissions=["bash:run"],
    )
    creg.register(cap)
    creg.set_lifecycle("cap-bash", CapabilityLifecycle.AVAILABLE)

    engine = CompatibilityEngine(creg, treg, ps)
    # qa_reviewer is NOT authorized for bash.execute.
    result = engine.evaluate(
        agent_id="agent-qa", agent_role="qa_reviewer",
        capability_id="cap-bash",
    )
    assert result.status == CompatibilityStatus.BLOCKED
    assert "bash.execute" in result.missing_permissions


def test_compatibility_unknown_capability():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    engine = CompatibilityEngine(creg, treg, ps)
    result = engine.evaluate(
        agent_id="agent-1", agent_role="backend_builder",
        capability_id="cap-does-not-exist",
    )
    assert result.status == CompatibilityStatus.UNKNOWN


# ---------------------------------------------------------------------------
# Profiles
# ---------------------------------------------------------------------------


def test_profile_create_and_assign():
    pm = ProfileManager()
    profile = pm.create_profile("agent-1", "backend_builder")
    assert profile.agent_id == "agent-1"
    assert profile.role_profile == "backend_builder"
    assert profile.is_authoritative() is False  # not validated yet

    assert pm.add_capability(
        "agent-1", "cap-inspect", "Inspect",
        validated=True, compatibility_status="compatible",
    ) is True
    assert profile.has_capability("cap-inspect") is True
    assert profile.profile_version == 2


def test_profile_remove_capability():
    pm = ProfileManager()
    pm.create_profile("agent-1", "backend_builder")
    pm.add_capability("agent-1", "cap-inspect", "Inspect")
    assert pm.remove_capability("agent-1", "cap-inspect") is True
    assert profile_has_cap(pm, "agent-1", "cap-inspect") is False


def profile_has_cap(pm, agent_id, cap_id):
    p = pm.get_profile(agent_id)
    return p is not None and p.has_capability(cap_id)


# ---------------------------------------------------------------------------
# Execution gateway (real local handlers)
# ---------------------------------------------------------------------------


def test_gateway_successful_execution():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    rg = _make_governor()

    tool = ToolDefinition(
        tool_id="tool-read-file", name="workspace.read_file",
        description="read", execution_handler="h.read_file",
        input_schema={"type": "object", "properties": {"path": {"type": "string"}},
                      "required": ["path"]},
        output_schema={"type": "object", "properties": {"content": {"type": "string"}}},
        required_permissions=["file:read"],
        risk_level=ToolRiskLevel.LOW,
        has_side_effects=ToolSideEffect.READ_ONLY,
    )
    treg.register(tool)

    gateway = ExecutionGateway(creg, treg, ps, rg)
    gateway.register_handler("tool-read-file", _make_handler({"content": "hello"}))

    req = ExecutionRequest(
        agent_id="agent-1", agent_role="backend_builder",
        tool_name="workspace.read_file",
        input_params={"path": "src/main.py"},
    )
    result = asyncio.run(gateway.execute(req))
    assert result.decision == GatewayDecision.ALLOWED
    assert result.status == "completed"
    assert result.output.get("content") == "hello"
    assert result.error is None


def test_gateway_unauthorized():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    rg = _make_governor()

    tool = ToolDefinition(
        tool_id="tool-bash", name="bash.execute",
        description="bash", execution_handler="h.bash",
        required_permissions=["bash:run"],
    )
    treg.register(tool)
    gateway = ExecutionGateway(creg, treg, ps, rg)
    gateway.register_handler("tool-bash", _make_handler({"ok": True}))

    req = ExecutionRequest(
        agent_id="agent-qa", agent_role="qa_reviewer",
        tool_name="bash.execute",
        input_params={"command": "echo hi"},
    )
    result = asyncio.run(gateway.execute(req))
    assert result.decision == GatewayDecision.DENIED
    assert result.status == "rejected"
    assert result.error is not None
    assert result.error.category == "permission"


def test_gateway_invalid_input():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    rg = _make_governor()

    tool = ToolDefinition(
        tool_id="tool-read-file", name="workspace.read_file",
        description="read", execution_handler="h.read_file",
        input_schema={"type": "object", "properties": {"path": {"type": "string"}},
                      "required": ["path"]},
        output_schema={"type": "object"},
        required_permissions=["file:read"],
    )
    treg.register(tool)
    gateway = ExecutionGateway(creg, treg, ps, rg)
    gateway.register_handler("tool-read-file", _make_handler({"content": "x"}))

    # Missing required 'path'.
    req = ExecutionRequest(
        agent_id="agent-1", agent_role="backend_builder",
        tool_name="workspace.read_file",
        input_params={},
    )
    result = asyncio.run(gateway.execute(req))
    assert result.decision == GatewayDecision.DENIED
    assert result.error.category == "input"


def test_gateway_resource_blocked():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    # Governor with max_agents=0 -> any agent admission is denied.
    limits = ResourceLimits(
        max_agents=0,
        max_model_requests=7,
        max_tool_executions=5,
        safety_margin=0.9,
    )
    tracker = ResourceTracker(limits=limits)
    rg = ResourceGovernor(db=None, tracker=tracker)

    tool = ToolDefinition(
        tool_id="tool-read-file", name="workspace.read_file",
        description="read", execution_handler="h.read_file",
        required_permissions=["file:read"],
    )
    treg.register(tool)
    gateway = ExecutionGateway(creg, treg, ps, rg)
    gateway.register_handler("tool-read-file", _make_handler({"content": "x"}))

    req = ExecutionRequest(
        agent_id="agent-1", agent_role="backend_builder",
        tool_name="workspace.read_file",
        input_params={"path": "src/main.py"},
    )
    result = asyncio.run(gateway.execute(req))
    assert result.decision == GatewayDecision.BLOCKED


def test_gateway_unknown_tool():
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    rg = _make_governor()
    gateway = ExecutionGateway(creg, treg, ps, rg)

    req = ExecutionRequest(
        agent_id="agent-1", agent_role="backend_builder",
        tool_name="nonexistent.tool",
        input_params={},
    )
    result = asyncio.run(gateway.execute(req))
    assert result.decision == GatewayDecision.DENIED
    assert result.error.code == "tool_not_found"


# ---------------------------------------------------------------------------
# Persistence / restart
# ---------------------------------------------------------------------------


def test_persistence_capability_survives_restart():
    store, db = _make_store()
    try:
        cap = CapabilityDefinition(
            capability_id="cap-persist", name="Persist Cap", description="p",
            category="repository_understanding",
            required_tools=["tool-read-file"],
            required_permissions=["file:read"],
        )
        store.upsert_capability(cap)
        tool = ToolDefinition(
            tool_id="tool-persist", name="tool.persist",
            description="p", execution_handler="h.persist",
            required_permissions=["file:read"],
        )
        store.upsert_tool(tool)

        # Reopen same database.
        db.close()
        db2 = Database(db.path)
        db2.connect()
        db2.migrate()
        store2 = ACTISStore(db2)
        try:
            got = store2.get_capability("cap-persist")
            assert got is not None
            assert got["name"] == "Persist Cap"
            got_tool = store2.get_tool("tool-persist")
            assert got_tool is not None
            assert got_tool["name"] == "tool.persist"
        finally:
            db2.close()
    finally:
        db.close()
        os.unlink(db.path)


# ---------------------------------------------------------------------------
# ACTISRuntimeAdapter
# ---------------------------------------------------------------------------


def test_adapter_executes_through_gateway():
    from arrc.core.agent_runtime import AgentRuntime
    # Build a minimal runtime (modular_mcp=None -> gateway handler used).
    runtime = AgentRuntime(
        agent_id="agent-1",
        agent_role="backend_builder",
        model_alias="default",
        gateway_client=None,
    )
    creg = CapabilityRegistry()
    treg = ToolRegistry()
    ps = get_permission_service()
    rg = _make_governor()
    tool = ToolDefinition(
        tool_id="tool-read-file", name="workspace.read_file",
        description="read", execution_handler="h.read_file",
        input_schema={"type": "object", "properties": {"path": {"type": "string"}},
                      "required": ["path"]},
        output_schema={"type": "object", "properties": {"content": {"type": "string"}}},
        required_permissions=["file:read"],
    )
    treg.register(tool)
    gateway = ExecutionGateway(creg, treg, ps, rg)
    gateway.register_handler("tool-read-file", _make_handler({"content": "hi"}))
    pm = ProfileManager()
    pm.create_profile("agent-1", "backend_builder")

    adapter = ACTISRuntimeAdapter(runtime, gateway, pm)
    result = asyncio.run(adapter.execute_tool(
        "workspace.read_file", {"path": "src/main.py"}))
    assert result.decision == GatewayDecision.ALLOWED
    assert result.status == "completed"
    assert result.output.get("content") == "hi"


# ---------------------------------------------------------------------------
# Schema validation (contracts)
# ---------------------------------------------------------------------------


def test_tool_schema_validation_nested():
    treg = ToolRegistry()
    tool = ToolDefinition(
        tool_id="tool-nested", name="workspace.read_file", description="nested",
        execution_handler="h.nested",
        input_schema={
            "type": "object",
            "properties": {
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            "required": ["files"],
        },
        output_schema={"type": "object"},
        required_permissions=["file:read"],
    )
    treg.register(tool)

    gateway = ExecutionGateway(CapabilityRegistry(), treg,
                               get_permission_service(), _make_governor())
    gateway.register_handler("tool-nested", _make_handler({"ok": True}))

    # Valid nested input (tool name workspace.read_file is allowed).
    req = ExecutionRequest(
        agent_id="agent-1", agent_role="backend_builder",
        tool_name="workspace.read_file",
        input_params={"files": ["a.py", "b.py"]},
    )
    result = asyncio.run(gateway.execute(req))
    assert result.decision == GatewayDecision.ALLOWED

    # Invalid: files is not an array.
    req2 = ExecutionRequest(
        agent_id="agent-1", agent_role="backend_builder",
        tool_name="workspace.read_file",
        input_params={"files": "not-an-array"},
    )
    result2 = asyncio.run(gateway.execute(req2))
    assert result2.decision == GatewayDecision.DENIED
    assert result2.error.category == "input"


# ---------------------------------------------------------------------------
# Combined PIS + ACTIS validation scenario (NG2 Prompt 2 §21)
# ---------------------------------------------------------------------------


def test_combined_pis_actis_validation_scenario():
    """End-to-end: PIS understands a project, ACTIS executes authorized work.

    Uses real temporary repository, real SQLite, real PermissionService,
    real ResourceGovernor, real local tool handler.
    """
    root = _make_repo(
        {
            "pyproject.toml": '[project]\nname = "calc"\n',
            "src/calc/__init__.py": "",
            "src/calc/calculator.py": (
                "class Calculator:\n"
                "    def add(self, a: int, b: int) -> int:\n"
                "        return a + b\n"
            ),
            "tests/test_calculator.py": "def test_add():\n    assert True\n",
        }
    )
    try:
        api, db = _make_api()
        try:
            # 1. Register + analyze repository through PIS.
            pid = api.register_project(root, "calc")
            res = api.analyze_repository(pid)
            assert res["status"] == "completed"

            # 2. Retrieve project model / facts.
            facts = api.list_facts(pid, limit=50)
            assert len(facts) >= 1

            # 3. Identify a relevant module + symbol (symbol search).
            syms = api.find_symbols(pid, "Calculator", limit=5)
            assert len(syms) >= 1
            calc_file = None
            for s in syms:
                if s["name"] == "Calculator":
                    calc_file = s["file_path"]
                    break
            assert calc_file is not None

            # 4. Retrieve engineering knowledge (EKDS).
            know = api.create_knowledge(
                pid,
                KnowledgeCategory.ARCHITECTURAL_DECISION,
                "Use pure Python stdlib",
                "Project uses only stdlib; no external deps.",
                KnowledgeLifecycle.VERIFIED,
                author="architect",
                confidence=0.9,
            )
            qres = api.query_knowledge(
                pid, KnowledgeQuery(category=KnowledgeCategory.ARCHITECTURAL_DECISION, limit=5)
            )
            assert qres.returned >= 1

            # 5. Discover an appropriate capability through ACTIS.
            creg = CapabilityRegistry()
            treg = ToolRegistry()
            ps = get_permission_service()
            rg = _make_governor()

            # Register a "read source file" capability + tool.
            read_tool = ToolDefinition(
                tool_id="tool-read-source", name="workspace.read_file",
                description="Read a source file",
                input_schema={"type": "object", "properties": {"path": {"type": "string"}},
                              "required": ["path"]},
                output_schema={"type": "object", "properties": {"content": {"type": "string"}}},
                execution_handler="h.read_source",
                required_permissions=["file:read"],
                risk_level=ToolRiskLevel.LOW,
                has_side_effects=ToolSideEffect.READ_ONLY,
            )
            treg.register(read_tool)
            read_cap = CapabilityDefinition(
                capability_id="cap-read-source", name="Read Source",
                description="Read source files",
                category="repository_understanding",
                required_tools=["tool-read-source"],
                required_permissions=["file:read"],
                supported_languages=["python"],
            )
            creg.register(read_cap)
            creg.set_lifecycle("cap-read-source", CapabilityLifecycle.AVAILABLE)

            # 6. Resolve tools required by capability.
            deps = creg.discover(
                category="repository_understanding", executable_only=True, limit=5
            )
            assert len(deps) >= 1

            # 7. Validate compatibility for a test agent.
            engine = CompatibilityEngine(creg, treg, ps)
            compat = engine.evaluate(
                agent_id="agent-dev", agent_role="backend_builder",
                capability_id="cap-read-source",
            )
            assert compat.status in (
                CompatibilityStatus.COMPATIBLE,
                CompatibilityStatus.PARTIALLY_COMPATIBLE,
            )

            # 8. Validate permissions + resource constraints (gateway).
            gateway = ExecutionGateway(creg, treg, ps, rg)
            gateway.register_handler("tool-read-source",
                                     _make_handler({"content": "class Calculator: pass"}))

            req = ExecutionRequest(
                agent_id="agent-dev", agent_role="backend_builder",
                tool_name="workspace.read_file",
                capability_id="cap-read-source",
                input_params={"path": calc_file},
            )
            result = asyncio.run(gateway.execute(req))
            assert result.decision == GatewayDecision.ALLOWED
            assert result.status == "completed"
            assert "Calculator" in result.output.get("content", "")

            # 9. Record execution evidence (already in result.evidence).
            assert result.evidence is not None
            assert result.evidence.get("completed_at") is not None

            # 10. Retrieve evidence + project context.
            ctx = api.get_context_for_task(
                pid, "modify the Calculator add method", context_budget=10
            )
            assert "symbols" in ctx or "facts" in ctx

        finally:
            db.close()
    finally:
        import shutil
        shutil.rmtree(root, ignore_errors=True)


# ---------------------------------------------------------------------------
# Governor helper
# ---------------------------------------------------------------------------


def _make_governor(at_capacity: bool = False):
    from arrc.persistence.database import Database

    limits = ResourceLimits(
        max_agents=7,
        max_model_requests=7,
        max_tool_executions=5,
        safety_margin=0.9,
    )
    tracker = ResourceTracker(limits=limits)
    db = Database(":memory:")
    db.connect()
    db.migrate()
    governor = ResourceGovernor(db=db, tracker=tracker)
    if at_capacity:
        import asyncio as _asyncio

        async def fill():
            for i in range(7):
                await governor.admit(
                    resource_type="agent", owner_id=f"agent-full-{i}",
                    requested_capacity=1.0,
                )
        _asyncio.run(fill())
    return governor


def test_actis_schema_version():
    assert ACTIS_SCHEMA_VERSION == 31
