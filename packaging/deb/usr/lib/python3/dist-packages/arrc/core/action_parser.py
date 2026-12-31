"""Action parser for ARRC Agent Runtime.

Parses model output into structured actions:
- tool_invocation: request to call a specific tool with arguments
- final_response: the agent's final answer to the task

A valid model action must be one of these two types. Arbitrary prose
is not treated as executable.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ActionType(str, Enum):
    TOOL_INVOCATION = "tool_invocation"
    FINAL_RESPONSE = "final_response"
    MALFORMED = "malformed"


@dataclass
class ToolInvocation:
    """A structured tool invocation requested by the model."""

    tool_name: str
    arguments: dict[str, Any]
    reason: str


@dataclass
class FinalResponse:
    """The agent's final answer to the task."""

    content: str


@dataclass
class ParsedAction:
    """Result of parsing a model response into a structured action."""

    action_type: ActionType
    tool_invocation: ToolInvocation | None = None
    final_response: FinalResponse | None = None
    raw_content: str = ""
    parse_error: str | None = None

    def is_valid(self) -> bool:
        return self.action_type != ActionType.MALFORMED


class ActionParser:
    """Parses model responses into structured actions.

    Supports two formats:
    1. JSON action blocks: {"action": "tool_invocation", "tool_name": "...", "arguments": {...}, "reason": "..."}
    2. JSON action blocks: {"action": "final_response", "content": "..."}

    Falls back to treating the entire response as a final_response if no
    valid JSON action block is found.
    """

    # Pattern to find JSON objects in the response
    _json_pattern = re.compile(r"\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", re.DOTALL)

    def parse(self, raw_content: str) -> ParsedAction:
        """Parse a model response into a structured action."""
        self._last_raw = raw_content

        # Try to find and parse JSON action blocks
        json_candidates = self._extract_json_candidates(raw_content)
        found_valid = False
        for candidate in json_candidates:
            parsed = self._try_parse_action(candidate)
            if parsed is not None and parsed.is_valid():
                return parsed
            if parsed is not None and not parsed.is_valid():
                found_valid = True  # JSON was found but action was invalid

        # If we found JSON but no valid action, return MALFORMED
        if found_valid:
            return ParsedAction(
                action_type=ActionType.MALFORMED,
                raw_content=raw_content,
                parse_error="No valid action found in JSON response",
            )

        # Fallback: treat entire response as a final response (plain text)
        stripped = raw_content.strip()
        if stripped:
            return ParsedAction(
                action_type=ActionType.FINAL_RESPONSE,
                final_response=FinalResponse(content=stripped),
                raw_content=raw_content,
            )

        return ParsedAction(
            action_type=ActionType.MALFORMED,
            raw_content=raw_content,
            parse_error="Empty or unparseable response",
        )

    def _extract_json_candidates(self, text: str) -> list[str]:
        """Extract potential JSON objects from text."""
        candidates = []
        for match in self._json_pattern.finditer(text):
            candidates.append(match.group())
        return candidates

    def _try_parse_action(self, candidate: str) -> ParsedAction | None:
        """Try to parse a JSON candidate as an action."""
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            return None

        if not isinstance(data, dict):
            return None

        action_type = data.get("action", "").strip().lower()

        if action_type == "tool_invocation":
            tool_name = data.get("tool_name", "").strip()
            arguments = data.get("arguments", {})
            reason = data.get("reason", "").strip()

            if not tool_name:
                return ParsedAction(
                    action_type=ActionType.MALFORMED,
                    raw_content=candidate,
                    parse_error="tool_invocation missing tool_name",
                )
            if not isinstance(arguments, dict):
                return ParsedAction(
                    action_type=ActionType.MALFORMED,
                    raw_content=candidate,
                    parse_error="arguments must be an object",
                )

            return ParsedAction(
                action_type=ActionType.TOOL_INVOCATION,
                tool_invocation=ToolInvocation(
                    tool_name=tool_name,
                    arguments=arguments,
                    reason=reason,
                ),
                raw_content=candidate,
            )

        if action_type == "final_response":
            content = data.get("content", "").strip()
            return ParsedAction(
                action_type=ActionType.FINAL_RESPONSE,
                final_response=FinalResponse(content=content),
                raw_content=candidate,
            )

        # Unknown action type
        return ParsedAction(
            action_type=ActionType.MALFORMED,
            raw_content=candidate,
            parse_error=f"Unknown action type: {action_type}",
        )

    @staticmethod
    def format_tool_result_for_model(
        tool_name: str,
        result: dict[str, Any],
        is_error: bool = False,
    ) -> str:
        """Format a tool result for feeding back to the model."""
        status = "error" if is_error else "success"
        return json.dumps(
            {
                "tool": tool_name,
                "status": status,
                "result": result if not is_error else {"error": result.get("error", str(result))},
            },
            indent=2,
        )

    @staticmethod
    def format_final_response_for_model(content: str) -> str:
        """Format a final response for the model to acknowledge."""
        return json.dumps(
            {
                "action": "final_response",
                "content": content,
            },
            indent=2,
        )
