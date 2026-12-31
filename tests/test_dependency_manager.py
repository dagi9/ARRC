"""Tests for the ARRC Dependency Manager."""

from __future__ import annotations

import pytest

from arrc.desktop.runtime.dependency_manager import (
    DependencyManager,
    DependencyCategory,
    DependencySource,
    DependencyLifecycle,
    DependencyStatus,
    DistributionType,
    detect_distribution,
    detect_linux_distro,
    is_debian_based,
    generate_bootstrap_script,
    get_dependency_registry,
)


class TestDependencyRegistry:
    """Test the dependency registry."""

    def test_registry_not_empty(self):
        registry = get_dependency_registry()
        assert len(registry) > 0

    def test_mandatory_system_deps_present(self):
        registry = get_dependency_registry()
        mandatory_system = [
            name for name, spec in registry.items()
            if spec.category == DependencyCategory.MANDATORY_SYSTEM
        ]
        assert "python3" in mandatory_system
        assert "python3-yaml" in mandatory_system
        assert "redis-server" in mandatory_system
        assert "python3-pip" in mandatory_system

    def test_mandatory_app_deps_present(self):
        registry = get_dependency_registry()
        mandatory_app = [
            name for name, spec in registry.items()
            if spec.category == DependencyCategory.MANDATORY_APP
        ]
        assert "pyyaml" in mandatory_app

    def test_optional_integrations_present(self):
        registry = get_dependency_registry()
        optional = [
            name for name, spec in registry.items()
            if spec.category == DependencyCategory.OPTIONAL_INTEGRATION
        ]
        assert "pyside6" in optional
        assert "litellm" in optional
        assert "nim_api" in optional

    def test_development_deps_present(self):
        registry = get_dependency_registry()
        dev = [
            name for name, spec in registry.items()
            if spec.category == DependencyCategory.DEVELOPMENT_ONLY
        ]
        assert "pytest" in dev
        assert "pytest-asyncio" in dev

    def test_litellm_is_venv_pip(self):
        registry = get_dependency_registry()
        litellm = registry["litellm"]
        assert litellm.source == DependencySource.VENV_PIP
        assert litellm.venv_name == "litellm"
        assert litellm.manages_runtime is True

    def test_redis_manages_runtime(self):
        registry = get_dependency_registry()
        redis = registry["redis-server"]
        assert redis.manages_runtime is True
        assert redis.lifecycle == DependencyLifecycle.ARRC_MANAGED


class TestDependencyManager:
    """Test the DependencyManager class."""

    def test_instantiation(self):
        dm = DependencyManager()
        assert dm is not None

    def test_get_all_dependencies(self):
        dm = DependencyManager()
        all_deps = dm.get_all_dependencies()
        assert len(all_deps) >= 10

    def test_get_mandatory_dependencies(self):
        dm = DependencyManager()
        mandatory = dm.get_mandatory_dependencies()
        assert len(mandatory) >= 5  # python3, python3-yaml, redis-server, python3-pip, pyyaml

    def test_get_arrc_managed_dependencies(self):
        dm = DependencyManager()
        managed = dm.get_arrc_managed_dependencies()
        names = [d.name for d in managed]
        assert "redis-server" in names
        assert "litellm" in names

    def test_check_dependency_python3(self):
        dm = DependencyManager()
        health = dm.check_dependency("python3")
        assert health.status == DependencyStatus.INSTALLED
        assert "3." in health.installed_version

    def test_check_dependency_redis(self):
        dm = DependencyManager()
        health = dm.check_dependency("redis-server")
        # Redis is running in test environment
        assert health.status in (DependencyStatus.INSTALLED, DependencyStatus.HEALTHY)
        assert health.detected_version != ""

    def test_check_dependency_pyyaml_missing(self):
        dm = DependencyManager()
        health = dm.check_dependency("pyyaml")
        # pyyaml not installed via pip in test env (installed via apt as python3-yaml)
        assert health.status in (DependencyStatus.MISSING, DependencyStatus.INSTALLED)

    def test_check_all_dependencies(self):
        dm = DependencyManager()
        results = dm.check_all_dependencies()
        assert len(results) >= 10
        for name, health in results.items():
            assert hasattr(health, 'status')
            assert hasattr(health, 'spec')

    def test_get_health_summary(self):
        dm = DependencyManager()
        summary = dm.get_health_summary()
        assert "distribution" in summary
        assert "total_dependencies" in summary
        assert "mandatory_total" in summary
        assert "mandatory_satisfied" in summary
        assert "overall_ready" in summary
        assert "details" in summary


class TestDistributionDetection:
    """Test distribution detection."""

    def test_detect_distribution_returns_enum(self):
        distro = detect_distribution()
        assert isinstance(distro, DistributionType)

    def test_detect_linux_distro(self):
        distro = detect_linux_distro()
        assert "id" in distro
        assert "version_id" in distro
        assert "pretty_name" in distro

    def test_is_debian_based(self):
        # This will be True on Debian/Ubuntu, False on others
        result = is_debian_based()
        assert isinstance(result, bool)


class TestBootstrapScript:
    """Test bootstrap script generation."""

    def test_generate_bootstrap_script(self):
        script = generate_bootstrap_script()
        assert isinstance(script, str)
        assert len(script) > 100
        assert "#!/bin/bash" in script
        assert "apt-get update" in script
        assert "redis-server" in script
        assert "python3" in script
        assert "apt-get install" in script
        assert "ARRC Portable Bootstrap" in script


class TestDependencySpec:
    """Test DependencySpec dataclass."""

    def test_to_dict(self):
        from arrc.desktop.runtime.dependency_manager import DependencySpec
        spec = DependencySpec(
            name="test",
            display_name="Test",
            category=DependencyCategory.MANDATORY_SYSTEM,
            source=DependencySource.APT,
            lifecycle=DependencyLifecycle.USER_MANAGED,
            purpose="Test purpose",
            min_version="1.0",
            tested_version="1.0",
        )
        d = spec.to_dict()
        assert d["name"] == "test"
        assert d["category"] == "mandatory_system"
        assert d["source"] == "apt"


class TestDependencyHealth:
    """Test DependencyHealth dataclass."""

    def test_to_dict(self):
        from arrc.desktop.runtime.dependency_manager import DependencyHealth, DependencySpec, DependencyStatus
        spec = DependencySpec(
            name="test",
            display_name="Test",
            category=DependencyCategory.MANDATORY_SYSTEM,
            source=DependencySource.APT,
            lifecycle=DependencyLifecycle.USER_MANAGED,
            purpose="Test",
            min_version="1.0",
            tested_version="1.0",
        )
        health = DependencyHealth(spec=spec, status=DependencyStatus.INSTALLED, installed_version="1.0")
        d = health.to_dict()
        assert d["name"] == "test"
        assert d["status"] == "installed"
        assert d["installed_version"] == "1.0"
        assert health.is_satisfied is True

    def test_is_satisfied_missing(self):
        from arrc.desktop.runtime.dependency_manager import DependencyHealth, DependencySpec, DependencyStatus
        spec = DependencySpec(
            name="test",
            display_name="Test",
            category=DependencyCategory.MANDATORY_SYSTEM,
            source=DependencySource.APT,
            lifecycle=DependencyLifecycle.USER_MANAGED,
            purpose="Test",
            min_version="1.0",
            tested_version="1.0",
        )
        health = DependencyHealth(spec=spec, status=DependencyStatus.MISSING)
        assert health.is_satisfied is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])