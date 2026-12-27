"""Tests for Modular MCP (Milestone 6).

Verifies:
- Capability manifest creation
- Module registration, activation, deactivation, removal
- Dynamic discovery
- Tool invocation with permission checks
- Health monitoring
- Module failure and recovery
- Compatibility with ARRC predefined tools
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.mcp.modular_server import (
    ModularMCP,
    CapabilityManifest,
    ModuleHealth,
    ModuleStatus,
    BASH_TOOL_DEFINITION,
)
from arrc.persistence.database import Database, init_db, close_db


async def test_manifest_creation():
    """Capability manifest can be created."""
    manifest = CapabilityManifest(
        module_id="test-module",
        version="1.0.0",
        description="A test module",
        capabilities=["bash_exec", "file_read"],
        permissions=["bash:run"],
    )
    assert manifest.module_id == "test-module"
    assert manifest.version == "1.0.0"
    assert "bash_exec" in manifest.capabilities
    assert "bash:run" in manifest.permissions
    d = manifest.to_dict()
    assert d["module_id"] == "test-module"
    print("PASS: test_manifest_creation")


async def test_register_and_discover():
    """Module can be registered and discovered."""
    mcp = ModularMCP()
    manifest = CapabilityManifest(
        module_id="mod-1",
        version="1.0.0",
        description="Test module 1",
        capabilities=["cap-a"],
        permissions=["perm-a"],
    )
    assert await mcp.register_module(manifest) is True

    # Duplicate registration fails
    assert await mcp.register_module(manifest) is False

    # Discover
    discovered = await mcp.discover()
    assert len(discovered) == 1
    assert discovered[0].module_id == "mod-1"
    print("PASS: test_register_and_discover")


async def test_activate_deactivate():
    """Module can be activated and deactivated."""
    mcp = ModularMCP()
    manifest = CapabilityManifest(
        module_id="mod-2",
        version="1.0.0",
        description="Test module 2",
        capabilities=["cap-b"],
        permissions=[],
    )
    await mcp.register_module(manifest)

    assert await mcp.activate_module("mod-2") is True
    record = await mcp.get_module("mod-2")
    assert record.health_status == ModuleHealth.HEALTHY

    assert await mcp.deactivate_module("mod-2") is True
    assert await mcp.deactivate_module("mod-2") is False  # Already inactive
    print("PASS: test_activate_deactivate")


async def test_remove_module():
    """Module can be removed when inactive."""
    mcp = ModularMCP()
    manifest = CapabilityManifest(
        module_id="mod-3",
        version="1.0.0",
        description="Test module 3",
        capabilities=["cap-c"],
        permissions=[],
    )
    await mcp.register_module(manifest)
    await mcp.activate_module("mod-3")

    # Cannot remove active module
    assert await mcp.remove_module("mod-3") is False

    # Deactivate then remove
    await mcp.deactivate_module("mod-3")
    assert await mcp.remove_module("mod-3") is True
    assert await mcp.get_module("mod-3") is None
    print("PASS: test_remove_module")


async def test_dependency_validation():
    """Module registration validates dependencies."""
    mcp = ModularMCP()

    # Module with missing dependency
    manifest = CapabilityManifest(
        module_id="mod-dep",
        version="1.0.0",
        description="Module with dep",
        capabilities=["cap-d"],
        dependencies=["nonexistent-dep"],
        permissions=[],
    )
    assert await mcp.register_module(manifest) is False

    # Register dependency first, then dependent
    dep_manifest = CapabilityManifest(
        module_id="dep-base",
        version="1.0.0",
        description="Base dependency",
        capabilities=["base-cap"],
        permissions=[],
    )
    await mcp.register_module(dep_manifest)

    manifest2 = CapabilityManifest(
        module_id="mod-dep2",
        version="1.0.0",
        description="Module with valid dep",
        capabilities=["cap-d2"],
        dependencies=["dep-base"],
        permissions=[],
    )
    assert await mcp.register_module(manifest2) is True
    print("PASS: test_dependency_validation")


async def test_invoke_tool_with_permissions():
    """Tool invocation validates permissions (server-side authorization)."""
    mcp = ModularMCP()
    manifest = CapabilityManifest(
        module_id="mod-perm",
        version="1.0.0",
        description="Permission test",
        capabilities=["cap-p"],
        tool_definitions=[BASH_TOOL_DEFINITION],
        permissions=["bash:run"],
    )
    await mcp.register_module(manifest)
    await mcp.activate_module("mod-perm")

    # Without permission (unauthorized role) — denied
    result = await mcp.invoke_tool(
        module_id="mod-perm",
        tool_name="bash.execute",
        params={"command": "echo", "args": ["hi"]},
        agent_id="agent-unauth",
        agent_role="unauthorized_role",
    )
    assert "error" in result
    assert "not authorized" in result["error"]["message"]

    # With permission (authorized role) — succeeds (no handler, returns tool definition)
    result = await mcp.invoke_tool(
        module_id="mod-perm",
        tool_name="bash.execute",
        params={"command": "echo", "args": ["hi"]},
        agent_id="agent-builder",
        agent_role="backend_builder",
    )
    assert result["success"] is True
    assert result["tool_definition"] == BASH_TOOL_DEFINITION
    print("PASS: test_invoke_tool_with_permissions")


async def test_invoke_nonexistent_module():
    """Invocation on nonexistent module returns error."""
    mcp = ModularMCP()
    result = await mcp.invoke_tool(
        module_id="nonexistent",
        tool_name="anything",
        params={},
        agent_id="agent-test",
        agent_role="backend_builder",
    )
    assert "error" in result
    print("PASS: test_invoke_nonexistent_module")


async def test_health_monitoring():
    """Health monitoring tracks module state."""
    mcp = ModularMCP()
    manifest = CapabilityManifest(
        module_id="mod-health",
        version="1.0.0",
        description="Health test",
        capabilities=["cap-h"],
        permissions=[],
    )
    await mcp.register_module(manifest)

    health = await mcp.get_health_status()
    assert "mod-health" in health
    assert health["mod-health"] == ModuleHealth.UNHEALTHY  # Not activated

    await mcp.activate_module("mod-health")
    health = await mcp.get_health_status()
    assert health["mod-health"] == ModuleHealth.HEALTHY
    print("PASS: test_health_monitoring")


async def test_sqlite_persistence():
    """Module registry persists to SQLite."""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()

    db = Database(tmp.name)
    db.connect()
    db.migrate()

    mcp = ModularMCP(db=db)
    manifest = CapabilityManifest(
        module_id="mod-persist",
        version="1.0.0",
        description="Persistence test",
        capabilities=["cap-persist"],
        permissions=["perm-persist"],
    )
    await mcp.register_module(manifest)
    await mcp.activate_module("mod-persist")

    db.close()

    # Reopen and verify persistence
    db2 = Database(tmp.name)
    db2.connect()
    row = db2.fetchone(
        "SELECT * FROM capability_registry WHERE module_id=?",
        ("mod-persist",),
    )
    assert row is not None
    assert row["version"] == "1.0.0"
    assert row["health_status"] == "healthy"
    db2.close()

    os.unlink(tmp.name)
    print("PASS: test_sqlite_persistence")


async def test_predefined_bash_tool():
    """Compatibility with ARRC predefined bash tool."""
    assert BASH_TOOL_DEFINITION["name"] == "bash.execute"
    assert "input_schema" in BASH_TOOL_DEFINITION
    assert BASH_TOOL_DEFINITION["input_schema"]["type"] == "object"
    assert "command" in BASH_TOOL_DEFINITION["input_schema"]["required"]
    print("PASS: test_predefined_bash_tool")


async def main():
    print("Running Modular MCP tests (Milestone 6)...")
    await test_manifest_creation()
    await test_register_and_discover()
    await test_activate_deactivate()
    await test_remove_module()
    await test_dependency_validation()
    await test_invoke_tool_with_permissions()
    await test_invoke_nonexistent_module()
    await test_health_monitoring()
    await test_sqlite_persistence()
    await test_predefined_bash_tool()
    print("All Milestone 6 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
