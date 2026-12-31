"""SQLite persistence store for the Project Intelligence System (PIS).

PIS reuses the existing ARRC SQLite database (schema v21) and applies
additive, versioned migrations (v22+) for PIS-specific tables. No existing
tables are modified or dropped; existing ARRC 2.2.0 data is preserved.

Durable PIS data:
- Project metadata and fingerprints
- PIM facts (evidence-backed project understanding)
- Project snapshots (versioned, reproducible)
- EKDS knowledge records and conflicts
- CIS analysis runs, file analyses, symbols, dependencies

Ephemeral coordination (Redis) is not introduced here; PIS durable state
lives in SQLite.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from arrc.persistence.database import Database

from arrc.intelligence.cis import (
    FileAnalysis,
    RepositoryDiscovery,
    RepositoryMap,
    Symbol,
    Dependency,
)
from arrc.intelligence.pim import ProjectFact, ProjectModel, ProjectSnapshot
from arrc.intelligence.ekds import (
    KnowledgeRecord,
    KnowledgeConflict,
    KnowledgeQuery,
    KnowledgeResult,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, default=str)


def _parse_json(value: Optional[str]) -> Any:
    if value is None or value == "":
        return None
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return value


def _split_sql(sql: str) -> list[str]:
    """Split a migration script into individual statements."""
    parts = []
    buf = []
    for line in sql.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue
        buf.append(line)
        if stripped.rstrip().endswith(";"):
            parts.append("\n".join(buf))
            buf = []
    if buf:
        parts.append("\n".join(buf))
    return parts


# ---------------------------------------------------------------------------
# Schema migrations (additive, v22+)
# ---------------------------------------------------------------------------

PIS_MIGRATIONS = [
    (22, """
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
        );
        CREATE INDEX IF NOT EXISTS idx_pis_projects_root ON pis_projects(repository_root);
    """),
    (23, """
        CREATE TABLE IF NOT EXISTS pis_facts (
            fact_id             TEXT PRIMARY KEY,
            project_id          TEXT NOT NULL,
            category            TEXT NOT NULL,
            key                 TEXT NOT NULL,
            value               TEXT,
            provenance          TEXT,
            confidence          REAL DEFAULT 0.5,
            verification_status TEXT DEFAULT 'pending',
            source_file         TEXT,
            source_location     TEXT,
            discovery_method    TEXT,
            first_observed      TEXT NOT NULL DEFAULT (datetime('now')),
            last_verified       TEXT,
            freshness           TEXT DEFAULT 'unknown',
            version             INTEGER DEFAULT 1,
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
        CREATE INDEX IF NOT EXISTS idx_pis_facts_project ON pis_facts(project_id);
        CREATE INDEX IF NOT EXISTS idx_pis_facts_key ON pis_facts(project_id, key);
        CREATE INDEX IF NOT EXISTS idx_pis_facts_category ON pis_facts(project_id, category);
    """),
    (24, """
        CREATE TABLE IF NOT EXISTS pis_snapshots (
            snapshot_id          TEXT PRIMARY KEY,
            project_id           TEXT NOT NULL,
            repository_fingerprint TEXT,
            analysis_version     INTEGER DEFAULT 1,
            created_at           TEXT NOT NULL DEFAULT (datetime('now')),
            fact_count           INTEGER DEFAULT 0,
            categories           TEXT,
            completeness         REAL DEFAULT 0.0,
            known_limitations    TEXT,
            source_fact_ids      TEXT,
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
        CREATE INDEX IF NOT EXISTS idx_pis_snapshots_project ON pis_snapshots(project_id);
    """),
    (25, """
        CREATE TABLE IF NOT EXISTS pis_knowledge (
            record_id         TEXT PRIMARY KEY,
            project_id        TEXT NOT NULL,
            category          TEXT NOT NULL,
            title             TEXT NOT NULL,
            content           TEXT NOT NULL,
            lifecycle         TEXT DEFAULT 'proposed',
            provenance        TEXT,
            conflict_state    TEXT DEFAULT 'none',
            conflicts_with    TEXT,
            supersedes        TEXT,
            tags              TEXT,
            created_at        TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at        TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
        CREATE INDEX IF NOT EXISTS idx_pis_knowledge_project ON pis_knowledge(project_id);
        CREATE INDEX IF NOT EXISTS idx_pis_knowledge_category ON pis_knowledge(project_id, category);
        CREATE INDEX IF NOT EXISTS idx_pis_knowledge_lifecycle ON pis_knowledge(project_id, lifecycle);
    """),
    (26, """
        CREATE TABLE IF NOT EXISTS pis_conflicts (
            conflict_id    TEXT PRIMARY KEY,
            record_a       TEXT NOT NULL,
            record_b       TEXT NOT NULL,
            project_id     TEXT NOT NULL,
            description    TEXT NOT NULL,
            state          TEXT DEFAULT 'pending',
            resolution     TEXT,
            resolved_at    TEXT,
            created_at     TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
        CREATE TABLE IF NOT EXISTS pis_analysis_runs (
            run_id             TEXT PRIMARY KEY,
            project_id         TEXT NOT NULL,
            status             TEXT NOT NULL,
            started_at         TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at       TEXT,
            file_count         INTEGER DEFAULT 0,
            analyzed_count     INTEGER DEFAULT 0,
            skipped_count      INTEGER DEFAULT 0,
            duration_ms        REAL,
            error              TEXT,
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
        CREATE TABLE IF NOT EXISTS pis_file_analysis (
            file_path       TEXT PRIMARY KEY,
            project_id      TEXT NOT NULL,
            language        TEXT,
            size_bytes      INTEGER,
            content_hash    TEXT,
            test_file       INTEGER DEFAULT 0,
            generated       INTEGER DEFAULT 0,
            binary          INTEGER DEFAULT 0,
            skipped         INTEGER DEFAULT 0,
            skip_reason     TEXT,
            confidence      TEXT,
            analyzed_at     TEXT,
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
        CREATE TABLE IF NOT EXISTS pis_symbols (
            symbol_id      TEXT PRIMARY KEY,
            project_id     TEXT NOT NULL,
            name           TEXT NOT NULL,
            symbol_type    TEXT,
            file_path      TEXT,
            language       TEXT,
            line_start     INTEGER,
            line_end       INTEGER,
            parent_symbol  TEXT,
            signature      TEXT,
            docstring      TEXT,
            confidence     TEXT,
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
        CREATE INDEX IF NOT EXISTS idx_pis_symbols_file ON pis_symbols(project_id, file_path);
        CREATE TABLE IF NOT EXISTS pis_dependencies (
            dep_id           TEXT PRIMARY KEY,
            project_id       TEXT NOT NULL,
            source_symbol    TEXT,
            target_symbol    TEXT,
            target_file      TEXT,
            dependency_type  TEXT,
            direct           INTEGER DEFAULT 1,
            confidence       TEXT,
            FOREIGN KEY (project_id) REFERENCES pis_projects(project_id)
        );
    """),
]


PIS_SCHEMA_VERSION = 26


class PISStore:
    """Durable persistence for PIS, layered on the existing ARRC database."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self._apply_migrations()

    # ------------------------------------------------------------------
    # Migrations
    # ------------------------------------------------------------------

    def _apply_migrations(self) -> None:
        """Apply additive PIS migrations up to PIS_SCHEMA_VERSION."""
        conn = self.db.connect()
        try:
            row = conn.execute("PRAGMA user_version").fetchone()
            current = int(row[0]) if row else 0
        except Exception:
            current = 0

        for version, sql in PIS_MIGRATIONS:
            if current >= version:
                continue
            conn.execute("BEGIN IMMEDIATE")
            try:
                for stmt in _split_sql(sql):
                    stmt = stmt.strip()
                    if stmt:
                        conn.execute(stmt)
                conn.execute(f"PRAGMA user_version = {version}")
                conn.commit()
                current = version
            except Exception:
                conn.rollback()
                raise

    # ------------------------------------------------------------------
    # Project
    # ------------------------------------------------------------------

    def upsert_project(
        self,
        project_id: str,
        project_name: str,
        repository_root: str,
        discovery: Optional[RepositoryDiscovery] = None,
    ) -> None:
        conn = self.db.connect()
        existing = conn.execute(
            "SELECT project_id FROM pis_projects WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        now = _now()
        langs = _json(discovery.languages) if discovery else "[]"
        frameworks = _json(discovery.frameworks) if discovery else "[]"
        pms = _json(discovery.package_managers) if discovery else "[]"
        if existing:
            conn.execute(
                """
                UPDATE pis_projects
                SET updated_at = ?,
                    project_type = ?, languages = ?, frameworks = ?,
                    package_managers = ?, file_count = ?, analyzed_count = ?,
                    discovery_confidence = ?
                WHERE project_id = ?
                """,
                (
                    now,
                    discovery.project_type.value if discovery else None,
                    langs,
                    frameworks,
                    pms,
                    discovery.file_count if discovery else 0,
                    discovery.analyzed_file_count if discovery else 0,
                    discovery.discovery_confidence.value if discovery else "observed",
                    project_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO pis_projects
                (project_id, project_name, project_type, repository_root,
                 languages, frameworks, package_managers, discovery_confidence,
                 file_count, analyzed_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    project_name,
                    discovery.project_type.value if discovery else "unknown",
                    repository_root,
                    langs,
                    frameworks,
                    pms,
                    discovery.discovery_confidence.value if discovery else "observed",
                    discovery.file_count if discovery else 0,
                    discovery.analyzed_file_count if discovery else 0,
                    now,
                    now,
                ),
            )
        conn.commit()

    def set_fingerprint(self, project_id: str, fingerprint: Optional[str]) -> None:
        conn = self.db.connect()
        conn.execute(
            "UPDATE pis_projects SET repository_fingerprint = ?, updated_at = ? WHERE project_id = ?",
            (fingerprint, _now(), project_id),
        )
        conn.commit()

    # ------------------------------------------------------------------
    # PIM facts
    # ------------------------------------------------------------------

    def upsert_fact(self, project_id: str, fact: ProjectFact) -> None:
        conn = self.db.connect()
        existing = conn.execute(
            "SELECT fact_id FROM pis_facts WHERE fact_id = ?", (fact.fact_id,)
        ).fetchone()
        now = _now()
        row = (
            fact.fact_id,
            project_id,
            fact.category.value,
            fact.key,
            _json(fact.value),
            fact.provenance.value,
            fact.confidence,
            fact.verification_status.value,
            fact.source_file,
            fact.source_location,
            fact.discovery_method,
            fact.first_observed or now,
            fact.last_verified,
            fact.freshness.value,
            fact.version,
        )
        if existing:
            conn.execute(
                """
                UPDATE pis_facts
                SET category = ?, key = ?, value = ?, provenance = ?,
                    confidence = ?, verification_status = ?, source_file = ?,
                    source_location = ?, discovery_method = ?,
                    first_observed = ?, last_verified = ?, freshness = ?,
                    version = version + 1
                WHERE fact_id = ?
                """,
                row[2:14] + (fact.fact_id,),
            )
        else:
            conn.execute(
                """
                INSERT INTO pis_facts
                (fact_id, project_id, category, key, value, provenance,
                 confidence, verification_status, source_file, source_location,
                 discovery_method, first_observed, last_verified, freshness, version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
        conn.commit()

    def get_fact(self, project_id: str, key: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM pis_facts WHERE project_id = ? AND key = ?",
            (project_id, key),
        ).fetchone()
        return self._row_to_fact_dict(row) if row else None

    def list_facts(
        self, project_id: str, category: Optional[str] = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        conn = self.db.connect()
        if category:
            rows = conn.execute(
                "SELECT * FROM pis_facts WHERE project_id = ? AND category = ? ORDER BY first_observed DESC LIMIT ?",
                (project_id, category, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM pis_facts WHERE project_id = ? ORDER BY first_observed DESC LIMIT ?",
                (project_id, limit),
            ).fetchall()
        return [self._row_to_fact_dict(r) for r in rows]

    def _row_to_fact_dict(self, row) -> dict[str, Any]:
        return {
            "fact_id": row[0],
            "project_id": row[1],
            "category": row[2],
            "key": row[3],
            "value": _parse_json(row[4]),
            "provenance": row[5],
            "confidence": row[6],
            "verification_status": row[7],
            "source_file": row[8],
            "source_location": row[9],
            "discovery_method": row[10],
            "first_observed": row[11],
            "last_verified": row[12],
            "freshness": row[13],
            "version": row[14],
        }

    # ------------------------------------------------------------------
    # Snapshots
    # ------------------------------------------------------------------

    def insert_snapshot(self, snapshot: ProjectSnapshot) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO pis_snapshots
            (snapshot_id, project_id, repository_fingerprint, analysis_version,
             created_at, fact_count, categories, completeness,
             known_limitations, source_fact_ids)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot.snapshot_id,
                str(snapshot.project_id),
                snapshot.repository_fingerprint,
                snapshot.analysis_version,
                snapshot.created_at,
                snapshot.fact_count,
                _json(snapshot.categories),
                snapshot.completeness,
                _json(snapshot.known_limitations),
                _json(snapshot.source_fact_ids),
            ),
        )
        conn.commit()

    def get_latest_snapshot(self, project_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM pis_snapshots WHERE project_id = ? ORDER BY created_at DESC LIMIT 1",
            (project_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "snapshot_id": row[0],
            "project_id": row[1],
            "repository_fingerprint": row[2],
            "analysis_version": row[3],
            "created_at": row[4],
            "fact_count": row[5],
            "categories": _parse_json(row[6]),
            "completeness": row[7],
            "known_limitations": _parse_json(row[8]),
            "source_fact_ids": _parse_json(row[9]),
        }

    # ------------------------------------------------------------------
    # EKDS knowledge
    # ------------------------------------------------------------------

    def upsert_knowledge(self, project_id: str, record: KnowledgeRecord) -> None:
        conn = self.db.connect()
        existing = conn.execute(
            "SELECT record_id FROM pis_knowledge WHERE record_id = ?",
            (record.record_id,),
        ).fetchone()
        now = _now()
        row = (
            record.record_id,
            project_id,
            record.category.value,
            record.title,
            record.content,
            record.lifecycle.value,
            _json(record.provenance.to_dict()),
            record.conflict_state.value,
            _json(record.conflicts_with),
            record.supersedes,
            _json(record.tags),
            record.created_at or now,
            now,
        )
        if existing:
            conn.execute(
                """
                UPDATE pis_knowledge
                SET category = ?, title = ?, content = ?, lifecycle = ?,
                    provenance = ?, conflict_state = ?, conflicts_with = ?,
                    supersedes = ?, tags = ?, updated_at = ?
                WHERE record_id = ?
                """,
                row[2:11] + (now, record.record_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO pis_knowledge
                (record_id, project_id, category, title, content, lifecycle,
                 provenance, conflict_state, conflicts_with, supersedes, tags,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                row,
            )
        conn.commit()

    def get_knowledge(self, record_id: str) -> Optional[dict[str, Any]]:
        conn = self.db.connect()
        row = conn.execute(
            "SELECT * FROM pis_knowledge WHERE record_id = ?", (record_id,)
        ).fetchone()
        return self._row_to_knowledge_dict(row) if row else None

    def query_knowledge(self, query: KnowledgeQuery) -> KnowledgeResult:
        conn = self.db.connect()
        sql = "SELECT * FROM pis_knowledge WHERE project_id = ?"
        params: list[Any] = [str(query.project_id)]
        if query.category:
            sql += " AND category = ?"
            params.append(query.category.value)
        if query.lifecycle:
            sql += " AND lifecycle = ?"
            params.append(query.lifecycle.value)
        if query.authoritative_only:
            sql += " AND lifecycle IN ('verified', 'confirmed')"
        if query.tags:
            for tag in query.tags:
                sql += " AND tags LIKE ?"
                params.append("%" + tag + "%")
        if query.search_text:
            sql += " AND (title LIKE ? OR content LIKE ?)"
            like = "%" + query.search_text + "%"
            params += [like, like]
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(query.limit + 1)
        rows = conn.execute(sql, tuple(params)).fetchall()
        truncated = len(rows) > query.limit
        rows = rows[: query.limit]
        records = [KnowledgeRecord.from_dict(self._row_to_knowledge_dict(r)) for r in rows]
        return KnowledgeResult(
            records=records,
            total_available=len(records) + (1 if truncated else 0),
            returned=len(records),
            truncated=truncated,
        )

    def _row_to_knowledge_dict(self, row) -> dict[str, Any]:
        return {
            "record_id": row[0],
            "project_id": row[1],
            "category": row[2],
            "title": row[3],
            "content": row[4],
            "lifecycle": row[5],
            "provenance": _parse_json(row[6]),
            "conflict_state": row[7],
            "conflicts_with": _parse_json(row[8]),
            "supersedes": row[9],
            "tags": _parse_json(row[10]),
            "created_at": row[11],
            "updated_at": row[12],
        }

    def insert_conflict(self, conflict: KnowledgeConflict) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO pis_conflicts
            (conflict_id, record_a, record_b, project_id, description,
             state, resolution, resolved_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                conflict.conflict_id,
                conflict.record_a,
                conflict.record_b,
                str(conflict.project_id),
                conflict.description,
                conflict.state.value,
                conflict.resolution,
                conflict.resolved_at,
                conflict.created_at,
            ),
        )
        conn.commit()

    # ------------------------------------------------------------------
    # CIS analysis persistence
    # ------------------------------------------------------------------

    def insert_analysis_run(
        self,
        run_id: str,
        project_id: str,
        status: str,
        file_count: int = 0,
        analyzed_count: int = 0,
        skipped_count: int = 0,
        duration_ms: Optional[float] = None,
        error: Optional[str] = None,
        completed_at: Optional[str] = None,
    ) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO pis_analysis_runs
            (run_id, project_id, status, file_count, analyzed_count,
             skipped_count, duration_ms, error, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (run_id, project_id, status, file_count, analyzed_count,
             skipped_count, duration_ms, error, completed_at),
        )
        conn.commit()

    def upsert_file_analysis(
        self, project_id: str, file_analysis: FileAnalysis
    ) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO pis_file_analysis
            (file_path, project_id, language, size_bytes, content_hash,
             test_file, generated, binary, skipped, skip_reason,
             confidence, analyzed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(file_path) DO UPDATE SET
                language=excluded.language, size_bytes=excluded.size_bytes,
                content_hash=excluded.content_hash, test_file=excluded.test_file,
                generated=excluded.generated, binary=excluded.binary,
                skipped=excluded.skipped, skip_reason=excluded.skip_reason,
                confidence=excluded.confidence, analyzed_at=excluded.analyzed_at
            """,
            (
                file_analysis.file_path,
                project_id,
                file_analysis.language,
                file_analysis.size_bytes,
                file_analysis.content_hash,
                1 if file_analysis.test_file else 0,
                1 if file_analysis.generated else 0,
                1 if file_analysis.binary else 0,
                1 if file_analysis.skipped else 0,
                file_analysis.skip_reason,
                file_analysis.confidence.value,
                file_analysis.analyzed_at,
            ),
        )
        conn.commit()

    def upsert_symbol(self, project_id: str, symbol: Symbol) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO pis_symbols
            (symbol_id, project_id, name, symbol_type, file_path, language,
             line_start, line_end, parent_symbol, signature, docstring, confidence)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol_id) DO UPDATE SET
                name=excluded.name, signature=excluded.signature,
                docstring=excluded.docstring, confidence=excluded.confidence
            """,
            (
                symbol.symbol_id,
                project_id,
                symbol.name,
                symbol.symbol_type.value,
                symbol.file_path,
                symbol.language,
                symbol.line_start,
                symbol.line_end,
                symbol.parent_symbol,
                symbol.signature,
                symbol.docstring,
                symbol.confidence.value,
            ),
        )
        conn.commit()

    def upsert_dependency(self, project_id: str, dep: Dependency, dep_id: str) -> None:
        conn = self.db.connect()
        conn.execute(
            """
            INSERT INTO pis_dependencies
            (dep_id, project_id, source_symbol, target_symbol, target_file,
             dependency_type, direct, confidence)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dep_id) DO NOTHING
            """,
            (
                dep_id,
                project_id,
                dep.source_symbol,
                dep.target_symbol,
                dep.target_file,
                dep.dependency_type,
                1 if dep.direct else 0,
                dep.confidence.value,
            ),
        )
        conn.commit()
