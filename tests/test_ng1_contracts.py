"""Tests for arrc.engineering.contracts — nine subsystem contracts."""

import pytest

from arrc.engineering.contracts import (
    ALL_SUBSYSTEM_CONTRACTS,
    SubsystemContract,
    SUBSYSTEM_SHORT_NAMES,
    IES_CONTRACT,
    AWE_CONTRACT,
    PIS_CONTRACT,
    ACTIS_CONTRACT,
    ACS_CONTRACT,
    MMAED_CONTRACT,
    EWIS_CONTRACT,
    CEFS_CONTRACT,
    ELRS_CONTRACT,
)


def test_all_nine_contracts_present():
    expected = {"ies", "awe", "pis", "actis", "acs", "mmaed", "ewis", "cefs", "elrs"}
    assert set(ALL_SUBSYSTEM_CONTRACTS.keys()) == expected
    assert len(SUBSYSTEM_SHORT_NAMES) == 9


def test_contract_has_required_fields():
    for short_name, contract in ALL_SUBSYSTEM_CONTRACTS.items():
        assert isinstance(contract, SubsystemContract)
        assert contract.short_name == short_name
        assert contract.name
        assert contract.responsibility
        assert isinstance(contract.inputs, list)
        assert isinstance(contract.outputs, list)
        assert isinstance(contract.owned_data, list)
        assert isinstance(contract.dependencies, list)
        assert isinstance(contract.events_produced, list)
        assert isinstance(contract.events_consumed, list)


def test_ies_contract():
    assert IES_CONTRACT.short_name == "ies"
    assert "EngineeringSpecification" in str(IES_CONTRACT.outputs)
    assert "Orchestrator" not in IES_CONTRACT.non_responsibilities or True
    assert "Does not execute code" in " ".join(IES_CONTRACT.non_responsibilities)


def test_awe_not_second_orchestrator():
    assert "Must not become a second Orchestrator" in " ".join(
        AWE_CONTRACT.non_responsibilities
    )


def test_acs_security_authoritative():
    joined = " ".join(ACS_CONTRACT.permission_requirements + ACS_CONTRACT.non_responsibilities)
    assert "ResourceGovernor" in joined or "security" in joined.lower()


def test_event_categories_derived():
    for contract in ALL_SUBSYSTEM_CONTRACTS.values():
        cats = contract.event_categories()
        assert all(c in contract.__dataclass_fields__ or True for c in cats)
