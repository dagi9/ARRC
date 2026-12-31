"""ACTIS agent capability profiles.

A structured representation of an agent's currently assigned capabilities,
supported tools, permission references, compatibility results, and resource
constraints.

A profile describes the agent's operational abilities. It must not become an
unrestricted permission document — permissions remain controlled by the
authoritative security system.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProfileAvailability(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    SUSPENDED = "suspended"
    DEGRADED = "degraded"


@dataclass
class AssignedCapability:
    """A single capability assigned to an agent."""

    capability_id: str
    capability_name: str
    assigned_at: str = field(default_factory=_now)
    validated: bool = False
    compatibility_status: Optional[str] = None
    conditions: list[str] = field(default_factory=list)


@dataclass
class AgentCapabilityProfile:
    """Structured representation of an agent's operational abilities."""

    agent_id: str
    role_profile: str
    assigned_capabilities: dict[str, AssignedCapability] = field(
        default_factory=dict
    )
    supported_tools: list[str] = field(default_factory=list)  # tool IDs
    permission_references: list[str] = field(default_factory=list)
    compatibility_results: dict[str, Any] = field(default_factory=dict)
    resource_constraints: dict[str, Any] = field(default_factory=dict)
    profile_version: int = 1
    created_at: str = field(default_factory=_now)
    last_validated: Optional[str] = None
    availability: ProfileAvailability = ProfileAvailability.ACTIVE

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "role_profile": self.role_profile,
            "assigned_capabilities": {
                cid: {
                    "capability_name": c.capability_name,
                    "assigned_at": c.assigned_at,
                    "validated": c.validated,
                    "compatibility_status": c.compatibility_status,
                    "conditions": c.conditions,
                }
                for cid, c in self.assigned_capabilities.items()
            },
            "supported_tools": self.supported_tools,
            "permission_references": self.permission_references,
            "compatibility_results": self.compatibility_results,
            "resource_constraints": self.resource_constraints,
            "profile_version": self.profile_version,
            "created_at": self.created_at,
            "last_validated": self.last_validated,
            "availability": self.availability.value,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentCapabilityProfile":
        return cls(
            agent_id=data["agent_id"],
            role_profile=data["role_profile"],
            assigned_capabilities={
                cid: AssignedCapability(
                    capability_id=cid,
                    capability_name=v.get("capability_name", ""),
                    assigned_at=v.get("assigned_at", _now()),
                    validated=bool(v.get("validated", False)),
                    compatibility_status=v.get("compatibility_status"),
                    conditions=list(v.get("conditions", [])),
                )
                for cid, v in data.get("assigned_capabilities", {}).items()
            },
            supported_tools=list(data.get("supported_tools", [])),
            permission_references=list(data.get("permission_references", [])),
            compatibility_results=data.get("compatibility_results", {}),
            resource_constraints=data.get("resource_constraints", {}),
            profile_version=int(data.get("profile_version", 1)),
            created_at=data.get("created_at", _now()),
            last_validated=data.get("last_validated"),
            availability=ProfileAvailability(
                data.get("availability", "active")
            ),
        )

    def capability_ids(self) -> list[str]:
        return list(self.assigned_capabilities.keys())

    def has_capability(self, capability_id: str) -> bool:
        ac = self.assigned_capabilities.get(capability_id)
        return ac is not None and self.availability == ProfileAvailability.ACTIVE

    def is_authoritative(self) -> bool:
        """True if the profile is active and validated."""
        return (
            self.availability == ProfileAvailability.ACTIVE
            and self.last_validated is not None
        )


@dataclass
class ProfileChange:
    """A record of a profile change."""

    change_id: str
    agent_id: str
    change_type: str  # capability_added, capability_removed, profile_updated
    capability_id: Optional[str]
    previous_version: int
    new_version: int
    timestamp: str = field(default_factory=_now)
    reason: Optional[str] = None


class ProfileManager:
    """Manages agent capability profiles.

    Profiles are created and updated through explicit, validated operations.
    The manager does not autonomously generate agents (that belongs to ACS);
    it records what capabilities an agent is authorized to use.
    """

    def __init__(self) -> None:
        self._profiles: dict[str, AgentCapabilityProfile] = {}
        self._change_history: list[ProfileChange] = []

    def create_profile(
        self,
        agent_id: str,
        role_profile: str,
        resource_constraints: Optional[dict[str, Any]] = None,
    ) -> AgentCapabilityProfile:
        if agent_id in self._profiles:
            raise ValueError(f"profile already exists for agent {agent_id}")
        profile = AgentCapabilityProfile(
            agent_id=agent_id,
            role_profile=role_profile,
            resource_constraints=resource_constraints or {},
        )
        self._profiles[agent_id] = profile
        self._record_change(
            agent_id, "profile_created", None, 0, profile.profile_version,
            "initial profile creation",
        )
        return profile

    def get_profile(self, agent_id: str) -> Optional[AgentCapabilityProfile]:
        return self._profiles.get(agent_id)

    def add_capability(
        self,
        agent_id: str,
        capability_id: str,
        capability_name: str,
        validated: bool = False,
        compatibility_status: Optional[str] = None,
        conditions: Optional[list[str]] = None,
    ) -> bool:
        profile = self._profiles.get(agent_id)
        if profile is None:
            return False
        prev_version = profile.profile_version
        profile.assigned_capabilities[capability_id] = AssignedCapability(
            capability_id=capability_id,
            capability_name=capability_name,
            validated=validated,
            compatibility_status=compatibility_status,
            conditions=conditions or [],
        )
        profile.supported_tools = list(
            dict.fromkeys(profile.supported_tools)
        )  # dedupe preserve order
        profile.profile_version += 1
        profile.last_validated = _now() if validated else profile.last_validated
        self._record_change(
            agent_id, "capability_added", capability_id, prev_version,
            profile.profile_version,
            "capability assigned to agent",
        )
        return True

    def remove_capability(
        self, agent_id: str, capability_id: str
    ) -> bool:
        profile = self._profiles.get(agent_id)
        if profile is None or capability_id not in profile.assigned_capabilities:
            return False
        prev_version = profile.profile_version
        del profile.assigned_capabilities[capability_id]
        profile.profile_version += 1
        profile.last_validated = _now()
        self._record_change(
            agent_id, "capability_removed", capability_id, prev_version,
            profile.profile_version,
            "capability removed from agent",
        )
        return True

    def update_validation(
        self,
        agent_id: str,
        capability_id: str,
        validated: bool,
        compatibility_status: Optional[str] = None,
    ) -> bool:
        profile = self._profiles.get(agent_id)
        if profile is None or capability_id not in profile.assigned_capabilities:
            return False
        ac = profile.assigned_capabilities[capability_id]
        ac.validated = validated
        if compatibility_status is not None:
            ac.compatibility_status = compatibility_status
        profile.last_validated = _now()
        return True

    def set_availability(
        self, agent_id: str, availability: ProfileAvailability
    ) -> bool:
        profile = self._profiles.get(agent_id)
        if profile is None:
            return False
        profile.availability = availability
        return True

    def list_profiles(self) -> list[AgentCapabilityProfile]:
        return list(self._profiles.values())

    def change_history(self, agent_id: Optional[str] = None) -> list[ProfileChange]:
        if agent_id is None:
            return list(self._change_history)
        return [c for c in self._change_history if c.agent_id == agent_id]

    def _record_change(
        self,
        agent_id: str,
        change_type: str,
        capability_id: Optional[str],
        previous_version: int,
        new_version: int,
        reason: Optional[str],
    ) -> None:
        self._change_history.append(
            ProfileChange(
                change_id=_new_id("profchg"),
                agent_id=agent_id,
                change_type=change_type,
                capability_id=capability_id,
                previous_version=previous_version,
                new_version=new_version,
                reason=reason,
            )
        )


def _new_id(prefix: str) -> str:
    import hashlib
    from datetime import datetime, timezone

    return f"{prefix}-{hashlib.sha256(datetime.now(timezone.utc).isoformat().encode()).hexdigest()[:12]}"
