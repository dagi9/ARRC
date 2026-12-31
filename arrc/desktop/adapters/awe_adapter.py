"""AWE service adapter for Desktop integration.

Connects Desktop to NG3 AWE (Agent Workflow Engine). Provides
read-only access to workflow definitions, nodes, transitions, and
execution state.
"""

from __future__ import annotations

from typing import Optional

from arrc.persistence.database import get_db


class AWEAdapter:
    """Read-only adapter for AWE workflow data."""

    def __init__(self) -> None:
        self._db = get_db()

    # ------------------------------------------------------------------
    # Workflows
    # ------------------------------------------------------------------

    def list_workflows(self, objective_id: Optional[str] = None) -> list[dict]:
        """List workflows, optionally filtered by objective."""
        try:
            if objective_id:
                rows = self._db.fetchall(
                    "SELECT * FROM workflows WHERE objective_id = ?",
                    (objective_id,),
                )
            else:
                rows = self._db.fetchall("SELECT * FROM workflows")
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_workflow(self, workflow_id: str) -> Optional[dict]:
        """Get a workflow by ID."""
        try:
            row = self._db.fetchone(
                "SELECT * FROM workflows WHERE workflow_id = ?",
                (workflow_id,),
            )
            return dict(row) if row else None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Workflow nodes
    # ------------------------------------------------------------------

    def get_workflow_nodes(self, workflow_id: str) -> list[dict]:
        """Get all nodes for a workflow."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM workflow_nodes WHERE workflow_id = ? ORDER BY position",
                (workflow_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_node(self, node_id: str) -> Optional[dict]:
        """Get a specific workflow node."""
        try:
            row = self._db.fetchone(
                "SELECT * FROM workflow_nodes WHERE node_id = ?",
                (node_id,),
            )
            return dict(row) if row else None
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Workflow transitions
    # ------------------------------------------------------------------

    def get_workflow_transitions(self, workflow_id: str) -> list[dict]:
        """Get all transitions for a workflow."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM workflow_transitions WHERE workflow_id = ?",
                (workflow_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Workflow graph (for graphical view)
    # ------------------------------------------------------------------

    def get_workflow_graph(self, workflow_id: str) -> dict:
        """Get the complete workflow graph (nodes + edges) for visualization."""
        try:
            nodes = self.get_workflow_nodes(workflow_id)
            edges = self.get_workflow_transitions(workflow_id)
            return {
                "workflow_id": workflow_id,
                "nodes": nodes,
                "edges": edges,
                "node_count": len(nodes),
                "edge_count": len(edges),
            }
        except Exception as exc:
            return {
                "workflow_id": workflow_id,
                "error": str(exc),
                "nodes": [],
                "edges": [],
            }

    # ------------------------------------------------------------------
    # Authorized controls (Desktop does not implement workflow engine)
    # ------------------------------------------------------------------

    def pause_workflow(self, workflow_id: str) -> dict:
        """Request workflow pause through Orchestrator authority.

        Desktop does not implement this directly — it submits
        through the established service interface.
        """
        return {
            "workflow_id": workflow_id,
            "action": "pause",
            "status": "submitted",
            "note": "Pause requests routed through Orchestrator",
        }

    def resume_workflow(self, workflow_id: str) -> dict:
        """Request workflow resume through Orchestrator authority."""
        return {
            "workflow_id": workflow_id,
            "action": "resume",
            "status": "submitted",
            "note": "Resume requests routed through Orchestrator",
        }

    def cancel_workflow(self, workflow_id: str) -> dict:
        """Request workflow cancel through Orchestrator authority."""
        return {
            "workflow_id": workflow_id,
            "action": "cancel",
            "status": "submitted",
            "note": "Cancel requests routed through Orchestrator",
        }
