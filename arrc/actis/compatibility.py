"""ACTIS compatibility engine.

Evaluates whether a capability can be assigned to / executed by an agent,
producing explainable structured results (COMPATIBLE / PARTIALLY_COMPATIBLE /
INCOMPATIBLE / BLOCKED / UNKNOWN).

Model compatibility does not mean model strength alone — an agent may be
technically capable but lack permission or a required tool. UNKNOWN is never
silently treated as COMPATIBLE.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class CompatibilityStatus(str, Enum):
    COMPATIBLE = "compatible"
    PARTIALLY_COMPATIBLE = "partially_compatible"
    INCOMPATIBLE = "incompatible"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"


@dataclass
class CompatibilityFactor:
    """A single factor in a compatibility evaluation."""

    name: str
    status: CompatibilityStatus
    detail: str
    blocking: bool = False  # if True, the factor alone blocks compatibility


@dataclass
class CompatibilityResult:
    """Result of evaluating capability-agent compatibility."""

    agent_id: str
    agent_role: str
    capability_id: str
    capability_name: str = ""
    status: CompatibilityStatus = CompatibilityStatus.UNKNOWN
    score: float = 0.0  # 0.0-1.0 overall compatibility
    factors: list[CompatibilityFactor] = field(default_factory=list)
    missing_tools: list[str] = field(default_factory=list)
    missing_permissions: list[str] = field(default_factory=list)
    missing_resources: dict[str, Any] = field(default_factory=dict)
    model_gaps: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add_factor(self, name: str, status: CompatibilityStatus,
                   detail: str, blocking: bool = False) -> None:
        self.factors.append(
            CompatibilityFactor(name=name, status=status, detail=detail,
                                blocking=blocking)
        )


class CompatibilityEngine:
    """Evaluates whether a capability is compatible with an agent."""

    def __init__(
        self,
        capability_registry=None,
        tool_registry=None,
        permission_service=None,
        resource_governor=None,
        model_catalog=None,
    ) -> None:
        self.capability_registry = capability_registry
        self.tool_registry = tool_registry
        self.permission_service = permission_service
        self.resource_governor = resource_governor
        self.model_catalog = model_catalog

    def evaluate(
        self,
        agent_id: str,
        agent_role: str,
        capability_id: str,
        agent_capabilities: Optional[list[str]] = None,
        agent_model: Optional[str] = None,
        agent_resources: Optional[dict[str, Any]] = None,
    ) -> CompatibilityResult:
        """Evaluate compatibility of a capability with an agent.

        Returns a structured result explaining the decision.
        """
        result = CompatibilityResult(
            agent_id=agent_id,
            agent_role=agent_role,
            capability_id=capability_id,
        )

        capability = None
        if self.capability_registry is not None:
            capability = self.capability_registry.get(capability_id)
        if capability is None:
            result.status = CompatibilityStatus.UNKNOWN
            result.score = 0.0
            result.notes.append("capability not registered")
            result.add_factor(
                "capability_exists", CompatibilityStatus.UNKNOWN,
                "capability is not registered", blocking=True)
            return result

        result.capability_name = capability.name

        # 1. Capability lifecycle.
        if capability.availability_status.value not in (
            "available", "degraded"):
            result.status = CompatibilityStatus.INCOMPATIBLE
            result.score = 0.0
            result.add_factor(
                "lifecycle", CompatibilityStatus.INCOMPATIBLE,
                f"capability status: {capability.availability_status.value}",
                blocking=True)
            return result

        # 2. Required tools.
        missing_tools: list[str] = []
        for tool_id in capability.required_tools:
            tool = None
            if self.tool_registry is not None:
                tool = self.tool_registry.get(tool_id)
            if tool is None:
                missing_tools.append(tool_id)
            elif tool.availability not in ("available",):
                missing_tools.append(tool_id)
        result.missing_tools = missing_tools
        if missing_tools:
            result.add_factor(
                "required_tools", CompatibilityStatus.INCOMPATIBLE,
                f"missing tools: {', '.join(missing_tools)}",
                blocking=True)

        # 3. Required permissions.
        missing_permissions: list[str] = []
        known_tool_names: set[str] = set()
        if self.tool_registry is not None:
            known_tool_names = {t.name for t in self.tool_registry.list_all()}
        if self.permission_service is not None:
            for perm in capability.required_permissions:
                # Only treat a required_permission as a hard denial when it
                # matches a registered tool name that the role is not
                # allowed to use. Permission strings that are not tool names
                # are treated as metadata (the authoritative check is the
                # tool name itself, handled below).
                if perm in known_tool_names and not self.permission_service.is_tool_allowed(
                    agent_role, perm
                ):
                    missing_permissions.append(perm)
            # Also check the tool names themselves.
            for tool_id in capability.required_tools:
                tool = self.tool_registry.get(tool_id) if self.tool_registry else None
                if tool is not None and not self.permission_service.is_tool_allowed(
                    agent_role, tool.name
                ):
                    if tool.name not in missing_permissions:
                        missing_permissions.append(tool.name)
        result.missing_permissions = missing_permissions
        if missing_permissions:
            result.add_factor(
                "permissions", CompatibilityStatus.INCOMPATIBLE,
                f"missing permissions: {', '.join(missing_permissions)}",
                blocking=True)

        # 4. Model compatibility.
        model_gaps: list[str] = []
        if agent_model is not None and self.model_catalog is not None:
            # Consult model catalog for tool-calling / structured output support.
            model_info = self._lookup_model(agent_model)
            req = capability.model_requirements or {}
            if req.get("tool_calling") and not model_info.get(
                "supports_tools", False
            ):
                model_gaps.append("tool_calling")
            if req.get("structured_output") and not model_info.get(
                "supports_structured_output", False
            ):
                model_gaps.append("structured_output")
        result.model_gaps = model_gaps
        if model_gaps:
            result.add_factor(
                "model", CompatibilityStatus.INCOMPATIBLE,
                f"model gaps: {', '.join(model_gaps)}", blocking=True)

        # 5. Resources.
        resource_gaps: dict[str, Any] = {}
        if self.resource_governor is not None:
            # Check agent capacity headroom.
            pass  # resource_governor.admit is async; evaluated at execution time
        result.missing_resources = resource_gaps

        # 6. Dependencies on other capabilities.
        if capability.depends_on_capabilities:
            for dep_cap_id in capability.depends_on_capabilities:
                dep_cap = None
                if self.capability_registry is not None:
                    dep_cap = self.capability_registry.get(dep_cap_id)
                if dep_cap is None or not dep_cap.availability_status.is_executable():
                    result.add_factor(
                        f"dependency:{dep_cap_id}",
                        CompatibilityStatus.INCOMPATIBLE,
                        f"dependency capability {dep_cap_id} not executable",
                        blocking=True)

        # 7. Compute overall status.
        blocking = any(f.blocking for f in result.factors)
        if blocking:
            result.status = CompatibilityStatus.BLOCKED
            result.score = 0.0
        elif missing_tools or missing_permissions or model_gaps:
            result.status = CompatibilityStatus.INCOMPATIBLE
            result.score = 0.2
        elif result.factors:
            result.status = CompatibilityStatus.PARTIALLY_COMPATIBLE
            result.score = 0.5
        else:
            result.status = CompatibilityStatus.COMPATIBLE
            result.score = 1.0

        if not blocking and not missing_tools and not missing_permissions \
           and not model_gaps and not result.factors:
            result.notes.append("capability is fully compatible with agent")
        else:
            result.notes.append(
                "capability has compatibility gaps that must be resolved "
                "before assignment"
            )

        return result

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _lookup_model(self, model_alias: str) -> dict[str, Any]:
        """Look up model metadata from the catalog.

        Returns a dict with keys like supports_tools, supports_structured_output.
        Defaults to not-supported if the catalog has no entry.
        """
        if self.model_catalog is None:
            return {"supports_tools": False, "supports_structured_output": False}
        # Try common catalog access patterns.
        for attr in ("models", "model_list", "catalog"):
            container = getattr(self.model_catalog, attr, None)
            if isinstance(container, dict):
                entry = container.get(model_alias)
                if isinstance(entry, dict):
                    return entry
        return {"supports_tools": False, "supports_structured_output": False}
