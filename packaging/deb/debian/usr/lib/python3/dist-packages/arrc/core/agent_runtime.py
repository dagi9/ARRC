"""ARRC Core Agent Runtime.

Implements the autonomous agent execution loop:

TASK → CONTEXT → MODEL → ACTION → TOOL → OBSERVATION → MODEL → FINAL OUTPUT

The AgentRuntime is responsible for:
- Receiving assigned tasks from the orchestrator
- Building bounded model context via ContextManager
- Requesting model responses through LiteLLM gateway (resource-tracked)
- Parsing model responses into structured actions (tool invocations or final responses)
- Executing authorized tools through ModularMCP (resource-tracked)
- Feeding tool results back to the model for further reasoning
- Producing final outputs and recording execution traces
- Creating artifacts for file-writing tool results

All agent inference requests go through LiteLLM gateway.
All tool execution goes through ModularMCP with server-side permission enforcement.
All execution traces are persisted to SQLite for observability and recovery.

M2 additions:
- ContextManager integration (bounded context, token budgets per model, summarization)
- ResourceTracker integration (model request + tool execution reservations with try/finally)
- Failure recovery hooks (cancel, resource cleanup on all exit paths)
"""

from __future__ import annotations

import asyncio
import json
import uuid
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from arrc.core.action_parser import (
    ActionParser,
    ActionType,
    FinalResponse,
    ParsedAction,
    ToolInvocation,
)
from arrc.core.agent_registry import AgentRole, AgentStatus
from arrc.core.artifact_manager import ArtifactManager
from arrc.bash_exec.executor import BashExecutor
from arrc.core.communication_service import CommunicationService, MessageType, UntrustedMessage
from arrc.core.config import ARRCConfig
from arrc.core.context_manager import ContextManager
from arrc.core.execution_trace import ExecutionTrace, ExecutionTraceStore, new_execution_id
from arrc.core.gateway_client import GatewayClient, ModelError, ModelResponse, ToolCall
from arrc.core.logging import logger
from arrc.persistence.database import Database
from arrc.persistence.redis_coordination import RedisCoordination
from arrc.core.resource_tracker import ResourceTracker
from arrc.core.resource_governor import ResourceGovernor

logger = logging.getLogger("arrc.core.agent_runtime")


DEFAULT_MAX_ITERATIONS = 10
DEFAULT_MAX_TOOL_CALLS = 20
DEFAULT_MAX_EXECUTION_SECONDS = 300
DEFAULT_MAX_MODEL_REQUESTS = 20


@dataclass
class ExecutionResult:
    """Result of an agent execution."""

    execution_id: str
    agent_id: str
    task_id: str
    status: str  # success, failed, timed_out, cancelled, budget_exhausted
    iterations: int
    model_requests: int
    tool_calls: int
    total_latency_ms: float
    final_content: str | None = None
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    traces: list[dict[str, Any]] = field(default_factory=list)


class AgentRuntime:
    """Executes agent tasks through the model gateway and ModularMCP.

    Implements the execution loop:
    TASK → CONTEXT → MODEL → ACTION → TOOL → OBSERVATION → MODEL → FINAL OUTPUT
    """

    def __init__(
        self,
        agent_id: str,
        agent_role: str,
        model_alias: str,
        gateway_client,
        model_router=None,
        modular_mcp=None,
        db=None,
        config=None,
        tools: list[dict[str, Any]] | None = None,
        resource_tracker: ResourceTracker | None = None,
        resource_governor: ResourceGovernor | None = None,
        context_manager: ContextManager | None = None,
        artifact_manager=None,
        tool_timeout_seconds: float | None = None,
        workspace_root: str | None = None,
    ) -> None:
        self.agent_id = agent_id
        self.agent_role = agent_role
        self.model_alias = model_alias
        self.workspace_root = workspace_root
        self.gateway_client = gateway_client
        self.model_router = model_router
        self.modular_mcp = modular_mcp
        self.db = db
        self.config = config

        # Execution limits (public for test configuration)
        self.max_iterations = DEFAULT_MAX_ITERATIONS
        self.max_tool_calls = DEFAULT_MAX_TOOL_CALLS
        self.max_execution_seconds = DEFAULT_MAX_EXECUTION_SECONDS
        self.max_model_requests = DEFAULT_MAX_MODEL_REQUESTS
        self.max_retries = 3

        # Tool execution timeout (optional, seconds)
        self.tool_timeout_seconds = tool_timeout_seconds

        # Cancellation flag
        self._cancelled = False

        # Execution tracking
        self._counter = 0
        self._model_requests = 0
        self._tool_calls = 0
        self._total_latency_ms = 0.0

        # Artifacts produced during execution
        self._artifacts: list[dict[str, Any]] = []

        # Execution traces
        self._traces: list[dict[str, Any]] = []
        self.trace_store = ExecutionTraceStore(db) if db is not None else None
        self._execution_id: str | None = None

        # Tools available to this agent (from orchestrator delegation)
        self._tools: list[dict[str, Any]] = tools or []

        # Context manager (bounded context, M2)
        self._context_manager = context_manager or ContextManager(
            max_messages=20, max_tokens=8000
        )

        # Resource tracker (M2)
        self._resource_tracker = resource_tracker
        # Resource governor (M6)
        self._resource_governor = resource_governor

        # Action parser
        self._action_parser = ActionParser()

        # Artifact manager (injected by orchestrator when a scoped workspace
        # is required; otherwise derived from the database).
        self._artifact_manager = artifact_manager or (
            ArtifactManager(db) if db is not None else None
        )

        # Communication service (M3)
        self._communication_service: CommunicationService | None = None
        self._last_message_check = 0.0
        self._message_check_interval = 2.0  # seconds between message checks

    # ------------------------------------------------------------------
    # Cancellation
    # ------------------------------------------------------------------

    def cancel(self) -> None:
        """Request cancellation of the current execution."""
        self._cancelled = True

    def set_communication_service(self, service: CommunicationService) -> None:
        """Set the communication service for message retrieval."""
        self._communication_service = service

    # ------------------------------------------------------------------
    # Message retrieval (M3)
    # ------------------------------------------------------------------

    async def _check_and_feed_messages(self) -> list[dict[str, Any]]:
        """Check for new messages and feed them into the execution context.

        Uses bounded polling: only checks if the interval has elapsed.
        Returns a list of new messages that were added to context.
        """
        if self._communication_service is None:
            return []

        now = time.monotonic()
        if now - self._last_message_check < self._message_check_interval:
            return []
        self._last_message_check = now

        try:
            result = await self._communication_service.receive_messages(
                agent_id=self.agent_id,
                agent_role=self.agent_role,
                limit=10,
            )
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning(
                "Message retrieval failed",
                extra={"component": "agent_runtime", "agent_id": self.agent_id, "error": str(exc)},
            )
            return []

        messages = result.get("messages", []) if isinstance(result, dict) else []
        new_messages = []
        for msg in messages:
            # Wrap as UntrustedMessage: external content never gets
            # system-level authority. Use role "user" with [EXTERNAL] prefix.
            untrusted = UntrustedMessage(
                message_id=msg.get("message_id", ""),
                conversation_id=msg.get("conversation_id", ""),
                channel_id=msg.get("channel_id"),
                sender_id=msg.get("sender_id", "unknown"),
                sender_role=msg.get("sender_role", "unknown"),
                recipient_id=msg.get("recipient_id"),
                message_type=msg.get("message_type", "direct"),
                content=msg.get("content", ""),
                task_id=msg.get("task_id"),
                parent_message_id=msg.get("parent_message_id"),
                created_at=msg.get("created_at", ""),
                metadata=msg.get("metadata", {}),
            )
            context_entry = untrusted.to_context_dict()
            self._context_manager.add_user(context_entry["content"])
            new_messages.append(msg)

        return new_messages

    # ------------------------------------------------------------------
    # Context building (M2: ContextManager integration)
    # ------------------------------------------------------------------

    def _build_context(self, task, iteration: int = 0) -> list[dict[str, str]]:
        """Build the bounded model context for a task.

        Uses ContextManager to preserve system instructions, task
        requirements, and recent tool observations while summarizing
        older history when within token limits.
        """
        cm = self._context_manager

        # Rebuild context fresh each iteration to reflect latest state
        # System prompt preserves role and task instructions
        system_prompt = (
            f"You are an autonomous {self.agent_role} agent. "
            f"Task: {task.title}. {task.description}\n"
            f"Acceptance criteria: {'; '.join(task.acceptance_criteria) if task.acceptance_criteria else 'none specified'}\n"
            "You must respond with a JSON action block: either "
            '{"action": "tool_invocation", "tool_name": "...", "arguments": {...}, "reason": "..."} '
            'or {"action": "final_response", "content": "..."}. '
            "Only invoke tools you are authorized to use."
        )
        cm.add_system(system_prompt)

        # Add user task message on first iteration
        if iteration == 0:
            cm.add_user(
                f"Task: {task.title}\n{task.description}\n"
                f"Acceptance criteria: {'; '.join(task.acceptance_criteria) if task.acceptance_criteria else 'none specified'}"
            )

        messages = cm.get_messages()

        # Enforce token budget: summarize if over limit
        if cm.estimate_tokens() > cm.max_tokens and cm.entry_count > 1:
            cm.summarize_older_entries(keep_recent=5)
            messages = cm.get_messages()

        return messages

    def _add_tool_result_to_context(self, tool_call_id: str, tool_result: dict[str, Any]) -> None:
        """Feed a tool result back into the bounded context."""
        content = json.dumps(tool_result)
        self._context_manager.add_tool(content, tool_call_id=tool_call_id)

    # ------------------------------------------------------------------
    # Model request (M2: ResourceTracker integration)
    # ------------------------------------------------------------------

    async def _request_model(
        self,
        context: list[dict[str, str]],
        tools: list[dict[str, Any]] | None = None,
    ) -> tuple[ModelResponse, str]:
        """Request a model completion through the resource-tracked gateway.

        Reserves a model request slot and a provider RPM slot before the
        call, releasing them in finally on all paths (success, failure,
        timeout, cancellation).
        Includes retry with backoff for retryable model errors.
        """
        tracker = self._resource_tracker
        governor = self._resource_governor
        # When no resource management is configured, allow the request.
        model_reserved = governor is None and tracker is None
        rpm_reserved = False
        tokens_reserved = False
        tokens_reconciled = False
        reserved_tokens = 0
        last_error: Exception | None = None

        # Estimate tokens for this request (prompt + completion allowance)
        estimated_tokens = len(str(context)) // 4 + 1000  # rough estimate

        try:
            # Governance-based admission and reservation for model request.
            # reserve_model_request() internally calls admit(), so we call
            # it once — not admit() followed by reserve_model_request().
            if governor is not None:
                model_reserved = await governor.reserve_model_request(
                    self.model_alias, task_id=self._current_task_id, owner_id=self.agent_id,
                )
                if model_reserved:
                    # Reserve token budget before inference
                    token_request_id = f"treq-{uuid.uuid4().hex[:12]}"
                    tokens_reserved = await governor.reserve_tokens(
                        self.agent_id, estimated_tokens,
                        task_id=self._current_task_id,
                        role=self.agent_role,
                        model_alias=self.model_alias,
                        request_id=token_request_id,
                    )
                    reserved_tokens = estimated_tokens if tokens_reserved else 0
                    if not tokens_reserved:
                        # Token budget exhausted — release model request and reject
                        await governor.release_model_request(
                            self.model_alias, owner_id=self.agent_id,
                            task_id=self._current_task_id,
                        )
                        model_reserved = False
            elif tracker is not None:
                model_reserved = await tracker.reserve_model_request(self.model_alias)

            if not model_reserved:
                raise ModelError(
                    code="unavailable",
                    message="Model request concurrency limit reached",
                    retryable=True,
                )

            # Reserve provider RPM slot
            if governor is not None:
                rpm_reserved = await governor.reserve_provider_request(
                    "nim", task_id=self._current_task_id, owner_id=self.agent_id,
                )
            elif tracker is not None:
                rpm_reserved = await tracker.reserve_provider_request("nim")
            else:
                rpm_reserved = True
            if not rpm_reserved:
                raise ModelError(
                    code="rate_limit",
                    message="Provider RPM limit reached",
                    retryable=True,
                    retry_after=5.0,
                )

            # Determine which client to use
            client = self.gateway_client
            use_router = self.model_router is not None

            # Retry loop with backoff for retryable errors
            max_attempts = self.max_retries + 1
            base_delay = 0.1
            for attempt in range(max_attempts):
                try:
                    if use_router:
                        response = await self.model_router.chat_completion_with_role(
                            role=self.agent_role,
                            messages=context,
                            temperature=0.7,
                            max_tokens=1000,
                            tools=tools,
                            tool_choice=None,
                            correlation_id=getattr(self, "_correlation_id", None),
                            owner_id=self.agent_id,
                            task_id=self._current_task_id,
                        )
                        if isinstance(response, tuple):
                            model_response, model_used = response
                        else:
                            model_response = response
                            model_used = self.model_alias
                    else:
                        response = await client.chat_completion(
                            model_alias=self.model_alias,
                            messages=context,
                            temperature=0.7,
                            max_tokens=1000,
                            role=self.agent_role,
                            tools=tools,
                            tool_choice=None,
                            owner_id=self.agent_id,
                            task_id=self._current_task_id,
                        )
                        model_response = response
                        model_used = self.model_alias

                    self._model_requests += 1
                    self._total_latency_ms += model_response.latency_ms

                    # Record provider feedback for adaptive concurrency
                    if governor is not None:
                        await governor.record_provider_feedback(
                            "model_request",
                            status_code=200,
                            latency_ms=model_response.latency_ms,
                            error=False,
                        )

                    # Reconcile actual token usage after inference
                    actual_tokens = (model_response.tokens_in or 0) + (model_response.tokens_out or 0)
                    if governor is not None and tokens_reserved:
                        await governor.reconcile_tokens(
                            self.agent_id, actual_tokens,
                            task_id=self._current_task_id,
                            model_alias=self.model_alias,
                            role=self.agent_role,
                            estimated_tokens=reserved_tokens,
                            request_id=token_request_id,
                        )
                        tokens_reconciled = True
                    elif tracker is not None and self.db is not None and actual_tokens > 0:
                        self.db.execute(
                            """INSERT INTO resource_accounting
                               (resource_type, resource_id, usage, metadata)
                               VALUES (?, ?, ?, ?)""",
                            (
                                "token",
                                self.model_alias,
                                float(actual_tokens),
                                json.dumps({"agent_id": self.agent_id, "model": self.model_alias}),
                            ),
                        )
                        self.db.commit()

                    return model_response, model_used

                except ModelError as exc:
                    last_error = exc
                    # Record provider feedback for adaptive concurrency
                    if governor is not None:
                        await governor.record_provider_feedback(
                            "model_request",
                            status_code=getattr(exc, 'status_code', None),
                            error=True,
                        )
                    if not exc.retryable or attempt == max_attempts - 1:
                        raise
                    delay = base_delay * (2 ** attempt)
                    await asyncio.sleep(delay)
                except Exception as exc:
                    last_error = exc
                    # Record provider feedback for adaptive concurrency
                    if governor is not None:
                        await governor.record_provider_feedback(
                            "model_request",
                            error=True,
                        )
                    if attempt == max_attempts - 1:
                        raise
                    delay = base_delay * (2 ** attempt)
                    await asyncio.sleep(delay)

            raise last_error or ModelError(
                code="unknown", message="Request failed", retryable=False
            )

        finally:
            # Release reservations on ALL paths: success, failure, timeout,
            # cancellation, agent termination.
            # Release in reverse order of acquisition.
            if rpm_reserved:
                if governor is not None:
                    await governor.release_provider_request(
                        "nim", owner_id=self.agent_id,
                        task_id=self._current_task_id,
                    )
                elif tracker is not None:
                    await tracker.release_provider_request()
            if model_reserved:
                if governor is not None:
                    await governor.release_model_request(
                        self.model_alias, owner_id=self.agent_id,
                        task_id=self._current_task_id,
                    )
                elif tracker is not None:
                    await tracker.release_model_request()
            if tokens_reserved and governor is not None and not tokens_reconciled:
                # Release full reservation on failure/cancellation (no reconcile was called)
                await governor.release_tokens(
                    self.agent_id, reserved_tokens,
                    task_id=self._current_task_id,
                    role=self.agent_role,
                    model_alias=self.model_alias,
                )

    # ------------------------------------------------------------------
    # Parse model response
    # ------------------------------------------------------------------

    def _parse_model_response(self, response: ModelResponse) -> ParsedAction:
        """Parse a model response into a structured action.

        Checks response.tool_calls first (LiteLLM tool-calling protocol),
        then falls back to ActionParser.parse() on content.
        """
        # LiteLLM native tool calls take precedence
        print(f"  [PARSE_MODEL] response.tool_calls={response.tool_calls}, type={type(response.tool_calls)}, len={len(response.tool_calls) if response.tool_calls else 'N/A'}")
        if response.tool_calls:
            tc = response.tool_calls[0]
            try:
                arguments = json.loads(tc.arguments) if isinstance(tc.arguments, str) else tc.arguments
            except (json.JSONDecodeError, TypeError):
                arguments = {}
            return ParsedAction(
                action_type=ActionType.TOOL_INVOCATION,
                tool_invocation=ToolInvocation(
                    tool_name=tc.original_name or tc.function_name,
                    arguments=arguments if isinstance(arguments, dict) else {},
                    reason="",
                ),
                raw_content=response.content or "",
            )

        return self._action_parser.parse(response.content or "")

    # ------------------------------------------------------------------
    # Tool execution (M2: ResourceTracker integration)
    # ------------------------------------------------------------------

    async def _execute_tool(
        self,
        tool_invocation,
    ) -> dict[str, Any]:
        """Execute a tool through ModularMCP with resource tracking.

        Tool execution capacity is reserved and released by ModularMCP
        (via ResourceGovernor). AgentRuntime does not perform a separate
        tracker-based reservation to avoid double reservation.
        """
        if self.modular_mcp is None:
            return {"error": {"code": "not_found", "message": "ModularMCP not configured"}}

        print(f"  [AGENT_RUNTIME] Executing tool: {tool_invocation.tool_name}, args_keys={list(tool_invocation.arguments.keys()) if tool_invocation.arguments else {}}")
        try:
            # Task-scoped workspace: run bash in the project folder and pass
            # the workspace root to workspace tools.
            if self.workspace_root and tool_invocation.tool_name == "bash.execute":
                from arrc.mcp.modular_server import _bash_result_to_dict

                executor = BashExecutor(
                    agent_id=self.agent_id,
                    workspace=self.workspace_root,
                )
                args = tool_invocation.arguments or {}
                result = await executor.execute(
                    command=args.get("command", ""),
                    args=args.get("args") or [],
                    cwd=args.get("cwd"),
                    env=args.get("env"),
                    timeout=args.get("timeout", 30.0),
                    async_mode=bool(args.get("async_mode", False)),
                )
                self._tool_calls += 1
                return _bash_result_to_dict(result)

            params = dict(tool_invocation.arguments or {})
            if self.workspace_root and tool_invocation.tool_name.startswith("workspace."):
                params["_workspace_root"] = self.workspace_root

            invoke = self.modular_mcp.invoke_tool(
                module_id="arrc-workspace",
                tool_name=tool_invocation.tool_name,
                params=params,
                agent_id=self.agent_id,
                agent_role=self.agent_role,
            )
            if self.tool_timeout_seconds is not None:
                result = await asyncio.wait_for(
                    invoke, timeout=self.tool_timeout_seconds
                )
            else:
                result = await invoke

            self._tool_calls += 1
            return result

        except asyncio.TimeoutError as exc:
            logger.warning(
                "Tool execution timed out",
                extra={
                    "component": "agent_runtime",
                    "agent_id": self.agent_id,
                    "tool": getattr(tool_invocation, "tool_name", "unknown"),
                    "timeout_seconds": self.tool_timeout_seconds,
                },
            )
            return {
                "error": {
                    "code": "tool_timeout",
                    "message": (
                        f"Tool {getattr(tool_invocation, 'tool_name', 'unknown')} "
                        f"timed out after {self.tool_timeout_seconds}s"
                    ),
                }
            }
        except Exception as exc:  # pragma: no cover - defensive
            logger.error(
                "Tool execution error",
                extra={
                    "component": "agent_runtime",
                    "agent_id": self.agent_id,
                    "tool": getattr(tool_invocation, "tool_name", "unknown"),
                    "error": str(exc),
                },
            )
            return {"error": {"code": "execution_error", "message": str(exc)}}

    # ------------------------------------------------------------------
    # Artifact creation (M1 wired)
    # ------------------------------------------------------------------

    def _maybe_create_artifact(
        self,
        task,
        tool_name: str,
        tool_result: dict[str, Any],
        tool_arguments: dict[str, Any] | None = None,
    ) -> None:
        """Create an artifact from a successful file-writing tool result."""
        if self._artifact_manager is None:
            return
        if tool_name not in ("bash.execute", "workspace.write_file"):
            return
        if not tool_result.get("success"):
            return

        # Determine relative path from tool result or arguments
        rel_path = tool_result.get("path", "")
        if not rel_path and tool_arguments:
            args = tool_arguments.get("args", [])
            command = tool_arguments.get("command", "")
            if tool_name == "bash.execute":
                for i, arg in enumerate(args):
                    if arg in (">", ">>") and i + 1 < len(args):
                        rel_path = args[i + 1]
                        break
                    if arg.startswith(">") and len(arg) > 1:
                        rel_path = arg[1:]
                        break
                if not rel_path and ">" in command:
                    parts = command.split(">", 1)
                    rel_path = parts[1].strip() if len(parts) > 1 else ""
            elif tool_name == "workspace.write_file":
                rel_path = tool_arguments.get("path", "")

        if not rel_path:
            return

        # Extract content if available
        content = tool_result.get("content", "")
        if not content and tool_name == "bash.execute":
            content = tool_result.get("output", "")
        if not content and tool_name == "workspace.write_file" and tool_arguments:
            content = tool_arguments.get("content", "")

        if not content:
            return

        try:
            artifact = self._artifact_manager.create_artifact(
                task_id=task.task_id,
                producing_agent_id=self.agent_id,
                artifact_type="source_file" if tool_name == "bash.execute" else "document",
                relative_path=rel_path,
                content=content,
                metadata={"tool": tool_name, "agent_role": self.agent_role},
                overwrite=True,
            )
            self._artifacts.append(artifact.to_dict())
            if task.deliverable_refs is None:
                task.deliverable_refs = []
            if artifact.artifact_id not in task.deliverable_refs:
                task.deliverable_refs.append(artifact.artifact_id)
        except ValueError:
            pass

    # ------------------------------------------------------------------
    # Execution trace recording
    # ------------------------------------------------------------------

    def _record_execution_trace(
        self,
        execution_id: str,
        iteration: int,
        agent_id: str,
        task_id: str,
        model_used: str,
        action_requested: dict[str, Any],
        tool_result: dict[str, Any] | None = None,
    ) -> None:
        """Record an execution trace to SQLite and in-memory list."""
        trace = {
            "trace_id": f"trace-{id(action_requested)}",
            "execution_id": execution_id,
            "iteration": iteration,
            "agent_id": agent_id,
            "task_id": task_id,
            "model_used": model_used,
            "action_requested": action_requested,
            "tool_result": tool_result,
            "start_timestamp": datetime.now(timezone.utc).isoformat(),
            "final_status": "running",
        }
        self._traces.append(trace)

        if self.trace_store is not None:
            try:
                et = ExecutionTrace(
                    trace_id=trace["trace_id"],
                    execution_id=execution_id,
                    iteration=iteration,
                    agent_id=agent_id,
                    task_id=task_id,
                    model_used=model_used,
                    action_requested=action_requested,
                    tool_result=tool_result,
                    start_timestamp=trace["start_timestamp"],
                    final_status="running",
                )
                self.trace_store.record_trace(et)
            except Exception as exc:  # pragma: no cover - defensive
                logger.debug(
                    "Trace persistence skipped",
                    extra={"component": "agent_runtime", "error": str(exc)},
                )

    # ------------------------------------------------------------------
    # Result building
    # ------------------------------------------------------------------

    def _build_result(
        self,
        execution_id: str,
        status: str,
        iterations: int,
        model_requests: int,
        tool_calls: int,
        total_latency_ms: float,
        final_content: str | None = None,
        artifacts: list[dict[str, Any]] | None = None,
        traces: list[dict[str, Any]] | None = None,
        error: str | None = None,
    ) -> ExecutionResult:
        """Build an ExecutionResult."""
        return ExecutionResult(
            execution_id=execution_id,
            agent_id=self.agent_id,
            task_id=self._current_task_id or "",
            status=status,
            iterations=iterations,
            model_requests=model_requests,
            tool_calls=tool_calls,
            total_latency_ms=total_latency_ms,
            final_content=final_content,
            artifacts=artifacts or [],
            error=error,
            traces=traces or self._traces,
        )

    # ------------------------------------------------------------------
    # Main execution loop
    # ------------------------------------------------------------------

    async def execute_task(
        self,
        task,
        tools: list[dict[str, Any]] | None = None,
    ) -> ExecutionResult:
        """Execute a task through the agent runtime loop.

        Args:
            task: The task to execute
            tools: Available tool definitions

        Returns:
            ExecutionResult with final status, outputs, and traces
        """
        self._current_task_id = task.task_id
        self._correlation_id = getattr(task, "correlation_id", "") or ""
        self._execution_id = new_execution_id()
        self._counter += 1
        self._cancelled = False

        # Use provided tools or fall back to instance tools
        active_tools = tools if tools is not None else self._tools

        # Reset context manager for this task
        self._context_manager.clear()

        # Build initial context
        context = self._build_context(task, iteration=0)

        # Track execution
        start_time = time.monotonic()
        iterations = 0
        model_requests = 0
        tool_calls = 0
        total_latency_ms = 0.0
        final_content = None

        # Main execution loop
        while iterations < self.max_iterations:
            iterations += 1
            print(f"  [AGENT_RUNTIME] Iteration {iterations}/{self.max_iterations}, agent={self.agent_id}")

            # Check cancellation
            if self._cancelled:
                return self._build_result(
                    self._execution_id, "cancelled", iterations, model_requests,
                    tool_calls, total_latency_ms, final_content=None,
                    error="Execution cancelled",
                )

            # Check deadline
            elapsed = time.monotonic() - start_time
            if elapsed >= self.max_execution_seconds:
                return self._build_result(
                    self._execution_id, "timed_out", iterations, model_requests,
                    tool_calls, total_latency_ms, final_content=None,
                    error="Execution deadline exceeded",
                )

            # Check model request budget
            if model_requests >= self.max_model_requests:
                return self._build_result(
                    self._execution_id, "budget_exhausted", iterations,
                    model_requests, tool_calls, total_latency_ms,
                    final_content=None,
                    error="Model request budget exhausted",
                )

            # Check for new messages (M3: bounded polling)
            new_messages = await self._check_and_feed_messages()
            if new_messages:
                logger.debug(
                    "New messages fed to agent context",
                    extra={"component": "agent_runtime", "agent_id": self.agent_id, "count": len(new_messages)},
                )

            # Build context for model request (bounded, M2)
            context = self._build_context(task, iterations)

            # Request model completion (resource-tracked, M2)
            try:
                response = await self._request_model(
                    context=context,
                    tools=active_tools,
                )
            except ModelError as exc:
                logger.error(
                    "Model request failed",
                    extra={
                        "component": "agent_runtime",
                        "agent_id": self.agent_id,
                        "task_id": task.task_id,
                        "error": str(exc),
                    },
                )
                return self._build_result(
                    self._execution_id, "failed", iterations, model_requests,
                    tool_calls, total_latency_ms, final_content=None,
                    error=f"Model request failed: {exc.message}",
                )
            except Exception as exc:
                logger.error(
                    "Model request failed",
                    extra={
                        "component": "agent_runtime",
                        "agent_id": self.agent_id,
                        "task_id": task.task_id,
                        "error": str(exc),
                    },
                )
                return self._build_result(
                    self._execution_id, "failed", iterations, model_requests,
                    tool_calls, total_latency_ms, final_content=None,
                    error=f"Model request failed: {exc}",
                )

            response, model_used = response
            model_requests += 1
            total_latency_ms += response.latency_ms

            # Record model request trace
            self._record_execution_trace(
                execution_id=self._execution_id,
                iteration=iterations,
                agent_id=self.agent_id,
                task_id=task.task_id,
                model_used=model_used,
                action_requested={
                    "type": "model_request",
                    "messages_count": len(context),
                    "has_tools": active_tools is not None and len(active_tools) > 0,
                },
            )

            # Parse model response into action
            parsed = self._parse_model_response(response)
            print(f"  [AGENT_RUNTIME] Parsed action_type: {parsed.action_type}, tool_calls={len(response.tool_calls)}")

            # A response with empty final content but tool calls is a reasoning
            # model requesting action — execute the tool calls rather than
            # discarding them. Only treat as incomplete when there is nothing
            # to act on (no tool calls and no final content).
            if response.is_incomplete and not response.tool_calls:
                logger.warning(
                    "Model response incomplete (empty final content)",
                    extra={
                        "component": "agent_runtime",
                        "agent_id": self.agent_id,
                        "task_id": task.task_id,
                        "finish_reason": response.finish_reason,
                    },
                )
                # Continue iterating to allow another attempt, up to max.
                if iterations >= self.max_iterations:
                    return self._build_result(
                        self._execution_id, "failed", iterations, model_requests,
                        tool_calls, total_latency_ms, final_content=None,
                        error="Model response incomplete: no final content",
                    )
                continue

            if parsed.action_type == ActionType.FINAL_RESPONSE:
                # Task complete
                final_content = parsed.final_response.content if parsed.final_response else ""
                break

            elif parsed.action_type == ActionType.TOOL_INVOCATION:
                # Execute tool through ModularMCP (resource-tracked, M2)
                tool_result = await self._execute_tool(parsed.tool_invocation)
                tool_calls += 1

                # Feed tool result back to model as context
                self._add_tool_result_to_context(
                    parsed.tool_invocation.tool_call_id if hasattr(parsed.tool_invocation, "tool_call_id") else "",
                    tool_result,
                )

                # Create artifact from file-writing tool results
                self._maybe_create_artifact(
                    task, parsed.tool_invocation.tool_name, tool_result,
                    parsed.tool_invocation.arguments,
                )

                # Record tool execution trace
                self._record_execution_trace(
                    execution_id=self._execution_id,
                    iteration=iterations,
                    agent_id=self.agent_id,
                    task_id=task.task_id,
                    model_used=model_used,
                    action_requested={
                        "tool": parsed.tool_invocation.tool_name,
                        "arguments": parsed.tool_invocation.arguments,
                        "reason": parsed.tool_invocation.reason,
                    },
                    tool_result=tool_result,
                )

                if tool_result.get("status") == "failed" or "error" in tool_result:
                    # Tool execution failed, feed error back to model
                    error_msg = tool_result.get("error", tool_result.get("message", "Unknown tool error"))
                    if isinstance(error_msg, dict):
                        error_msg = error_msg.get("message", str(error_msg))
                    context.append({
                        "role": "tool",
                        "tool_call_id": getattr(parsed.tool_invocation, "tool_call_id", ""),
                        "content": f"Error: {error_msg}",
                    })
                else:
                    context.append({
                        "role": "tool",
                        "tool_call_id": getattr(parsed.tool_invocation, "tool_call_id", ""),
                        "content": self._format_tool_result_for_model(tool_result),
                    })

            # If we reach here without a final response, something went wrong
        if final_content is None:
            error = "Agent execution ended without final response"
            status = "budget_exhausted" if iterations >= self.max_iterations else "failed"
            return self._build_result(
                self._execution_id, status, iterations, model_requests,
                tool_calls, total_latency_ms, final_content=None,
                error=error,
            )

        return self._build_result(
            self._execution_id, "success", iterations, model_requests,
            tool_calls, total_latency_ms,
            final_content=final_content,
            artifacts=self._artifacts,
            traces=self._traces,
        )

    # ------------------------------------------------------------------
    # Tool result formatting
    # ------------------------------------------------------------------

    @staticmethod
    def _format_tool_result_for_model(tool_result: dict[str, Any]) -> str:
        """Format a tool result for feeding back to the model."""
        return json.dumps(tool_result)
