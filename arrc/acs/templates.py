"""Agent Configuration System — Agent Templates and Role Profiles.

Templates define reusable, versioned agent configurations. Role profiles
define authoritative responsibilities that agents may assume. Both are
versioned and immutable once published.

Key principles:
- Roles describe responsibility, NOT capabilities. Capabilities must be
  explicitly registered in ACTIS and explicitly assigned.
- Template changes do not mutate configurations already used by running
  agents (immutable snapshots).
- Dynamic role profiles are composed from approved responsibility
  definitions and bounded by permission constraints.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class TemplateLifecycle(str, Enum):
    """Lifecycle states for agent templates."""

    DRAFT = "draft"
    REVIEW = "review"
    APPROVED = "approved"        # available for agent generation
    DEPRECATED = "deprecated"    # retained but not for new agents
    RETIRED = "retired"          # removed from use


class RoleProfileStatus(str, Enum):
    """Lifecycle states for role profiles."""

    PROPOSED = "proposed"
    APPROVED = "approved"        # available for composition
    DEPRECATED = "deprecated"
    RETIRED = "retired"


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class RoleProfile:
    """Defines an agent's responsibility boundary.

    A role profile describes what an agent is responsible for. It does NOT
    grant capabilities or tools - those are assigned separately through
    ACTIS. Roles can be composed from approved responsibility definitions.
    """

    profile_id: str
    name: str
    description: str
    role_profile: str = ""
    responsibilities: list[str] = field(default_factory=list)
    # e.g. ["implement_backend_features", "write_unit_tests", "review_code"]
    domain: str = "general"
    # e.g. "backend", "frontend", "security", "data", "infrastructure"
    required_capabilities: list[str] = field(default_factory=list)
    # capability IDs that are typically needed
    suggested_tools: list[str] = field(default_factory=list)
    # tool IDs typically needed
    autonomy_level: str = "supervised"
    # default autonomy level
    resource_class: str = "standard"
    version: str = "1.0.0"
    status: RoleProfileStatus = RoleProfileStatus.PROPOSED
    created_at: str = field(default_factory=_now)
    approved_at: Optional[str] = None
    approved_by: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile_id": self.profile_id,
            "name": self.name,
            "description": self.description,
            "role_profile": self.role_profile,
            "responsibilities": self.responsibilities,
            "domain": self.domain,
            "required_capabilities": self.required_capabilities,
            "suggested_tools": self.suggested_tools,
            "autonomy_level": self.autonomy_level,
            "resource_class": self.resource_class,
            "version": self.version,
            "status": self.status.value,
            "created_at": self.created_at,
            "approved_at": self.approved_at,
            "approved_by": self.approved_by,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RoleProfile":
        return cls(
            profile_id=data["profile_id"],
            name=data["name"],
            description=data["description"],
            role_profile=data.get("role_profile", ""),
            responsibilities=list(data.get("responsibilities", [])),
            domain=data.get("domain", "general"),
            required_capabilities=list(data.get("required_capabilities", [])),
            suggested_tools=list(data.get("suggested_tools", [])),
            autonomy_level=data.get("autonomy_level", "supervised"),
            resource_class=data.get("resource_class", "standard"),
            version=data.get("version", "1.0.0"),
            status=RoleProfileStatus(data.get("status", "proposed")),
            created_at=data.get("created_at", _now()),
            approved_at=data.get("approved_at"),
            approved_by=data.get("approved_by"),
            metadata=data.get("metadata", {}),
        )

    def is_approved(self) -> bool:
        return self.status == RoleProfileStatus.APPROVED


@dataclass
class AgentTemplate:
    """Reusable, versioned agent template.

    A template defines a starting point for agent configuration. It is NOT
    a role - roles describe responsibility, templates describe how to
    configure an agent for a specific type of work.
    """

    template_id: str
    name: str
    description: str
    intended_role: str
    intended_role_profile: Optional[str] = None
    version: str = "1.0.0"
    category: str = "general"
    # e.g. "backend", "frontend", "qa", "security", "devops", "general"

    # Template-defined defaults
    model_preferences: dict[str, Any] = field(default_factory=dict)
    # e.g. {"preferred_alias": "default", "requires_tools": true}

    required_capabilities: list[str] = field(default_factory=list)
    # capability IDs that this template always requires

    suggested_tools: list[str] = field(default_factory=list)
    # tool IDs typically needed

    context_strategy: dict[str, Any] = field(default_factory=dict)
    # context retrieval preferences

    collaboration_mode: str = "independent"
    autonomy_level: str = "supervised"

    resource_profile: dict[str, Any] = field(default_factory=dict)
    # e.g. {"max_concurrent_executions": 1, "context_budget": 8000}

    validation_rules: dict[str, Any] = field(default_factory=dict)
    # additional validation constraints

    lifecycle: TemplateLifecycle = TemplateLifecycle.DRAFT
    created_at: str = field(default_factory=_now)
    approved_at: Optional[str] = None
    approved_by: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "template_id": self.template_id,
            "name": self.name,
            "description": self.description,
            "intended_role": self.intended_role,
            "intended_role_profile": self.intended_role_profile,
            "version": self.version,
            "category": self.category,
            "model_preferences": self.model_preferences,
            "required_capabilities": self.required_capabilities,
            "suggested_tools": self.suggested_tools,
            "context_strategy": self.context_strategy,
            "collaboration_mode": self.collaboration_mode,
            "autonomy_level": self.autonomy_level,
            "resource_profile": self.resource_profile,
            "validation_rules": self.validation_rules,
            "lifecycle": self.lifecycle.value,
            "created_at": self.created_at,
            "approved_at": self.approved_at,
            "approved_by": self.approved_by,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentTemplate":
        return cls(
            template_id=data["template_id"],
            name=data["name"],
            description=data["description"],
            intended_role=data["intended_role"],
            intended_role_profile=data.get("intended_role_profile"),
            version=data.get("version", "1.0.0"),
            category=data.get("category", "general"),
            model_preferences=data.get("model_preferences", {}),
            required_capabilities=list(data.get("required_capabilities", [])),
            suggested_tools=list(data.get("suggested_tools", [])),
            context_strategy=data.get("context_strategy", {}),
            collaboration_mode=data.get("collaboration_mode", "independent"),
            autonomy_level=data.get("autonomy_level", "supervised"),
            resource_profile=data.get("resource_profile", {}),
            validation_rules=data.get("validation_rules", {}),
            lifecycle=TemplateLifecycle(data.get("lifecycle", "draft")),
            created_at=data.get("created_at", _now()),
            approved_at=data.get("approved_at"),
            approved_by=data.get("approved_by"),
            metadata=data.get("metadata", {}),
        )

    def is_approved(self) -> bool:
        return self.lifecycle == TemplateLifecycle.APPROVED


# ---------------------------------------------------------------------------
# Template and Role Profile Registries
# ---------------------------------------------------------------------------


class TemplateRegistry:
    """Registry of agent templates.

    Templates are versioned. Registering a new version of an existing
    template does not affect configurations already created from earlier
    versions.
    """

    def __init__(self) -> None:
        self._templates: dict[str, list[AgentTemplate]] = {}

    def register(self, template: AgentTemplate) -> bool:
        """Register a template. Returns True on success."""
        versions = self._templates.setdefault(template.template_id, [])
        for existing in versions:
            if existing.version == template.version:
                if existing.to_dict() != template.to_dict():
                    return False  # conflicting version
                return True  # same version, same content — idempotent
        versions.append(template)
        return True

    def get(self, template_id: str) -> Optional[AgentTemplate]:
        versions = self._templates.get(template_id)
        if not versions:
            return None
        return versions[-1]  # latest version

    def get_version(self, template_id: str, version: str) -> Optional[AgentTemplate]:
        """Get a specific version of a template."""
        versions = self._templates.get(template_id)
        if not versions:
            return None
        for t in versions:
            if t.version == version:
                return t
        return None

    def list_all(self) -> list[AgentTemplate]:
        result: list[AgentTemplate] = []
        for versions in self._templates.values():
            result.extend(versions)
        return result

    def get_approved(self) -> list[AgentTemplate]:
        return [t for t in self.list_all() if t.is_approved()]

    def count(self) -> int:
        return sum(len(v) for v in self._templates.values())


class RoleProfileRegistry:
    """Registry of role profiles.

    Role profiles define responsibilities. They are approved independently
    of templates and can be composed into new configurations.
    """

    def __init__(self) -> None:
        self._profiles: dict[str, RoleProfile] = {}

    def register(self, profile: RoleProfile) -> bool:
        """Register a role profile. Returns True on success."""
        if profile.profile_id in self._profiles:
            existing = self._profiles[profile.profile_id]
            if existing.version == profile.version:
                if existing.to_dict() != profile.to_dict():
                    return False
            else:
                pass  # new version allowed
        self._profiles[profile.profile_id] = profile
        return True

    def get(self, profile_id: str) -> Optional[RoleProfile]:
        return self._profiles.get(profile_id)

    def list_all(self) -> list[RoleProfile]:
        return list(self._profiles.values())

    def get_approved(self) -> list[RoleProfile]:
        return [p for p in self._profiles.values() if p.is_approved()]

    def count(self) -> int:
        return len(self._profiles)


# ---------------------------------------------------------------------------
# Built-in templates and role profiles
# ---------------------------------------------------------------------------


def _builtin_templates() -> list[AgentTemplate]:
    """Built-in agent templates for common engineering roles."""

    templates = []

    # Backend Builder template
    templates.append(
        AgentTemplate(
            template_id="template-backend-builder-v1",
            name="Backend Builder",
            description="Implements backend functionality, writes server-side code,",
            intended_role="backend_builder",
            intended_role_profile="role-backend-builder-v1",
            version="1.0.0",
            category="backend",
            model_preferences={
                "preferred_alias": "default",
                "requires_tools": True,
            },
            required_capabilities=[
                "code_generation",
                "file_write",
                "file_read",
            ],
            suggested_tools=[
                "workspace.write_file",
                "workspace.read_file",
                "workspace.list_files",
                "bash.execute",
            ],
            context_strategy={
                "include_task_specification": True,
                "include_project_intelligence": True,
                "context_budget": 8000,
            },
            collaboration_mode="coordinated",
            autonomy_level="supervised",
            resource_profile={
                "max_concurrent_executions": 1,
                "context_budget": 8000,
                "priority": 50,
            },
            validation_rules={
                "require_test_coverage": True,
                "require_qa_approval": True,
            },
            lifecycle=TemplateLifecycle.APPROVED,
            approved_at=_now(),
            approved_by="system",
        )
    )

    # QA Reviewer template
    templates.append(
        AgentTemplate(
            template_id="template-qa-reviewer-v1",
            name="QA Reviewer",
            description="Reviews code quality, runs tests, verifies artifacts",
            intended_role="qa_reviewer",
            intended_role_profile="role-qa-reviewer-v1",
            version="1.0.0",
            category="qa",
            model_preferences={
                "preferred_alias": "default",
                "requires_tools": True,
            },
            required_capabilities=[
                "quality_assurance",
                "test_execution",
                "artifact_verification",
            ],
            suggested_tools=[
                "workspace.read_file",
                "workspace.list_files",
                "bash.execute",
            ],
            context_strategy={
                "include_task_specification": True,
                "include_project_intelligence": True,
                "include_prior_execution_evidence": True,
                "context_budget": 6000,
            },
            collaboration_mode="peer_review",
            autonomy_level="supervised",
            resource_profile={
                "max_concurrent_executions": 1,
                "context_budget": 6000,
                "priority": 60,
            },
            validation_rules={
                "require_test_execution": True,
                "require_artifact_verification": True,
            },
            lifecycle=TemplateLifecycle.APPROVED,
            approved_at=_now(),
            approved_by="system",
        )
    )

    # Researcher template
    templates.append(
        AgentTemplate(
            template_id="template-researcher-v1",
            name="Researcher",
            description="Researches, gathers information, synthesizes findings",
            intended_role="researcher",
            intended_role_profile="role-researcher-v1",
            version="1.0.0",
            category="research",
            model_preferences={
                "preferred_alias": "default",
                "requires_tools": True,
            },
            required_capabilities=[
                "information_gathering",
                "summarization",
                "web_search",
            ],
            suggested_tools=[
                "workspace.read_file",
                "workspace.list_files",
                "workspace.search",
            ],
            context_strategy={
                "include_task_specification": True,
                "include_project_intelligence": True,
                "context_budget": 10000,
            },
            collaboration_mode="independent",
            autonomy_level="delegated",
            resource_profile={
                "max_concurrent_executions": 1,
                "context_budget": 10000,
                "priority": 40,
            },
            validation_rules={},
            lifecycle=TemplateLifecycle.APPROVED,
            approved_at=_now(),
            approved_by="system",
        )
    )

    return templates


def _builtin_role_profiles() -> list[RoleProfile]:
    """Built-in role profiles for common engineering roles."""

    profiles = []

    profiles.append(
        RoleProfile(
            profile_id="role-backend-builder-v1",
            name="Backend Builder",
            description="Implements backend functionality, writes server-side code, designs APIs",
            responsibilities=[
                "implement_backend_features",
                "write_server_side_code",
                "design_apis",
                "integrate_with_databases",
            ],
            domain="backend",
            required_capabilities=[
                "code_generation",
                "file_write",
                "file_read",
            ],
            suggested_tools=[
                "workspace.write_file",
                "workspace.read_file",
                "bash.execute",
            ],
            autonomy_level="supervised",
            resource_class="standard",
            version="1.0.0",
            status=RoleProfileStatus.APPROVED,
            approved_at=_now(),
            approved_by="system",
        )
    )

    profiles.append(
        RoleProfile(
            profile_id="role-qa-reviewer-v1",
            name="QA Reviewer",
            description="Reviews code quality, runs tests, verifies artifacts",
            responsibilities=[
                "run_test_suites",
                "verify_artifacts",
                "review_code_quality",
                "identify_regressions",
            ],
            domain="qa",
            required_capabilities=[
                "quality_assurance",
                "test_execution",
                "artifact_verification",
            ],
            suggested_tools=[
                "workspace.read_file",
                "bash.execute",
            ],
            autonomy_level="supervised",
            resource_class="standard",
            version="1.0.0",
            status=RoleProfileStatus.APPROVED,
            approved_at=_now(),
            approved_by="system",
        )
    )

    profiles.append(
        RoleProfile(
            profile_id="role-researcher-v1",
            name="Researcher",
            description="Researches, gathers information, synthesizes findings",
            responsibilities=[
                "gather_information",
                "synthesize_findings",
                "research_technical_topics",
            ],
            domain="research",
            required_capabilities=[
                "information_gathering",
                "summarization",
            ],
            suggested_tools=[
                "workspace.read_file",
                "workspace.search",
            ],
            autonomy_level="delegated",
            resource_class="standard",
            version="1.0.0",
            status=RoleProfileStatus.APPROVED,
            approved_at=_now(),
            approved_by="system",
        )
    )

    return profiles


# Registry instances (singletons for the ACS subsystem)
template_registry = TemplateRegistry()
role_profile_registry = RoleProfileRegistry()

# Register built-ins
for t in _builtin_templates():
    template_registry.register(t)
for p in _builtin_role_profiles():
    role_profile_registry.register(p)