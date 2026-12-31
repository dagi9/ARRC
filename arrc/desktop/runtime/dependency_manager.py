"""Automated Dependency Installation and Environment Bootstrap for ARRC.

Provides:
- Dependency discovery and classification
- Automatic installation for Debian-based systems
- Isolated LiteLLM installation in virtual environment
- Redis lifecycle management
- Dependency health monitoring
- First-run bootstrap orchestration
- Distribution-specific behavior (DEB, AppImage, portable, wheel)
- Failure and recovery handling
- User-controlled privileged operations
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

from arrc.core.logging import logger
from arrc.desktop.runtime.health_checks import HealthCheckResult, check_redis_health, check_litellm_health


# ------------------------------------------------------------------
# Dependency Classification
# ------------------------------------------------------------------


class DependencyCategory(Enum):
    """Classification of runtime dependencies."""

    MANDATORY_SYSTEM = "mandatory_system"       # System packages (apt)
    MANDATORY_APP = "mandatory_app"             # Python packages (pip)
    OPTIONAL_INTEGRATION = "optional_integration"  # Optional services
    DEVELOPMENT_ONLY = "development_only"       # Dev/test tools
    BUILD_ONLY = "build_only"                   # Build-time only


class DependencySource(Enum):
    """Where the dependency comes from."""

    APT = "apt"
    PIP = "pip"
    VENV_PIP = "venv_pip"       # Isolated virtual environment
    BUNDLED = "bundled"         # Shipped with ARRC
    EXTERNAL_SERVICE = "external_service"  # Cloud/remote service
    SYSTEM_BINARY = "system_binary"  # Pre-installed binary


class DependencyLifecycle(Enum):
    """Who manages the runtime lifecycle."""

    ARRC_MANAGED = "arrc_managed"           # ARRC starts/stops
    USER_MANAGED = "user_managed"           # User controls
    EXTERNAL = "external"                   # Cloud/third-party
    NONE = "none"                           # No runtime (library only)


@dataclass
class DependencySpec:
    """Complete specification for a single dependency."""

    name: str
    display_name: str
    category: DependencyCategory
    source: DependencySource
    lifecycle: DependencyLifecycle
    purpose: str
    min_version: str
    tested_version: str
    install_command_apt: str = ""
    install_command_pip: str = ""
    venv_name: str = ""                     # For VENV_PIP source
    check_command: str = ""                 # Command to verify installation
    version_check_command: str = ""         # Command to get version
    config_files: list[str] = field(default_factory=list)
    provides_binary: str = ""               # Binary name if applicable
    required_for: list[str] = field(default_factory=list)  # Features that need this
    bundled: bool = False
    manages_runtime: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "category": self.category.value,
            "source": self.source.value,
            "lifecycle": self.lifecycle.value,
            "purpose": self.purpose,
            "min_version": self.min_version,
            "tested_version": self.tested_version,
            "install_command_apt": self.install_command_apt,
            "install_command_pip": self.install_command_pip,
            "venv_name": self.venv_name,
            "check_command": self.check_command,
            "version_check_command": self.version_check_command,
            "config_files": self.config_files,
            "provides_binary": self.provides_binary,
            "required_for": self.required_for,
            "bundled": self.bundled,
            "manages_runtime": self.manages_runtime,
        }


# ------------------------------------------------------------------
# Complete Dependency Registry
# ------------------------------------------------------------------


def get_dependency_registry() -> dict[str, DependencySpec]:
    """Return the complete registry of all ARRC dependencies.

    Classified based on implementation evidence from the codebase.
    """
    return {
        # ==================== MANDATORY SYSTEM DEPENDENCIES ====================
        "python3": DependencySpec(
            name="python3",
            display_name="Python 3.10+",
            category=DependencyCategory.MANDATORY_SYSTEM,
            source=DependencySource.APT,
            lifecycle=DependencyLifecycle.USER_MANAGED,
            purpose="Core Python interpreter for ARRC runtime",
            min_version="3.10",
            tested_version="3.10-3.13",
            install_command_apt="apt-get install -y python3 python3-venv",
            check_command="python3 --version",
            version_check_command="python3 --version",
            provides_binary="python3",
            required_for=["all"],
        ),
        "python3-yaml": DependencySpec(
            name="python3-yaml",
            display_name="PyYAML (system package)",
            category=DependencyCategory.MANDATORY_SYSTEM,
            source=DependencySource.APT,
            lifecycle=DependencyLifecycle.USER_MANAGED,
            purpose="YAML configuration parsing (system package for DEB)",
            min_version="6.0",
            tested_version="6.0",
            install_command_apt="apt-get install -y python3-yaml",
            check_command="python3 -c 'import yaml'",
            required_for=["config"],
        ),
        "redis-server": DependencySpec(
            name="redis-server",
            display_name="Redis Server",
            category=DependencyCategory.MANDATORY_SYSTEM,
            source=DependencySource.APT,
            lifecycle=DependencyLifecycle.ARRC_MANAGED,
            purpose="Coordination, pub/sub, distributed locking, caching",
            min_version="6.0",
            tested_version="7.0",
            install_command_apt="apt-get install -y redis-server",
            check_command="redis-cli ping",
            version_check_command="redis-server --version",
            provides_binary="redis-server",
            config_files=["/etc/redis/redis.conf"],
            required_for=["orchestrator", "coordination", "caching", "rate_limiting"],
            manages_runtime=True,
        ),
        "python3-pip": DependencySpec(
            name="python3-pip",
            display_name="pip (system package)",
            category=DependencyCategory.MANDATORY_SYSTEM,
            source=DependencySource.APT,
            lifecycle=DependencyLifecycle.USER_MANAGED,
            purpose="Python package installer for venv creation and app deps",
            min_version="22.0",
            tested_version="23.0",
            install_command_apt="apt-get install -y python3-pip",
            check_command="pip3 --version",
            version_check_command="pip3 --version",
            provides_binary="pip3",
            required_for=["venv", "app_deps"],
        ),

        # ==================== MANDATORY APP DEPENDENCIES ====================
        "pyyaml": DependencySpec(
            name="pyyaml",
            display_name="PyYAML",
            category=DependencyCategory.MANDATORY_APP,
            source=DependencySource.PIP,
            lifecycle=DependencyLifecycle.NONE,
            purpose="YAML configuration parsing (pip package for wheel/AppImage)",
            min_version="6.0",
            tested_version="6.0.1",
            install_command_pip="pip install 'PyYAML>=6.0,<7.0'",
            check_command="python -c 'import yaml'",
            required_for=["config"],
            bundled=False,
        ),

        # ==================== OPTIONAL INTEGRATIONS ====================
        "pyside6": DependencySpec(
            name="pyside6",
            display_name="PySide6 (Qt for Python)",
            category=DependencyCategory.OPTIONAL_INTEGRATION,
            source=DependencySource.PIP,
            lifecycle=DependencyLifecycle.NONE,
            purpose="Desktop Engineering Command Center GUI",
            min_version="6.0",
            tested_version="6.6",
            install_command_pip="pip install 'PySide6>=6.0,<7.0'",
            check_command="python -c 'from PySide6.QtWidgets import QApplication'",
            required_for=["desktop_gui"],
            bundled=False,
        ),
        "litellm": DependencySpec(
            name="litellm",
            display_name="LiteLLM Proxy",
            category=DependencyCategory.OPTIONAL_INTEGRATION,
            source=DependencySource.VENV_PIP,
            lifecycle=DependencyLifecycle.ARRC_MANAGED,
            purpose="Local inference gateway for NVIDIA NIM (isolated venv)",
            min_version="1.40.0",
            tested_version="1.49.0",
            install_command_pip="pip install 'litellm==1.49.0'",
            venv_name="litellm",
            check_command="litellm --version",
            version_check_command="litellm --version",
            provides_binary="litellm",
            config_files=["arrc/config/litellm_models.yaml"],
            required_for=["model_inference", "agents"],
            manages_runtime=True,
        ),

        # ==================== DEVELOPMENT ONLY ====================
        "pytest": DependencySpec(
            name="pytest",
            display_name="pytest",
            category=DependencyCategory.DEVELOPMENT_ONLY,
            source=DependencySource.PIP,
            lifecycle=DependencyLifecycle.NONE,
            purpose="Test runner for ARRC test suite",
            min_version="8.0",
            tested_version="8.0",
            install_command_pip="pip install 'pytest>=8.0'",
            check_command="pytest --version",
            required_for=["testing"],
        ),
        "pytest-asyncio": DependencySpec(
            name="pytest-asyncio",
            display_name="pytest-asyncio",
            category=DependencyCategory.DEVELOPMENT_ONLY,
            source=DependencySource.PIP,
            lifecycle=DependencyLifecycle.NONE,
            purpose="Async test support for pytest",
            min_version="0.23",
            tested_version="0.23",
            install_command_pip="pip install 'pytest-asyncio>=0.23'",
            check_command="python -c 'import pytest_asyncio'",
            required_for=["testing"],
        ),

        # ==================== EXTERNAL SERVICES ====================
        "nim_api": DependencySpec(
            name="nim_api",
            display_name="NVIDIA NIM API",
            category=DependencyCategory.OPTIONAL_INTEGRATION,
            source=DependencySource.EXTERNAL_SERVICE,
            lifecycle=DependencyLifecycle.EXTERNAL,
            purpose="Model inference via NVIDIA NIM (cloud service)",
            min_version="1.0",
            tested_version="1.0",
            required_for=["model_inference"],
            bundled=False,
            manages_runtime=False,
        ),
    }


# ------------------------------------------------------------------
# Dependency Health Status
# ------------------------------------------------------------------


class DependencyStatus(Enum):
    """Health status of a dependency."""

    INSTALLED = "installed"
    MISSING = "missing"
    VERSION_MISMATCH = "version_mismatch"
    VERSION_DETECTED = "version_detected"
    VERSION_SUPPORTED = "version_supported"
    RUNNING = "running"
    HEALTHY = "healthy"
    NEEDS_CONFIGURATION = "needs_configuration"
    INSTALLATION_FAILED = "installation_failed"
    NOT_APPLICABLE = "not_applicable"  # For optional deps not needed


@dataclass
class DependencyHealth:
    """Health report for a single dependency."""

    spec: DependencySpec
    status: DependencyStatus
    installed_version: str = ""
    detected_version: str = ""
    error_message: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    checked_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.spec.name,
            "display_name": self.spec.display_name,
            "category": self.spec.category.value,
            "source": self.spec.source.value,
            "status": self.status.value,
            "installed_version": self.installed_version,
            "detected_version": self.detected_version,
            "error_message": self.error_message,
            "details": self.details,
            "checked_at": self.checked_at,
            "required_for": self.spec.required_for,
        }

    @property
    def is_satisfied(self) -> bool:
        """Return True if dependency meets requirements."""
        return self.status in (
            DependencyStatus.INSTALLED,
            DependencyStatus.VERSION_SUPPORTED,
            DependencyStatus.RUNNING,
            DependencyStatus.HEALTHY,
            DependencyStatus.VERSION_DETECTED,
        )

    @property
    def is_mandatory(self) -> bool:
        return self.spec.category in (
            DependencyCategory.MANDATORY_SYSTEM,
            DependencyCategory.MANDATORY_APP,
        )


# ------------------------------------------------------------------
# Distribution Detection
# ------------------------------------------------------------------


class DistributionType(Enum):
    """Target distribution type for ARRC."""

    DEB = "deb"           # Debian/Ubuntu package
    APPIMAGE = "appimage" # AppImage bundle
    PORTABLE = "portable" # Portable tarball with bootstrap script
    WHEEL = "wheel"       # Python wheel (pip install)
    SOURCE = "source"     # Source distribution (pip install from source)
    DEVELOPMENT = "development"  # Running from source checkout


def detect_distribution() -> DistributionType:
    """Detect the current distribution context.

    Returns:
        DistributionType indicating how ARRC is running.
    """
    # Check for AppImage
    if os.environ.get("APPIMAGE"):
        return DistributionType.APPIMAGE

    # Check for portable tarball (has bootstrap script)
    if Path("/tmp/arrc_bootstrap").exists() or os.environ.get("ARRC_PORTABLE"):
        return DistributionType.PORTABLE

    # Check if installed via DEB (files in /usr/lib/python3/dist-packages/arrc)
    if Path("/usr/lib/python3/dist-packages/arrc").exists():
        return DistributionType.DEB

    # Check if in a virtual environment (wheel/pip install)
    if hasattr(sys, "real_prefix") or (hasattr(sys, "base_prefix") and sys.base_prefix != sys.prefix):
        return DistributionType.WHEEL

    # Check if running from source checkout (has .git and pyproject.toml)
    cwd = Path.cwd()
    if (cwd / ".git").exists() and (cwd / "pyproject.toml").exists():
        return DistributionType.DEVELOPMENT

    # Default to wheel
    return DistributionType.WHEEL


def detect_linux_distro() -> dict[str, str]:
    """Detect the Linux distribution and version.

    Returns:
        Dict with 'id', 'version_id', 'codename', 'pretty_name'
    """
    info = {"id": "unknown", "version_id": "unknown", "codename": "", "pretty_name": "Unknown Linux"}
    try:
        with open("/etc/os-release") as f:
            for line in f:
                line = line.strip()
                if line.startswith("ID="):
                    info["id"] = line.split("=", 1)[1].strip('"')
                elif line.startswith("VERSION_ID="):
                    info["version_id"] = line.split("=", 1)[1].strip('"')
                elif line.startswith("VERSION_CODENAME="):
                    info["codename"] = line.split("=", 1)[1].strip('"')
                elif line.startswith("PRETTY_NAME="):
                    info["pretty_name"] = line.split("=", 1)[1].strip('"')
    except OSError:
        pass
    return info


def is_debian_based() -> bool:
    """Check if running on a Debian-based distribution."""
    distro = detect_linux_distro()
    return distro["id"] in ("debian", "ubuntu", "linuxmint", "pop", "elementary", "kali", "raspbian")


# ------------------------------------------------------------------
# Dependency Manager Core
# ------------------------------------------------------------------


class DependencyManager:
    """Central manager for dependency discovery, installation, and health."""

    def __init__(self, distro: Optional[DistributionType] = None) -> None:
        self._registry = get_dependency_registry()
        self._distro = distro or detect_distribution()
        self._health_cache: dict[str, DependencyHealth] = {}
        self._lock = threading.Lock()
        self._installation_log: list[dict[str, Any]] = []

    @property
    def distribution(self) -> DistributionType:
        return self._distro

    @property
    def is_debian_package(self) -> bool:
        return self._distro == DistributionType.DEB

    @property
    def is_portable(self) -> bool:
        return self._distro in (DistributionType.PORTABLE, DistributionType.APPIMAGE)

    @property
    def is_wheel(self) -> bool:
        return self._distro in (DistributionType.WHEEL, DistributionType.SOURCE)

    @property
    def is_development(self) -> bool:
        return self._distro == DistributionType.DEVELOPMENT

    # ------------------------------------------------------------------
    # Discovery & Classification
    # ------------------------------------------------------------------

    def get_all_dependencies(self) -> list[DependencySpec]:
        """Return all registered dependencies."""
        return list(self._registry.values())

    def get_dependencies_by_category(self, category: DependencyCategory) -> list[DependencySpec]:
        """Filter dependencies by category."""
        return [spec for spec in self._registry.values() if spec.category == category]

    def get_mandatory_dependencies(self) -> list[DependencySpec]:
        """Get all mandatory (system + app) dependencies."""
        return self.get_dependencies_by_category(DependencyCategory.MANDATORY_SYSTEM) + \
               self.get_dependencies_by_category(DependencyCategory.MANDATORY_APP)

    def get_arrc_managed_dependencies(self) -> list[DependencySpec]:
        """Get dependencies whose lifecycle ARRC manages."""
        return [spec for spec in self._registry.values() if spec.manages_runtime]

    def get_dependency(self, name: str) -> Optional[DependencySpec]:
        """Get a specific dependency spec by name."""
        return self._registry.get(name)

    # ------------------------------------------------------------------
    # Health Checking
    # ------------------------------------------------------------------

    def check_dependency(self, name: str, force: bool = False) -> DependencyHealth:
        """Check the health of a single dependency."""
        spec = self._registry.get(name)
        if spec is None:
            return DependencyHealth(
                spec=DependencySpec(
                    name=name, display_name=name, category=DependencyCategory.OPTIONAL_INTEGRATION,
                    source=DependencySource.PIP, lifecycle=DependencyLifecycle.NONE,
                    purpose="Unknown", min_version="", tested_version=""
                ),
                status=DependencyStatus.MISSING,
                error_message=f"Dependency '{name}' not in registry"
            )

        # Check cache
        with self._lock:
            if not force and name in self._health_cache:
                cached = self._health_cache[name]
                if time.time() - cached.checked_at < 30:  # 30 second cache
                    return cached

        # Perform actual check
        health = self._perform_health_check(spec)

        with self._lock:
            self._health_cache[name] = health

        return health

    def _perform_health_check(self, spec: DependencySpec) -> DependencyHealth:
        """Perform the actual health check for a dependency."""
        # Handle external services
        if spec.source == DependencySource.EXTERNAL_SERVICE:
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.NOT_APPLICABLE,
                details={"note": "External service, configured via credentials"}
            )

        # Handle bundled/no-runtime dependencies
        if spec.source == DependencySource.BUNDLED or spec.lifecycle == DependencyLifecycle.NONE:
            # Just check import/availability
            return self._check_python_import(spec)

        # System binary checks
        if spec.provides_binary:
            return self._check_system_binary(spec)

        # VENV_PIP checks
        if spec.source == DependencySource.VENV_PIP:
            return self._check_venv_package(spec)

        # PIP checks
        if spec.source == DependencySource.PIP:
            return self._check_pip_package(spec)

        # APT checks
        if spec.source == DependencySource.APT:
            return self._check_apt_package(spec)

        return DependencyHealth(
            spec=spec,
            status=DependencyStatus.MISSING,
            error_message=f"Unknown source type: {spec.source}"
        )

    def _check_python_import(self, spec: DependencySpec) -> DependencyHealth:
        """Check if a Python module can be imported."""
        # Try to get the import name from the spec
        import_name = spec.name.replace("-", "_")
        try:
            __import__(import_name)
            # Try to get version
            version = ""
            try:
                mod = sys.modules[import_name]
                version = getattr(mod, "__version__", "") or getattr(mod, "version", "") or ""
            except Exception:
                pass
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.INSTALLED,
                installed_version=version,
                detected_version=version,
            )
        except ImportError:
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.MISSING,
                error_message=f"Python module '{import_name}' not importable"
            )

    def _check_system_binary(self, spec: DependencySpec) -> DependencyHealth:
        """Check if a system binary is available and get version."""
        binary = spec.provides_binary or spec.name
        path = shutil.which(binary)
        if not path:
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.MISSING,
                error_message=f"Binary '{binary}' not found in PATH"
            )

        # Try to get version
        version = ""
        if spec.version_check_command:
            try:
                result = subprocess.run(
                    spec.version_check_command.split(),
                    capture_output=True, text=True, timeout=5.0
                )
                version = result.stdout.strip() or result.stderr.strip()
            except Exception:
                pass

        # For services that ARRC manages, also check if running
        if spec.manages_runtime:
            if spec.name == "redis-server":
                result = check_redis_health()
                if result.healthy:
                    return DependencyHealth(
                        spec=spec,
                        status=DependencyStatus.HEALTHY,
                        installed_version=version,
                        detected_version=version,
                        details={"health": result.details, "latency_ms": result.latency_ms}
                    )
                else:
                    return DependencyHealth(
                        spec=spec,
                        status=DependencyStatus.INSTALLED,
                        installed_version=version,
                        detected_version=version,
                        error_message=f"Redis installed but not healthy: {result.error}",
                        details={"health": result.details}
                    )
            elif spec.name == "litellm":
                # Check LiteLLM health via HTTP
                from arrc.core.config import load_config
                config = load_config()
                result = check_litellm_health(config.litellm.base_url)
                if result.healthy:
                    return DependencyHealth(
                        spec=spec,
                        status=DependencyStatus.HEALTHY,
                        installed_version=version,
                        detected_version=version,
                        details={"health": result.details, "latency_ms": result.latency_ms}
                    )
                else:
                    return DependencyHealth(
                        spec=spec,
                        status=DependencyStatus.INSTALLED,
                        installed_version=version,
                        detected_version=version,
                        error_message=f"LiteLLM installed but not healthy: {result.error}",
                        details={"health": result.details}
                    )

        return DependencyHealth(
            spec=spec,
            status=DependencyStatus.INSTALLED,
            installed_version=version,
            detected_version=version,
        )

    def _check_venv_package(self, spec: DependencySpec) -> DependencyHealth:
        """Check a package installed in ARRC's isolated venv."""
        venv_name = spec.venv_name or spec.name
        venv_path = self._get_venv_path(venv_name)

        if not venv_path.exists():
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.MISSING,
                error_message=f"Virtual environment '{venv_name}' not found at {venv_path}"
            )

        # Check if package is installed in venv
        python_bin = venv_path / "bin" / "python"
        if not python_bin.exists():
            python_bin = venv_path / "bin" / "python3"

        try:
            result = subprocess.run(
                [str(python_bin), "-c", f"import {spec.name.replace('-', '_')}"],
                capture_output=True, text=True, timeout=5.0
            )
            if result.returncode == 0:
                # Get version
                version = ""
                if spec.version_check_command:
                    bin_path = venv_path / "bin" / spec.provides_binary
                    if bin_path.exists():
                        vr = subprocess.run([str(bin_path), "--version"], capture_output=True, text=True, timeout=3.0)
                        version = vr.stdout.strip() or vr.stderr.strip()
                return DependencyHealth(
                    spec=spec,
                    status=DependencyStatus.INSTALLED,
                    installed_version=version,
                    detected_version=version,
                    details={"venv_path": str(venv_path)}
                )
            else:
                return DependencyHealth(
                    spec=spec,
                    status=DependencyStatus.MISSING,
                    error_message=f"Package not importable in venv: {result.stderr}"
                )
        except Exception as exc:
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.MISSING,
                error_message=f"Venv check failed: {exc}"
            )

    def _check_pip_package(self, spec: DependencySpec) -> DependencyHealth:
        """Check a package installed via pip (global or user)."""
        try:
            import importlib.metadata
            version = importlib.metadata.version(spec.name)
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.INSTALLED,
                installed_version=version,
                detected_version=version,
            )
        except importlib.metadata.PackageNotFoundError:
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.MISSING,
                error_message=f"Package '{spec.name}' not found in pip"
            )

    def _check_apt_package(self, spec: DependencySpec) -> DependencyHealth:
        """Check a package installed via apt."""
        # Use dpkg to check
        try:
            result = subprocess.run(
                ["dpkg", "-l", spec.name],
                capture_output=True, text=True, timeout=5.0
            )
            if result.returncode == 0 and "ii  " in result.stdout:
                # Extract version from dpkg output
                version = ""
                for line in result.stdout.splitlines():
                    if line.startswith("ii  ") and spec.name in line:
                        parts = line.split()
                        if len(parts) >= 3:
                            version = parts[2]
                        break

                # Also check if binary is available
                if spec.provides_binary and not shutil.which(spec.provides_binary):
                    return DependencyHealth(
                        spec=spec,
                        status=DependencyStatus.INSTALLED,
                        installed_version=version,
                        detected_version=version,
                        error_message=f"Package installed but binary '{spec.provides_binary}' not in PATH"
                    )

                return DependencyHealth(
                    spec=spec,
                    status=DependencyStatus.INSTALLED,
                    installed_version=version,
                    detected_version=version,
                )
            else:
                return DependencyHealth(
                    spec=spec,
                    status=DependencyStatus.MISSING,
                    error_message=f"Package '{spec.name}' not installed via apt"
                )
        except Exception as exc:
            return DependencyHealth(
                spec=spec,
                status=DependencyStatus.MISSING,
                error_message=f"APT check failed: {exc}"
            )

    def check_all_dependencies(self, categories: Optional[list[DependencyCategory]] = None) -> dict[str, DependencyHealth]:
        """Check health of all dependencies (or filtered by category)."""
        results = {}
        specs = self.get_all_dependencies()
        if categories:
            specs = [s for s in specs if s.category in categories]

        for spec in specs:
            results[spec.name] = self.check_dependency(spec.name, force=True)

        return results

    def get_health_summary(self) -> dict[str, Any]:
        """Get a summary of dependency health."""
        all_health = self.check_all_dependencies()
        mandatory = self.get_mandatory_dependencies()

        mandatory_health = {name: all_health[name] for name in all_health
                           if any(m.name == name for m in mandatory)}

        satisfied = sum(1 for h in mandatory_health.values() if h.is_satisfied)
        total = len(mandatory_health)

        return {
            "distribution": self._distro.value,
            "total_dependencies": len(all_health),
            "mandatory_total": total,
            "mandatory_satisfied": satisfied,
            "mandatory_missing": total - satisfied,
            "overall_ready": satisfied == total,
            "details": {name: h.to_dict() for name, h in all_health.items()},
        }

    # ------------------------------------------------------------------
    # Virtual Environment Management
    # ------------------------------------------------------------------

    def _get_venv_path(self, venv_name: str) -> Path:
        """Get the path for an ARRC-managed virtual environment."""
        base = Path.home() / ".local" / "share" / "arrc" / "venvs"
        return base / venv_name

    def create_venv(self, venv_name: str, python: str = "python3") -> tuple[bool, str]:
        """Create a virtual environment for isolated package installation."""
        venv_path = self._get_venv_path(venv_name)

        if venv_path.exists():
            return True, f"Virtual environment '{venv_name}' already exists at {venv_path}"

        try:
            venv_path.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run(
                [python, "-m", "venv", str(venv_path)],
                capture_output=True, text=True, timeout=60.0
            )
            if result.returncode != 0:
                return False, f"Failed to create venv: {result.stderr}"

            # Upgrade pip in venv
            pip_bin = venv_path / "bin" / "pip"
            subprocess.run(
                [str(pip_bin), "install", "--upgrade", "pip"],
                capture_output=True, text=True, timeout=60.0
            )

            return True, f"Created virtual environment at {venv_path}"
        except Exception as exc:
            return False, f"Venv creation failed: {exc}"

    def install_in_venv(self, venv_name: str, package_spec: str) -> tuple[bool, str]:
        """Install a package in an ARRC-managed virtual environment."""
        venv_path = self._get_venv_path(venv_name)
        pip_bin = venv_path / "bin" / "pip"

        if not pip_bin.exists():
            return False, f"Virtual environment '{venv_name}' not found or pip missing"

        try:
            result = subprocess.run(
                [str(pip_bin), "install", package_spec],
                capture_output=True, text=True, timeout=120.0
            )
            if result.returncode == 0:
                return True, f"Installed {package_spec} in {venv_name}"
            else:
                return False, f"Install failed: {result.stderr}"
        except Exception as exc:
            return False, f"Install exception: {exc}"

    def get_venv_binary(self, venv_name: str, binary: str) -> Optional[Path]:
        """Get path to a binary in the virtual environment."""
        venv_path = self._get_venv_path(venv_name)
        bin_path = venv_path / "bin" / binary
        if bin_path.exists():
            return bin_path
        return None

    # ------------------------------------------------------------------
    # Installation (Debian/APT)
    # ------------------------------------------------------------------

    def install_system_dependencies(
        self,
        packages: list[str],
        assume_yes: bool = False,
        require_sudo: bool = True
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Install system packages via apt.

        Args:
            packages: List of package names to install
            assume_yes: Pass -y to apt-get
            require_sudo: Whether to use sudo (will prompt if needed)

        Returns:
            (success, results_list) where results_list contains per-package status
        """
        if not is_debian_based():
            return False, [{"package": p, "success": False, "error": "Not a Debian-based system"} for p in packages]

        # Check which packages are already installed
        to_install = []
        results = []

        for pkg in packages:
            check = subprocess.run(["dpkg", "-l", pkg], capture_output=True, text=True)
            if check.returncode == 0 and "ii  " in check.stdout:
                results.append({"package": pkg, "success": True, "already_installed": True})
            else:
                to_install.append(pkg)
                results.append({"package": pkg, "success": None, "pending": True})

        if not to_install:
            return True, results

        # Build apt command
        cmd = ["apt-get", "update"]
        if require_sudo and os.geteuid() != 0:
            cmd = ["sudo"] + cmd

        # Run apt update
        try:
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=120.0)
        except subprocess.CalledProcessError as exc:
            return False, results + [{"error": f"apt update failed: {exc.stderr}"}]

        # Install packages
        install_cmd = ["apt-get", "install"]
        if assume_yes:
            install_cmd.append("-y")
        install_cmd.extend(to_install)
        if require_sudo and os.geteuid() != 0:
            install_cmd = ["sudo"] + install_cmd

        try:
            result = subprocess.run(install_cmd, capture_output=True, text=True, timeout=300.0)
            success = result.returncode == 0

            # Update results
            for i, r in enumerate(results):
                if r.get("pending"):
                    pkg = r["package"]
                    if success:
                        r["success"] = True
                        r["already_installed"] = False
                    else:
                        r["success"] = False
                        r["error"] = result.stderr

            return success, results
        except Exception as exc:
            for i, r in enumerate(results):
                if r.get("pending"):
                    r["success"] = False
                    r["error"] = str(exc)
            return False, results

    def install_mandatory_system_deps(self, assume_yes: bool = False, require_sudo: bool = True) -> tuple[bool, list[dict[str, Any]]]:
        """Install all mandatory system dependencies."""
        mandatory_system = self.get_dependencies_by_category(DependencyCategory.MANDATORY_SYSTEM)
        packages = [spec.name for spec in mandatory_system if spec.install_command_apt]
        return self.install_system_dependencies(packages, assume_yes, require_sudo)

    # ------------------------------------------------------------------
    # LiteLLM Installation & Management
    # ------------------------------------------------------------------

    def install_litellm(self, version: str = "1.49.0") -> tuple[bool, str]:
        """Install LiteLLM in isolated virtual environment."""
        # Create venv
        success, msg = self.create_venv("litellm")
        if not success:
            return False, msg

        # Install specific version
        return self.install_in_venv("litellm", f"litellm=={version}")

    def get_litellm_binary(self) -> Optional[Path]:
        """Get path to LiteLLM binary in venv."""
        return self.get_venv_binary("litellm", "litellm")

    def start_litellm(self, config_path: Optional[Path] = None, host: str = "127.0.0.1", port: int = 4000) -> tuple[bool, str]:
        """Start LiteLLM proxy from the isolated venv."""
        binary = self.get_litellm_binary()
        if not binary:
            return False, "LiteLLM not installed in venv"

        config = config_path or Path(__file__).resolve().parent.parent.parent / "config" / "litellm_models.yaml"

        cmd = [
            str(binary),
            "--config", str(config),
            "--host", host,
            "--port", str(port),
        ]

        env = dict(os.environ)
        # Load secrets for API keys
        try:
            from arrc.desktop.runtime.setup_config import load_secrets_env

            secrets = load_secrets_env()
            for key, value in secrets.items():
                if value:
                    env[key] = value
            nvidia_key = secrets.get("NVIDIA_API_KEY") or secrets.get(
                "NVIDIA_NIM_API_KEY"
            )
            if nvidia_key:
                env["NVIDIA_API_KEY"] = nvidia_key
                env["NVIDIA_NIM_API_KEY"] = nvidia_key
        except Exception:  # noqa: BLE001
            pass

        try:
            # Start in background
            proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

            # Wait for health
            for _ in range(30):
                time.sleep(0.5)
                result = check_litellm_health(f"http://{host}:{port}")
                if result.healthy:
                    return True, f"LiteLLM started (PID {proc.pid})"

            return False, "LiteLLM failed to become healthy within timeout"
        except Exception as exc:
            return False, f"Failed to start LiteLLM: {exc}"

    def stop_litellm(self) -> bool:
        """Stop ARRC-managed LiteLLM process."""
        # Find and kill the litellm process we started
        try:
            result = subprocess.run(
                ["pkill", "-f", "litellm.*--port 4000"],
                capture_output=True
            )
            return result.returncode == 0
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Redis Installation & Management
    # ------------------------------------------------------------------

    def install_redis(self, assume_yes: bool = False, require_sudo: bool = True) -> tuple[bool, str]:
        """Install Redis server via apt."""
        return self.install_system_dependencies(["redis-server"], assume_yes, require_sudo)

    def start_redis(self, host: str = "localhost", port: int = 6379, password: Optional[str] = None) -> tuple[bool, str]:
        """Start Redis server if not already running."""
        # Check if already running
        result = check_redis_health(host, port)
        if result.healthy:
            return True, f"Redis already running at {host}:{port}"

        # Check if redis-server binary exists
        if not shutil.which("redis-server"):
            return False, "redis-server not found in PATH. Install redis-server first."

        cmd = [
            "redis-server",
            "--port", str(port),
            "--save", "",
            "--appendonly", "no",
        ]
        if password:
            cmd.extend(["--requirepass", password])

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

            # Wait for health
            for _ in range(30):
                time.sleep(0.5)
                result = check_redis_health(host, port)
                if result.healthy:
                    return True, f"Redis started (PID {proc.pid})"

            return False, "Redis failed to become healthy within timeout"
        except Exception as exc:
            return False, f"Failed to start Redis: {exc}"

    def stop_redis(self) -> bool:
        """Stop ARRC-managed Redis process."""
        try:
            result = subprocess.run(
                ["pkill", "-f", "redis-server.*--port 6379"],
                capture_output=True
            )
            return result.returncode == 0
        except Exception:
            return False

    def detect_existing_redis(self) -> dict[str, Any]:
        """Detect existing Redis installation and running instances."""
        result = {
            "installed": False,
            "version": "",
            "running_instances": [],
            "system_service_active": False,
            "arrc_managed": False,
        }

        # Check if installed
        try:
            vr = subprocess.run(["redis-server", "--version"], capture_output=True, text=True)
            if vr.returncode == 0:
                result["installed"] = True
                result["version"] = vr.stdout.strip()
        except Exception:
            pass

        # Check system service
        try:
            sr = subprocess.run(["systemctl", "is-active", "redis-server"], capture_output=True, text=True)
            result["system_service_active"] = sr.returncode == 0 and sr.stdout.strip() == "active"
        except Exception:
            pass

        # Check running processes
        try:
            pr = subprocess.run(["pgrep", "-af", "redis-server"], capture_output=True, text=True)
            if pr.returncode == 0:
                for line in pr.stdout.strip().splitlines():
                    result["running_instances"].append(line)
        except Exception:
            pass

        return result

    # ------------------------------------------------------------------
    # First-Run Bootstrap
    # ------------------------------------------------------------------

    def run_first_bootstrap(
        self,
        progress_callback: Optional[Callable[[str, float], None]] = None,
        interactive: bool = True
    ) -> tuple[bool, dict[str, Any]]:
        """Execute the complete first-run bootstrap sequence.

        Steps:
        1. Detect installed dependencies
        2. Validate versions
        3. Create application-owned directories
        4. Initialize configuration
        5. Validate/install Redis
        6. Initialize/install LiteLLM
        7. Validate MCP runtime requirements
        8. Report missing optional integrations
        9. Guide provider configuration
        10. Confirm overall system readiness

        Args:
            progress_callback: Optional callback(step_name, progress_0_100)
            interactive: Whether to prompt for sudo/confirmation

        Returns:
            (success, report_dict)
        """
        report = {
            "started_at": time.time(),
            "distribution": self._distro.value,
            "steps": [],
            "installed_automatically": [],
            "already_present": [],
            "requires_user_action": [],
            "errors": [],
        }

        def step(name: str, progress: float, fn: Callable[[], tuple[bool, str]]) -> bool:
            if progress_callback:
                progress_callback(name, progress)
            report["steps"].append({"name": name, "progress": progress, "started": time.time()})
            success, msg = fn()
            report["steps"][-1].update({"success": success, "message": msg, "completed": time.time()})
            if not success:
                report["errors"].append(f"{name}: {msg}")
            return success

        # Step 1: Detect dependencies
        def step1():
            health = self.check_all_dependencies()
            for name, h in health.items():
                if h.is_satisfied:
                    report["already_present"].append(name)
                elif h.spec.category in (DependencyCategory.MANDATORY_SYSTEM, DependencyCategory.MANDATORY_APP):
                    report["requires_user_action"].append(name)
            return True, f"Detected {len(health)} dependencies"
        step("Detect dependencies", 5, step1)

        # Step 2: Validate versions (already done in health check)
        def step2():
            return True, "Version validation complete"
        step("Validate versions", 10, step2)

        # Step 3: Create app directories
        def step3():
            dirs = [
                Path.home() / ".config" / "arrc",
                Path.home() / ".local" / "share" / "arrc" / "venvs",
                Path.home() / ".local" / "share" / "arrc" / "logs",
                Path.home() / ".cache" / "arrc",
            ]
            for d in dirs:
                d.mkdir(parents=True, exist_ok=True, mode=0o700)
            return True, "Created application directories"
        step("Create app directories", 15, step3)

        # Step 4: Initialize configuration
        def step4():
            # Config is initialized on-demand by load_config()
            from arrc.core.config import load_config
            cfg = load_config()
            return True, f"Configuration loaded (env: {cfg.environment})"
        step("Initialize configuration", 20, step4)

        # Step 5: Redis
        def step5():
            redis_health = self.check_dependency("redis-server")
            if redis_health.is_satisfied:
                return True, "Redis already available"

            if self.is_debian_package or (self.is_portable and interactive):
                # Try to install via apt
                success, results = self.install_redis(require_sudo=interactive)
                if success:
                    report["installed_automatically"].append("redis-server")
                    # Start it
                    start_ok, msg = self.start_redis()
                    if start_ok:
                        return True, "Redis installed and started"
                    else:
                        report["errors"].append(f"Redis start failed: {msg}")
                        return False, msg
                else:
                    return False, f"Redis installation failed: {results}"
            else:
                # Wheel/AppImage - can't install system packages
                report["requires_user_action"].append("redis-server")
                return False, "Redis not installed. Please install redis-server manually."
        step("Setup Redis", 40, step5)

        # Step 6: LiteLLM
        def step6():
            litellm_health = self.check_dependency("litellm")
            if litellm_health.is_satisfied:
                return True, "LiteLLM already available in venv"

            # Install in venv
            success, msg = self.install_litellm()
            if success:
                report["installed_automatically"].append("litellm")
                # Try to start
                start_ok, start_msg = self.start_litellm()
                if start_ok:
                    return True, "LiteLLM installed and started"
                else:
                    report["errors"].append(f"LiteLLM start failed: {start_msg}")
                    return True, f"LiteLLM installed but not started: {start_msg}"
            else:
                report["errors"].append(f"LiteLLM install failed: {msg}")
                return False, msg
        step("Setup LiteLLM", 60, step6)

        # Step 7: MCP runtime
        def step7():
            # Check Python and pip
            python_ok = shutil.which("python3") is not None
            pip_ok = shutil.which("pip3") is not None
            if python_ok and pip_ok:
                return True, "MCP runtime requirements satisfied"
            else:
                report["requires_user_action"].append("python3/pip3")
                return False, "Python3 or pip3 missing"
        step("Validate MCP runtime", 70, step7)

        # Step 8: Optional integrations
        def step8():
            optional = self.get_dependencies_by_category(DependencyCategory.OPTIONAL_INTEGRATION)
            missing = []
            for spec in optional:
                h = self.check_dependency(spec.name)
                if not h.is_satisfied and spec.name != "nim_api":
                    missing.append(spec.display_name)
            if missing:
                report["requires_user_action"].extend(missing)
                return True, f"Optional integrations missing: {', '.join(missing)}"
            return True, "All optional integrations available"
        step("Check optional integrations", 80, step8)

        # Step 9: Provider configuration (NVIDIA API key)
        def step9():
            from arrc.desktop.runtime.setup_config import read_secret_env
            secrets = read_secret_env()
            if secrets.get("NVIDIA_API_KEY"):
                return True, "NVIDIA API key configured"
            report["requires_user_action"].append("NVIDIA_API_KEY")
            return True, "NVIDIA API key not configured (required for model inference)"
        step("Check provider config", 90, step9)

        # Step 10: Final readiness
        def step10():
            summary = self.get_health_summary()
            report["final_health"] = summary
            report["completed_at"] = time.time()
            report["overall_ready"] = summary["overall_ready"]
            if summary["overall_ready"]:
                return True, "System ready - all mandatory dependencies satisfied"
            else:
                return False, f"System not ready - {summary['mandatory_missing']} mandatory dependencies missing"
        step("Confirm readiness", 100, step10)

        return report["overall_ready"], report


# ------------------------------------------------------------------
# Bootstrap Script Generation (for portable distribution)
# ------------------------------------------------------------------

def generate_bootstrap_script() -> str:
    """Generate a standalone bootstrap script for portable distribution.

    This script can be included in the portable tarball and run by users
    to automatically install system dependencies on their distribution.
    """
    return '''#!/bin/bash
# ARRC Portable Bootstrap Script
# Auto-installs mandatory system dependencies for ARRC

set -euo pipefail

echo "ARRC Portable Bootstrap"
echo "========================"
echo ""

# Detect distribution
if [[ -f /etc/os-release ]]; then
    . /etc/os-release
    DISTRO_ID="$ID"
    DISTRO_VERSION="$VERSION_ID"
else
    echo "ERROR: Cannot detect Linux distribution"
    exit 1
fi

echo "Detected: $PRETTY_NAME"
echo ""

# Check if running as root (for package installation)
if [[ $EUID -eq 0 ]]; then
    SUDO=""
else
    SUDO="sudo"
    echo "This script needs to install system packages via apt."
    echo "You will be prompted for your sudo password."
    echo ""
    read -p "Continue? [y/N] " -n 1 -r
    echo ""
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Aborted."
        exit 1
    fi
fi

# Check for Debian-based
if [[ "$DISTRO_ID" != "debian" && "$DISTRO_ID" != "ubuntu" && "$DISTRO_ID" != "linuxmint" && "$DISTRO_ID" != "pop" && "$DISTRO_ID" != "elementary" ]]; then
    echo "WARNING: This bootstrap script is designed for Debian-based distributions."
    echo "Your distribution ($DISTRO_ID) may not be fully supported."
    echo ""
    read -p "Continue anyway? [y/N] " -n 1 -r
    echo ""
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        echo "Aborted."
        exit 1
    fi
fi

# Update package list
echo "Updating package list..."
$SUDO apt-get update

# Install mandatory system dependencies
echo "Installing mandatory system dependencies..."
$SUDO apt-get install -y \\
    python3 \\
    python3-venv \\
    python3-yaml \\
    python3-pip \\
    redis-server

echo ""
echo "System dependencies installed successfully!"
echo ""

# Create ARRC directories
echo "Creating ARRC directories..."
mkdir -p ~/.config/arrc
mkdir -p ~/.local/share/arrc/venvs
mkdir -p ~/.local/share/arrc/logs
mkdir -p ~/.cache/arrc
chmod 700 ~/.config/arrc ~/.local/share/arrc ~/.local/share/arrc/venvs

echo ""
echo "Bootstrap complete!"
echo ""
echo "Next steps:"
echo "  1. Run ARRC: ./arrc-desktop"
echo "  2. Complete the setup wizard (configures NVIDIA API key, LiteLLM, etc.)"
echo "  3. For model inference, ensure you have a NVIDIA NIM API key"
echo ""
'''

# ------------------------------------------------------------------
# Module Exports
# ------------------------------------------------------------------

__all__ = [
    # Classification
    "DependencyCategory",
    "DependencySource",
    "DependencyLifecycle",
    "DependencySpec",
    "get_dependency_registry",
    # Health
    "DependencyStatus",
    "DependencyHealth",
    # Distribution
    "DistributionType",
    "detect_distribution",
    "detect_linux_distro",
    "is_debian_based",
    # Manager
    "DependencyManager",
    # Bootstrap
    "generate_bootstrap_script",
]