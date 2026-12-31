"""Delegation strategy and coordination control for ARRC M9.3.

Selects an execution strategy (DIRECT / SEQUENTIAL / PARALLEL) based on
task assessment, dependencies, resource availability, and agent
capabilities. Provides file-ownership tracking to prevent or serialize
conflicting concurrent writes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ExecutionStrategy(str, Enum):
    """Broad execution strategies for delegated work."""

    DIRECT = "direct"        # orchestrator or one qualified agent handles it
    SEQUENTIAL = "sequential"  # dependent work in an ordered plan
    PARALLEL = "parallel"      # independent workstreams concurrently


@dataclass
class DelegationPlan:
    """Result of delegation planning: strategy and reasoning."""

    strategy: ExecutionStrategy = ExecutionStrategy.DIRECT
    reasons: list[str] = field(default_factory=list)
    rejected_alternatives: list[str] = field(default_factory=list)
    expected_coordination_cost: int = 0   # 0..100
    resource_constraints: list[str] = field(default_factory=list)
    confidence: float = 0.0               # 0.0..1.0
    warnings: list[str] = field(default_factory=list)
    max_workstreams: int = 1              # bounded 1..7
    sequential_groups: list[list[str]] = field(default_factory=list)  # ordered waves of subtask_ids
    parallel_groups: list[list[str]] = field(default_factory=list)    # independent waves

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy.value,
            "reasons": self.reasons,
            "rejected_alternatives": self.rejected_alternatives,
            "expected_coordination_cost": self.expected_coordination_cost,
            "resource_constraints": self.resource_constraints,
            "confidence": self.confidence,
            "warnings": self.warnings,
            "max_workstreams": self.max_workstreams,
            "sequential_groups": self.sequential_groups,
            "parallel_groups": self.parallel_groups,
        }


@dataclass
class FileOwnership:
    """Tracks which subtask/agent owns a file to prevent conflicting writes."""

    file_path: str
    owner_subtask_id: str | None = None
    owner_agent_id: str | None = None
    locked: bool = False


class DelegationPlanner:
    """Selects an execution strategy and bounds coordination.

    Deterministic, explainable, and does not assume parallel is faster.
    """

    def __init__(self, max_agents: int = 7) -> None:
        self.max_agents = max_agents
        # file_path -> FileOwnership
        self._file_ownership: dict[str, FileOwnership] = {}

    # ------------------------------------------------------------------
    # Strategy selection
    # ------------------------------------------------------------------

    def plan(
        self,
        assessment,
        dependency_graph: dict[str, list[str]],
        subtask_ids: list[str],
        available_slots: int,
        required_capabilities: list[str] | None = None,
    ) -> DelegationPlan:
        """Produce a delegation plan for the assessed task.

        available_slots: remaining agent slots within the 7-agent cap.
        """
        required_capabilities = list(required_capabilities or [])
        plan = DelegationPlan()
        plan.max_workstreams = min(
            max(1, assessment.estimated_workstreams), available_slots, self.max_agents
        )

        reasons: list[str] = []
        rejected: list[str] = []

        # Count independent (no-dependency) subtasks.
        independent = [sid for sid in subtask_ids if not dependency_graph.get(sid)]
        dependent = [sid for sid in subtask_ids if dependency_graph.get(sid)]

        n_sub = len(subtask_ids)
        n_indep = len(independent)

        # ---- Decision logic ----

        # High complexity + many dependencies -> sequential.
        if (
            assessment.complexity_level.value == "complex"
            and len(dependent) > 0
            and n_indep <= 1
        ):
            plan.strategy = ExecutionStrategy.SEQUENTIAL
            reasons.append(
                "Complex task with dependent subtasks; sequential execution preserves order."
            )
            rejected.append(
                "parallel: rejected because dependent subtasks cannot run concurrently"
            )
            plan.expected_coordination_cost = max(
                plan.expected_coordination_cost, assessment.coordination_cost
            )

        # Many independent subtasks + slots -> parallel.
        elif (
            n_indep >= 2
            and available_slots >= 2
            and assessment.parallelization_score >= 50
            and assessment.complexity_level.value != "complex"
        ):
            plan.strategy = ExecutionStrategy.PARALLEL
            reasons.append(
                f"{n_indep} independent subtask(s) with {available_slots} slot(s); "
                "parallel execution is beneficial."
            )
            rejected.append(
                "sequential: rejected because independent subtasks have no ordering constraint"
            )
            plan.expected_coordination_cost = min(
                100, assessment.coordination_cost + 10
            )  # parallel adds sync cost

        # Single subtask or small isolated task -> direct.
        elif n_sub <= 1 or (
            assessment.complexity_level.value == "simple"
            and assessment.parallelization_score < 50
        ):
            plan.strategy = ExecutionStrategy.DIRECT
            reasons.append(
                "Small isolated task; direct execution avoids delegation overhead."
            )
            rejected.append(
                "parallel: rejected because no independent workstreams exist"
            )
            rejected.append(
                "sequential: rejected because there are no dependent steps to order"
            )
            plan.expected_coordination_cost = min(40, assessment.coordination_cost)

        # Fallback: sequential for safety when uncertain.
        else:
            plan.strategy = ExecutionStrategy.SEQUENTIAL
            reasons.append(
                "No clear parallelism; defaulting to sequential for predictable outcomes."
            )
            rejected.append(
                "parallel: rejected due to insufficient independent work or slots"
            )
            plan.expected_coordination_cost = assessment.coordination_cost

        # Resource constraints.
        if available_slots < 2:
            plan.resource_constraints.append(
                f"only {available_slots} agent slot(s) available within {self.max_agents}-agent cap"
            )
            if plan.strategy == ExecutionStrategy.PARALLEL:
                plan.strategy = ExecutionStrategy.SEQUENTIAL
                reasons.append(
                    "downgraded parallel to sequential due to limited agent slots"
                )
                rejected.append(
                    "parallel: insufficient agent slots for concurrent workstreams"
                )

        if assessment.risk_score > 70:
            plan.warnings.append(
                "High risk score; prefer conservative sequential handling and extra QA."
            )
            if plan.strategy == ExecutionStrategy.PARALLEL:
                plan.strategy = ExecutionStrategy.SEQUENTIAL
                reasons.append(
                    "downgraded parallel to sequential due to high risk score"
                )

        if assessment.confidence < 0.6:
            plan.warnings.append(
                "Low assessment confidence; consider investigation before decomposition."
            )

        plan.reasons = reasons
        plan.rejected_alternatives = rejected
        plan.confidence = round(
            min(1.0, 0.5 + 0.2 * (1 if plan.reasons else 0) + 0.1 * assessment.confidence),
            2,
        )

        # Build sequential waves (dependency-respecting) and parallel groups.
        plan.sequential_groups, plan.parallel_groups = self._waves(
            dependency_graph, subtask_ids, plan.strategy
        )
        return plan

    # ------------------------------------------------------------------
    # Wave construction
    # ------------------------------------------------------------------

    def _waves(
        self,
        dependency_graph: dict[str, list[str]],
        subtask_ids: list[str],
        strategy: ExecutionStrategy,
    ) -> tuple[list[list[str]], list[list[str]]]:
        """Return (sequential_waves, parallel_groups).

        sequential_waves: ordered waves where each wave's deps are met by prior waves.
        parallel_groups: independent subtask groups that may run together.
        """
        id_set = set(subtask_ids)
        graph = {sid: [d for d in dependency_graph.get(sid, []) if d in id_set] for sid in subtask_ids}

        # Compute waves by dependency level ( topo levels ).
        completed: set[str] = set()
        remaining = list(subtask_ids)
        waves: list[list[str]] = []
        while remaining:
            wave = [sid for sid in remaining if all(d in completed for d in graph[sid])]
            if not wave:
                # Cycle or unresolvable; append remaining as a final wave to avoid stall.
                wave = list(remaining)
            waves.append(wave)
            completed.update(wave)
            remaining = [sid for sid in remaining if sid not in wave]

        sequential_waves = waves

        # Parallel groups = independent subtasks within each wave (no deps within wave).
        parallel_groups: list[list[str]] = []
        for wave in waves:
            indep_in_wave = [sid for sid in wave if not graph[sid]]
            if indep_in_wave:
                parallel_groups.append(indep_in_wave)

        return sequential_waves, parallel_groups

    # ------------------------------------------------------------------
    # File ownership
    # ------------------------------------------------------------------

    def claim_file(
        self, file_path: str, subtask_id: str, agent_id: str | None = None
    ) -> bool:
        """Claim ownership of a file for a subtask.

        Returns False if the file is currently locked by a different subtask.
        A released (unlocked) file is claimable again.
        """
        existing = self._file_ownership.get(file_path)
        if existing is not None and existing.locked and existing.owner_subtask_id != subtask_id:
            return False
        self._file_ownership[file_path] = FileOwnership(
            file_path=file_path,
            owner_subtask_id=subtask_id,
            owner_agent_id=agent_id,
            locked=True,
        )
        return True

    def release_file(self, file_path: str, subtask_id: str) -> None:
        """Release file ownership if owned by this subtask."""
        existing = self._file_ownership.get(file_path)
        if existing is not None and existing.owner_subtask_id == subtask_id:
            existing.locked = False
            existing.owner_subtask_id = None
            existing.owner_agent_id = None

    def is_owned_by_another(self, file_path: str, subtask_id: str) -> bool:
        existing = self._file_ownership.get(file_path)
        return existing is not None and existing.owner_subtask_id != subtask_id and existing.locked

    def owners(self) -> dict[str, dict[str, str | None]]:
        return {
            fp: {
                "owner_subtask_id": fo.owner_subtask_id,
                "owner_agent_id": fo.owner_agent_id,
                "locked": fo.locked,
            }
            for fp, fo in self._file_ownership.items()
        }
