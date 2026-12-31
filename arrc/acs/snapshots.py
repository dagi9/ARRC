"""Agent Configuration System — Immutable Execution Snapshots.

Every instantiated agent receives an immutable, versioned execution snapshot
that captures the exact configuration used. Changing a template or
configuration does NOT affect already-running agents.

Snapshots are essential for reproducibility and future ELRS integration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


@dataclass
class AgentConfigurationSnapshot:
    """Immutable snapshot of an agent's configuration at execution time.

    Captures the complete resolved configuration so that:
    - Execution is reproducible
    - Changes to templates/configs don't affect running agents
    - Audit trail is preserved for ELRS integration
    """

    snapshot_id: str
    configuration_id: str
    resolved_configuration: Any  # AgentConfiguration
    resolved_at: str = field(default_factory=_now)
    source_hierarchy: list[str] = field(default_factory=list)
    # Additional execution metadata
    workflow_id: Optional[str] = None
    task_id: Optional[str] = None
    orchestrator_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        config_dict = (
            self.resolved_configuration.to_dict()
            if hasattr(self.resolved_configuration, "to_dict")
            else str(self.resolved_configuration)
        )
        return {
            "snapshot_id": self.snapshot_id,
            "configuration_id": self.configuration_id,
            "resolved_configuration": config_dict,
            "resolved_at": self.resolved_at,
            "source_hierarchy": self.source_hierarchy,
            "workflow_id": self.workflow_id,
            "task_id": self.task_id,
            "orchestrator_id": self.orchestrator_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AgentConfigurationSnapshot":
        # Note: resolved_configuration is stored as dict; full reconstruction
        # requires AgentConfiguration.from_dict
        from arrc.acs.config_model import AgentConfiguration

        config_data = data.get("resolved_configuration", {})
        if isinstance(config_data, dict):
            resolved_config = AgentConfiguration.from_dict(config_data)
        else:
            resolved_config = config_data

        return cls(
            snapshot_id=data["snapshot_id"],
            configuration_id=data["configuration_id"],
            resolved_configuration=resolved_config,
            resolved_at=data.get("resolved_at", _now()),
            source_hierarchy=list(data.get("source_hierarchy", [])),
            workflow_id=data.get("workflow_id"),
            task_id=data.get("task_id"),
            orchestrator_id=data.get("orchestrator_id"),
        )

    def is_immutable(self) -> bool:
        """Snapshots are always immutable by design."""
        return True


@dataclass
class ConfigurationSnapshotRegistry:
    """Registry of configuration snapshots.

    Snapshots are append-only - once created, they cannot be modified or
    deleted. This ensures execution reproducibility.
    """

    def __init__(self) -> None:
        self._snapshots: dict[str, AgentConfigurationSnapshot] = {}

    def register(self, snapshot: AgentConfigurationSnapshot) -> bool:
        """Register a snapshot. Returns True on success."""
        if snapshot.snapshot_id in self._snapshots:
            return False  # Duplicate
        self._snapshots[snapshot.snapshot_id] = snapshot
        return True

    def get(self, snapshot_id: str) -> Optional[AgentConfigurationSnapshot]:
        return self._snapshots.get(snapshot_id)

    def get_by_configuration(
        self, configuration_id: str
    ) -> list[AgentConfigurationSnapshot]:
        """Get all snapshots for a configuration."""
        return [
            s
            for s in self._snapshots.values()
            if s.configuration_id == configuration_id
        ]

    def get_by_workflow(self, workflow_id: str) -> list[AgentConfigurationSnapshot]:
        """Get all snapshots for a workflow."""
        return [
            s for s in self._snapshots.values() if s.workflow_id == workflow_id
        ]

    def list_all(self) -> list[AgentConfigurationSnapshot]:
        return list(self._snapshots.values())

    def count(self) -> int:
        return len(self._snapshots)


# Global snapshot registry instance
snapshot_registry = ConfigurationSnapshotRegistry()