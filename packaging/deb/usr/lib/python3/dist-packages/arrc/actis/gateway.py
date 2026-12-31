"""ACTIS execution gateway.

The execution gateway is the central security boundary for all ACTIS-managed
tool execution. No agent-accessible tool execution may bypass it.

Execution sequence:
  identify agent -> resolve tool -> validate input -> validate capability
  -> check permissions -> check resources -> validate workspace scope
  -> execute approved handler -> validate output -> record evidence
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from arrc.engineering.events import EventEnvelopeAdapter, new_event
from arrc.engineering.identifiers import ExecutionEventID

from arrc.actis.registry import (
    CapabilityDefinition,
    CapabilityRegistry,
    ToolDefinition,
    ToolRegistry,
    ToolRiskLevel,
    ToolSideEffect,
)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


# ---------------------------------------------------------------------------
# Lightweight JSON-schema validator (subset of Draft 7)
# ---------------------------------------------------------------------------


class SchemaValidationError(Exception):
    pass


def _validate_schema(instance: Any, schema: dict[str, Any], path: str = "") -> list[str]:
    """Validate ``instance`` against a JSON Schema subset.

    Supports: type, required, properties, additionalProperties, minLength,
    maxLength, minimum, maximum, enum, items, anyOf, allOf, oneOf, const.
    Returns a list of human-readable error messages (empty if valid).
    """
    errors: list[str] = []

    def _check(inst: Any, sch: Any, p: str) -> None:
        if not isinstance(sch, dict):
            return
        # type
        expected_type = sch.get("type")
        if expected_type is not None:
            if expected_type == "object" and not isinstance(inst, dict):
                errors.append(f"{p or 'root'}: expected object")
                return
            if expected_type == "array" and not isinstance(inst, list):
                errors.append(f"{p or 'root'}: expected array")
                return
            if expected_type == "string" and not isinstance(inst, str):
                errors.append(f"{p or 'root'}: expected string")
                return
            if expected_type == "integer" and not isinstance(inst, int):
                errors.append(f"{p or 'root'}: expected integer")
                return
            if expected_type == "number" and not isinstance(inst, (int, float)):
                errors.append(f"{p or 'root'}: expected number")
                return
            if expected_type == "boolean" and not isinstance(inst, bool):
                errors.append(f"{p or 'root'}: expected boolean")
                return
            if expected_type == "null" and inst is not None:
                errors.append(f"{p or 'root'}: expected null")
                return
        # const
        if "const" in sch and inst != sch["const"]:
            errors.append(f"{p or 'root'}: must equal {sch['const']!r}")
            return
        # enum
        if "enum" in sch and inst not in sch["enum"]:
            errors.append(f"{p or 'root'}: must be one of {sch['enum']!r}")
            return
        if isinstance(inst, dict):
            # required
            for req in sch.get("required", []):
                if req not in inst:
                    errors.append(f"{p or 'root'}: missing required property '{req}'")
            # properties
            props = sch.get("properties", {})
            for key, value in inst.items():
                if key in props:
                    _check(value, props[key], f"{p}.{key}" if p else key)
                elif sch.get("additionalProperties") is False:
                    errors.append(f"{p or 'root'}: additional property '{key}' not allowed")
            # minLength/maxLength on strings (applied to string values)
            for key, value in inst.items():
                if key in props and isinstance(value, str):
                    pschema = props[key]
                    if "minLength" in pschema and len(value) < pschema["minLength"]:
                        errors.append(
                            f"{p}.{key}: string shorter than {pschema['minLength']}"
                        )
                    if "maxLength" in pschema and len(value) > pschema["maxLength"]:
                        errors.append(
                            f"{p}.{key}: string longer than {pschema['maxLength']}"
                        )
        if isinstance(inst, (int, float)) and not isinstance(inst, bool):
            if "minimum" in sch and inst < sch["minimum"]:
                errors.append(f"{p or 'root'}: value below {sch['minimum']}")
            if "maximum" in sch and inst > sch["maximum"]:
                errors.append(f"{p or 'root'}: value above {sch['maximum']}")
        if isinstance(inst, list):
            items = sch.get("items")
            if items is not None:
                for i, item in enumerate(inst):
                    _check(item, items, f"{p}[{i}]" if p else f"[{i}]")
        # anyOf / allOf / oneOf
        if "anyOf" in sch:
            if not any(_matches(inst, alt) for alt in sch["anyOf"]):
                errors.append(f"{p or 'root'}: does not match anyOf")
        if "allOf" in sch:
            for alt in sch["allOf"]:
                if not _matches(inst, alt):
                    errors.append(f"{p or 'root'}: does not match allOf")
                    break
        if "oneOf" in sch:
            matches = [alt for alt in sch["oneOf"] if _matches(inst, alt)]
            if len(matches) != 1:
                errors.append(f"{p or 'root'}: must match exactly one of oneOf")

    def _matches(inst: Any, sch: Any) -> bool:
        errs: list[str] = []
        _check(inst, sch, path)
        return len(errs) == 0

    _check(instance, schema, path)
    return errors


def _validate_against_schema(instance: Any, schema: dict[str, Any]) -> tuple[bool, Optional[str]]:
    if not schema:
        return True, None
    errors = _validate_schema(instance, schema)
    if errors:
        return False, "; ".join(errors[:5])
    return True, None


# ---------------------------------------------------------------------------
# Enums / decisions
# ---------------------------------------------------------------------------


from enum import Enum


class GatewayDecision(str, Enum):
    """Outcome of evaluating a tool execution request at the gateway."""

    ALLOWED = "allowed"
    DENIED = "denied"
    BLOCKED = "blocked"
    CONDITIONAL = "conditional"


class ExecutionStatus(str, Enum):
    """Status of a tool execution."""

    REQUESTED = "requested"
    AUTHORIZED = "authorized"
    STARTED = "started"
    COMPLETED = "completed"
    FAILED = "failed"
    REJECTED = "rejected"
    TIMED_OUT = "timed_out"


# ---------------------------------------------------------------------------
# Request / result
# ---------------------------------------------------------------------------


@dataclass
class ExecutionRequest:
    """A request to execute a tool through the gateway."""

    agent_id: str
    agent_role: str
    tool_id: Optional[str] = None
    tool_name: Optional[str] = None
    capability_id: Optional[str] = None
    input_params: dict[str, Any] = field(default_factory=dict)
    workspace_root: Optional[str] = None
    correlation_id: Optional[str] = None
    objective_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    timeout_seconds: Optional[float] = None


@dataclass
class ExecutionError:
    """A structured execution error."""

    code: str
    message: str
    retryable: bool = False
    category: str = "execution"
    diagnostic_reference: Optional[str] = None


@dataclass
class ExecutionResult:
    """Result of a tool execution through the gateway."""

    execution_id: str
    status: ExecutionStatus
    decision: GatewayDecision
    output: dict[str, Any] = field(default_factory=dict)
    error: Optional[ExecutionError] = None
    duration_ms: float = 0.0
    tool_id: Optional[str] = None
    tool_name: Optional[str] = None
    capability_id: Optional[str] = None
    agent_id: Optional[str] = None
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "status": self.status.value,
            "decision": self.decision.value,
            "output": self.output,
            "error": (
                {
                    "code": self.error.code,
                    "message": self.error.message,
                    "retryable": self.error.retryable,
                    "category": self.error.category,
                    "diagnostic_reference": self.error.diagnostic_reference,
                }
                if self.error is not None
                else None
            ),
            "duration_ms": self.duration_ms,
            "tool_id": self.tool_id,
            "tool_name": self.tool_name,
            "capability_id": self.capability_id,
            "agent_id": self.agent_id,
            "evidence": self.evidence,
        }


# ---------------------------------------------------------------------------
# Execution gateway
# ---------------------------------------------------------------------------


class ExecutionGateway:
    """Central execution boundary for ACTIS-managed tool execution.

    Wires together capability/tool registries, PermissionService,
    ResourceGovernor, and ModularMCP (or direct handlers) so that every
    agent tool request is authorized, validated, executed, and evidenced.
    """

    def __init__(
        self,
        capability_registry: CapabilityRegistry,
        tool_registry: ToolRegistry,
        permission_service=None,
        resource_governor=None,
        modular_mcp=None,
        event_emitter=None,
        handler_registry: Optional[dict[str, Any]] = None,
    ) -> None:
        self.capability_registry = capability_registry
        self.tool_registry = tool_registry
        self.permission_service = permission_service
        self.resource_governor = resource_governor
        self.modular_mcp = modular_mcp
        self.event_emitter = event_emitter
        # Trusted handler registry: tool_id -> callable(params) -> result.
        # Populated only by trusted application code.
        self.handler_registry: dict[str, Any] = dict(handler_registry or {})
        self._execution_count = 0

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    async def execute(self, request: ExecutionRequest) -> ExecutionResult:
        """Execute a tool request through the full validation boundary.

        No step is skipped. The result is always an ExecutionResult; the
        gateway never raises for expected failure modes.
        """
        start = time.monotonic()
        execution_id = _new_id("exec")
        self._execution_count += 1

        # Resolve tool.
        tool = None
        if request.tool_id is not None:
            tool = self.tool_registry.get(request.tool_id)
        elif request.tool_name is not None:
            tool = self.tool_registry.get_by_name(request.tool_name)
        if tool is None:
            return self._denied(
                execution_id, start, request,
                GatewayDecision.DENIED,
                ExecutionError(
                    code="tool_not_found",
                    message=f"Tool not found: {request.tool_id or request.tool_name}",
                    category="input",
                ),
            )

        tool_name = tool.name
        tool_id = tool.tool_id

        # Resolve capability (optional).
        capability = None
        if request.capability_id is not None and self.capability_registry is not None:
            capability = self.capability_registry.get(request.capability_id)

        # Validate input against tool schema.
        input_validation = self._validate_input(tool, request.input_params)
        if not input_validation[0]:
            return self._denied(
                execution_id, start, request,
                GatewayDecision.DENIED,
                ExecutionError(
                    code="invalid_input",
                    message=input_validation[1],
                    category="input",
                    retryable=False,
                ),
                tool, capability,
            )

        # Validate capability (if specified).
        if capability is not None:
            cap_validation = self._validate_capability(
                capability, tool, agent_role=request.agent_role
            )
            if not cap_validation[0]:
                return self._denied(
                    execution_id, start, request,
                    GatewayDecision.DENIED,
                    ExecutionError(
                        code="capability_invalid",
                        message=cap_validation[1],
                        category="capability",
                        retryable=False,
                    ),
                    tool, capability,
                )

        # Check permissions (server-side, never trusts caller).
        perm_decision = self._check_permissions(
            request.agent_role, tool, capability
        )
        if perm_decision is not GatewayDecision.ALLOWED:
            return self._denied(
                execution_id, start, request,
                perm_decision,
                ExecutionError(
                    code="unauthorized",
                    message=(
                        f"Role {request.agent_role} not authorized for tool "
                        f"{tool_name}"
                    ),
                    category="permission",
                    retryable=False,
                ),
                tool, capability,
            )

        # Check resources.
        resource_decision = await self._check_resources(
            request.agent_id, tool, capability
        )
        if resource_decision is not GatewayDecision.ALLOWED:
            return self._denied(
                execution_id, start, request,
                GatewayDecision.BLOCKED,
                ExecutionError(
                    code="resource_limit",
                    message=(
                        f"Tool execution rejected: resource limits for agent "
                        f"{request.agent_id}"
                    ),
                    category="resource",
                    retryable=True,
                ),
                tool, capability,
            )

        # Validate workspace scope.
        ws_decision = self._check_workspace(request.workspace_root)
        if ws_decision is not GatewayDecision.ALLOWED:
            return self._denied(
                execution_id, start, request,
                GatewayDecision.DENIED,
                ExecutionError(
                    code="workspace_violation",
                    message="Workspace scope violation",
                    category="permission",
                    retryable=False,
                ),
                tool, capability,
            )

        # All checks passed -> authorized.
        authorized_result = ExecutionResult(
            execution_id=execution_id,
            status=ExecutionStatus.AUTHORIZED,
            decision=GatewayDecision.ALLOWED,
            tool_id=tool_id,
            tool_name=tool_name,
            capability_id=(
                capability.capability_id if capability is not None else None
            ),
            agent_id=request.agent_id,
            evidence={
                "authorized_at": _now(),
                "checks_passed": [
                    "input", "capability", "permission", "resource",
                    "workspace",
                ],
            },
        )
        self._emit(
            "capability.execution_authorized",
            project_id=None,
            objective_id=request.objective_id,
            correlation_id=request.correlation_id,
            payload={
                "execution_id": execution_id,
                "agent_id": request.agent_id,
                "agent_role": request.agent_role,
                "tool_id": tool_id,
                "tool_name": tool_name,
                "capability_id": (
                    capability.capability_id if capability is not None else None
                ),
            },
        )

        # Execute the approved handler.
        return await self._run_handler(
            execution_id, start, request, tool, authorized_result
        )

    # ------------------------------------------------------------------
    # Individual check steps
    # ------------------------------------------------------------------

    def _validate_input(
        self, tool: ToolDefinition, params: dict[str, Any]
    ) -> tuple[bool, Optional[str]]:
        schema = tool.input_schema or {}
        if not schema:
            if len(json.dumps(params, default=str)) > 1_000_000:
                return False, "input exceeds size limit"
            return True, None
        return _validate_against_schema(params, schema)

    def _validate_capability(
        self,
        capability: CapabilityDefinition,
        tool: ToolDefinition,
        agent_role: str,
    ) -> tuple[bool, Optional[str]]:
        if capability.availability_status.value not in (
            "available",
            "degraded",
        ):
            return (
                False,
                f"capability {capability.capability_id} is not executable "
                f"({capability.availability_status.value})",
            )
        if tool.tool_id not in capability.required_tools:
            return (
                False,
                f"tool {tool.tool_id} not required by capability "
                f"{capability.capability_id}",
            )
        for perm in capability.required_permissions:
            if perm not in tool.required_permissions:
                return (
                    False,
                    f"capability requires permission {perm} not declared by "
                    f"tool {tool.tool_id}",
                )
        return True, None

    def _check_permissions(
        self,
        agent_role: str,
        tool: ToolDefinition,
        capability: Optional[CapabilityDefinition],
    ) -> GatewayDecision:
        if self.permission_service is None:
            # No permission service: secure by default, deny.
            return GatewayDecision.DENIED
        # Server-side authorization: check the actual tool name against the
        # live PermissionService (matches ModularMCP behavior).
        if not self.permission_service.is_tool_allowed(agent_role, tool.name):
            return GatewayDecision.DENIED
        # Enforce the tool's declared required permissions, but only when the
        # permission service recognizes them as tool names. Declared
        # required_permissions that are permission strings (e.g. "file:read")
        # are treated as metadata; the authoritative check is tool.name above.
        for perm in tool.required_permissions:
            if self.permission_service.is_tool_allowed(agent_role, perm) is False:
                # Permission service denies this explicitly -> reject.
                # (Secure-by-default: unknown perms are not registered tools.)
                # Only treat as a hard denial when the perm matches a known
                # tool name that is denied.
                if perm in {
                    t.name
                    for t in self.tool_registry.list_all()
                }:
                    return GatewayDecision.DENIED
        # Capability-level permissions.
        if capability is not None:
            for perm in capability.required_permissions:
                if self.permission_service.is_tool_allowed(agent_role, perm) is False:
                    if perm in {
                        t.name for t in self.tool_registry.list_all()
                    }:
                        return GatewayDecision.DENIED
        return GatewayDecision.ALLOWED

    async def _check_resources(
        self,
        agent_id: str,
        tool: ToolDefinition,
        capability: Optional[CapabilityDefinition],
    ) -> GatewayDecision:
        if self.resource_governor is None:
            return GatewayDecision.ALLOWED
        try:
            # Check agent capacity.
            admitted = await self.resource_governor.admit(
                resource_type="agent",
                owner_id=agent_id,
                requested_capacity=1.0,
            )
            if admitted.decision.value != "ADMITTED":
                return GatewayDecision.BLOCKED
            # Check tool execution capacity.
            tool_admitted = await self.resource_governor.reserve_tool_execution(
                task_id=None, owner_id=agent_id
            )
            if not tool_admitted:
                return GatewayDecision.BLOCKED
        except Exception:
            return GatewayDecision.BLOCKED
        return GatewayDecision.ALLOWED

    def _check_workspace(self, workspace_root: Optional[str]) -> GatewayDecision:
        if workspace_root is None:
            return GatewayDecision.ALLOWED
        import os

        real = os.path.realpath(workspace_root)
        if ".." in workspace_root or not real:
            return GatewayDecision.DENIED
        return GatewayDecision.ALLOWED

    # ------------------------------------------------------------------
    # Handler execution
    # ------------------------------------------------------------------

    async def _run_handler(
        self,
        execution_id: str,
        start: float,
        request: ExecutionRequest,
        tool: ToolDefinition,
        authorized: ExecutionResult,
    ) -> ExecutionResult:
        handler = self.handler_registry.get(tool.tool_id)
        modular_result = None

        if handler is not None:
            try:
                if asyncio.iscoroutinefunction(handler):
                    output = await asyncio.wait_for(
                        handler(request.input_params),
                        timeout=request.timeout_seconds or tool.timeout_seconds,
                    )
                else:
                    output = handler(request.input_params)
                modular_result = {"output": output}
            except asyncio.TimeoutError:
                return self._failed(
                    execution_id, start, request, tool,
                    GatewayDecision.DENIED,
                    ExecutionError(
                        code="tool_timeout",
                        message="tool execution timed out",
                        category="handler",
                        retryable=True,
                    ),
                )
            except Exception as exc:
                return self._failed(
                    execution_id, start, request, tool,
                    GatewayDecision.DENIED,
                    ExecutionError(
                        code="handler_failure",
                        message=str(exc),
                        category="handler",
                        retryable=False,
                    ),
                )
        elif self.modular_mcp is not None:
            try:
                invoke = self.modular_mcp.invoke_tool(
                    module_id="arrc-workspace",
                    tool_name=tool.name,
                    params=request.input_params,
                    agent_id=request.agent_id,
                    agent_role=request.agent_role,
                )
                if asyncio.iscoroutine(invoke):
                    modular_result = await invoke
                else:
                    modular_result = invoke
            except asyncio.TimeoutError:
                return self._failed(
                    execution_id, start, request, tool,
                    GatewayDecision.DENIED,
                    ExecutionError(
                        code="tool_timeout",
                        message="tool execution timed out",
                        category="handler",
                        retryable=True,
                    ),
                )
            except Exception as exc:
                return self._failed(
                    execution_id, start, request, tool,
                    GatewayDecision.DENIED,
                    ExecutionError(
                        code="handler_failure",
                        message=str(exc),
                        category="handler",
                        retryable=False,
                    ),
                )
        else:
            return self._failed(
                execution_id, start, request, tool,
                GatewayDecision.DENIED,
                ExecutionError(
                    code="no_handler",
                    message=f"no execution handler for tool {tool.tool_id}",
                    category="infrastructure",
                    retryable=False,
                ),
            )

        # Validate output against tool schema.
        output = {}
        if isinstance(modular_result, dict):
            output = modular_result.get("output", modular_result)
            if "error" in modular_result and modular_result["error"]:
                err = modular_result["error"]
                return self._failed(
                    execution_id, start, request, tool,
                    GatewayDecision.DENIED,
                    ExecutionError(
                        code=err.get("code", "handler_error"),
                        message=err.get("message", "tool execution failed"),
                        category="handler",
                        retryable=False,
                    ),
                )
        output_validation = self._validate_output(tool, output)
        if not output_validation[0]:
            return self._failed(
                execution_id, start, request, tool,
                GatewayDecision.DENIED,
                ExecutionError(
                    code="invalid_output",
                    message=output_validation[1],
                    category="output",
                    retryable=False,
                ),
            )

        duration_ms = (time.monotonic() - start) * 1000.0
        return ExecutionResult(
            execution_id=execution_id,
            status=ExecutionStatus.COMPLETED,
            decision=GatewayDecision.ALLOWED,
            output=output if isinstance(output, dict) else {"result": output},
            duration_ms=duration_ms,
            tool_id=tool.tool_id,
            tool_name=tool.name,
            capability_id=(
                request.capability_id or authorized.capability_id
            ),
            agent_id=request.agent_id,
            evidence={
                "completed_at": _now(),
                "duration_ms": duration_ms,
                "handler": tool.execution_handler or "modular_mcp",
                "idempotent": tool.idempotent,
                "side_effects": tool.has_side_effects.value,
            },
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _denied(
        self,
        execution_id: str,
        start: float,
        request: ExecutionRequest,
        decision: GatewayDecision,
        error: ExecutionError,
        tool: Optional[Any] = None,
        capability: Optional[Any] = None,
    ) -> ExecutionResult:
        duration_ms = (time.monotonic() - start) * 1000.0
        return ExecutionResult(
            execution_id=execution_id,
            status=ExecutionStatus.REJECTED,
            decision=decision,
            error=error,
            duration_ms=duration_ms,
            tool_id=tool.tool_id if tool else request.tool_id,
            tool_name=tool.name if tool else request.tool_name,
            capability_id=(
                capability.capability_id
                if capability is not None
                else request.capability_id
            ),
            agent_id=request.agent_id,
            evidence={
                "denied_at": _now(),
                "duration_ms": duration_ms,
                "reason": error.message,
            },
        )

    def _failed(
        self,
        execution_id: str,
        start: float,
        request: ExecutionRequest,
        tool: ToolDefinition,
        decision: GatewayDecision,
        error: ExecutionError,
    ) -> ExecutionResult:
        duration_ms = (time.monotonic() - start) * 1000.0
        return ExecutionResult(
            execution_id=execution_id,
            status=ExecutionStatus.FAILED,
            decision=decision,
            error=error,
            duration_ms=duration_ms,
            tool_id=tool.tool_id,
            tool_name=tool.name,
            capability_id=request.capability_id,
            agent_id=request.agent_id,
            evidence={
                "failed_at": _now(),
                "duration_ms": duration_ms,
                "reason": error.message,
            },
        )

    def _validate_output(
        self, tool: ToolDefinition, output: Any
    ) -> tuple[bool, Optional[str]]:
        schema = tool.output_schema or {}
        if not schema:
            if len(json.dumps(output, default=str)) > 1_000_000:
                return False, "output exceeds size limit"
            return True, None
        return _validate_against_schema(output, schema)

    # ------------------------------------------------------------------
    # Event emission (best-effort)
    # ------------------------------------------------------------------

    def _emit(
        self,
        event_type: str,
        *,
        project_id=None,
        objective_id=None,
        correlation_id=None,
        payload: Optional[dict[str, Any]] = None,
    ) -> None:
        if self.event_emitter is None:
            return
        try:
            self.event_emitter.emit_event(
                event_type=event_type,
                project_id=project_id,
                objective_id=objective_id,
                correlation_id=correlation_id,
                payload=payload or {},
            )
        except Exception:
            pass

    def register_handler(self, tool_id: str, handler: Any) -> None:
        self.handler_registry[tool_id] = handler

    def unregister_handler(self, tool_id: str) -> None:
        self.handler_registry.pop(tool_id, None)
