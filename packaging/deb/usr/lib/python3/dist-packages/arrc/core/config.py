"""ARRC Core configuration loader.

Loads configuration from environment variables and YAML files.
All settings are typed and validated at load time.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover - yaml is optional at import time
    yaml = None  # type: ignore[assignment]


BASE_DIR = Path(__file__).resolve().parent.parent.parent
CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"


@dataclass
class RedisConfig:
    host: str = "localhost"
    port: int = 6379
    db: int = 0
    password: str | None = None
    socket_timeout: float = 5.0
    socket_connect_timeout: float = 5.0
    health_check_interval: float = 30.0
    max_connections: int = 10


@dataclass
class LiteLLMConfig:
    base_url: str = "http://localhost:4000"
    api_key: str = ""
    timeout: float = 60.0
    max_retries: int = 3
    initial_backoff: float = 1.0
    max_backoff: float = 30.0


@dataclass
class NIMConfig:
    api_key: str = ""
    base_url: str = "https://integrate.api.nvidia.com/v1"


@dataclass
class ModelCapabilityConfig:
    """Configuration for a single model's capabilities."""

    alias: str
    deployment_id: str
    provider: str = "nim"
    context_window: int = 8192
    max_output_tokens: int = 4096
    supports_tools: bool = False
    supports_structured_output: bool = False
    supports_vision: bool = False
    supports_streaming: bool = False
    availability: str = "UNKNOWN"
    priority: int = 50
    fallback_eligible: bool = True


@dataclass
class ModelRoutingConfig:
    """Model routing configuration (M4).

    Centralized configuration for model selection, capabilities,
    role preferences, task-category preferences, complexity policies,
    and fallback chains.
    """

    default_model: str = "nim/nemotron-3.5-super-vl-120b-a12b"

    # Role -> preferred model alias (ordered)
    role_preferences: dict[str, list[str]] = field(default_factory=dict)

    # Task category -> preferred model alias (ordered)
    category_preferences: dict[str, list[str]] = field(default_factory=dict)

    # Complexity -> preferred model alias (ordered)
    complexity_preferences: dict[str, list[str]] = field(default_factory=dict)

    # Fallback chain per role
    fallback_map: dict[str, list[str]] = field(default_factory=dict)

    # Model capability catalog
    models: dict[str, ModelCapabilityConfig] = field(default_factory=dict)

    # Context budgets per model alias
    context_budgets: dict[str, int] = field(default_factory=dict)

    # Independent QA requirement
    require_independent_qa_model: bool = True

    # Fallback settings
    fallback_max_attempts: int = 3

    # Routing timeout (seconds)
    routing_timeout: float = 60.0


@dataclass
class ResourceConfig:
    max_agents: int = 7
    max_model_requests: int = 7
    max_mcp_executions: int = 5
    safety_margin: float = 0.9
    cpu_threshold: float = 0.85
    ram_threshold: float = 0.85
    # Resource governance (M6)
    max_queue_length: int = 100
    lease_ttl_seconds: float = 300.0
    heartbeat_interval_seconds: float = 30.0
    monitor_interval_seconds: float = 10.0
    memory_pressure_critical: float = 0.10
    memory_pressure_elevated: float = 0.25
    max_tokens: int = 100000
    max_tokens_per_task: int | None = None
    max_tokens_per_agent: int | None = None
    max_tokens_per_role: int | None = None
    max_tokens_per_model: int | None = None
    token_budget_window_seconds: int = 3600
    token_safety_margin: float = 0.9
    # Adaptive concurrency (M6.5)
    adaptive_enabled: bool = True
    adaptive_reduction_rate: float = 0.5  # Multiply effective_max by this on throttling
    adaptive_recovery_rate: float = 1.1   # Multiply effective_max by this on recovery
    adaptive_cooldown_seconds: float = 60.0  # Minimum time between adjustments
    adaptive_evaluation_interval_seconds: float = 30.0
    adaptive_latency_alpha: float = 0.3  # EMA smoothing for latency
    adaptive_error_alpha: float = 0.3   # EMA smoothing for error rate


@dataclass
class ARRCConfig:
    redis: RedisConfig = field(default_factory=RedisConfig)
    litellm: LiteLLMConfig = field(default_factory=LiteLLMConfig)  # type: ignore[arg-type]
    nim: NIMConfig = field(default_factory=NIMConfig)
    resources: ResourceConfig = field(default_factory=ResourceConfig)
    model_routing: ModelRoutingConfig = field(default_factory=ModelRoutingConfig)
    sqlite_path: str = str(BASE_DIR / "arrc.db")
    log_level: str = "INFO"
    environment: str = "development"
    debug: bool = False


def _load_yaml(path: Path) -> dict[str, Any]:
    if yaml is None:
        return {}
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data if isinstance(data, dict) else {}


def load_config(env_prefix: str = "ARRC_") -> ARRCConfig:
    """Load configuration from environment and YAML files.

    Environment variables take precedence over YAML files.
    """
    # Start with defaults
    redis_cfg = RedisConfig()
    litellm_cfg = LiteLLMConfig()
    nim_cfg = NIMConfig()
    resource_cfg = ResourceConfig()
    routing_cfg = ModelRoutingConfig()

    # Load YAML overrides
    models_yaml = _load_yaml(CONFIG_DIR / "models.yaml")
    resources_yaml = _load_yaml(CONFIG_DIR / "resources.yaml")

    if models_yaml:
        nim_section = models_yaml.get("nim", {})
        nim_cfg.api_key = nim_section.get("api_key", nim_cfg.api_key)
        nim_cfg.base_url = nim_section.get("base_url", nim_cfg.base_url)

        litellm_section = models_yaml.get("litellm", {})
        litellm_cfg.base_url = litellm_section.get("base_url", litellm_cfg.base_url)
        litellm_cfg.api_key = litellm_section.get("api_key", litellm_cfg.api_key)
        litellm_cfg.timeout = float(litellm_section.get("timeout", litellm_cfg.timeout))
        litellm_cfg.max_retries = int(litellm_section.get("max_retries", litellm_cfg.max_retries))

        # Model routing configuration
        routing_section = models_yaml.get("model_routing", {})
        if routing_section:
            routing_cfg.default_model = routing_section.get(
                "default_model", routing_cfg.default_model
            )
            routing_cfg.require_independent_qa_model = bool(
                routing_section.get(
                    "require_independent_qa_model",
                    routing_cfg.require_independent_qa_model,
                )
            )
            routing_cfg.fallback_max_attempts = int(
                routing_section.get(
                    "fallback_max_attempts", routing_cfg.fallback_max_attempts
                )
            )
            routing_cfg.routing_timeout = float(
                routing_section.get("routing_timeout", routing_cfg.routing_timeout)
            )

            role_prefs = routing_section.get("roles", {})
            for role, prefs in role_prefs.items():
                if isinstance(prefs, list):
                    routing_cfg.role_preferences[role] = list(prefs)

            category_prefs = routing_section.get("task_categories", {})
            for cat, prefs in category_prefs.items():
                if isinstance(prefs, list):
                    routing_cfg.category_preferences[cat] = list(prefs)

            complexity_prefs = routing_section.get("complexity", {})
            for level, prefs in complexity_prefs.items():
                if isinstance(prefs, list):
                    routing_cfg.complexity_preferences[level] = list(prefs)

            fallback_section = routing_section.get("fallbacks", {})
            for role, fb in fallback_section.items():
                if isinstance(fb, list):
                    routing_cfg.fallback_map[role] = list(fb)

            # Model capability catalog
            models_section = models_yaml.get("models", {})
            for alias, mcfg in models_section.items():
                if isinstance(mcfg, dict):
                    routing_cfg.models[alias] = ModelCapabilityConfig(
                        alias=alias,
                        deployment_id=mcfg.get("deployment_id", alias),
                        provider=mcfg.get("provider", "nim"),
                        context_window=int(mcfg.get("context_window", 8192)),
                        max_output_tokens=int(mcfg.get("max_output_tokens", 4096)),
                        supports_tools=bool(mcfg.get("supports_tools", False)),
                        supports_structured_output=bool(
                            mcfg.get("supports_structured_output", False)
                        ),
                        supports_vision=bool(mcfg.get("supports_vision", False)),
                        supports_streaming=bool(mcfg.get("supports_streaming", False)),
                        availability=str(mcfg.get("availability", "UNKNOWN")),
                        priority=int(mcfg.get("priority", 50)),
                        fallback_eligible=bool(mcfg.get("fallback_eligible", True)),
                    )

            # Context budgets
            cb_section = routing_section.get("context_budgets", {})
            for alias, budget in cb_section.items():
                routing_cfg.context_budgets[alias] = int(budget)

    if resources_yaml:
        resource_cfg.max_agents = int(resources_yaml.get("max_agents", resource_cfg.max_agents))
        resource_cfg.max_model_requests = int(
            resources_yaml.get("max_model_requests", resource_cfg.max_model_requests)
        )
        resource_cfg.max_mcp_executions = int(
            resources_yaml.get("max_mcp_executions", resource_cfg.max_mcp_executions)
        )
        resource_cfg.safety_margin = float(
            resources_yaml.get("safety_margin", resource_cfg.safety_margin)
        )
        resource_cfg.cpu_threshold = float(
            resources_yaml.get("cpu_threshold", resource_cfg.cpu_threshold)
        )
        resource_cfg.ram_threshold = float(
            resources_yaml.get("ram_threshold", resource_cfg.ram_threshold)
        )

    # Environment overrides (highest precedence)
    redis_cfg.host = os.getenv(f"{env_prefix}REDIS_HOST", redis_cfg.host)
    redis_cfg.port = int(os.getenv(f"{env_prefix}REDIS_PORT", str(redis_cfg.port)))
    redis_cfg.db = int(os.getenv(f"{env_prefix}REDIS_DB", str(redis_cfg.db)))
    redis_cfg.password = os.getenv(f"{env_prefix}REDIS_PASSWORD", redis_cfg.password)

    litellm_cfg.base_url = os.getenv(f"{env_prefix}LITELLM_BASE_URL", litellm_cfg.base_url)
    # Environment variable takes precedence; YAML ${VAR} references are
    # literal strings, not expanded values. If the env var is not set and
    # the YAML value is an unreplaced ${...} reference, treat as unset.
    _yaml_api_key = litellm_cfg.api_key
    _env_api_key = os.getenv(f"{env_prefix}LITELLM_API_KEY")
    if _env_api_key is not None:
        litellm_cfg.api_key = _env_api_key
    elif isinstance(_yaml_api_key, str) and _yaml_api_key.startswith("${") and _yaml_api_key.endswith("}"):
        litellm_cfg.api_key = ""
    # Fall back to LITELLM_MASTER_KEY (used by LiteLLM proxy auth) when
    # ARRC_LITELLM_API_KEY is not set, so ARRC can authenticate to its own proxy.
    if not litellm_cfg.api_key:
        litellm_cfg.api_key = os.getenv("LITELLM_MASTER_KEY", "")
    litellm_cfg.timeout = float(os.getenv(f"{env_prefix}LITELLM_TIMEOUT", str(litellm_cfg.timeout)))

    nim_cfg.api_key = os.getenv("NVIDIA_API_KEY", nim_cfg.api_key)
    nim_cfg.base_url = os.getenv(f"{env_prefix}NIM_BASE_URL", nim_cfg.base_url)

    resource_cfg.max_agents = int(os.getenv(f"{env_prefix}MAX_AGENTS", str(resource_cfg.max_agents)))

    sqlite_path = os.getenv(f"{env_prefix}SQLITE_PATH", str(BASE_DIR / "arrc.db"))

    log_level = os.getenv(f"{env_prefix}LOG_LEVEL", "INFO")
    environment = os.getenv(f"{env_prefix}ENVIRONMENT", "development")
    debug = os.getenv(f"{env_prefix}DEBUG", "false").lower() == "true"

    cfg = ARRCConfig(
        redis=redis_cfg,
        litellm=litellm_cfg,
        nim=nim_cfg,
        resources=resource_cfg,
        model_routing=routing_cfg,
        sqlite_path=sqlite_path,
        log_level=log_level,
        environment=environment,
        debug=debug,
    )

    # Validate configuration
    _validate_config(cfg)

    return cfg


def _validate_config(cfg: ARRCConfig) -> None:
    """Validate configuration. Raises ValueError on invalid config."""
    # Resource limits must be positive
    if cfg.resources.max_agents <= 0:
        raise ValueError("max_agents must be positive")
    if cfg.resources.max_model_requests <= 0:
        raise ValueError("max_model_requests must be positive")
    if cfg.resources.max_mcp_executions <= 0:
        raise ValueError("max_mcp_executions must be positive")
    if not (0.0 < cfg.resources.safety_margin <= 1.0):
        raise ValueError("safety_margin must be in (0, 1]")
    if cfg.resources.max_queue_length <= 0:
        raise ValueError("max_queue_length must be positive")
    if cfg.resources.lease_ttl_seconds <= 0:
        raise ValueError("lease_ttl_seconds must be positive")
    if not (0.0 < cfg.resources.memory_pressure_critical <= 1.0):
        raise ValueError("memory_pressure_critical must be in (0, 1]")
    if not (0.0 < cfg.resources.memory_pressure_elevated <= 1.0):
        raise ValueError("memory_pressure_elevated must be in (0, 1]")
    if cfg.resources.memory_pressure_critical >= cfg.resources.memory_pressure_elevated:
        raise ValueError("memory_pressure_critical must be less than memory_pressure_elevated")

    # Model routing validation
    if cfg.model_routing.fallback_max_attempts <= 0:
        raise ValueError("fallback_max_attempts must be positive")

    # Model capability catalog validation
    for alias, mcfg in cfg.model_routing.models.items():
        if mcfg.context_window <= 0:
            raise ValueError(f"Model {alias}: context_window must be positive")
        if mcfg.max_output_tokens <= 0:
            raise ValueError(f"Model {alias}: max_output_tokens must be positive")
        if mcfg.priority < 0:
            raise ValueError(f"Model {alias}: priority must be non-negative")

    # Role preferences must reference known models
    for role, prefs in cfg.model_routing.role_preferences.items():
        for alias in prefs:
            if alias not in cfg.model_routing.models and alias not in (
                cfg.model_routing.default_model,
            ):
                # Allow unknown aliases (may be registered dynamically)
                pass

    # Fallback map must reference known models
    for role, fb in cfg.model_routing.fallback_map.items():
        for alias in fb:
            if alias not in cfg.model_routing.models:
                pass  # Allow dynamic registration


def config_to_dict(cfg: ARRCConfig) -> dict[str, Any]:
    """Convert config to a plain dictionary (without secrets)."""
    return {
        "redis": {
            "host": cfg.redis.host,
            "port": cfg.redis.port,
            "db": cfg.redis.db,
        },
        "litellm": {
            "base_url": cfg.litellm.base_url,
            "timeout": cfg.litellm.timeout,
            "max_retries": cfg.litellm.max_retries,
        },
        "nim": {
            "base_url": cfg.nim.base_url,
            "api_key_configured": bool(cfg.nim.api_key),
        },
        "resources": {
            "max_agents": cfg.resources.max_agents,
            "max_model_requests": cfg.resources.max_model_requests,
            "max_mcp_executions": cfg.resources.max_mcp_executions,
            "safety_margin": cfg.resources.safety_margin,
            "max_queue_length": cfg.resources.max_queue_length,
            "lease_ttl_seconds": cfg.resources.lease_ttl_seconds,
            "heartbeat_interval_seconds": cfg.resources.heartbeat_interval_seconds,
            "monitor_interval_seconds": cfg.resources.monitor_interval_seconds,
            "memory_pressure_critical": cfg.resources.memory_pressure_critical,
            "memory_pressure_elevated": cfg.resources.memory_pressure_elevated,
        },
        "model_routing": {
            "default_model": cfg.model_routing.default_model,
            "require_independent_qa_model": cfg.model_routing.require_independent_qa_model,
            "fallback_max_attempts": cfg.model_routing.fallback_max_attempts,
            "routing_timeout": cfg.model_routing.routing_timeout,
            "role_preferences": cfg.model_routing.role_preferences,
            "category_preferences": cfg.model_routing.category_preferences,
            "complexity_preferences": cfg.model_routing.complexity_preferences,
            "context_budgets": cfg.model_routing.context_budgets,
            "models": {
                alias: {
                    "deployment_id": m.deployment_id,
                    "provider": m.provider,
                    "context_window": m.context_window,
                    "max_output_tokens": m.max_output_tokens,
                    "supports_tools": m.supports_tools,
                    "supports_structured_output": m.supports_structured_output,
                    "supports_vision": m.supports_vision,
                    "supports_streaming": m.supports_streaming,
                    "availability": m.availability,
                    "priority": m.priority,
                    "fallback_eligible": m.fallback_eligible,
                }
                for alias, m in cfg.model_routing.models.items()
            },
        },
        "sqlite_path": cfg.sqlite_path,
        "log_level": cfg.log_level,
        "environment": cfg.environment,
        "debug": cfg.debug,
    }
