# Agent Capability Profiles (ACTIS)

**Project:** swarm_gateway (ARRC)
**Subsystem:** ACTIS — agent capability profiles
**Status:** Implemented (NG2 Prompt 2)

## 1. Purpose

`AgentCapabilityProfile` describes an agent's operational abilities. It is
not an unrestricted permission document — permissions remain controlled by
the authoritative security system.

## 2. Profile Contents

- `agent_id`, `role_profile`
- `assigned_capabilities` (capability_id → AssignedCapability with
  validated flag, compatibility status, conditions)
- `supported_tools` (tool IDs)
- `permission_references`
- `compatibility_results`
- `resource_constraints`
- `profile_version`, `created_at`, `last_validated`, `availability`

## 3. Lifecycle

`ProfileManager` creates, updates, and tracks profiles:
- `create_profile`, `get_profile`, `list_profiles`
- `add_capability`, `remove_capability`, `update_validation`, `set_availability`
- `change_history` (audit trail of profile changes)

A profile is authoritative only when active and validated.

## 4. Integration

Profiles are consumed by `ACTISRuntimeAdapter` when wiring the
`AgentRuntime` to the ACTIS execution gateway.
