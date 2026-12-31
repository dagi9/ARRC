"""PIS service adapter for Desktop integration.

Connects Desktop to NG2 PIS (Project Intelligence System). Provides
read-only access to project intelligence data including codebase
model, architecture overview, modules, dependencies, and tests.
"""

from __future__ import annotations

from typing import Optional

from arrc.persistence.database import get_db


class PISAdapter:
    """Read-only adapter for PIS project intelligence data."""

    def __init__(self) -> None:
        self._db = get_db()

    # ------------------------------------------------------------------
    # Project overview
    # ------------------------------------------------------------------

    def get_project_overview(self, project_id: str) -> dict:
        """Get project overview data."""
        try:
            # Query project data from database
            row = self._db.fetchone(
                "SELECT * FROM pis_projects WHERE project_id = ?",
                (project_id,),
            )
            if row:
                return dict(row)
            return {
                "project_id": project_id,
                "error": "Project not found",
                "available": False,
            }
        except Exception as exc:
            return {
                "project_id": project_id,
                "error": str(exc),
                "available": False,
            }

    def list_projects(self) -> list[dict]:
        """List all projects from PIS."""
        try:
            rows = self._db.fetchall("SELECT * FROM pis_projects")
            projects = []
            for row in rows:
                data = dict(row)
                projects.append(
                    {
                        "project_id": data.get("project_id", ""),
                        "name": data.get("project_name", "unknown"),
                        "path": data.get("repository_root", ""),
                        "language": "unknown",
                        "status": "indexed" if data.get("file_count") else "registered",
                        "last_indexed": data.get("updated_at", ""),
                    }
                )
            return projects
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Codebase intelligence
    # ------------------------------------------------------------------

    def get_codebase_model(self, project_id: str) -> dict:
        """Get codebase model (modules, dependencies, symbols)."""
        try:
            # Try to get PIS data from available tables
            row = self._db.fetchone(
                "SELECT * FROM pis_codebase_model WHERE project_id = ?",
                (project_id,),
            )
            if row:
                return dict(row)
            return {
                "project_id": project_id,
                "modules": [],
                "dependencies": [],
                "symbols": [],
                "available": False,
                "error": "Codebase model not available",
            }
        except Exception as exc:
            return {
                "project_id": project_id,
                "error": str(exc),
                "available": False,
            }

    def get_architecture_summary(self, project_id: str) -> dict:
        """Get architecture summary for a project."""
        try:
            row = self._db.fetchone(
                "SELECT * FROM pis_architecture WHERE project_id = ?",
                (project_id,),
            )
            if row:
                return dict(row)
            return {
                "project_id": project_id,
                "available": False,
                "error": "Architecture data not available",
            }
        except Exception as exc:
            return {
                "project_id": project_id,
                "error": str(exc),
                "available": False,
            }

    def get_tests(self, project_id: str) -> list[dict]:
        """Get test structure for a project."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM pis_tests WHERE project_id = ?",
                (project_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ------------------------------------------------------------------
    # Project intelligence health
    # ------------------------------------------------------------------

    def get_intelligence_health(self, project_id: str) -> dict:
        """Get PIS health status (indexing freshness, confidence)."""
        try:
            row = self._db.fetchone(
                "SELECT * FROM pis_health WHERE project_id = ? ORDER BY checked_at DESC LIMIT 1",
                (project_id,),
            )
            if row:
                return dict(row)
            return {
                "project_id": project_id,
                "available": False,
                "error": "No intelligence health data",
                "last_indexed": None,
                "freshness": "unknown",
            }
        except Exception as exc:
            return {
                "project_id": project_id,
                "error": str(exc),
                "available": False,
            }

    # ------------------------------------------------------------------
    # Engineering knowledge
    # ------------------------------------------------------------------

    def get_engineering_decisions(self, project_id: str) -> list[dict]:
        """Get architectural decisions for a project."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM pis_decisions WHERE project_id = ?",
                (project_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    def get_coding_conventions(self, project_id: str) -> list[dict]:
        """Get coding conventions for a project."""
        try:
            rows = self._db.fetchall(
                "SELECT * FROM pis_conventions WHERE project_id = ?",
                (project_id,),
            )
            return [dict(r) for r in rows]
        except Exception:
            return []
