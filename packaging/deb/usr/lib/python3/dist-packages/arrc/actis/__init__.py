"""Agent Capability & Tool Interface System (ACTIS).

ACTIS makes agent capabilities explicit, discoverable, and enforceable.

It distinguishes:
- Capability: a meaningful engineering ability (what an agent can do).
- Tool: an executable interface (how a capability is performed).
- Permission: runtime authorization (whether an agent may use a tool).
- Resource: runtime limits (whether execution fits within budget).

ACTIS does NOT autonomously create or manage agents (that belongs to ACS).
It does NOT replace ModularMCP or PermissionService or ResourceGovernor —
it builds on them, adding typed capability/tool contracts, a controlled
execution gateway, compatibility evaluation, and agent capability profiles.

All agent-accessible tool execution passes through the ACTIS execution
gateway, which enforces permission and resource checks at runtime.
"""

from __future__ import annotations

__version__ = "1.0.0-ng2-p2"

from arrc.actis.registry import (  # noqa: F401
    CapabilityDefinition,
    ToolDefinition,
    CapabilityLifecycle,
    ToolRiskLevel,
    CapabilityRegistry,
    ToolRegistry,
)
from arrc.actis.composition import (  # noqa: F401
    CapabilityDependency,
    DependencyValidator,
    CompositionResult,
)
from arrc.actis.gateway import (  # noqa: F401
    ExecutionGateway,
    ExecutionRequest,
    ExecutionResult,
    GatewayDecision,
)
from arrc.actis.compatibility import (  # noqa: F401
    CompatibilityEngine,
    CompatibilityResult,
    CompatibilityStatus,
)
from arrc.actis.profiles import (  # noqa: F401
    AgentCapabilityProfile,
    ProfileManager,
)
from arrc.actis.store import (  # noqa: F401
    ACTISStore,
    ACTIS_SCHEMA_VERSION,
)
from arrc.actis.events import (  # noqa: F401
    ACTISEventEmitter,
)

from arrc.actis.integration import (  # noqa: F401
    ACTISRuntimeAdapter,
)

__all__ = [
    "__version__",
    "CapabilityDefinition",
    "ToolDefinition",
    "CapabilityLifecycle",
    "ToolRiskLevel",
    "CapabilityRegistry",
    "ToolRegistry",
    "CapabilityDependency",
    "DependencyValidator",
    "CompositionResult",
    "ExecutionGateway",
    "ExecutionRequest",
    "ExecutionResult",
    "GatewayDecision",
    "CompatibilityEngine",
    "CompatibilityResult",
    "CompatibilityStatus",
    "AgentCapabilityProfile",
    "ProfileManager",
    "ACTISStore",
    "ACTIS_SCHEMA_VERSION",
    "ACTISEventEmitter",
    "ACTISRuntimeAdapter",
]
