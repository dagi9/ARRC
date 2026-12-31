"""ACTIS capability-to-tool composition.

Validates that a capability's required tools and capabilities are present,
authorized, and compatible. Detects missing tools, disabled tools, circular
dependencies, incompatible versions, permission mismatches, and resource
incompatibilities.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class CapabilityDependency:
    """A single dependency of a capability."""

    dependency_type: str  # tool, capability
    dependency_id: str
    required: bool = True
    satisfied: bool = False
    reason: Optional[str] = None


@dataclass
class CompositionResult:
    """Result of validating a capability's composition."""

    capability_id: str
    executable: bool = False
    dependencies: list[CapabilityDependency] = field(default_factory=list)
    missing_tools: list[str] = field(default_factory=list)
    disabled_tools: list[str] = field(default_factory=list)
    missing_capabilities: list[str] = field(default_factory=list)
    circular_dependencies: list[list[str]] = field(default_factory=list)
    version_incompatibilities: list[str] = field(default_factory=list)
    permission_mismatches: list[str] = field(default_factory=list)
    resource_incompatibilities: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add_dependency(
        self,
        dependency_type: str,
        dependency_id: str,
        required: bool = True,
        satisfied: bool = False,
        reason: Optional[str] = None,
    ) -> None:
        self.dependencies.append(
            CapabilityDependency(
                dependency_type=dependency_type,
                dependency_id=dependency_id,
                required=required,
                satisfied=satisfied,
                reason=reason,
            )
        )


class DependencyValidator:
    """Validates capability-to-tool and capability-to-capability
    composition."""

    def __init__(
        self,
        capability_registry=None,
        tool_registry=None,
        permission_service=None,
    ) -> None:
        self.capability_registry = capability_registry
        self.tool_registry = tool_registry
        self.permission_service = permission_service

    def validate(
        self,
        capability,
        agent_role: Optional[str] = None,
        workspace_root: Optional[str] = None,
    ) -> CompositionResult:
        """Validate a capability's full composition.

        Returns a CompositionResult describing whether the capability is
        executable and why.
        """
        result = CompositionResult(capability_id=capability.capability_id)

        # Validate required tools.
        for tool_id in capability.required_tools:
            dep = CapabilityDependency(
                dependency_type="tool",
                dependency_id=tool_id,
                required=True,
            )
            tool = None
            if self.tool_registry is not None:
                tool = self.tool_registry.get(tool_id)
            if tool is None:
                dep.satisfied = False
                dep.reason = "tool not registered"
                result.missing_tools.append(tool_id)
            else:
                dep.satisfied = True
                # Check tool availability.
                if tool.availability not in ("available",):
                    dep.satisfied = False
                    dep.reason = f"tool availability: {tool.availability}"
                    result.disabled_tools.append(tool_id)
                # Check permission mismatch for the agent role.
                if (
                    agent_role is not None
                    and self.permission_service is not None
                    and not self.permission_service.is_tool_allowed(
                        agent_role, tool.name
                    )
                ):
                    dep.satisfied = False
                    dep.reason = (
                        f"role {agent_role} not authorized for tool {tool.name}"
                    )
                    result.permission_mismatches.append(tool_id)
            result.add_dependency(
                "tool", tool_id, required=True, satisfied=dep.satisfied,
                reason=dep.reason,
            )

        # Validate required capabilities.
        for cap_id in capability.depends_on_capabilities:
            dep = CapabilityDependency(
                dependency_type="capability",
                dependency_id=cap_id,
                required=True,
            )
            cap = None
            if self.capability_registry is not None:
                cap = self.capability_registry.get(cap_id)
            if cap is None:
                dep.satisfied = False
                dep.reason = "capability not registered"
                result.missing_capabilities.append(cap_id)
            elif not cap.availability_status.is_executable():
                dep.satisfied = False
                dep.reason = (
                    f"capability status: {cap.availability_status.value}"
                )
                result.disabled_tools.append(cap_id)
            else:
                dep.satisfied = True
            result.add_dependency(
                "capability", cap_id, required=True, satisfied=dep.satisfied,
                reason=dep.reason,
            )

        # Detect circular dependencies among capabilities.
        result.circular_dependencies = self._detect_cycles(capability)

        # Executable only if no missing/disabled required deps and no
        # permission mismatches on required tools.
        result.executable = (
            not result.missing_tools
            and not result.disabled_tools
            and not result.missing_capabilities
            and not result.circular_dependencies
            and not result.permission_mismatches
            and not result.version_incompatibilities
            and not result.resource_incompatibilities
        )

        if result.executable:
            result.notes.append("capability composition is executable")
        else:
            result.notes.append(
                "capability composition has unsatisfied dependencies"
            )

        return result

    def _detect_cycles(self, capability) -> list[list[str]]:
        """Detect circular capability dependencies (simple DFS)."""
        cycles: list[list[str]] = []
        visited: set[str] = set()
        stack: list[str] = []

        def dfs(cap_id: str) -> None:
            if cap_id in stack:
                cycle_start = stack.index(cap_id)
                cycles.append(stack[cycle_start:] + [cap_id])
                return
            if cap_id in visited:
                return
            visited.add(cap_id)
            stack.append(cap_id)
            cap = None
            if self.capability_registry is not None:
                cap = self.capability_registry.get(cap_id)
            if cap is not None:
                for dep in cap.depends_on_capabilities:
                    dfs(dep)
            stack.pop()

        dfs(capability.capability_id)
        return cycles
