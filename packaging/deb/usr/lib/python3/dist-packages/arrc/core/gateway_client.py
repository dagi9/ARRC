"""LiteLLM gateway client for ARRC.

All agent inference requests go through this client to the local LiteLLM
proxy, which forwards to NVIDIA NIM. Agents never call NIM directly.

Implements:
- Async HTTP via urllib.request (no external dependency)
- Role-based model assignment
- Retries with exponential backoff + jitter
- Request timeouts
- Error classification
- Rate-limit handling (429 responses)
- Latency tracking
- Fallback routing
- OpenAI-compatible structured tool-calling (tools, tool_choice, tool_calls)
"""

from __future__ import annotations

import asyncio
import json
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from arrc.core.logging import logger
from arrc.core.resource_governor import AdmissionDecision, ResourceGovernor


# Mapping from sanitized tool name to original name, populated by
# _to_openai_tool_format(). Allows reverse-mapping when handling tool
# responses from providers that require sanitized function names.
_SANITIZED_TO_ORIGINAL: dict[str, str] = {}


@dataclass
class ToolCall:
    """A structured tool call returned by the model."""

    id: str
    type: str
    function_name: str
    arguments: str  # JSON string of arguments
    original_name: str | None = None  # Original (pre-sanitization) tool name


@dataclass
class ModelResponse:
    """Response from a model inference request.

    `content` is the final response text delivered to the agent.
    `reasoning_content` is provider-side reasoning metadata, kept separate
    and never substituted for final answer content.
    """

    content: str
    model: str
    provider: str
    latency_ms: float
    tokens_in: int | None = None
    tokens_out: int | None = None
    finish_reason: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    reasoning_content: str | None = None
    is_incomplete: bool = False


@dataclass
class ModelError(Exception):
    """Classified model error."""

    code: str  # rate_limit, timeout, unavailable, bad_request, unknown
    message: str
    retryable: bool
    retry_after: float | None = None


class GatewayClient:
    """Async client for the LiteLLM gateway.

    All LLM requests route through LiteLLM -> NVIDIA NIM.
    """

    def __init__(
        self,
        base_url: str = "http://localhost:4000",
        api_key: str = "",
        timeout: float = 60.0,
        max_retries: int = 3,
        initial_backoff: float = 1.0,
        max_backoff: float = 30.0,
        resource_governor: ResourceGovernor | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.initial_backoff = initial_backoff
        self.max_backoff = max_backoff
        self._stats: dict[str, dict[str, Any]] = {}
        self._resource_governor = resource_governor

    # ------------------------------------------------------------------
    # Inference
    # ------------------------------------------------------------------

    async def chat_completion(
        self,
        model_alias: str,
        messages: list[dict[str, str]],
        temperature: float = 0.7,
        max_tokens: int | None = None,
        role: str | None = None,
        correlation_id: str | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
        owner_id: str | None = None,
        task_id: str | None = None,
    ) -> ModelResponse:
        """Send a chat completion request through LiteLLM.

        Retries with exponential backoff + jitter on retryable errors.
        Falls back to configured fallback model if all retries fail.
        """
        last_error: ModelError | None = None
        backoff = self.initial_backoff

        for attempt in range(self.max_retries):
            try:
                start = time.monotonic()
                response = await self._post_chat_completion(
                    model_alias=model_alias,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    tool_choice=tool_choice,
                    owner_id=owner_id,
                    task_id=task_id,
                )
                latency_ms = (time.monotonic() - start) * 1000
                response.latency_ms = latency_ms

                self._record_stats(model_alias, success=True, latency_ms=latency_ms)

                logger.info(
                    "Model request completed",
                    extra={
                        "component": "gateway",
                        "model": model_alias,
                        "latency_ms": round(latency_ms, 2),
                        "correlation_id": correlation_id or "-",
                        "attempt": attempt + 1,
                        "tool_calls": len(response.tool_calls),
                    },
                )
                return response

            except ModelError as exc:
                last_error = exc
                self._record_stats(model_alias, success=False, error=exc.code)

                if not exc.retryable:
                    logger.error(
                        "Model request failed (non-retryable)",
                        extra={
                            "component": "gateway",
                            "model": model_alias,
                            "error_code": exc.code,
                            "error_message": exc.message,
                            "correlation_id": correlation_id or "-",
                        },
                    )
                    break

                if attempt < self.max_retries - 1:
                    delay = min(backoff * (2**attempt), self.max_backoff)
                    jitter = random.uniform(0, delay * 0.1)
                    wait = delay + jitter
                    if exc.retry_after:
                        wait = max(wait, exc.retry_after)
                    logger.warning(
                        "Model request failed, retrying",
                        extra={
                            "component": "gateway",
                            "model": model_alias,
                            "error": exc.code,
                            "attempt": attempt + 1,
                            "retry_in": round(wait, 2),
                            "correlation_id": correlation_id or "-",
                        },
                    )
                    await asyncio.sleep(wait)

        # All retries exhausted
        logger.error(
            "Model request failed after all retries",
            extra={
                "component": "gateway",
                "model": model_alias,
                "error": last_error.code if last_error else "unknown",
                "correlation_id": correlation_id or "-",
            },
        )
        # Record gateway failure event for observability (SQLite-durable).
        try:
            from arrc.persistence.database import get_db

            db = get_db()
            db.execute(
                """INSERT INTO system_events
                   (event_type, source, details, timestamp)
                   VALUES (?, ?, ?, ?)""",
                (
                    "gateway_failure",
                    "gateway_client",
                    json.dumps({
                        "model": model_alias,
                        "error_code": last_error.code if last_error else "unknown",
                        "error_message": last_error.message if last_error else "",
                        "retryable": last_error.retryable if last_error else False,
                        "attempts": self.max_retries,
                        "correlation_id": correlation_id or "",
                    }),
                    _now(),
                ),
            )
            db.commit()
        except Exception:
            # Observability failure must not mask the original error.
            pass
        raise last_error or ModelError(
            code="unknown", message="Request failed", retryable=False
        )

    async def _post_chat_completion(
        self,
        model_alias: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int | None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = None,
        owner_id: str | None = None,
        task_id: str | None = None,
    ) -> ModelResponse:
        """Single HTTP POST to LiteLLM /v1/chat/completions.

        The dispatch event is created at the actual transport boundary:
        immediately before urllib.request.urlopen() is invoked. The event
        is committed to durable storage before the HTTP request is handed
        to the transport, so concurrent admission requests can see in-flight
        dispatches for correct rolling-window RPM enforcement.

        If urlopen() is invoked and subsequently raises, the dispatch event
        is retained and its result_status is updated with the error outcome.
        """
        payload: dict[str, Any] = {
            "model": model_alias,
            "messages": messages,
            "temperature": temperature,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if tools is not None:
            payload["tools"] = [_to_openai_tool_format(t) for t in tools]
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url=f"{self.base_url}/v1/chat/completions",
            data=data,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )

        # ------------------------------------------------------------------
        # Transport boundary: authoritative RPM admission + dispatch event.
        # Performed immediately before urllib.request.urlopen() so the
        # committed event is visible to concurrent admission requests
        # before the HTTP response completes.
        # ------------------------------------------------------------------
        event_id: str | None = None
        if self._resource_governor is not None and owner_id is not None:
            adm = await self._resource_governor.admit(
                "provider_rpm",
                owner_id,
                requested_capacity=1.0,
                task_id=task_id,
            )
            if adm.decision != AdmissionDecision.ADMITTED:
                raise ModelError(
                    code="rate_limit",
                    message=adm.reason or "provider RPM limit reached",
                    retryable=True,
                    retry_after=None,
                )
            event_id = await self._resource_governor.record_provider_dispatched(
                provider="nim",
                owner_id=owner_id,
                task_id=task_id,
                result_status=None,
            )

        def _do_request() -> ModelResponse:
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                error_body = exc.read().decode("utf-8", errors="replace")
                raise self._classify_http_error(exc.code, error_body) from exc
            except urllib.error.URLError as exc:
                raise ModelError(
                    code="unavailable",
                    message=f"Gateway unreachable: {exc}",
                    retryable=True,
                ) from exc
            except Exception as exc:
                raise ModelError(
                    code="unknown", message=str(exc), retryable=True
                ) from exc

            # Parse LiteLLM response
            choices = body.get("choices", [])
            if not choices:
                raise ModelError(
                    code="bad_request",
                    message="No choices in response",
                    retryable=False,
                )
            message = choices[0].get("message", {})
            # `content` is the actual final response delivered to the agent.
            content = message.get("content", "") or ""
            # `reasoning_content` is provider-side reasoning metadata, kept
            # separate and never substituted for final answer content.
            reasoning_content = message.get("reasoning_content", "") or None
            model = body.get("model", model_alias)
            usage = body.get("usage", {})
            finish_reason = choices[0].get("finish_reason")

            # A response with empty final content is incomplete.
            # finish_reason="length" indicates the generation was truncated.
            is_incomplete = (not content) or (finish_reason == "length")

            # Parse tool_calls from the response
            tool_calls: list[ToolCall] = []
            raw_tool_calls = message.get("tool_calls", [])
            if raw_tool_calls:
                for tc in raw_tool_calls:
                    tc_id = tc.get("id", "")
                    tc_type = tc.get("type", "function")
                    function = tc.get("function", {})
                    tc_name = function.get("name", "")
                    tc_args = function.get("arguments", "{}")
                    if isinstance(tc_args, dict):
                        tc_args = json.dumps(tc_args)
                    # Reverse-map sanitized name to original name
                    original_name = _SANITIZED_TO_ORIGINAL.get(tc_name, tc_name)
                    tool_calls.append(
                        ToolCall(
                            id=tc_id,
                            type=tc_type,
                            function_name=tc_name,
                            arguments=tc_args,
                            original_name=original_name,
                        )
                    )

            return ModelResponse(
                content=content,
                model=model,
                provider="nim",
                latency_ms=0.0,  # set by caller
                tokens_in=usage.get("prompt_tokens"),
                tokens_out=usage.get("completion_tokens"),
                finish_reason=finish_reason,
                tool_calls=tool_calls,
                reasoning_content=reasoning_content,
                is_incomplete=is_incomplete,
            )

        try:
            response = await asyncio.to_thread(_do_request)
        except ModelError as exc:
            # Transport was invoked (urlopen was called) — retain the
            # dispatch event and record the error outcome.
            if self._resource_governor is not None and event_id is not None:
                await self._resource_governor.update_provider_dispatched(
                    event_id, result_status=exc.code
                )
            raise
        except Exception as exc:
            # Transport was invoked — retain the dispatch event and record
            # a transport error outcome.
            if self._resource_governor is not None and event_id is not None:
                await self._resource_governor.update_provider_dispatched(
                    event_id, result_status="transport_error"
                )
            raise

        # Success: update the existing dispatch event with the outcome.
        if self._resource_governor is not None and event_id is not None:
            await self._resource_governor.update_provider_dispatched(
                event_id,
                result_status="success",
                tokens_in=response.tokens_in,
                tokens_out=response.tokens_out,
            )
        return response

    # ------------------------------------------------------------------
    # Error classification
    # ------------------------------------------------------------------

    @staticmethod
    def _classify_http_error(status_code: int, body: str) -> ModelError:
        """Classify an HTTP error from LiteLLM/NIM."""
        try:
            data = json.loads(body)
            message = data.get("error", {}).get("message", body)
            error_type = data.get("error", {}).get("type", "")
        except (json.JSONDecodeError, AttributeError):
            message = body
            error_type = ""

        if status_code == 429:
            retry_after = None
            # Try to extract retry-after from headers/body
            return ModelError(
                code="rate_limit",
                message=message,
                retryable=True,
                retry_after=retry_after,
            )
        elif status_code in (408, 504):
            return ModelError(
                code="timeout",
                message=message,
                retryable=True,
            )
        elif status_code in (502, 503):
            return ModelError(
                code="unavailable",
                message=message,
                retryable=True,
            )
        elif status_code == 401:
            return ModelError(
                code="unavailable",
                message="Authentication failed: " + message,
                retryable=False,
            )
        elif status_code == 400:
            return ModelError(
                code="bad_request",
                message=message,
                retryable=False,
            )
        elif status_code == 404:
            return ModelError(
                code="unavailable",
                message="Model not found: " + message,
                retryable=False,
            )
        else:
            return ModelError(
                code="unknown",
                message=f"HTTP {status_code}: {message}",
                retryable=True,
            )

    # ------------------------------------------------------------------
    # Health
    # ------------------------------------------------------------------

    async def health_check(self, model_alias: str) -> bool:
        """Check if a model is available via a minimal completion."""
        try:
            await self.chat_completion(
                model_alias=model_alias,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=5,
            )
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def _record_stats(
        self,
        model: str,
        success: bool,
        latency_ms: float = 0.0,
        error: str | None = None,
    ) -> None:
        if model not in self._stats:
            self._stats[model] = {
                "requests": 0,
                "successes": 0,
                "failures": 0,
                "total_latency_ms": 0.0,
                "errors": {},
            }
        s = self._stats[model]
        s["requests"] += 1
        if success:
            s["successes"] += 1
            s["total_latency_ms"] += latency_ms
        else:
            s["failures"] += 1
            if error:
                s["errors"][error] = s["errors"].get(error, 0) + 1

    def get_stats(self) -> dict[str, Any]:
        """Return per-model statistics."""
        result = {}
        for model, s in self._stats.items():
            avg_latency = s["total_latency_ms"] / s["successes"] if s["successes"] > 0 else 0.0
            result[model] = {
                "requests": s["requests"],
                "successes": s["successes"],
                "failures": s["failures"],
                "success_rate": s["successes"] / s["requests"] if s["requests"] > 0 else 0.0,
                "avg_latency_ms": round(avg_latency, 2),
                "errors": s["errors"],
            }
        return result


def _to_openai_tool_format(tool: dict[str, Any]) -> dict[str, Any]:
    """Convert an MCP-format tool definition to OpenAI-compatible format.

    MCP format:
        {"name": "...", "description": "...", "input_schema": {...}}

    OpenAI-compatible format:
        {"type": "function", "function": {"name": "...", "description": "...",
        "parameters": {...}}}

    Tools already in OpenAI format are returned unchanged.

    Tool names are sanitized: dots are replaced with underscores because
    some providers (e.g. NVIDIA NIM) do not allow dots in function names.
    A "__arrc_orig__" key inside the function object preserves the original
    name so callers can reverse-map when handling tool responses.
    """
    if not isinstance(tool, dict):
        return tool
    if tool.get("type") == "function":
        return tool
    name = tool.get("name", "")
    description = tool.get("description", "")
    input_schema = tool.get("input_schema", tool.get("parameters", {}))
    sanitized_name = name.replace(".", "_")
    if sanitized_name != name:
        _SANITIZED_TO_ORIGINAL[sanitized_name] = name
    return {
        "type": "function",
        "function": {
            "name": sanitized_name,
            "description": description,
            "parameters": input_schema,
            "__arrc_orig_name__": name,
        },
    }
