"""ACTIS capability and tool registry.

Provides typed, versioned capability and tool definitions plus registry
services for registration, lifecycle management, and discovery.

Capabilities represent engineering abilities; tools represent executable
interfaces. A capability depends on one or more tools and may depend on
other capabilities.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class CapabilityLifecycle(str, Enum):
    """Lifecycle states for a capability definition."""

    REGISTERED = "registered"      # added but not yet validated
    VALIDATED = "validated"        # contracts and dependencies validated
    AVAILABLE = "available"        # executable (dependencies satisfied)
    DEGRADED = "degraded"          # partially executable (some deps missing)
    DISABLED = "disabled"          # administratively disabled
    DEPRECATED = "deprecated"      # retained but not for new assignments

    def is_executable(self) -> bool:
        return self in (CapabilityLifecycle.AVAILABLE, CapabilityLifecycle.DEGRADED)


class ToolRiskLevel(str, Enum):
    """Risk level of a tool execution."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ToolSideEffect(str, Enum):
    """Side-effect classification of a tool."""

    READ_ONLY = "read_only"
    IDEMPOTENT_WRITE = "idempotent_write"
    NON_IDEMPOTENT_WRITE = "non_idempotent_write"
    DESTRUCTIVE = "destructive"


# ---------------------------------------------------------------------------
# Capability definition
# ---------------------------------------------------------------------------


@dataclass
class CapabilityDefinition:
    """Typed, versioned definition of an engineering capability.

    A capability represents a meaningful engineering ability an agent can
    perform through one or more approved tools. It is not a role and does
    not itself grant permission.
    """

    capability_id: str
    name: str
    description: str
    category: str  # e.g. repository_understanding, software_development
    version: str = "1.0.0"
    input_contract: dict[str, Any] = field(default_factory=dict)
    output_contract: dict[str, Any] = field(default_factory=dict)
    required_tools: list[str] = field(default_factory=list)  # tool IDs
    required_permissions: list[str] = field(default_factory=list)
    required_resources: dict[str, Any] = field(default_factory=dict)
    supported_languages: list[str] = field(default_factory=list)
    supported_project_types: list[str] = field(default_factory=list)
    depends_on_capabilities: list[str] = field(default_factory=list)
    model_requirements: dict[str, Any] = field(default_factory=dict)
    execution_characteristics: dict[str, Any] = field(default_factory=dict)
    risk_classification: str = "medium"
    availability_status: CapabilityLifecycle = CapabilityLifecycle.REGISTERED
    validation_status: str = "pending"  # pending / validated / invalid
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "version": self.version,
            "input_contract": self.input_contract,
            "output_contract": self.output_contract,
            "required_tools": self.required_tools,
            "required_permissions": self.required_permissions,
            "required_resources": self.required_resources,
            "supported_languages": self.supported_languages,
            "supported_project_types": self.supported_project_types,
            "depends_on_capabilities": self.depends_on_capabilities,
            "model_requirements": self.model_requirements,
            "execution_characteristics": self.execution_characteristics,
            "risk_classification": self.risk_classification,
            "availability_status": self.availability_status.value,
            "validation_status": self.validation_status,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CapabilityDefinition":
        return cls(
            capability_id=data["capability_id"],
            name=data["name"],
            description=data["description"],
            category=data["category"],
            version=data.get("version", "1.0.0"),
            input_contract=data.get("input_contract", {}),
            output_contract=data.get("output_contract", {}),
            required_tools=list(data.get("required_tools", [])),
            required_permissions=list(data.get("required_permissions", [])),
            required_resources=data.get("required_resources", {}),
            supported_languages=list(data.get("supported_languages", [])),
            supported_project_types=list(data.get("supported_project_types", [])),
            depends_on_capabilities=list(data.get("depends_on_capabilities", [])),
            model_requirements=data.get("model_requirements", {}),
            execution_characteristics=data.get("execution_characteristics", {}),
            risk_classification=data.get("risk_classification", "medium"),
            availability_status=CapabilityLifecycle(
                data.get("availability_status", "registered")
            ),
            validation_status=data.get("validation_status", "pending"),
            metadata=data.get("metadata", {}),
        )


# ---------------------------------------------------------------------------
# Tool definition
# ---------------------------------------------------------------------------


@dataclass
class ToolDefinition:
    """Typed, versioned definition of an executable tool interface.

    A tool is an executable interface, not a role, capability, or arbitrary
    model instruction. Tool definitions are validated before registration
    and may only be registered by trusted application code.
    """

    tool_id: str
    name: str
    description: str
    version: str = "1.0.0"
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)
    execution_handler: str = ""  # trusted handler reference
    required_permissions: list[str] = field(default_factory=list)
    resource_requirements: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 30.0
    risk_level: ToolRiskLevel = ToolRiskLevel.MEDIUM
    idempotent: bool = False
    has_side_effects: ToolSideEffect = ToolSideEffect.READ_ONLY
    availability: str = "available"  # available / degraded / disabled
    ownership: str = "actis"  # actis / mcp / internal / external
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_id": self.tool_id,
            "name": self.name,
            "description": self.description,
            "version": self.version,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "execution_handler": self.execution_handler,
            "required_permissions": self.required_permissions,
            "resource_requirements": self.resource_requirements,
            "timeout_seconds": self.timeout_seconds,
            "risk_level": self.risk_level.value,
            "idempotent": self.idempotent,
            "has_side_effects": self.has_side_effects.value,
            "availability": self.availability,
            "ownership": self.ownership,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ToolDefinition":
        return cls(
            tool_id=data["tool_id"],
            name=data["name"],
            description=data["description"],
            version=data.get("version", "1.0.0"),
            input_schema=data.get("input_schema", {}),
            output_schema=data.get("output_schema", {}),
            execution_handler=data.get("execution_handler", ""),
            required_permissions=list(data.get("required_permissions", [])),
            resource_requirements=data.get("resource_requirements", {}),
            timeout_seconds=float(data.get("timeout_seconds", 30.0)),
            risk_level=ToolRiskLevel(data.get("risk_level", "medium")),
            idempotent=bool(data.get("idempotent", False)),
            has_side_effects=ToolSideEffect(
                data.get("has_side_effects", "read_only")
            ),
            availability=data.get("availability", "available"),
            ownership=data.get("ownership", "actis"),
            metadata=data.get("metadata", {}),
        )


# ---------------------------------------------------------------------------
# Registries
# ---------------------------------------------------------------------------


class ValidationResult:
    """Result of validating a definition."""

    def __init__(self, valid: bool, errors: list[str] | None = None) -> None:
        self.valid = valid
        self.errors = errors or []


class CapabilityRegistry:
    """Registry of capability definitions.

    Owns capability registration, lifecycle transitions, and discovery.
    Capabilities are not executable until validated and their dependencies
    are satisfied.
    """

    def __init__(self) -> None:
        self._capabilities: dict[str, CapabilityDefinition] = {}
        self._versions: dict[str, list[str]] = {}  # capability_id -> [version]

    def register(self, definition: CapabilityDefinition) -> ValidationResult:
        """Register a capability definition.

        Duplicate registration of the same capability_id+version is
        deterministic (idempotent if identical, error if conflicting).
        """
        errors: list[str] = []
        if not definition.capability_id or not definition.name:
            errors.append("capability_id and name are required")
        if not definition.version:
            errors.append("version is required")
        existing = self._capabilities.get(definition.capability_id)
        if existing is not None:
            if existing.version == definition.version:
                if existing.to_dict() != definition.to_dict():
                    errors.append(
                        f"conflicting definition for {definition.capability_id} "
                        f"v{definition.version}"
                    )
            else:
                # New version of an existing capability.
                self._versions.setdefault(definition.capability_id, []).append(
                    definition.version
                )
        if errors:
            return ValidationResult(valid=False, errors=errors)
        self._capabilities[definition.capability_id] = definition
        return ValidationResult(valid=True)

    def get(self, capability_id: str) -> Optional[CapabilityDefinition]:
        return self._capabilities.get(capability_id)

    def list_all(self) -> list[CapabilityDefinition]:
        return list(self._capabilities.values())

    def set_lifecycle(
        self, capability_id: str, lifecycle: CapabilityLifecycle
    ) -> bool:
        cap = self._capabilities.get(capability_id)
        if cap is None:
            return False
        cap.availability_status = lifecycle
        return True

    def discover(
        self,
        *,
        category: Optional[str] = None,
        required_tool: Optional[str] = None,
        required_permission: Optional[str] = None,
        supported_language: Optional[str] = None,
        supported_project_type: Optional[str] = None,
        lifecycle: Optional[CapabilityLifecycle] = None,
        executable_only: bool = False,
        limit: int = 50,
    ) -> list[CapabilityDefinition]:
        """Discover capabilities matching the given criteria.

        Returns structured results explaining why each matches, its
        prerequisites, permissions, and limitations.
        """
        results: list[CapabilityDefinition] = []
        for cap in self._capabilities.values():
            if category is not None and cap.category != category:
                continue
            if required_tool is not None and required_tool not in cap.required_tools:
                continue
            if required_permission is not None and required_permission not in cap.required_permissions:
                continue
            if (
                supported_language is not None
                and supported_language not in cap.supported_languages
            ):
                continue
            if (
                supported_project_type is not None
                and supported_project_type not in cap.supported_project_types
            ):
                continue
            if lifecycle is not None and cap.availability_status != lifecycle:
                continue
            if executable_only and not cap.availability_status.is_executable():
                continue
            results.append(cap)
            if len(results) >= limit:
                break
        return results

    def count(self) -> int:
        return len(self._capabilities)


class ToolRegistry:
    """Registry of tool definitions.

    Owns tool registration, validation, and discovery. Tool definitions are
    validated before registration; only trusted application code may
    register executable implementations.
    """

    def __init__(self) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self._by_name: dict[str, str] = {}  # tool name -> tool_id

    def register(self, definition: ToolDefinition) -> ValidationResult:
        """Register a tool definition.

        Duplicate registration of the same tool_id+version is deterministic.
        """
        errors: list[str] = []
        if not definition.tool_id or not definition.name:
            errors.append("tool_id and name are required")
        if not definition.version:
            errors.append("version is required")
        if not definition.execution_handler:
            errors.append("execution_handler is required")
        existing = self._tools.get(definition.tool_id)
        if existing is not None:
            if existing.version == definition.version:
                if existing.to_dict() != definition.to_dict():
                    errors.append(
                        f"conflicting definition for {definition.tool_id} "
                        f"v{definition.version}"
                    )
            else:
                pass  # new version allowed
        if errors:
            return ValidationResult(valid=False, errors=errors)
        self._tools[definition.tool_id] = definition
        self._by_name[definition.name] = definition.tool_id
        return ValidationResult(valid=True)

    def get(self, tool_id: str) -> Optional[ToolDefinition]:
        return self._tools.get(tool_id)

    def get_by_name(self, name: str) -> Optional[ToolDefinition]:
        tool_id = self._by_name.get(name)
        if tool_id is None:
            return None
        return self._tools.get(tool_id)

    def list_all(self) -> list[ToolDefinition]:
        return list(self._tools.values())

    def set_availability(self, tool_id: str, availability: str) -> bool:
        tool = self._tools.get(tool_id)
        if tool is None:
            return False
        tool.availability = availability
        return True

    def count(self) -> int:
        return len(self._tools)
