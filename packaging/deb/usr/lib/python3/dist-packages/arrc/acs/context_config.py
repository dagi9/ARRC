"""Agent Configuration System — Context Configuration.

Builds task-specific context for agents using PIS project intelligence,
bounding context size to avoid dumping entire repositories into agent
context windows.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    import hashlib

    return f"{prefix}-{hashlib.sha256(_now().encode()).hexdigest()[:12]}"


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class ContextSource:
    """A single context source for an agent."""

    source_type: str  # project_intelligence, task_spec, artifact, etc.
    source_id: str
    content_summary: str
    relevance_score: float  # 0.0-1.0
    max_tokens: int
    retrieved_at: str = field(default_factory=_now)


@dataclass
class ContextBundle:
    """A bounded context bundle assembled for an agent."""

    bundle_id: str
    agent_id: str
    task_id: Optional[str] = None
    total_tokens: int = 0
    token_budget: int = 8000
    sources: list[ContextSource] = field(default_factory=list)
    retrieval_strategy: str = "targeted"
    created_at: str = field(default_factory=_now)

    def is_within_budget(self) -> bool:
        return self.total_tokens <= self.token_budget

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle_id,
            "agent_id": self.agent_id,
            "task_id": self.task_id,
            "total_tokens": self.total_tokens,
            "token_budget": self.token_budget,
            "sources": [
                {
                    "source_type": s.source_type,
                    "source_id": s.source_id,
                    "content_summary": s.content_summary,
                    "relevance_score": s.relevance_score,
                    "max_tokens": s.max_tokens,
                }
                for s in self.sources
            ],
            "retrieval_strategy": self.retrieval_strategy,
            "created_at": self.created_at,
        }


# ---------------------------------------------------------------------------
# Context Builder
# ---------------------------------------------------------------------------


class ContextBuilder:
    """Builds bounded context bundles for agents using PIS intelligence."""

    def __init__(
        self,
        pis_api: Optional[Any] = None,
        default_token_budget: int = 8000,
    ) -> None:
        self.pis_api = pis_api
        self.default_token_budget = default_token_budget

    def build_context(
        self,
        agent_id: str,
        task_specification: Optional[dict[str, Any]] = None,
        project_id: Optional[str] = None,
        include_task_spec: bool = True,
        include_project_intelligence: bool = True,
        include_engineering_knowledge: bool = True,
        include_dependency_outputs: bool = True,
        context_budget: Optional[int] = None,
        retrieval_strategy: str = "targeted",
    ) -> ContextBundle:
        """Build a context bundle for an agent.

        Selects relevant context sources within the token budget, prioritizing
        task-specific and project-relevant information.
        """
        budget = context_budget or self.default_token_budget
        bundle = ContextBundle(
            bundle_id=_new_id("ctx"),
            agent_id=agent_id,
            task_id=task_specification.get("task_id") if task_specification else None,
            token_budget=budget,
            retrieval_strategy=retrieval_strategy,
        )

        # 1. Task specification context
        if include_task_spec and task_specification:
            task_content = self._summarize_task_spec(task_specification)
            task_tokens = self._estimate_tokens(task_content)
            if self._can_add(bundle, task_tokens):
                bundle.sources.append(
                    ContextSource(
                        source_type="task_specification",
                        source_id=task_specification.get("specification_id", "unknown"),
                        content_summary=task_content,
                        relevance_score=1.0,
                        max_tokens=task_tokens,
                    )
                )
                bundle.total_tokens += task_tokens

        # 2. Project intelligence from PIS
        if include_project_intelligence and project_id and self.pis_api is not None:
            try:
                context = self.pis_api.get_context_for_task(
                    project_id=__import__("arrc.engineering.identifiers", fromlist=["ProjectID"]).ProjectID(project_id),
                    objective=task_specification.get("original_objective", "") if task_specification else "",
                    context_budget=max(2000, budget // 3),
                )
                for fact in context.get("facts", [])[:5]:
                    fact_content = f"{fact.get('key', '')}: {fact.get('value', '')}"
                    fact_tokens = self._estimate_tokens(fact_content)
                    if self._can_add(bundle, fact_tokens):
                        bundle.sources.append(
                            ContextSource(
                                source_type="project_intelligence",
                                source_id=fact.get("key", "unknown"),
                                content_summary=fact_content,
                                relevance_score=fact.get("confidence", 0.5),
                                max_tokens=fact_tokens,
                            )
                        )
                        bundle.total_tokens += fact_tokens
            except Exception:
                # PIS is best-effort; continue without project intelligence
                pass

        # 3. Engineering knowledge
        if include_engineering_knowledge and self.pis_api is not None:
            try:
                knowledge = self.pis_api.query_knowledge(
                    project_id=__import__("arrc.engineering.identifiers", fromlist=["ProjectID"]).ProjectID(project_id),
                    query=task_specification.get("original_objective", "") if task_specification else "",
                    limit=3,
                ) if project_id else None
                if knowledge:
                    for record in knowledge.records[:3]:
                        kg_content = f"{record.title}: {record.content}"
                        kg_tokens = self._estimate_tokens(kg_content)
                        if self._can_add(bundle, kg_tokens):
                            bundle.sources.append(
                                ContextSource(
                                    source_type="engineering_knowledge",
                                    source_id=record.record_id,
                                    content_summary=kg_content,
                                    relevance_score=0.7,
                                    max_tokens=kg_tokens,
                                )
                            )
                            bundle.total_tokens += kg_tokens
            except Exception:
                pass

        return bundle

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _can_add(self, bundle: ContextBundle, tokens: int) -> bool:
        return bundle.total_tokens + tokens <= bundle.token_budget

    def _estimate_tokens(self, text: str) -> int:
        """Rough token estimate: ~4 characters per token."""
        return max(1, len(text) // 4)

    def _summarize_task_spec(self, spec: dict[str, Any]) -> str:
        """Create a concise summary of a task specification."""
        parts = []
        if spec.get("objective"):
            parts.append(f"Objective: {spec['objective']}")
        if spec.get("acceptance_criteria"):
            parts.append(f"Acceptance: {'; '.join(spec['acceptance_criteria'])}")
        if spec.get("expected_deliverables"):
            parts.append(f"Deliverables: {', '.join(spec['expected_deliverables'])}")
        return " | ".join(parts)