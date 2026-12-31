"""Context Management for ARRC 2.1.

Manages bounded context for agent model requests. Instead of passing the
entire execution history into every model request, uses a sliding window
with optional summarization to keep context within token limits.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ContextEntry:
    """A single entry in the conversation context."""

    role: str  # system, user, assistant, tool
    content: str
    tool_call_id: str | None = None
    timestamp: str = field(default_factory=lambda: __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat())


class ContextManager:
    """Manages bounded context for agent model requests.

    Uses a sliding window to keep the most recent messages while
    preserving the system prompt. Optionally summarizes older messages
    to reduce token usage.
    """

    def __init__(
        self,
        max_messages: int = 20,
        max_tokens: int = 8000,
        system_prompt: str | None = None,
    ) -> None:
        self.max_messages = max_messages
        self.max_tokens = max_tokens
        self.system_prompt = system_prompt or ""
        self._entries: list[ContextEntry] = []

    def add_system(self, content: str) -> None:
        """Add or replace the system prompt."""
        self.system_prompt = content
        # Remove existing system entries and add new one at front
        self._entries = [e for e in self._entries if e.role != "system"]
        self._entries.insert(0, ContextEntry(role="system", content=content))

    def add_user(self, content: str, tool_call_id: str | None = None) -> None:
        """Add a user message."""
        self._entries.append(ContextEntry(role="user", content=content, tool_call_id=tool_call_id))

    def add_assistant(self, content: str, tool_call_id: str | None = None) -> None:
        """Add an assistant message."""
        self._entries.append(ContextEntry(role="assistant", content=content, tool_call_id=tool_call_id))

    def add_tool(self, content: str, tool_call_id: str) -> None:
        """Add a tool result message."""
        self._entries.append(ContextEntry(role="tool", content=content, tool_call_id=tool_call_id))

    def get_messages(self) -> list[dict[str, str]]:
        """Get the context as a list of message dicts for the model.

        Applies sliding window: keeps system prompt + most recent messages
        within the message and token limits.
        """
        messages: list[dict[str, str]] = []

        # Always include system prompt first
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})

        # Add non-system entries, bounded by max_messages (subtracting system)
        non_system = [e for e in self._entries if e.role != "system"]
        available_slots = max(0, self.max_messages - (1 if self.system_prompt else 0))
        window = non_system[-available_slots:] if available_slots > 0 else non_system

        for entry in window:
            msg: dict[str, str] = {"role": entry.role, "content": entry.content}
            if entry.tool_call_id:
                msg["tool_call_id"] = entry.tool_call_id
            messages.append(msg)

        return messages

    def estimate_tokens(self) -> int:
        """Rough token estimate (4 chars per token)."""
        total = len(self.system_prompt)
        for entry in self._entries:
            if entry.role == "system":
                continue  # Already counted in system_prompt
            total += len(entry.content)
        return total // 4

    def is_within_limits(self) -> bool:
        """Check if context is within token limits."""
        return self.estimate_tokens() <= self.max_tokens

    def summarize_older_entries(self, keep_recent: int = 5) -> str:
        """Summarize older entries into a single summary message.

        Returns the summary text.
        """
        if len(self._entries) <= keep_recent:
            return ""

        older = self._entries[:-keep_recent]
        recent = self._entries[-keep_recent:]

        # Build a simple summary
        summary_parts = []
        for entry in older:
            if entry.role == "tool":
                summary_parts.append(f"Tool result: {entry.content[:100]}...")
            elif entry.role == "assistant":
                summary_parts.append(f"Assistant: {entry.content[:100]}...")
            else:
                summary_parts.append(f"{entry.role}: {entry.content[:100]}...")

        summary = "Context summary: " + " | ".join(summary_parts)

        # Replace older entries with summary
        self._entries = [
            ContextEntry(role="system", content=f"Context summary: {summary}")
        ] + recent

        return summary

    def clear(self) -> None:
        """Clear all context entries."""
        self._entries = []
        self.system_prompt = ""

    @property
    def entry_count(self) -> int:
        """Return the number of context entries."""
        return len(self._entries)
