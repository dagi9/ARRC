"""ARRC Core Model Registry (M4).

Centralized capability catalog for all configured models.

Maintains structured metadata for every model:
- Model alias, LiteLLM deployment identifier, provider
- Availability status (AVAILABLE, UNAVAILABLE, DEGRADED, UNKNOWN, DISABLED)
- Context-window limit, maximum output tokens
- Tool-calling, structured-output, vision, streaming capabilities
- Configured priority, fallback eligibility, operational constraints

Availability is never inferred merely from YAML presence.
It is set explicitly via configuration, provider metadata, or
actual capability verification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ModelAvailability(str, Enum):
    """Model availability states.

    AVAILABLE   - Model is known to be operational.
    UNAVAILABLE - Model is known to be down.
    DEGRADED    - Model is operational but experiencing issues.
    UNKNOWN     - Availability has not been verified.
    DISABLED    - Model is administratively disabled.
    """

    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    DEGRADED = "DEGRADED"
    UNKNOWN = "UNKNOWN"
    DISABLED = "DISABLED"


@dataclass
class ModelCapability:
    """Capability flags for a model."""

    supports_tools: bool = False
    supports_structured_output: bool = False
    supports_vision: bool = False
    supports_streaming: bool = False

    def has(self, capability: str) -> bool:
        """Check if the model has a specific capability."""
        return getattr(self, capability, False)

    def missing(self, required: list[str]) -> list[str]:
        """Return list of required capabilities this model does not have."""
        return [c for c in required if not self.has(c)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "supports_tools": self.supports_tools,
            "supports_structured_output": self.supports_structured_output,
            "supports_vision": self.supports_vision,
            "supports_streaming": self.supports_streaming,
        }


@dataclass
class ModelEntry:
    """A single model entry in the registry."""

    model_id: str
    alias: str
    deployment_id: str
    provider: str = "nim"
    context_window: int = 8192
    max_output_tokens: int = 4096
    capabilities: ModelCapability = field(default_factory=ModelCapability)
    availability: ModelAvailability = ModelAvailability.UNKNOWN
    priority: int = 50
    fallback_eligible: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "alias": self.alias,
            "deployment_id": self.deployment_id,
            "provider": self.provider,
            "context_window": self.context_window,
            "max_output_tokens": self.max_output_tokens,
            "capabilities": self.capabilities.to_dict(),
            "availability": self.availability.value,
            "priority": self.priority,
            "fallback_eligible": self.fallback_eligible,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModelEntry":
        cap_data = data.get("capabilities", {})
        capabilities = ModelCapability(
            supports_tools=cap_data.get("supports_tools", False),
            supports_structured_output=cap_data.get("supports_structured_output", False),
            supports_vision=cap_data.get("supports_vision", False),
            supports_streaming=cap_data.get("supports_streaming", False),
        )
        return cls(
            model_id=data["model_id"],
            alias=data["alias"],
            deployment_id=data["deployment_id"],
            provider=data.get("provider", "nim"),
            context_window=data.get("context_window", 8192),
            max_output_tokens=data.get("max_output_tokens", 4096),
            capabilities=capabilities,
            availability=ModelAvailability(data.get("availability", "UNKNOWN")),
            priority=data.get("priority", 50),
            fallback_eligible=data.get("fallback_eligible", True),
            metadata=data.get("metadata", {}),
        )

    def satisfies(self, required_capabilities: list[str]) -> bool:
        """Return True if this model has all required capabilities."""
        return len(self.capabilities.missing(required_capabilities)) == 0

    def fits_context(self, estimated_tokens: int, reserve_output: int = 0) -> bool:
        """Return True if estimated input + reserved output fits in context window."""
        available = self.context_window - reserve_output
        return estimated_tokens <= available


class ModelRegistry:
    """Centralized model registry and capability catalog.

    Loads model metadata from configuration and persists to SQLite.
    Provides lookup by alias, deployment ID, and capability filtering.
    """

    def __init__(self, db=None) -> None:
        self.db = db
        self._models: dict[str, ModelEntry] = {}      # keyed by model_id
        self._by_alias: dict[str, ModelEntry] = {}      # keyed by alias
        self._by_deployment: dict[str, ModelEntry] = {} # keyed by deployment_id

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------

    def register(self, entry: ModelEntry, persist: bool = True) -> None:
        """Register a model in the registry.

        Raises ValueError if alias or model_id already exists.
        """
        if entry.model_id in self._models:
            raise ValueError(f"Model already registered: {entry.model_id}")
        if entry.alias in self._by_alias:
            raise ValueError(f"Alias already registered: {entry.alias}")

        self._models[entry.model_id] = entry
        self._by_alias[entry.alias] = entry
        self._by_deployment[entry.deployment_id] = entry

        if persist and self.db is not None:
            self._persist(entry)

    def _persist(self, entry: ModelEntry) -> None:
        """Persist a model entry to SQLite."""
        import json as _json

        self.db.execute(
            """INSERT OR REPLACE INTO model_registry
               (model_id, alias, deployment_id, provider, context_window,
                max_output_tokens, supports_tools, supports_structured_output,
                supports_vision, supports_streaming, availability, priority,
                fallback_eligible, metadata, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))""",
            (
                entry.model_id,
                entry.alias,
                entry.deployment_id,
                entry.provider,
                entry.context_window,
                entry.max_output_tokens,
                int(entry.capabilities.supports_tools),
                int(entry.capabilities.supports_structured_output),
                int(entry.capabilities.supports_vision),
                int(entry.capabilities.supports_streaming),
                entry.availability.value,
                entry.priority,
                int(entry.fallback_eligible),
                _json.dumps(entry.metadata),
            ),
        )
        self.db.commit()

    def load_from_db(self) -> None:
        """Load all models from SQLite into memory."""
        if self.db is None:
            return
        rows = self.db.fetchall("SELECT * FROM model_registry")
        for row in rows:
            entry = ModelEntry(
                model_id=row["model_id"],
                alias=row["alias"],
                deployment_id=row["deployment_id"],
                provider=row["provider"],
                context_window=row["context_window"],
                max_output_tokens=row["max_output_tokens"],
                capabilities=ModelCapability(
                    supports_tools=bool(row["supports_tools"]),
                    supports_structured_output=bool(row["supports_structured_output"]),
                    supports_vision=bool(row["supports_vision"]),
                    supports_streaming=bool(row["supports_streaming"]),
                ),
                availability=ModelAvailability(row["availability"]),
                priority=row["priority"],
                fallback_eligible=bool(row["fallback_eligible"]),
                metadata=__import__("json").loads(row["metadata"] or "{}"),
            )
            self._models[entry.model_id] = entry
            self._by_alias[entry.alias] = entry
            self._by_deployment[entry.deployment_id] = entry

    # ------------------------------------------------------------------
    # Lookup
    # ------------------------------------------------------------------

    def get(self, model_id: str) -> ModelEntry | None:
        """Get a model entry by model_id."""
        return self._models.get(model_id)

    def get_by_alias(self, alias: str) -> ModelEntry | None:
        """Get a model entry by alias."""
        return self._by_alias.get(alias)

    def get_model(self, model_alias: str) -> ModelEntry | None:
        """Get a model entry by alias (alias for get_by_alias)."""
        return self.get_by_alias(model_alias)

    def get_by_deployment(self, deployment_id: str) -> ModelEntry | None:
        """Get a model entry by deployment ID."""
        return self._by_deployment.get(deployment_id)

    def list_all(self) -> list[ModelEntry]:
        """Return all registered models."""
        return list(self._models.values())

    def list_available(self) -> list[ModelEntry]:
        """Return models with AVAILABLE or DEGRADED availability."""
        return [
            m for m in self._models.values()
            if m.availability in (ModelAvailability.AVAILABLE, ModelAvailability.DEGRADED)
        ]

    def list_by_capability(self, capability: str) -> list[ModelEntry]:
        """Return models that have a specific capability."""
        return [m for m in self._models.values() if m.capabilities.has(capability)]

    # ------------------------------------------------------------------
    # Availability management
    # ------------------------------------------------------------------

    def set_availability(self, alias: str, availability: ModelAvailability) -> bool:
        """Set the availability state for a model alias."""
        entry = self._by_alias.get(alias)
        if entry is None:
            return False
        entry.availability = availability
        if self.db is not None:
            self.db.execute(
                """UPDATE model_registry SET availability=?, updated_at=datetime('now')
                   WHERE alias=?""",
                (availability.value, alias),
            )
            self.db.commit()
        return True

    def set_degraded(self, alias: str, reason: str | None = None) -> bool:
        """Mark a model as degraded."""
        entry = self._by_alias.get(alias)
        if entry is None:
            return False
        entry.availability = ModelAvailability.DEGRADED
        if reason:
            entry.metadata["degraded_reason"] = reason
        if self.db is not None:
            self.db.execute(
                """UPDATE model_registry SET availability='DEGRADED', updated_at=datetime('now')
                   WHERE alias=?""",
                (alias,),
            )
            self.db.commit()
        return True

    def set_unavailable(self, alias: str) -> bool:
        """Mark a model as unavailable."""
        return self.set_availability(alias, ModelAvailability.UNAVAILABLE)

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    def get_stats(self) -> dict[str, Any]:
        """Return registry statistics."""
        total = len(self._models)
        by_availability: dict[str, int] = {}
        for m in self._models.values():
            key = m.availability.value
            by_availability[key] = by_availability.get(key, 0) + 1
        return {
            "total_models": total,
            "by_availability": by_availability,
            "aliases": list(self._by_alias.keys()),
        }
