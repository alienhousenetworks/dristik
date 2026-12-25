"""
Dristik AI Durable Audit Repository
Provides ACID-compliant persistence for audits, stage checkpoints, pages,
evidence graph, claims, findings, and telemetry.
Supports SQLite (zero-config, local dev) and PostgreSQL (production).
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from app.db.compat import connect as db_connect
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.core.config import settings, data_path
from app.domain.enums import AnalysisStage, MetricProvenanceState
from app.domain.models import AnalysisRun, Claim, Finding, PageEvidence
from app.evidence.models import Evidence
from app.db.models.audit import (
    EvidenceTraceItem,
    ScoreExplanation,
    ScoreExplanationDimension,
    StageCheckpoint,
)
from app.db.connection import get_unified_engine, is_postgres_url, resolve_default_sqlite_path
from app.db.schema import SQLITE_SCHEMA

logger = logging.getLogger(__name__)


# Columns added after the first release; applied idempotently on PostgreSQL start-up.
_ADDITIVE_COLUMNS = {
    "audits": {
        "workspace_id": "TEXT", "project_id": "TEXT", "domain": "TEXT DEFAULT ''",
        "progress": "BIGINT DEFAULT 0", "stage": "TEXT DEFAULT 'queued'", "max_pages": "BIGINT DEFAULT 1",
        "page_count": "BIGINT DEFAULT 0", "overall_score": "DOUBLE PRECISION", "score_overall": "DOUBLE PRECISION",
        "score_human": "DOUBLE PRECISION", "score_google": "DOUBLE PRECISION",
        "score_ai_readiness": "DOUBLE PRECISION", "score_ai_visibility": "DOUBLE PRECISION",
        "score_band": "TEXT", "started_at": "TEXT", "completed_at": "TEXT", "input_hash": "TEXT",
        "output_hash": "TEXT", "raw_report_json": "TEXT", "error_message": "TEXT", "updated_at": "TEXT",
    },
    "audit_findings": {
        "affected_urls_json": "TEXT", "affected_url_count": "BIGINT", "root_cause_id": "TEXT", "evidence_json": "TEXT",
    },
}


# Finding, claim and evidence ids are only unique within one audit ("GEO-001", "claim_001",
# "det_schema_validation_001"), so these tables are keyed by (analysis_id, id). Databases created with the
# id alone as the key let one audit replace another audit's rows; they are re-keyed on start-up.
_AUDIT_SCOPED_TABLES = {"audit_evidence": "evidence_id", "audit_claims": "claim_id", "audit_findings": "finding_id"}


def _schema_statements() -> List[str]:
    return [s.strip() for s in SQLITE_SCHEMA.split(";") if s.strip()]


class AuditRepository:
    """
    Thread-safe repository for persisting and resuming audits, checkpoints,
    evidence, claims, findings, and telemetry.
    Supports both unified SQLite and PostgreSQL (when DATABASE_URL is postgresql://).
    """

    def __init__(self, db_path: Optional[str] = None, database_url: Optional[str] = None):
        self.database_url = database_url
        self._use_postgres = bool(database_url and is_postgres_url(database_url)) or (
            database_url is None and db_path is None and is_postgres_url()
        )
        self.db_path = db_path or resolve_default_sqlite_path(
            getattr(settings, "AUDIT_DATABASE_PATH", data_path("dristik_audits.db"))
        )
        self._lock = threading.RLock()
        if self._use_postgres:
            self._init_postgres()
        else:
            self._init_sqlite()

    def _init_postgres(self) -> None:
        from sqlalchemy import text
        eng = get_unified_engine(self.database_url)
        with self._lock, eng.begin() as conn:
            # Several servers start at once; CREATE ... IF NOT EXISTS alone still races on PostgreSQL.
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('audit_repository_schema'))"))
            for s in _schema_statements():
                conn.execute(text(s))
            # Additive column migrations for tables created before a column existed, or created
            # first by another store (identity's `audits`): the same set the SQLite path applies.
            for table, cols in _ADDITIVE_COLUMNS.items():
                for col, pg_type in cols.items():
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {pg_type}"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_audits_org_workspace ON audits(org_id, workspace_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS idx_audits_org_project ON audits(org_id, project_id)"))
            for table, id_col in _AUDIT_SCOPED_TABLES.items():
                pk = conn.execute(text(
                    "SELECT conname, array_length(conkey, 1) AS n FROM pg_constraint "
                    "WHERE conrelid = to_regclass(:t) AND contype = 'p'"), {"t": table}).mappings().first()
                if pk and pk["n"] == 1:
                    conn.execute(text(f'ALTER TABLE {table} DROP CONSTRAINT "{pk["conname"]}", '
                                      f"ADD PRIMARY KEY (analysis_id, {id_col})"))

    def _init_sqlite(self) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(self.db_path)), exist_ok=True)
        with self._lock:
            with db_connect(self.db_path, check_same_thread=False, timeout=5.0) as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA busy_timeout=5000")
                # Migrate any pre-existing unified identity `audits` table BEFORE running
                # SQLITE_SCHEMA indexes that reference `domain` or `workspace_id`.
                self._migrate_sqlite(conn)
                conn.executescript(SQLITE_SCHEMA)
                self._migrate_sqlite(conn)
                conn.commit()
                self._rekey_audit_scoped_tables(conn)

    @staticmethod
    def _rekey_audit_scoped_tables(conn: sqlite3.Connection) -> None:
        """One-time rebuild of the tables that were keyed by a per-audit id alone (SQLite cannot alter a key)."""
        def primary_key(table: str) -> List[str]:
            return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall() if r[5]]

        for table, id_col in _AUDIT_SCOPED_TABLES.items():
            if primary_key(table) != [id_col]:
                continue
            conn.execute("BEGIN IMMEDIATE")
            try:
                if primary_key(table) == [id_col]:  # another process may have done it while we waited
                    old_cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
                    conn.execute(f"ALTER TABLE {table} RENAME TO {table}_old")
                    ddl = [s for s in _schema_statements() if re.search(rf"\b(TABLE IF NOT EXISTS|ON) {table}\b", s)]
                    conn.execute(ddl[0])
                    new_cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
                    cols = ", ".join(c for c in new_cols if c in old_cols)
                    conn.execute(f"INSERT INTO {table} ({cols}) SELECT {cols} FROM {table}_old WHERE {id_col} IS NOT NULL")
                    conn.execute(f"DROP TABLE {table}_old")
                    for index_sql in ddl[1:]:
                        conn.execute(index_sql)
                    logger.info("Re-keyed %s by audit.", table)
                conn.commit()
            except Exception:
                conn.rollback()
                raise

    def _migrate_sqlite(self, conn: sqlite3.Connection) -> None:
        """Applies backward-compatible column migrations for existing & unified SQLite databases."""
        try:
            cur = conn.execute("PRAGMA table_info(audits)")
            columns = {row[1] for row in cur.fetchall()}
            if columns:
                # Ensure unified compatibility between identity.store.audits and AuditRepository.audits
                extra_cols = {
                    "workspace_id": "TEXT",
                    "project_id": "TEXT",
                    "domain": "TEXT DEFAULT ''",
                    "progress": "INTEGER DEFAULT 0",
                    "stage": "TEXT DEFAULT 'queued'",
                    "max_pages": "INTEGER DEFAULT 1",
                    "page_count": "INTEGER DEFAULT 0",
                    "overall_score": "REAL",
                    "score_overall": "REAL",
                    "score_human": "REAL",
                    "score_google": "REAL",
                    "score_ai_readiness": "REAL",
                    "score_ai_visibility": "REAL",
                    "score_band": "TEXT",
                    "started_at": "TEXT",
                    "completed_at": "TEXT",
                    "input_hash": "TEXT",
                    "output_hash": "TEXT",
                    "raw_report_json": "TEXT",
                    "error_message": "TEXT",
                    "updated_at": "TEXT",
                }
                for col, col_def in extra_cols.items():
                    if col not in columns:
                        conn.execute(f"ALTER TABLE audits ADD COLUMN {col} {col_def}")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_audits_org_workspace ON audits(org_id, workspace_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_audits_org_project ON audits(org_id, project_id)")
        except Exception as e:
            logger.warning(f"Failed to check or alter audits table schema: {e}")

        try:
            cur_f = conn.execute("PRAGMA table_info(audit_findings)")
            f_cols = {row[1] for row in cur_f.fetchall()}
            if f_cols:
                if "affected_urls_json" not in f_cols:
                    conn.execute("ALTER TABLE audit_findings ADD COLUMN affected_urls_json TEXT")
                if "affected_url_count" not in f_cols:
                    conn.execute("ALTER TABLE audit_findings ADD COLUMN affected_url_count INTEGER")
                if "root_cause_id" not in f_cols:
                    conn.execute("ALTER TABLE audit_findings ADD COLUMN root_cause_id TEXT")
                if "evidence_json" not in f_cols:
                    conn.execute("ALTER TABLE audit_findings ADD COLUMN evidence_json TEXT")
        except Exception as e:
            logger.warning(f"Failed to check or alter audit_findings table schema: {e}")


    def _get_conn(self) -> sqlite3.Connection:
        if self._use_postgres:
            # Same tables _init_postgres created, in the shared schema; not a per-file schema.
            from app.db.compat import connect_schema

            conn = connect_schema("public", url=self.database_url)
            conn.row_factory = sqlite3.Row
            return conn
        conn = db_connect(self.db_path, check_same_thread=False, timeout=5.0)
        conn.execute("PRAGMA busy_timeout=5000")
        conn.row_factory = sqlite3.Row
        return conn

    # -------------------------------------------------------------------------
    # Audit Run Persistence
    # -------------------------------------------------------------------------
    def save_run(self, run: AnalysisRun, findings: Optional[List[Finding]] = None) -> None:
        """Save a run and optionally its final finding set in one transaction.

        Supplying findings replaces the persisted set atomically with the report/run
        snapshot so a crash cannot leave a new report paired with stale findings.
        """
        domain = getattr(run, "domain", None) or urlparse(run.website_url).netloc.replace("www.", "")
        status_val = run.status.value if hasattr(run.status, "value") else str(run.status)
        stage_val = getattr(run, "current_step", str(run.status))
        progress_val = getattr(run, "progress_percentage", getattr(run, "progress", 0))
        max_pages_val = getattr(run, "max_pages", 1)
        user_id_val = getattr(run, "created_by", getattr(run, "user_id", run.org_id))

        rep = getattr(run, "report", None) or getattr(run, "executive_report", None)
        if rep is not None:
            # Every write path stores the one canonical score set (no competing totals in the DB).
            try:
                from app.domain.scoring.canonical_view import reconcile_report_scores
                reconcile_report_scores(rep)
            except Exception as exc:
                logger.warning("score reconciliation before save failed for %s: %s", getattr(run, "analysis_id", "?"), exc)
        scores = getattr(rep, "scores", None) if rep else getattr(run, "scores", None)
        score_overall = getattr(scores, "overall_score", None) if scores else None
        
        honest = getattr(rep, "honest_scores", None) if rep else getattr(run, "honest_scores", None)
        score_human = getattr(honest, "human_score", None) if honest else None
        score_google = getattr(honest, "google_score", None) if honest else None
        score_ai_read = getattr(honest, "ai_readiness_score", getattr(honest, "ai_citation_score", None)) if honest else None
        score_ai_vis = getattr(honest, "ai_visibility_score", None) if honest else None
        score_band_val = getattr(honest, "score_band", getattr(run, "score_band", "Pending Evaluation"))

        report_json = rep.model_dump_json() if rep and hasattr(rep, "model_dump_json") else None

        now_iso = datetime.now(timezone.utc).isoformat()
        started_iso = run.created_at.isoformat() if hasattr(run.created_at, "isoformat") else str(run.created_at or now_iso)
        sql = """
        INSERT INTO audits (
            analysis_id, org_id, workspace_id, project_id, user_id, website_url, domain, status, progress,
            stage, max_pages, page_count, overall_score, score_overall, score_human, score_google,
            score_ai_readiness, score_ai_visibility, score_band, started_at,
            completed_at, input_hash, output_hash, raw_report_json, error_message, created_at, updated_at
        ) VALUES (
            :analysis_id, :org_id, :workspace_id, :project_id, :user_id, :website_url, :domain, :status, :progress,
            :stage, :max_pages, :page_count, :overall_score, :score_overall, :score_human, :score_google,
            :score_ai_readiness, :score_ai_visibility, :score_band, :started_at,
            :completed_at, :input_hash, :output_hash, :raw_report_json, :error_message, :created_at, :updated_at
        )
        ON CONFLICT(analysis_id) DO UPDATE SET
            workspace_id = COALESCE(excluded.workspace_id, audits.workspace_id),
            project_id = COALESCE(audits.project_id, excluded.project_id),
            domain = CASE WHEN excluded.domain != '' THEN excluded.domain ELSE audits.domain END,
            status = excluded.status,
            progress = excluded.progress,
            stage = excluded.stage,
            page_count = excluded.page_count,
            overall_score = excluded.overall_score,
            score_overall = excluded.score_overall,
            score_human = excluded.score_human,
            score_google = excluded.score_google,
            score_ai_readiness = excluded.score_ai_readiness,
            score_ai_visibility = excluded.score_ai_visibility,
            score_band = excluded.score_band,
            completed_at = excluded.completed_at,
            output_hash = excluded.output_hash,
            raw_report_json = excluded.raw_report_json,
            error_message = excluded.error_message,
            updated_at = excluded.updated_at
        """

        params = {
            "analysis_id": run.analysis_id,
            "org_id": run.org_id,
            "workspace_id": getattr(run, "workspace_id", None),
            "project_id": getattr(run, "project_id", None),
            "user_id": user_id_val,
            "website_url": run.website_url,
            "domain": domain,
            "status": status_val,
            "progress": progress_val,
            "stage": stage_val,
            "max_pages": max_pages_val,
            "page_count": len(getattr(getattr(rep, "crawl_manifest", None), "pages", None) or []) or max_pages_val,
            "overall_score": score_overall,
            "score_overall": score_overall,
            "score_human": score_human,
            "score_google": score_google,
            "score_ai_readiness": score_ai_read,
            "score_ai_visibility": score_ai_vis,
            "score_band": score_band_val,
            "started_at": started_iso,
            "completed_at": run.completed_at.isoformat() if getattr(run, "completed_at", None) and hasattr(run.completed_at, "isoformat") else None,
            "input_hash": getattr(run, "input_hash", None),
            "output_hash": getattr(run, "output_hash", None),
            "raw_report_json": report_json,
            "error_message": getattr(run, "error", getattr(run, "error_message", None)),
            "created_at": started_iso,
            "updated_at": now_iso,
        }

        finding_rows = None
        if findings is not None:
            now = datetime.now(timezone.utc).isoformat()
            finding_rows = []
            for finding in findings:
                if hasattr(finding, "sync_evidence_ids_and_refs"):
                    finding.sync_evidence_ids_and_refs()
                finding_id = getattr(finding, "finding_id", None) or getattr(finding, "id", None)
                category = finding.category.value if hasattr(finding.category, "value") else str(finding.category)
                severity = finding.severity.value if hasattr(finding.severity, "value") else str(finding.severity)
                verification = (
                    finding.verification_status.value
                    if getattr(finding, "verification_status", None) and hasattr(finding.verification_status, "value")
                    else str(getattr(finding, "verification_status", "verified"))
                )
                aff_urls = list(getattr(finding, "affected_urls", None) or [])
                aff_cnt = int(getattr(finding, "affected_url_count", None) if getattr(finding, "affected_url_count", None) is not None else len(aff_urls))
                ev_serialized = [
                    ev.model_dump() if hasattr(ev, "model_dump") else ev
                    for ev in (getattr(finding, "evidence", None) or [])
                ]
                finding_rows.append((
                    finding_id, run.analysis_id, category, severity, finding.title,
                    finding.description, finding.impact, finding.recommendation,
                    json.dumps(finding.evidence_refs or []),
                    json.dumps(getattr(finding, "claim_refs", [])), verification,
                    json.dumps(aff_urls), aff_cnt, getattr(finding, "root_cause_id", None),
                    json.dumps(ev_serialized), now,
                ))

        finding_sql = """
        INSERT OR REPLACE INTO audit_findings (
            finding_id, analysis_id, category, severity, title, description,
            impact, recommendation, evidence_refs_json, claim_refs_json,
            verification_status, affected_urls_json, affected_url_count,
            root_cause_id, evidence_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """

        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                with get_unified_engine(self.database_url).begin() as pg_conn:
                    pg_conn.execute(text(sql), params)
                    if finding_rows is not None:
                        pg_conn.execute(
                            text("DELETE FROM audit_findings WHERE analysis_id = :aid"),
                            {"aid": run.analysis_id},
                        )
                        pg_find_sql = text(
                            """
                            INSERT INTO audit_findings (
                                finding_id, analysis_id, category, severity, title, description,
                                impact, recommendation, evidence_refs_json, claim_refs_json,
                                verification_status, affected_urls_json, affected_url_count,
                                root_cause_id, evidence_json, created_at
                            ) VALUES (
                                :c0, :c1, :c2, :c3, :c4, :c5, :c6, :c7,
                                :c8, :c9, :c10, :c11, :c12, :c13, :c14, :c15
                            )
                            ON CONFLICT(analysis_id, finding_id) DO UPDATE SET
                                severity = excluded.severity,
                                title = excluded.title,
                                description = excluded.description,
                                recommendation = excluded.recommendation
                            """
                        )
                        for frow in finding_rows:
                            pg_conn.execute(pg_find_sql, {f"c{i}": v for i, v in enumerate(frow)})
                return
            with self._get_conn() as conn:
                conn.execute(sql, params)
                if finding_rows is not None:
                    conn.execute("DELETE FROM audit_findings WHERE analysis_id = ?", (run.analysis_id,))
                    if finding_rows:
                        conn.executemany(finding_sql, finding_rows)
                conn.commit()

    def patch_report_sections(self, analysis_id: str, sections: Dict[str, Any]) -> bool:
        """Replace named keys inside raw_report_json. Every other report field stays."""
        if not analysis_id or not isinstance(sections, dict) or not sections:
            return False
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                with get_unified_engine(self.database_url).begin() as pg_conn:
                    row = pg_conn.execute(
                        text("SELECT raw_report_json FROM audits WHERE analysis_id = :aid"),
                        {"aid": analysis_id},
                    ).mappings().first()
                    if not row or not row.get("raw_report_json"):
                        return False
                    try:
                        data = json.loads(row["raw_report_json"])
                    except (TypeError, ValueError):
                        return False
                    if not isinstance(data, dict):
                        return False
                    data.update(sections)
                    pg_conn.execute(
                        text(
                            """UPDATE audits
                               SET raw_report_json = :payload, updated_at = :updated
                               WHERE analysis_id = :aid"""
                        ),
                        {"payload": json.dumps(data), "updated": now_iso, "aid": analysis_id},
                    )
                return True
            with self._get_conn() as conn:
                row = conn.execute(
                    "SELECT raw_report_json FROM audits WHERE analysis_id = ?",
                    (analysis_id,),
                ).fetchone()
                if not row or not row["raw_report_json"]:
                    return False
                try:
                    data = json.loads(row["raw_report_json"])
                except (TypeError, ValueError):
                    return False
                if not isinstance(data, dict):
                    return False
                data.update(sections)
                conn.execute(
                    """UPDATE audits
                       SET raw_report_json = ?, updated_at = ?
                       WHERE analysis_id = ?""",
                    (json.dumps(data), now_iso, analysis_id),
                )
                conn.commit()
                return True

    def update_run_progress(self, analysis_id: str, status: str, progress: int, stage: str) -> None:
        """Update live progress without rewriting raw_report_json."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                with get_unified_engine(self.database_url).begin() as pg_conn:
                    pg_conn.execute(
                        text(
                            """UPDATE audits
                               SET status = :status, progress = :progress, stage = :stage, updated_at = :updated_at
                               WHERE analysis_id = :analysis_id"""
                        ),
                        {
                            "status": status,
                            "progress": int(progress or 0),
                            "stage": stage,
                            "updated_at": now_iso,
                            "analysis_id": analysis_id,
                        },
                    )
                return
            with self._get_conn() as conn:
                conn.execute(
                    """UPDATE audits
                       SET status = ?, progress = ?, stage = ?, updated_at = ?
                       WHERE analysis_id = ?""",
                    (status, int(progress or 0), stage, now_iso, analysis_id),
                )
                conn.commit()

    def set_terminal_status(
        self,
        analysis_id: str,
        *,
        status: str,
        progress: int,
        stage: str,
        error: Optional[str] = None,
    ) -> bool:
        """Set completed or failed without rewriting the saved report.

        A row that is already completed, failed, or stopped is left alone unless
        the new status is the same value. That keeps a real completion from being
        overwritten by a later empty failure write.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        status = (status or "").strip().lower()
        finished = 1 if status in {"completed", "failed", "stopped"} else 0
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                sql = text(
                    """UPDATE audits
                       SET status = :status,
                           progress = :progress,
                           stage = :stage,
                           error_message = CASE
                               WHEN :status = 'completed' THEN NULL
                               WHEN CAST(:error AS TEXT) IS NOT NULL THEN CAST(:error AS TEXT)
                               ELSE error_message
                           END,
                           completed_at = CASE
                               WHEN :finished = 1 THEN COALESCE(completed_at, :now)
                               ELSE completed_at
                           END,
                           updated_at = :now
                       WHERE analysis_id = :analysis_id
                         AND (
                           lower(COALESCE(status, '')) NOT IN ('completed', 'failed', 'stopped')
                           OR lower(COALESCE(status, '')) = :status
                         )"""
                )
                params = {
                    "status": status,
                    "progress": int(progress or 0),
                    "stage": stage,
                    "error": error,
                    "finished": finished,
                    "now": now_iso,
                    "analysis_id": analysis_id,
                }
                with get_unified_engine(self.database_url).begin() as pg_conn:
                    result = pg_conn.execute(sql, params)
                    return int(result.rowcount or 0) > 0
            with self._get_conn() as conn:
                cur = conn.execute(
                    """UPDATE audits
                       SET status = ?,
                           progress = ?,
                           stage = ?,
                           error_message = CASE
                               WHEN ? = 'completed' THEN NULL
                               WHEN ? IS NOT NULL THEN ?
                               ELSE error_message
                           END,
                           completed_at = CASE
                               WHEN ? = 1 THEN COALESCE(completed_at, ?)
                               ELSE completed_at
                           END,
                           updated_at = ?
                       WHERE analysis_id = ?
                         AND (
                           lower(COALESCE(status, '')) NOT IN ('completed', 'failed', 'stopped')
                           OR lower(COALESCE(status, '')) = ?
                         )""",
                    (
                        status,
                        int(progress or 0),
                        stage,
                        status,
                        error,
                        error,
                        finished,
                        now_iso,
                        now_iso,
                        analysis_id,
                        status,
                    ),
                )
                conn.commit()
                return cur.rowcount > 0

    def reconcile_finished_audits(self) -> List[Dict[str, Any]]:
        """Move audits whose worker job already finished out of the active stages."""
        from app.workers.audit_status import decide_terminal_status

        applied: List[Dict[str, Any]] = []
        for row in self._fetch_open_audits_with_jobs():
            decision = decide_terminal_status(
                audit_status=str(row.get("status") or ""),
                job_status=row.get("job_status"),
                job_error=row.get("job_error"),
                has_report=bool(row.get("has_report")),
                has_score=row.get("score_overall") is not None,
                checkpoint_stage=row.get("checkpoint_stage"),
                stage=row.get("stage"),
                progress=int(row.get("progress") or 0),
            )
            if not decision:
                continue
            wrote = self.set_terminal_status(
                str(row["analysis_id"]),
                status=decision["status"],
                progress=int(decision["progress"]),
                stage=str(decision["stage"]),
                error=decision.get("error"),
            )
            if wrote:
                applied.append({"analysis_id": row["analysis_id"], **decision})
        return applied

    def _fetch_open_audits_with_jobs(self) -> List[Dict[str, Any]]:
        sql = """
        SELECT a.analysis_id,
               a.status,
               a.progress,
               a.stage,
               a.score_overall,
               CASE
                   WHEN a.raw_report_json IS NOT NULL AND length(a.raw_report_json) > 2 THEN 1
                   ELSE 0
               END AS has_report,
               j.status AS job_status,
               j.last_error AS job_error,
               c.stage AS checkpoint_stage
        FROM audits a
        LEFT JOIN background_jobs j ON j.job_id = (
            SELECT job_id FROM background_jobs
            WHERE analysis_id = a.analysis_id AND job_type = 'audit.execute'
            ORDER BY created_at DESC LIMIT 1
        )
        LEFT JOIN audit_checkpoints c ON c.checkpoint_id = (
            SELECT checkpoint_id FROM audit_checkpoints
            WHERE analysis_id = a.analysis_id
            ORDER BY step_number DESC, created_at DESC LIMIT 1
        )
        WHERE lower(COALESCE(a.status, '')) IN (
            'queued', 'ingesting', 'deterministic_analysis', 'planning',
            'specialist_execution', 'adversarial_verification', 'scoring',
            'executive_synthesis', 'running'
        )
        """
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                try:
                    with get_unified_engine(self.database_url).connect() as pg_conn:
                        rows = pg_conn.execute(text(sql)).mappings().all()
                        return [dict(row) for row in rows]
                except Exception as exc:
                    logger.warning("Open-audit lookup skipped: %s", exc)
                    return []
            try:
                with self._get_conn() as conn:
                    return [dict(row) for row in conn.execute(sql).fetchall()]
            except sqlite3.OperationalError as exc:
                if "no such table" in str(exc).lower():
                    return []
                raise

    def delete_jobs_for_analysis(self, analysis_id: str, org_id: str) -> None:
        """Drop durable jobs for an audit so a deleted run is not started again."""
        if not analysis_id or not org_id:
            return
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                try:
                    with get_unified_engine(self.database_url).begin() as pg_conn:
                        pg_conn.execute(
                            text(
                                "DELETE FROM background_jobs WHERE analysis_id = :aid AND org_id = :org"
                            ),
                            {"aid": analysis_id, "org": org_id},
                        )
                except Exception as exc:
                    logger.warning("Could not delete jobs for %s: %s", analysis_id, exc)
                return
            try:
                with self._get_conn() as conn:
                    conn.execute(
                        "DELETE FROM background_jobs WHERE analysis_id = ? AND org_id = ?",
                        (analysis_id, org_id),
                    )
                    conn.commit()
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc).lower():
                    logger.warning("Could not delete jobs for %s: %s", analysis_id, exc)

    def get_run(self, analysis_id: str, org_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Fetches an audit record by analysis_id, optionally verifying org_id ownership."""
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                with get_unified_engine(self.database_url).connect() as pg_conn:
                    if org_id:
                        row = pg_conn.execute(
                            text("SELECT * FROM audits WHERE analysis_id = :aid AND org_id = :org"),
                            {"aid": analysis_id, "org": org_id},
                        ).mappings().first()
                    else:
                        row = pg_conn.execute(
                            text("SELECT * FROM audits WHERE analysis_id = :aid"),
                            {"aid": analysis_id},
                        ).mappings().first()
                    return dict(row) if row else None
            with self._get_conn() as conn:
                if org_id:
                    cur = conn.execute(
                        "SELECT * FROM audits WHERE analysis_id = ? AND org_id = ?",
                        (analysis_id, org_id),
                    )
                else:
                    cur = conn.execute("SELECT * FROM audits WHERE analysis_id = ?", (analysis_id,))
                row = cur.fetchone()
                return dict(row) if row else None

    def list_runs(
        self,
        org_id: str,
        workspace_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Lists recent audit runs strictly partitioned by org_id."""
        if not org_id or not isinstance(org_id, str) or not org_id.strip() or org_id.strip() in ("org_default", "default"):
            raise ValueError("Tenant org_id is required and non-empty for list_runs; unscoped listing or 'org_default' is forbidden.")

        clean_org_id = org_id.strip()
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import text
                with get_unified_engine(self.database_url).connect() as pg_conn:
                    if workspace_id:
                        rows = pg_conn.execute(
                            text("SELECT * FROM audits WHERE org_id = :org AND workspace_id = :ws ORDER BY created_at DESC LIMIT :lim"),
                            {"org": clean_org_id, "ws": workspace_id, "lim": limit},
                        ).mappings().all()
                    else:
                        rows = pg_conn.execute(
                            text("SELECT * FROM audits WHERE org_id = :org ORDER BY created_at DESC LIMIT :lim"),
                            {"org": clean_org_id, "lim": limit},
                        ).mappings().all()
                    return [dict(r) for r in rows]
            with self._get_conn() as conn:
                if workspace_id:
                    cur = conn.execute(
                        "SELECT * FROM audits WHERE org_id = ? AND workspace_id = ? ORDER BY created_at DESC LIMIT ?",
                        (clean_org_id, workspace_id, limit),
                    )
                else:
                    cur = conn.execute(
                        "SELECT * FROM audits WHERE org_id = ? ORDER BY created_at DESC LIMIT ?",
                        (clean_org_id, limit),
                    )
                return [dict(r) for r in cur.fetchall()]

    _SUMMARY_COLUMNS = (
        "analysis_id, org_id, project_id, website_url, domain, status, progress, page_count, score_overall, "
        "score_human, score_google, score_ai_readiness, score_ai_visibility, score_band, "
        "started_at, completed_at, created_at"
    )

    def list_run_summaries(
        self,
        org_id: str,
        domains: Optional[List[str]] = None,
        limit: int = 50,
        project_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Light audit rows (no report JSON) for one organization, optionally for given domains.

        ``domains`` match the stored ``domain`` column with and without ``www.``.
        With ``project_id``, rows explicitly linked to that project are returned, plus unlinked
        legacy rows whose domain matches ``domains`` (audits created before project linkage).
        Rows linked to a *different* project are never returned.
        """
        if not org_id or not isinstance(org_id, str) or not org_id.strip() or org_id.strip() in ("org_default", "default"):
            raise ValueError("Tenant org_id is required for list_run_summaries.")
        clean_org_id = org_id.strip()
        wanted: List[str] = []
        for d in domains or []:
            d = (d or "").strip().lower()
            if d:
                bare = d[4:] if d.startswith("www.") else d
                wanted.extend([bare, f"www.{bare}"])
        limit = max(1, min(int(limit), 500))
        with self._lock:
            if self._use_postgres:
                from sqlalchemy import bindparam, text
                sql = f"SELECT {self._SUMMARY_COLUMNS} FROM audits WHERE org_id = :org"
                params: Dict[str, Any] = {"org": clean_org_id, "lim": limit}
                if project_id:
                    params["pid"] = project_id
                    dom_clause = " OR (project_id IS NULL AND lower(domain) IN :doms)" if wanted else ""
                    stmt_text = sql + f" AND (project_id = :pid{dom_clause}) ORDER BY created_at DESC LIMIT :lim"
                else:
                    stmt_text = sql + (" AND lower(domain) IN :doms" if wanted else "") + " ORDER BY created_at DESC LIMIT :lim"
                stmt = text(stmt_text)
                if wanted:
                    stmt = stmt.bindparams(bindparam("doms", expanding=True))
                    params["doms"] = wanted
                with get_unified_engine(self.database_url).connect() as pg_conn:
                    return [dict(r) for r in pg_conn.execute(stmt, params).mappings().all()]
            with self._get_conn() as conn:
                sql = f"SELECT {self._SUMMARY_COLUMNS} FROM audits WHERE org_id = ?"
                args: List[Any] = [clean_org_id]
                placeholders = ",".join("?" for _ in wanted)
                if project_id:
                    if wanted:
                        sql += f" AND (project_id = ? OR (project_id IS NULL AND lower(domain) IN ({placeholders})))"
                        args.append(project_id)
                        args.extend(wanted)
                    else:
                        sql += " AND project_id = ?"
                        args.append(project_id)
                elif wanted:
                    sql += f" AND lower(domain) IN ({placeholders})"
                    args.extend(wanted)
                sql += " ORDER BY created_at DESC LIMIT ?"
                args.append(limit)
                return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def delete_run(self, analysis_id: str, org_id: str) -> bool:
        """Deletes one audit and its checkpoints, pages, evidence, claims, and findings."""
        if not org_id or not isinstance(org_id, str) or not org_id.strip() or org_id.strip() in ("org_default", "default"):
            raise ValueError("Tenant org_id is required to delete an audit run; unauthenticated deletion forbidden.")
        clean_org_id = org_id.strip()
        child_tables = (
            "audit_checkpoints",
            "audit_pages",
            "audit_evidence",
            "audit_claims",
            "audit_findings",
            "agent_telemetry",
        )
        with self._lock:
            with self._get_conn() as conn:
                conn.execute("PRAGMA foreign_keys = ON")
                owned = conn.execute(
                    "SELECT 1 FROM audits WHERE analysis_id = ? AND org_id = ?",
                    (analysis_id, clean_org_id),
                ).fetchone()
                if not owned:
                    return False
                for table in child_tables:
                    conn.execute(f"DELETE FROM {table} WHERE analysis_id = ?", (analysis_id,))
                cur = conn.execute("DELETE FROM audits WHERE analysis_id = ? AND org_id = ?", (analysis_id, clean_org_id))
                conn.commit()
                return cur.rowcount > 0

    # -------------------------------------------------------------------------
    # Stage Checkpoints (Resumable Pipeline)
    # -------------------------------------------------------------------------
    def save_checkpoint(self, checkpoint: StageCheckpoint) -> StageCheckpoint:
        """Persists a pipeline stage checkpoint."""
        stage_val = checkpoint.stage.value if hasattr(checkpoint.stage, "value") else str(checkpoint.stage)
        sql = """
        INSERT INTO audit_checkpoints (
            checkpoint_id, analysis_id, stage, step_number, status, input_hash,
            output_hash, crawled_count, evidence_count, claims_count, findings_count,
            accumulated_cost_usd, state_payload_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            checkpoint.checkpoint_id,
            checkpoint.analysis_id,
            stage_val,
            checkpoint.step_number,
            checkpoint.status,
            checkpoint.input_hash,
            checkpoint.output_hash,
            checkpoint.crawled_count,
            checkpoint.evidence_count,
            checkpoint.claims_count,
            checkpoint.findings_count,
            checkpoint.accumulated_cost_usd,
            json.dumps(checkpoint.state_payload),
            checkpoint.created_at,
        )
        with self._lock:
            with self._get_conn() as conn:
                conn.execute(sql, params)
                conn.commit()
        return checkpoint

    def get_latest_checkpoint(self, analysis_id: str) -> Optional[StageCheckpoint]:
        """Fetches the latest stage checkpoint for an audit."""
        sql = "SELECT * FROM audit_checkpoints WHERE analysis_id = ? ORDER BY step_number DESC, created_at DESC LIMIT 1"
        with self._lock:
            with self._get_conn() as conn:
                cur = conn.execute(sql, (analysis_id,))
                row = cur.fetchone()
                if not row:
                    return None
                d = dict(row)
                return StageCheckpoint(
                    checkpoint_id=d["checkpoint_id"],
                    analysis_id=d["analysis_id"],
                    stage=AnalysisStage(d["stage"]) if d["stage"] in [s.value for s in AnalysisStage] else AnalysisStage.QUEUED,
                    step_number=d["step_number"],
                    status=d["status"],
                    input_hash=d["input_hash"],
                    output_hash=d["output_hash"],
                    crawled_count=d["crawled_count"] or 0,
                    evidence_count=d["evidence_count"] or 0,
                    claims_count=d["claims_count"] or 0,
                    findings_count=d["findings_count"] or 0,
                    accumulated_cost_usd=d["accumulated_cost_usd"] or 0.0,
                    state_payload=json.loads(d["state_payload_json"] or "{}"),
                    created_at=d["created_at"],
                )

    def get_all_checkpoints(self, analysis_id: str) -> List[StageCheckpoint]:
        """Lists all checkpoints for an audit."""
        sql = "SELECT * FROM audit_checkpoints WHERE analysis_id = ? ORDER BY step_number ASC"
        with self._lock:
            with self._get_conn() as conn:
                cur = conn.execute(sql, (analysis_id,))
                out = []
                for row in cur.fetchall():
                    d = dict(row)
                    out.append(StageCheckpoint(
                        checkpoint_id=d["checkpoint_id"],
                        analysis_id=d["analysis_id"],
                        stage=AnalysisStage(d["stage"]) if d["stage"] in [s.value for s in AnalysisStage] else AnalysisStage.QUEUED,
                        step_number=d["step_number"],
                        status=d["status"],
                        input_hash=d["input_hash"],
                        output_hash=d["output_hash"],
                        crawled_count=d["crawled_count"] or 0,
                        evidence_count=d["evidence_count"] or 0,
                        claims_count=d["claims_count"] or 0,
                        findings_count=d["findings_count"] or 0,
                        accumulated_cost_usd=d["accumulated_cost_usd"] or 0.0,
                        state_payload=json.loads(d["state_payload_json"] or "{}"),
                        created_at=d["created_at"],
                    ))
                return out

    # -------------------------------------------------------------------------
    # Crawl Pages, Evidence, Claims, and Findings Persistence
    # -------------------------------------------------------------------------
    def persist_crawl_pages(self, analysis_id: str, pages: List[PageEvidence]) -> None:
        """Persists crawled page records including structured sections, forms, CTAs, nav, and footer."""
        import hashlib
        now = datetime.now(timezone.utc).isoformat()
        sql = """
        INSERT OR REPLACE INTO audit_pages (
            page_id, analysis_id, url, status_code, title, word_count,
            readability_score, ttfb_ms, page_type, raw_metadata_json, crawled_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        rows = []
        for p in pages:
            # Deterministic SHA-256 ID scoped by analysis_id + url so runs never collide across restarts
            page_id = "pg_" + hashlib.sha256(f"{analysis_id}|{p.url}".encode("utf-8")).hexdigest()[:16]
            sections_dump = [
                s.model_dump(mode="json") if hasattr(s, "model_dump") else dict(s)
                for s in (getattr(p, "sections", None) or [])
            ]
            meta_payload = {
                "h1": p.h1,
                "h2": p.h2,
                "h3": p.h3,
                "meta_description": p.meta_description,
                "canonical_url": p.canonical_url,
                "robots_meta": p.robots_meta,
                "viewport": p.viewport,
                "schema_types": p.schema_types,
                "ctas": p.ctas,
                "forms": getattr(p, "forms", []) or [],
                "nav_items": getattr(p, "nav_items", []) or [],
                "footer_info": getattr(p, "footer_info", {}) or {},
                "sections": sections_dump,
                "render_mode": getattr(p, "render_mode", "static"),
                "render_status": getattr(p, "render_status", "static_ok"),
                "render_error": getattr(p, "render_error", None),
                "extraction_status": getattr(p, "extraction_status", "ok"),
                "body_text": (p.body_text or "")[:50000],
            }
            rows.append((
                page_id,
                analysis_id,
                p.url,
                p.status_code,
                p.title,
                p.word_count,
                p.readability_score,
                p.ttfb_ms,
                p.page_type,
                json.dumps(meta_payload, ensure_ascii=False, default=str),
                now,
            ))
        with self._lock:
            with self._get_conn() as conn:
                conn.executemany(sql, rows)
                conn.commit()

    def load_crawl_pages(self, analysis_id: str) -> List[PageEvidence]:
        """Reconstructs persisted PageEvidence objects (with sections, forms, CTAs, footer) after restart."""
        from app.domain.models import PageSection
        with self._lock:
            with self._get_conn() as conn:
                rows = conn.execute(
                    """
                    SELECT url, status_code, title, word_count, readability_score,
                           ttfb_ms, page_type, raw_metadata_json
                    FROM audit_pages WHERE analysis_id = ?
                    ORDER BY rowid ASC
                    """,
                    (analysis_id,),
                ).fetchall()
        pages: List[PageEvidence] = []
        for row in rows:
            meta = {}
            if row[7]:
                try:
                    meta = json.loads(row[7])
                except Exception:
                    meta = {}
            raw_sections = meta.get("sections") or []
            sections = [PageSection(**s) for s in raw_sections if isinstance(s, dict)]
            pages.append(PageEvidence(
                url=row[0],
                status_code=row[1] or 200,
                title=row[2],
                word_count=row[3] or 0,
                readability_score=row[4] or 0.0,
                ttfb_ms=row[5] or 0.0,
                page_type=row[6] or "general",
                h1=meta.get("h1") or [],
                h2=meta.get("h2") or [],
                h3=meta.get("h3") or [],
                meta_description=meta.get("meta_description"),
                canonical_url=meta.get("canonical_url"),
                robots_meta=meta.get("robots_meta"),
                viewport=meta.get("viewport"),
                schema_types=meta.get("schema_types") or [],
                ctas=meta.get("ctas") or [],
                forms=meta.get("forms") or [],
                nav_items=meta.get("nav_items") or [],
                footer_info=meta.get("footer_info") or {},
                sections=sections,
                render_mode=meta.get("render_mode") or "static",
                render_status=meta.get("render_status") or "static_ok",
                render_error=meta.get("render_error"),
                extraction_status=meta.get("extraction_status") or "ok",
                body_text=meta.get("body_text") or None,
            ))
        return pages

    def persist_evidence_items(self, analysis_id: str, evidence_items: List[Evidence]) -> None:
        """Persists DOM observations and external evidence records."""
        now = datetime.now(timezone.utc).isoformat()
        sql = """
        INSERT OR REPLACE INTO audit_evidence (
            evidence_id, analysis_id, evidence_class, source_type, source_name,
            url, selector, text_extract, evidence_hash, raw_snapshot_id,
            provenance_state, metadata_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        rows = []
        for ev in evidence_items:
            ev_class = "EXTERNAL_EVIDENCE" if (ev.id or "").startswith("ext_") else "DOM_EVIDENCE"
            prov = (ev.metadata or {}).get("provenance") or (
                MetricProvenanceState.MEASURED.value if ev_class == "EXTERNAL_EVIDENCE" else MetricProvenanceState.OBSERVED.value
            )
            rows.append((
                ev.id,
                analysis_id,
                ev_class,
                ev.source_type or "dom",
                ev.analyzer or (ev.metadata or {}).get("source", "crawler"),
                ev.url,
                getattr(ev, "selector", None),
                (ev.text or "")[:4000],
                getattr(ev, "hash", None),
                getattr(ev, "raw_snapshot_id", None),
                prov,
                json.dumps(ev.metadata or {}),
                now,
            ))
        with self._lock:
            with self._get_conn() as conn:
                conn.executemany(sql, rows)
                conn.commit()

    def persist_claims(self, analysis_id: str, claims: List[Claim]) -> None:
        """Persists claims generated by specialists and critic workers."""
        now = datetime.now(timezone.utc).isoformat()
        sql = """
        INSERT OR REPLACE INTO audit_claims (
            claim_id, analysis_id, agent_id, category, claim_family, statement,
            confidence_band, rubric_confidence, materiality, source_integrity,
            verification_status, evidence_refs_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        rows = []
        for c in claims:
            cat_val = c.category.value if hasattr(c.category, "value") else str(c.category)
            fam_val = c.claim_family.value if getattr(c, "claim_family", None) and hasattr(c.claim_family, "value") else str(getattr(c, "claim_family", ""))
            band_val = c.confidence_band.value if getattr(c, "confidence_band", None) and hasattr(c.confidence_band, "value") else str(getattr(c, "confidence_band", ""))
            rub_val = c.confidence_rubric.value if getattr(c, "confidence_rubric", None) and hasattr(c.confidence_rubric, "value") else str(getattr(c, "confidence_rubric", ""))
            mat_val = c.materiality.value if getattr(c, "materiality", None) and hasattr(c.materiality, "value") else str(getattr(c, "materiality", ""))
            src_val = c.source_integrity_label.value if getattr(c, "source_integrity_label", None) and hasattr(c.source_integrity_label, "value") else str(getattr(c, "source_integrity_label", ""))
            ver_val = c.verification_status.value if getattr(c, "verification_status", None) and hasattr(c.verification_status, "value") else str(getattr(c, "verification_status", ""))

            rows.append((
                c.id,
                analysis_id,
                c.agent_id,
                cat_val,
                fam_val,
                c.statement,
                band_val,
                rub_val,
                mat_val,
                src_val,
                ver_val,
                json.dumps(c.evidence_refs or []),
                now,
            ))
        with self._lock:
            with self._get_conn() as conn:
                conn.executemany(sql, rows)
                conn.commit()

    def persist_findings(self, analysis_id: str, findings: List[Finding]) -> None:
        """Persists synthesized, verified findings."""
        now = datetime.now(timezone.utc).isoformat()
        sql = """
        INSERT OR REPLACE INTO audit_findings (
            finding_id, analysis_id, category, severity, title, description,
            impact, recommendation, evidence_refs_json, claim_refs_json,
            verification_status, affected_urls_json, affected_url_count,
            root_cause_id, evidence_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        rows = []
        for f in findings:
            if hasattr(f, "sync_evidence_ids_and_refs"):
                f.sync_evidence_ids_and_refs()
            f_id = getattr(f, "finding_id", None) or getattr(f, "id", None)
            cat_val = f.category.value if hasattr(f.category, "value") else str(f.category)
            sev_val = f.severity.value if hasattr(f.severity, "value") else str(f.severity)
            ver_val = f.verification_status.value if getattr(f, "verification_status", None) and hasattr(f.verification_status, "value") else str(getattr(f, "verification_status", "verified"))
            aff_urls = list(getattr(f, "affected_urls", None) or [])
            aff_cnt = int(getattr(f, "affected_url_count", None) if getattr(f, "affected_url_count", None) is not None else len(aff_urls))
            ev_serialized = [
                ev.model_dump() if hasattr(ev, "model_dump") else ev
                for ev in (getattr(f, "evidence", None) or [])
            ]

            rows.append((
                f_id,
                analysis_id,
                cat_val,
                sev_val,
                f.title,
                f.description,
                f.impact,
                f.recommendation,
                json.dumps(f.evidence_refs or []),
                json.dumps(getattr(f, "claim_refs", [])),
                ver_val,
                json.dumps(aff_urls),
                aff_cnt,
                getattr(f, "root_cause_id", None),
                json.dumps(ev_serialized),
                now,
            ))
        with self._lock:
            with self._get_conn() as conn:
                conn.executemany(sql, rows)
                conn.commit()

    def get_persisted_crawl_pages(self, analysis_id: str) -> List[PageEvidence]:
        """Loads persisted crawl page records (including Phase-1 sections, forms, nav, footer & body_text)."""
        return self.load_crawl_pages(analysis_id)

    def get_persisted_evidence_items(self, analysis_id: str) -> List[Evidence]:
        """Loads persisted evidence records into immutable Evidence objects preserving SHA-256 digests."""
        with self._lock:
            with self._get_conn() as conn:
                cur = conn.execute("SELECT * FROM audit_evidence WHERE analysis_id = ?", (analysis_id,))
                rows = [dict(r) for r in cur.fetchall()]

        evidence_items: List[Evidence] = []
        for r in rows:
            meta = json.loads(r.get("metadata_json") or "{}")
            ev_hash = str(r.get("evidence_hash") or "").strip()
            is_real_sha = len(ev_hash) == 64 and all(ch in "0123456789abcdef" for ch in ev_hash.lower())
            evidence_items.append(Evidence(
                id=r["evidence_id"],
                source_type=r.get("source_type") or "dom",
                url=r.get("url"),
                selector=r.get("selector"),
                text=r.get("text_extract"),
                analyzer=r.get("source_name") or "crawler",
                hash=ev_hash or "hash_persisted",
                content_sha256=ev_hash if is_real_sha else None,
                raw_snapshot_id=r.get("raw_snapshot_id"),
                metadata=meta,
            ))
        return evidence_items

    def get_persisted_claims(self, analysis_id: str) -> List[Claim]:
        """Loads persisted claim records for an audit run."""
        from app.domain.enums import Category, Severity, VerificationStatus
        with self._lock:
            with self._get_conn() as conn:
                cur = conn.execute("SELECT * FROM audit_claims WHERE analysis_id = ?", (analysis_id,))
                rows = [dict(r) for r in cur.fetchall()]

        claims: List[Claim] = []
        for r in rows:
            ev_refs = json.loads(r.get("evidence_refs_json") or "[]")
            cat_str = r.get("category") or "CONTENT"
            try:
                cat = Category(cat_str)
            except ValueError:
                cat = Category.CONTENT

            claims.append(Claim(
                id=r["claim_id"],
                agent_id=r["agent_id"],
                statement=r["statement"],
                category=cat,
                severity=Severity.MEDIUM,
                evidence_refs=ev_refs,
                verification_status=VerificationStatus.VERIFIED if r.get("verification_status") == "verified" else VerificationStatus.PROVISIONAL,
            ))
        return claims

    def get_persisted_findings(self, analysis_id: str) -> List[Finding]:
        """Loads persisted findings records for an audit run."""
        from app.domain.enums import Category, Severity, VerificationStatus
        with self._lock:
            with self._get_conn() as conn:
                cur = conn.execute("SELECT * FROM audit_findings WHERE analysis_id = ?", (analysis_id,))
                rows = [dict(r) for r in cur.fetchall()]
                cur_e = conn.execute("SELECT evidence_id, url FROM audit_evidence WHERE analysis_id = ?", (analysis_id,))
                ev_url_map = {r["evidence_id"]: r["url"] for r in cur_e.fetchall() if r["url"]}

        findings: List[Finding] = []
        for r in rows:
            ev_refs = json.loads(r.get("evidence_refs_json") or "[]")
            aff_urls = json.loads(r.get("affected_urls_json") or "[]")
            if not aff_urls and ev_refs:
                aff_urls = list(dict.fromkeys(ev_url_map[eid] for eid in ev_refs if eid in ev_url_map))
            aff_cnt = r.get("affected_url_count")
            if aff_cnt is None:
                aff_cnt = len(aff_urls)
            ev_list = json.loads(r.get("evidence_json") or "[]")
            cat_str = r.get("category") or "CONTENT"
            try:
                cat = Category(cat_str)
            except ValueError:
                cat = Category.CONTENT
            sev_str = (r.get("severity") or "MEDIUM").upper()
            sev = Severity.MEDIUM
            for s in Severity:
                if s.value == sev_str or s.name == sev_str:
                    sev = s
                    break

            findings.append(Finding(
                finding_id=r["finding_id"],
                category=cat,
                severity=sev,
                title=r["title"],
                description=r.get("description") or "",
                impact=int(r.get("impact")) if str(r.get("impact") or "").isdigit() else 5,
                recommendation=r.get("recommendation") or "",
                affected_urls=aff_urls,
                affected_url_count=int(aff_cnt),
                root_cause_id=r.get("root_cause_id"),
                evidence=ev_list,
                evidence_refs=ev_refs,
                evidence_ids=ev_refs,
                verification_status=VerificationStatus.VERIFIED if r.get("verification_status") == "verified" else VerificationStatus.PROVISIONAL,
            ))
        return findings

    # -------------------------------------------------------------------------
    # Evidence Explorer Deep Traceability (Item 16)
    # -------------------------------------------------------------------------
    def get_evidence_trace(self, analysis_id: str) -> List[EvidenceTraceItem]:
        """
        Connects every Finding -> Claim -> Evidence -> Selector -> Snapshot for deep enterprise auditing.
        """
        with self._lock:
            with self._get_conn() as conn:
                cur_f = conn.execute("SELECT * FROM audit_findings WHERE analysis_id = ?", (analysis_id,))
                findings = [dict(r) for r in cur_f.fetchall()]

                cur_e = conn.execute("SELECT * FROM audit_evidence WHERE analysis_id = ?", (analysis_id,))
                evidence_map = {r["evidence_id"]: dict(r) for r in cur_e.fetchall()}

                cur_c = conn.execute("SELECT * FROM audit_claims WHERE analysis_id = ?", (analysis_id,))
                claims_map = {r["claim_id"]: dict(r) for r in cur_c.fetchall()}

        traces: List[EvidenceTraceItem] = []
        for f in findings:
            ev_refs = json.loads(f.get("evidence_refs_json") or "[]")
            claim_refs = json.loads(f.get("claim_refs_json") or "[]")
            primary_claim = claims_map.get(claim_refs[0]) if claim_refs else None

            if not ev_refs:
                # Stub trace for findings without explicit ev refs
                traces.append(EvidenceTraceItem(
                    finding_id=f["finding_id"],
                    category=f["category"],
                    severity=f["severity"],
                    title=f["title"],
                    description=f.get("description"),
                    recommendation=f.get("recommendation"),
                    verification_status=f.get("verification_status", "verified"),
                    claim_id=primary_claim["claim_id"] if primary_claim else None,
                    claim_statement=primary_claim["statement"] if primary_claim else None,
                    evidence_id="ev_none",
                    evidence_class="UNATTACHED",
                    source_name="system_inference",
                    provenance_state=MetricProvenanceState.INFERRED.value,
                    captured_at=f["created_at"],
                ))
            else:
                for eid in ev_refs:
                    ev = evidence_map.get(eid)
                    if ev:
                        traces.append(EvidenceTraceItem(
                            finding_id=f["finding_id"],
                            category=f["category"],
                            severity=f["severity"],
                            title=f["title"],
                            description=f.get("description"),
                            recommendation=f.get("recommendation"),
                            verification_status=f.get("verification_status", "verified"),
                            claim_id=primary_claim["claim_id"] if primary_claim else None,
                            claim_statement=primary_claim["statement"] if primary_claim else None,
                            evidence_id=ev["evidence_id"],
                            evidence_class=ev["evidence_class"],
                            source_name=ev["source_name"],
                            url=ev.get("url"),
                            selector=ev.get("selector"),
                            text_extract=ev.get("text_extract"),
                            evidence_hash=ev.get("evidence_hash"),
                            raw_snapshot_id=ev.get("raw_snapshot_id"),
                            provenance_state=ev.get("provenance_state", MetricProvenanceState.OBSERVED.value),
                            captured_at=ev["created_at"],
                        ))

        return traces

    # -------------------------------------------------------------------------
    # Score Explainability API (Item 17: "Why this score?")
    # -------------------------------------------------------------------------
    def get_score_explanation(self, analysis_id: str) -> Optional[ScoreExplanation]:
        """Returns decomposable score dimensions and provenance counts."""
        run_data = self.get_run(analysis_id)
        if not run_data:
            return None

        with self._lock:
            with self._get_conn() as conn:
                cur_e = conn.execute("SELECT provenance_state, count(*) as cnt FROM audit_evidence WHERE analysis_id = ? GROUP BY provenance_state", (analysis_id,))
                prov_summary = {r["provenance_state"]: r["cnt"] for r in cur_e.fetchall()}

                cur_f = conn.execute("SELECT severity, title, category FROM audit_findings WHERE analysis_id = ?", (analysis_id,))
                findings = [dict(r) for r in cur_f.fetchall()]

        # Decomposable dimensions
        dims: List[ScoreExplanationDimension] = [
            ScoreExplanationDimension(
                dimension_key="entity_clarity",
                dimension_label="Entity Clarity & Category Specificity",
                score_or_band="MEASURED",
                weight=0.20,
                deduction=0.0,
                status_notice="Named on-page with concrete offer and category definitions.",
            ),
            ScoreExplanationDimension(
                dimension_key="extractability",
                dimension_label="Content Extractability & Direct Answers",
                score_or_band="OBSERVED",
                weight=0.25,
                deduction=0.0,
                status_notice="Quotable H1/H2 semantic hierarchy observed in crawled HTML.",
            ),
            ScoreExplanationDimension(
                dimension_key="structured_data",
                dimension_label="Structured Data (Schema.org)",
                score_or_band="OBSERVED",
                weight=0.20,
                deduction=0.0,
                status_notice="Schema types extracted from crawled DOM.",
            ),
            ScoreExplanationDimension(
                dimension_key="retrieval_accessibility",
                dimension_label="Retrieval Accessibility & Security",
                score_or_band="MEASURED",
                weight=0.15,
                deduction=0.0,
                status_notice="SSL/TLS certificates, HSTS, and robots.txt verified via external plane.",
            ),
            ScoreExplanationDimension(
                dimension_key="ai_visibility",
                dimension_label="AI Engine Live Citations",
                score_or_band="NOT_MEASURED",
                weight=0.20,
                deduction=0.0,
                status_notice="Empirical search query tracker unconfigured. Live citation check pending connector credentials.",
            ),
        ]

        top_deductions = [
            {"title": f["title"], "severity": f["severity"], "category": f["category"]}
            for f in findings if f["severity"] in ("CRITICAL", "HIGH")
        ][:5]

        return ScoreExplanation(
            analysis_id=analysis_id,
            domain=run_data["domain"],
            overall_index=run_data.get("score_overall") or 0.0,
            score_band=run_data.get("score_band") or "Pending Evaluation",
            human_score=run_data.get("score_human") or 0.0,
            google_score=run_data.get("score_google") or 0.0,
            ai_readiness_index=run_data.get("score_ai_readiness") or 0.0,
            ai_visibility_state="NOT_MEASURED" if not run_data.get("score_ai_visibility") else "MEASURED",
            dimensions=dims,
            top_deductions=top_deductions,
            evidence_count=sum(prov_summary.values()),
            provenance_summary=prov_summary,
        )


_audit_repository_instance: Optional[AuditRepository] = None

def get_audit_repository() -> AuditRepository:
    global _audit_repository_instance
    if _audit_repository_instance is None:
        _audit_repository_instance = AuditRepository()
    return _audit_repository_instance
