"""Desktop project management service.

Owns project registration, metadata, and workspace operations for the
Command Center. Uses PIS (``pis_projects``) as the source of truth and
keeps desktop-only metadata in an additive table.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from arrc.intelligence.api import ProjectIntelligenceAPI
from arrc.persistence.database import Database, get_db


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _repo_name_from_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    if cleaned.endswith(".git"):
        cleaned = cleaned[:-4]
    match = re.search(r"[:/]([^/:]+)$", cleaned)
    return match.group(1) if match else "repository"


def default_projects_root() -> Path:
    """Return the default local directory for cloned projects."""
    candidates = [
        Path.home() / "Documents" / "projects",
        Path.home() / "Projects",
        Path.home() / "projects",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


class ProjectService:
    """Project creation, import, and metadata operations."""

    def __init__(self, db: Optional[Database] = None) -> None:
        self._db = db or get_db()
        self._db.connect()
        self._db.migrate()
        # Additive task context columns (run regardless of schema version).
        for column_sql in (
            "ALTER TABLE tasks ADD COLUMN project_id TEXT",
            "ALTER TABLE tasks ADD COLUMN workspace_root TEXT",
        ):
            try:
                self._db.execute(column_sql)
                self._db.commit()
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    pass
        self._pis = ProjectIntelligenceAPI(db=self._db)
        self._ensure_meta_table()

    def _ensure_meta_table(self) -> None:
        # PIS migrations may be skipped when the shared DB user_version is
        # already ahead of PIS migration numbers; ensure the project table
        # exists using the same additive schema.
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS pis_projects (
                project_id           TEXT PRIMARY KEY,
                project_name         TEXT NOT NULL,
                project_type         TEXT,
                repository_root      TEXT NOT NULL,
                repository_fingerprint TEXT,
                languages            TEXT,
                frameworks           TEXT,
                package_managers     TEXT,
                discovery_confidence TEXT,
                file_count           INTEGER DEFAULT 0,
                analyzed_count       INTEGER DEFAULT 0,
                created_at           TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at           TEXT NOT NULL DEFAULT (datetime('now'))
            )
            """
        )
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS idx_pis_projects_root ON pis_projects(repository_root)"
        )
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS project_desktop_meta (
                project_id TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT 'local',
                repo_url TEXT,
                kilo_session_id TEXT,
                last_opened_at TEXT,
                created_at TEXT NOT NULL
            )
            """
        )

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self._db.fetchall(
            """
            SELECT p.*, m.source, m.repo_url, m.kilo_session_id,
                   m.last_opened_at
            FROM pis_projects p
            LEFT JOIN project_desktop_meta m ON m.project_id = p.project_id
            ORDER BY p.updated_at DESC
            """
        )
        projects: list[dict[str, Any]] = []
        for row in rows:
            data = dict(row)
            languages = data.get("languages") or "[]"
            projects.append(
                {
                    "project_id": data.get("project_id", ""),
                    "name": data.get("project_name") or data.get("project_id", ""),
                    "path": data.get("repository_root", ""),
                    "language": self._format_languages(languages),
                    "status": "indexed" if data.get("file_count") else "registered",
                    "last_indexed": data.get("updated_at", ""),
                    "source": data.get("source") or "local",
                    "repo_url": data.get("repo_url") or "",
                    "kilo_session_id": data.get("kilo_session_id") or "",
                    "file_count": data.get("file_count", 0),
                }
            )
        return projects

    @staticmethod
    def _format_languages(raw: Any) -> str:
        if not raw:
            return "unknown"
        try:
            import json

            parsed = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(parsed, dict):
                return ", ".join(list(parsed.keys())[:3]) or "unknown"
            if isinstance(parsed, list):
                return ", ".join(str(x) for x in parsed[:3]) or "unknown"
        except Exception:  # noqa: BLE001
            pass
        return str(raw)

    def get_project(self, project_id: str) -> Optional[dict[str, Any]]:
        for project in self.list_projects():
            if project["project_id"] == project_id:
                return project
        return None

    def find_by_path(self, path: str) -> Optional[dict[str, Any]]:
        resolved = str(Path(path).expanduser().resolve())
        for project in self.list_projects():
            try:
                if str(Path(project["path"]).expanduser().resolve()) == resolved:
                    return project
            except OSError:
                continue
        return None

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def _save_meta(
        self,
        project_id: str,
        source: str = "local",
        repo_url: str = "",
        kilo_session_id: str = "",
    ) -> None:
        self._db.execute(
            """
            INSERT INTO project_desktop_meta
                (project_id, source, repo_url, kilo_session_id, last_opened_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET
                source=excluded.source,
                repo_url=excluded.repo_url,
                kilo_session_id=excluded.kilo_session_id,
                last_opened_at=excluded.last_opened_at
            """,
            (project_id, source, repo_url, kilo_session_id, _now(), _now()),
        )

    def create_local_project(
        self,
        name: str,
        path: str,
        init_git: bool = False,
        source: str = "local",
        repo_url: str = "",
        kilo_session_id: str = "",
    ) -> dict[str, Any]:
        target = Path(path).expanduser()
        if not target.exists():
            target.mkdir(parents=True, exist_ok=True)
        if not target.is_dir():
            raise ValueError(f"Project path is not a directory: {target}")
        if init_git and not (target / ".git").exists():
            subprocess.run(
                ["git", "init"],
                cwd=str(target),
                check=True,
                capture_output=True,
                text=True,
            )
        existing = self.find_by_path(str(target))
        if existing:
            self._save_meta(
                existing["project_id"],
                source,
                repo_url,
                kilo_session_id,
            )
            return self.get_project(existing["project_id"]) or existing

        detected_repo_url = repo_url or self._detect_git_remote(target)
        detected_source = source
        if not repo_url and detected_repo_url:
            detected_source = "github"

        project_id = self._pis.register_project(
            repository_root=str(target),
            project_name=name or target.name,
        )
        self._save_meta(
            str(project_id), detected_source, detected_repo_url, kilo_session_id
        )
        return self.get_project(str(project_id)) or {
            "project_id": str(project_id),
            "name": name or target.name,
            "path": str(target),
        }

    @staticmethod
    def _detect_git_remote(path: Path) -> str:
        """Return the origin remote URL for an existing local checkout."""
        try:
            proc = subprocess.run(
                ["git", "config", "--get", "remote.origin.url"],
                cwd=str(path),
                capture_output=True,
                text=True,
                timeout=5,
            )
            return (proc.stdout or "").strip() if proc.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def suggest_clone_destination(self, url: str, name: Optional[str] = None) -> str:
        """Derive a non-conflicting destination path for a repository."""
        repo_name = _repo_name_from_url(url) if not name else name.strip()
        base = default_projects_root()
        candidate = base / repo_name
        counter = 1
        while candidate.exists():
            candidate = base / f"{repo_name}-{counter}"
            counter += 1
        return str(candidate)

    def list_github_repos(self, limit: int = 50) -> list[dict[str, str]]:
        """List repositories for the authenticated GitHub user via gh."""
        if not shutil.which("gh"):
            return []
        try:
            proc = subprocess.run(
                [
                    "gh",
                    "repo",
                    "list",
                    "--limit",
                    str(limit),
                    "--json",
                    "nameWithOwner,sshUrl,url,description",
                ],
                capture_output=True,
                text=True,
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        if proc.returncode != 0:
            return []
        try:
            repos = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            return []
        result = []
        for repo in repos:
            result.append(
                {
                    "name": str(repo.get("nameWithOwner", "")),
                    "url": str(repo.get("url") or repo.get("sshUrl") or ""),
                    "description": str(repo.get("description") or ""),
                }
            )
        return result

    def clone_github_project(
        self,
        url: str,
        destination: str = "",
        name: Optional[str] = None,
    ) -> dict[str, Any]:
        if not url.strip():
            raise ValueError("Repository URL is required")
        if not destination.strip():
            destination = self.suggest_clone_destination(url, name)
        target = Path(destination).expanduser()
        if target.exists() and any(target.iterdir()):
            # Existing extracted source code is accepted as-is; never clone
            # over or delete the user's files.
            return self.create_local_project(
                name or target.name,
                str(target),
                source="github",
                repo_url=url,
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            ["git", "clone", url, str(target)],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or "git clone failed")
        project_name = name or target.name
        return self.create_local_project(
            project_name,
            str(target),
            source="github",
            repo_url=url,
        )

    def register_kilo_session(self, session: dict[str, Any]) -> dict[str, Any]:
        directory = session.get("directory") or ""
        if not directory:
            raise ValueError("Kilo session has no workspace directory")
        return self.create_local_project(
            session.get("title") or Path(directory).name,
            directory,
            source="kilo_session",
            kilo_session_id=str(session.get("id", "")),
        )

    def unregister_project(self, project_id: str) -> None:
        self._db.execute(
            "DELETE FROM project_desktop_meta WHERE project_id = ?",
            (project_id,),
        )
        self._db.execute(
            "DELETE FROM pis_projects WHERE project_id = ?",
            (project_id,),
        )

    def refresh_project(self, project_id: str) -> None:
        project = self.get_project(project_id)
        if project is None:
            return
        from arrc.engineering.identifiers import ProjectID

        self._pis.analyze_repository(ProjectID(project_id))
        self._save_meta(
            project_id,
            project.get("source", "local"),
            project.get("repo_url", ""),
            project.get("kilo_session_id", ""),
        )

    def open_in_kilo(self, project_id: str) -> bool:
        project = self.get_project(project_id)
        if project is None:
            return False
        kilo = shutil.which("kilo") or shutil.which("kilocode")
        if not kilo:
            return False
        path = project.get("path", "")
        if not os.path.isdir(path):
            return False
        subprocess.Popen([kilo], cwd=path)
        return True
