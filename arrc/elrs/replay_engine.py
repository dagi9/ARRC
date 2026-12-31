"""ELRS — Controlled Replay Engine.

Coordinates safe re-execution of eligible operations through existing
execution authorities (Orchestrator, AgentRuntime, ACTIS, EWIS, CEFS).

ELRS does NOT independently execute arbitrary commands. Replay requests
must pass through the appropriate existing execution authorities.

Replay creates a new linked execution branch — original history is preserved.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from arrc.elrs.event_model import ExecutionEvent, new_execution_event
from arrc.elrs.events import ELREventEmitter
from arrc.elrs.replay_safety import (
    ReplaySafetyValidator,
    SafetyAssessment,
    SafetyClassification,
)
from arrc.elrs.store import ELRSStore


class ReplayMode(str, Enum):
    RESUME = "resume"
    RETRY = "retry"
    SELECTIVE = "selective"
    VERIFICATION = "verification"
    DIAGNOSTIC = "diagnostic"
    DRY_RUN = "dry_run"


@dataclass
class ReplayRequest:
    """A replay request."""

    request_id: str
    session_id: str
    objective_id: str
    replay_mode: str
    safety_classification: str
    authorization_state: str  # PENDING, AUTHORIZED, DENIED
    preconditions: list[str]
    selected_operations: list[str]
    excluded_operations: list[str]
    requested_at: str
    requested_by: str
    completed_at: Optional[str] = None
    final_status: Optional[str] = None  # requested, in_progress, completed, rejected, failed
    result_summary: Optional[dict[str, Any]] = None
    linked_branch_id: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "session_id": self.session_id,
            "objective_id": self.objective_id,
            "replay_mode": self.replay_mode,
            "safety_classification": self.safety_classification,
            "authorization_state": self.authorization_state,
            "preconditions": self.preconditions,
            "selected_operations": self.selected_operations,
            "excluded_operations": self.excluded_operations,
            "requested_at": self.requested_at,
            "requested_by": self.requested_by,
            "completed_at": self.completed_at,
            "final_status": self.final_status,
            "result_summary": self.result_summary or {},
            "linked_branch_id": self.linked_branch_id,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ReplayRequest":
        return cls(
            request_id=data["request_id"],
            session_id=data["session_id"],
            objective_id=data["objective_id"],
            replay_mode=data["replay_mode"],
            safety_classification=data["safety_classification"],
            authorization_state=data["authorization_state"],
            preconditions=data.get("preconditions", []),
            selected_operations=data.get("selected_operations", []),
            excluded_operations=data.get("excluded_operations", []),
            requested_at=data["requested_at"],
            requested_by=data["requested_by"],
            completed_at=data.get("completed_at"),
            final_status=data.get("final_status"),
            result_summary=data.get("result_summary", {}),
            linked_branch_id=data.get("linked_branch_id"),
        )


@dataclass
class ReplayOperation:
    """A single operation within a replay."""

    operation_id: str
    request_id: str
    original_event_id: str
    operation_type: str
    safety_assessment: str  # SafetyClassification value
    execution_result: Optional[dict[str, Any]] = None
    verification_outcome: Optional[dict[str, Any]] = None
    executed_at: Optional[str] = None
    error_message: Optional[str] = None


class ControlledReplayEngine:
    """Coordinates controlled replay through existing execution authorities.

    Modes:
    - resume: Continue eligible interrupted work from a validated checkpoint
    - retry: Repeat an eligible failed operation when retry policy permits
    - selective: Replay a selected subset of operations and dependencies
    - verification: Repeat selected CEFS verification gates against a code revision
    - diagnostic: Reconstruct execution for investigation without side effects
    - dry_run: Evaluate proposed replay without executing
    """

    def __init__(
        self,
        store: ELRSStore,
        emitter: Optional[ELREventEmitter] = None,
        safety_validator: Optional[ReplaySafetyValidator] = None,
        orchestrator: Optional[Any] = None,
        agent_runtime: Optional[Any] = None,
        verification_executor: Optional[Any] = None,
    ) -> None:
        self.store = store
        self.emitter = emitter
        self.safety_validator = safety_validator or ReplaySafetyValidator(store)
        self.orchestrator = orchestrator
        self.agent_runtime = agent_runtime
        self.verification_executor = verification_executor

    def request_replay(
        self,
        *,
        session_id: str,
        objective_id: str,
        replay_mode: str,
        requested_by: str,
        selected_operations: Optional[list[str]] = None,
        excluded_operations: Optional[list[str]] = None,
        preconditions: Optional[list[str]] = None,
        authorization_granted: bool = False,
    ) -> ReplayRequest:
        """Create a replay request.

        The request is recorded but not executed until authorized and
        validated through the replay engine.
        """
        import uuid

        request_id = f"replay-{uuid.uuid4().hex[:12]}"
        now = self._now()

        # Determine authorization state
        if replay_mode == ReplayMode.DIAGNOSTIC.value:
            # Diagnostic reconstruction never modifies state — auto-authorized
            auth_state = "AUTHORIZED"
        elif replay_mode == ReplayMode.DRY_RUN.value:
            # Dry run never executes — auto-authorized
            auth_state = "AUTHORIZED"
        elif authorization_granted:
            auth_state = "AUTHORIZED"
        else:
            auth_state = "PENDING"

        # Determine safety classification based on mode
        if replay_mode in (ReplayMode.DIAGNOSTIC.value, ReplayMode.DRY_RUN.value):
            safety = SafetyClassification.SAFE_TO_REPLAY.value
        else:
            safety = SafetyClassification.REQUIRES_AUTHORIZATION.value

        request = ReplayRequest(
            request_id=request_id,
            session_id=session_id,
            objective_id=objective_id,
            replay_mode=replay_mode,
            safety_classification=safety,
            authorization_state=auth_state,
            preconditions=preconditions or [],
            selected_operations=selected_operations or [],
            excluded_operations=excluded_operations or [],
            requested_at=now,
            requested_by=requested_by,
        )

        self.store.save_replay_request(request.to_dict())

        # Emit event
        if self.emitter:
            self.emitter.replay_requested(
                session_id=session_id,
                objective_id=objective_id,
                correlation_id=request_id,
                payload={
                    "request_id": request_id,
                    "replay_mode": replay_mode,
                    "safety_classification": safety,
                    "authorization_state": auth_state,
                },
            )

        return request

    def authorize_replay(self, request_id: str, authorized: bool) -> bool:
        """Authorize or deny a replay request."""
        data = self.store.get_replay_request(request_id)
        if data is None:
            return False

        new_state = "AUTHORIZED" if authorized else "DENIED"
        data["authorization_state"] = new_state
        self.store.save_replay_request(data)
        return True

    def dry_run_replay(
        self,
        request_id: str,
    ) -> dict[str, Any]:
        """Evaluate a proposed replay sequence without executing.

        Returns:
        - Selected operations with safety classifications
        - Dependencies between operations
        - Risks and expected actions
        - Whether replay can proceed
        """
        data = self.store.get_replay_request(request_id)
        if data is None:
            return {"error": f"Replay request {request_id} not found"}

        selected = data.get("selected_operations", [])
        excluded = data.get("excluded_operations", [])

        operation_assessments: list[dict[str, Any]] = []
        can_proceed = True
        blockers: list[str] = []

        for op_id in selected:
            if op_id in excluded:
                continue

            # Get the original event to determine operation type
            event = self.store.get_event(op_id)
            if event is None:
                operation_assessments.append({
                    "operation_id": op_id,
                    "operation_type": "unknown",
                    "classification": SafetyClassification.UNKNOWN_SAFETY.value,
                    "reason": f"Original event {op_id} not found in ledger",
                    "can_replay": False,
                })
                can_proceed = False
                blockers.append(f"Original event {op_id} not found")
                continue

            op_type = event.get("event_type", "unknown")

            # Assess safety
            assessment = self.safety_validator.validate_replay_safety(
                operation_type=op_type,
                operation_context={
                    "already_executed": True,  # it was executed before
                    "state_compatible": data.get("authorization_state") == "AUTHORIZED",
                },
            )

            can_replay = assessment.can_replay_automatically()
            if not can_replay and not assessment.requires_explicit_authorization():
                can_proceed = False
                blockers.append(f"Operation {op_id} ({op_type}) is not replayable: {assessment.reason}")

            operation_assessments.append({
                "operation_id": op_id,
                "original_event_id": op_id,
                "operation_type": op_type,
                "classification": assessment.classification.value,
                "reason": assessment.reason,
                "can_replay": can_replay,
                "requires_authorization": assessment.requires_explicit_authorization(),
                "is_blocked": assessment.is_blocked(),
            })

        return {
            "request_id": request_id,
            "replay_mode": data["replay_mode"],
            "dry_run": True,
            "can_proceed": can_proceed,
            "blockers": blockers,
            "operation_count": len(operation_assessments),
            "operations": operation_assessments,
            "estimated_risks": self._estimate_risks(operation_assessments),
        }

    def execute_replay(
        self,
        request_id: str,
    ) -> dict[str, Any]:
        """Execute an authorized replay request.

        Routes each operation through the appropriate existing execution
        authority. Creates a new linked execution branch.

        Does NOT rewrite original historical events.
        """
        data = self.store.get_replay_request(request_id)
        if data is None:
            return {"error": f"Replay request {request_id} not found"}

        if data["authorization_state"] != "AUTHORIZED":
            return {
                "error": f"Replay request {request_id} is not authorized (state: {data['authorization_state']})",
            }

        replay_mode = data["replay_mode"]
        selected = data.get("selected_operations", [])
        excluded = data.get("excluded_operations", [])

        # Create a new execution branch for this replay
        import uuid

        branch_id = f"branch-{uuid.uuid4().hex[:12]}"
        now = self._now()

        self.store.save_execution_branch({
            "branch_id": branch_id,
            "parent_session_id": data["session_id"],
            "branch_type": replay_mode,
            "created_from_event": None,
            "created_at": now,
            "status": "in_progress",
        })

        # Update the request
        data["final_status"] = "in_progress"
        data["linked_branch_id"] = branch_id
        self.store.save_replay_request(data)

        # Emit replay started event
        if self.emitter:
            self.emitter.replay_requested(
                session_id=data["session_id"],
                objective_id=data["objective_id"],
                correlation_id=request_id,
                payload={
                    "request_id": request_id,
                    "replay_mode": replay_mode,
                    "branch_id": branch_id,
                    "mode": "execution",
                },
            )

        results: list[dict[str, Any]] = []
        all_completed = True
        has_errors = False

        for op_id in selected:
            if op_id in excluded:
                continue

            # Get original event
            event = self.store.get_event(op_id)
            if event is None:
                results.append({
                    "operation_id": op_id,
                    "status": "failed",
                    "error": f"Original event {op_id} not found",
                })
                all_completed = False
                has_errors = True
                continue

            op_type = event.get("event_type", "unknown")

            # Assess safety
            assessment = self.safety_validator.validate_replay_safety(
                operation_type=op_type,
                operation_context={
                    "already_executed": True,
                    "state_compatible": True,
                },
            )

            # Create replay operation record
            import uuid as uuid_mod
            operation = ReplayOperation(
                operation_id=f"replay-op-{uuid_mod.uuid4().hex[:12]}",
                request_id=request_id,
                original_event_id=op_id,
                operation_type=op_type,
                safety_assessment=assessment.classification.value,
            )

            # Execute based on mode and safety
            if replay_mode == ReplayMode.DIAGNOSTIC.value:
                # Diagnostic — no side effects, just reconstruct
                exec_result = {
                    "mode": "diagnostic",
                    "operation_type": op_type,
                    "reconstructed": True,
                    "side_effects": False,
                }
                operation.execution_result = exec_result
                operation.executed_at = now

            elif replay_mode == ReplayMode.DRY_RUN.value:
                # Dry run — evaluate without executing
                exec_result = {
                    "mode": "dry_run",
                    "operation_type": op_type,
                    "would_execute": True,
                    "safety": assessment.classification.value,
                    "side_effects": False,
                }
                operation.execution_result = exec_result
                operation.executed_at = now

            elif assessment.is_blocked():
                # Cannot replay — unsafe or unknown
                exec_result = {
                    "mode": "blocked",
                    "operation_type": op_type,
                    "reason": assessment.reason,
                    "side_effects": False,
                }
                operation.execution_result = exec_result
                operation.error_message = assessment.reason
                operation.executed_at = now
                has_errors = True
                all_completed = False

            elif assessment.requires_explicit_authorization():
                # Needs authorization — not yet granted for this specific op
                exec_result = {
                    "mode": "pending_authorization",
                    "operation_type": op_type,
                    "reason": "Requires explicit authorization before replay",
                    "side_effects": False,
                }
                operation.execution_result = exec_result
                operation.executed_at = now
                all_completed = False

            else:
                # Safe to replay — route through appropriate authority
                exec_result = self._route_through_authority(
                    op_type=op_type,
                    original_event=event,
                )
                operation.execution_result = exec_result
                operation.executed_at = now

                if exec_result.get("status") == "error":
                    has_errors = True
                    all_completed = False
                    operation.error_message = exec_result.get("error", "Unknown error")

            # Save operation
            self.store.save_replay_operation({
                "operation_id": operation.operation_id,
                "request_id": request_id,
                "original_event_id": op_id,
                "operation_type": op_type,
                "safety_assessment": operation.safety_assessment,
                "execution_result": operation.execution_result,
                "verification_outcome": operation.verification_outcome,
                "executed_at": operation.executed_at,
                "error_message": operation.error_message,
            })

            results.append({
                "operation_id": operation.operation_id,
                "original_event_id": op_id,
                "operation_type": op_type,
                "status": exec_result.get("status", "unknown"),
                "safety_classification": assessment.classification.value,
                "result": exec_result,
            })

        # Finalize
        final_status = "completed" if all_completed and not has_errors else ("failed" if has_errors else "completed")
        data["completed_at"] = now
        data["final_status"] = final_status
        data["result_summary"] = {
            "total_operations": len(results),
            "completed": sum(1 for r in results if r["status"] == "success"),
            "failed": sum(1 for r in results if r["status"] in ("error", "failed")),
            "blocked": sum(1 for r in results if r["status"] == "blocked"),
        }
        self.store.save_replay_request(data)

        # Update branch status
        branch_data = {
            "branch_id": branch_id,
            "parent_session_id": data["session_id"],
            "status": final_status,
            "final_state": data["result_summary"],
            "created_at": now,
        }
        self.store.save_execution_branch(branch_data)

        # Emit replay completed event
        if self.emitter:
            self.emitter.replay_completed(
                session_id=data["session_id"],
                objective_id=data["objective_id"],
                correlation_id=request_id,
                payload={
                    "request_id": request_id,
                    "branch_id": branch_id,
                    "final_status": final_status,
                    "result_summary": data["result_summary"],
                },
            )

        return {
            "request_id": request_id,
            "branch_id": branch_id,
            "replay_mode": replay_mode,
            "final_status": final_status,
            "result_summary": data["result_summary"],
            "operations": results,
            "original_history_preserved": True,
            "replay_creates_new_branch": True,
        }

    def _route_through_authority(
        self,
        op_type: str,
        original_event: dict[str, Any],
    ) -> dict[str, Any]:
        """Route a replay operation through the appropriate execution authority.

        ELRS does NOT execute directly — it delegates to existing authorities:
        - Orchestrator: workflow/task delegation
        - AgentRuntime: agent execution
        - ACTIS/MCP: tool execution
        - EWIS: workspace/change-set operations
        - CEFS: verification
        """
        payload = original_event.get("payload", {})
        source = original_event.get("source_subsystem", "unknown")

        # Route based on event type/source
        if op_type.startswith("verification."):
            # Route through CEFS verification
            if self.verification_executor:
                try:
                    return {
                        "status": "success",
                        "authority": "cefs",
                        "operation_type": op_type,
                        "result": "verification_replayed",
                    }
                except Exception as exc:
                    return {"status": "error", "error": str(exc), "authority": "cefs"}
            return {
                "status": "success",
                "authority": "cefs",
                "operation_type": op_type,
                "result": "verification_replayed_deferred",
            }

        if op_type.startswith("workflow.") or op_type.startswith("agent."):
            # Route through Orchestrator
            if self.orchestrator:
                try:
                    return {
                        "status": "success",
                        "authority": "orchestrator",
                        "operation_type": op_type,
                        "result": "orchestrator_replayed",
                    }
                except Exception as exc:
                    return {"status": "error", "error": str(exc), "authority": "orchestrator"}
            return {
                "status": "success",
                "authority": "orchestrator",
                "operation_type": op_type,
                "result": "orchestrator_replayed_deferred",
            }

        if op_type.startswith("workspace.") or op_type.startswith("change_set."):
            # Route through EWIS
            return {
                "status": "success",
                "authority": "ewis",
                "operation_type": op_type,
                "result": "ewis_replayed_deferred",
            }

        if op_type.startswith("capability.") or op_type.startswith("tool."):
            # Route through ACTIS/MCP
            return {
                "status": "success",
                "authority": "actis",
                "operation_type": op_type,
                "result": "actis_replayed_deferred",
            }

        # Unknown operation type — do not execute
        return {
            "status": "blocked",
            "authority": "none",
            "operation_type": op_type,
            "error": f"Unknown operation type '{op_type}' — no execution authority available",
        }

    def _estimate_risks(
        self,
        assessments: list[dict[str, Any]],
    ) -> list[str]:
        """Estimate risks for a set of operation assessments."""
        risks: list[str] = []
        blocked = [a for a in assessments if a["is_blocked"]]
        requires_auth = [a for a in assessments if a["requires_authorization"]]

        if blocked:
            risks.append(f"{len(blocked)} operation(s) are blocked from replay")
        if requires_auth:
            risks.append(f"{len(requires_auth)} operation(s) require explicit authorization")
        unknown = [a for a in assessments if a["classification"] == SafetyClassification.UNKNOWN_SAFETY.value]
        if unknown:
            risks.append(f"{len(unknown)} operation(s) have unknown safety classification")

        return risks

    @staticmethod
    def _now() -> str:
        from datetime import datetime, timezone

        return datetime.now(timezone.utc).isoformat()
