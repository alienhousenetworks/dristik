"""Durable, idempotent, multi-tenant history for completed AEO measurement scorecards.

Uses PostgreSQL when `DATABASE_URL` is configured with a `postgres://` or
`postgresql://` DSN; falls back cleanly to SQLite for local dev and unit tests.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.config import data_path

logger = logging.getLogger("dristik.aeo_analytics_history")

DB_PATH = data_path("aeo_analytics_history.db")


class AeoAnalyticsHistoryStore:
    def __init__(self, db_path: str = DB_PATH, database_url: Optional[str] = None):
        self.db_path = db_path
        env_url = database_url if database_url is not None else (os.getenv("DATABASE_URL") or "").strip()
        # Only use Postgres when an explicit postgres DSN is set AND caller didn't pass a custom test sqlite path
        self._pg_url: Optional[str] = (
            env_url
            if env_url.startswith(("postgres://", "postgresql://")) and db_path == DB_PATH
            else None
        )
        self._pg_driver: Optional[str] = None
        if self._pg_url:
            self._pg_driver = self._detect_pg_driver()
            if not self._pg_driver:
                logger.warning("Postgres DATABASE_URL set but neither psycopg nor psycopg2 is installed; falling back to SQLite.")
                self._pg_url = None

        if not self._pg_url:
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()

    @staticmethod
    def _detect_pg_driver() -> Optional[str]:
        try:
            import psycopg  # noqa: F401
            return "psycopg"
        except ImportError:
            pass
        try:
            import psycopg2  # noqa: F401
            return "psycopg2"
        except ImportError:
            return None

    def _connect_pg(self) -> Any:
        if self._pg_driver == "psycopg":
            import psycopg
            return psycopg.connect(self._pg_url)
        import psycopg2
        return psycopg2.connect(self._pg_url)

    def _connect_sqlite(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS aeo_analytics_snapshots (
                            analysis_id TEXT PRIMARY KEY,
                            tenant_id TEXT NOT NULL DEFAULT 'default',
                            domain TEXT NOT NULL,
                            captured_at TEXT NOT NULL,
                            formula_version TEXT NOT NULL,
                            scorecard_json TEXT NOT NULL
                        )
                    """)
                    cur.execute("""
                        CREATE INDEX IF NOT EXISTS idx_aeo_history_tenant_domain_time
                        ON aeo_analytics_snapshots(tenant_id, domain, captured_at ASC)
                    """)
                conn.commit()
            return

        with self._connect_sqlite() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS aeo_analytics_snapshots (
                    analysis_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL DEFAULT 'default',
                    domain TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    formula_version TEXT NOT NULL,
                    scorecard_json TEXT NOT NULL
                )
            """)
            # Safe migration for pre-existing local SQLite databases without tenant_id
            cols = {row[1] for row in conn.execute("PRAGMA table_info(aeo_analytics_snapshots)").fetchall()}
            if "tenant_id" not in cols:
                conn.execute("ALTER TABLE aeo_analytics_snapshots ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default'")
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_aeo_history_tenant_domain_time
                ON aeo_analytics_snapshots(tenant_id, domain, captured_at ASC)
            """)
            conn.commit()

    @staticmethod
    def _clean_domain(domain: Optional[str]) -> str:
        value = (domain or "").strip().lower()
        value = value.removeprefix("https://").removeprefix("http://")
        return value.split("/")[0].removeprefix("www.")

    def record_snapshot(
        self,
        analysis_id: str,
        domain: Optional[str],
        scorecard: Dict[str, Any],
        captured_at: Optional[str] = None,
        formula_version: str = "aeo-four-pillars-v1",
        tenant_id: str = "default",
    ) -> bool:
        """Insert one snapshot per completed analysis; repeated calls are safe."""
        clean_domain = self._clean_domain(domain)
        clean_tenant = (tenant_id or "default").strip() or "default"
        if not analysis_id or not clean_domain:
            return False
        timestamp = captured_at or datetime.now(timezone.utc).isoformat()
        serialized = json.dumps(scorecard, separators=(",", ":"), sort_keys=True)

        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO aeo_analytics_snapshots
                            (analysis_id, tenant_id, domain, captured_at, formula_version, scorecard_json)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (analysis_id) DO NOTHING
                        """,
                        (analysis_id, clean_tenant, clean_domain, timestamp, formula_version, serialized),
                    )
                    inserted = cur.rowcount == 1
                conn.commit()
                return inserted

        with self._connect_sqlite() as conn:
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO aeo_analytics_snapshots
                    (analysis_id, tenant_id, domain, captured_at, formula_version, scorecard_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (analysis_id, clean_tenant, clean_domain, timestamp, formula_version, serialized),
            )
            conn.commit()
            return cursor.rowcount == 1

    def get_domain_history(
        self,
        domain: str,
        limit: int = 100,
        tenant_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        clean_domain = self._clean_domain(domain)
        bounded_limit = max(1, min(int(limit), 500))
        clean_tenant = (tenant_id or "").strip() or None

        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    if clean_tenant:
                        cur.execute(
                            """
                            SELECT analysis_id, tenant_id, domain, captured_at, formula_version, scorecard_json
                            FROM aeo_analytics_snapshots
                            WHERE tenant_id = %s AND domain = %s
                            ORDER BY captured_at ASC, analysis_id ASC
                            LIMIT %s
                            """,
                            (clean_tenant, clean_domain, bounded_limit),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT analysis_id, tenant_id, domain, captured_at, formula_version, scorecard_json
                            FROM aeo_analytics_snapshots
                            WHERE domain = %s
                            ORDER BY captured_at ASC, analysis_id ASC
                            LIMIT %s
                            """,
                            (clean_domain, bounded_limit),
                        )
                    rows = cur.fetchall()
            return [
                {
                    "analysis_id": r[0],
                    "tenant_id": r[1],
                    "domain": r[2],
                    "captured_at": r[3],
                    "formula_version": r[4],
                    "scorecard": json.loads(r[5]),
                }
                for r in rows
            ]

        with self._connect_sqlite() as conn:
            if clean_tenant:
                rows = conn.execute(
                    """
                    SELECT analysis_id, tenant_id, domain, captured_at, formula_version, scorecard_json
                    FROM aeo_analytics_snapshots
                    WHERE tenant_id = ? AND domain = ?
                    ORDER BY captured_at ASC, analysis_id ASC
                    LIMIT ?
                    """,
                    (clean_tenant, clean_domain, bounded_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT analysis_id, tenant_id, domain, captured_at, formula_version, scorecard_json
                    FROM aeo_analytics_snapshots
                    WHERE domain = ?
                    ORDER BY captured_at ASC, analysis_id ASC
                    LIMIT ?
                    """,
                    (clean_domain, bounded_limit),
                ).fetchall()
        return [
            {
                "analysis_id": row["analysis_id"],
                "tenant_id": row["tenant_id"],
                "domain": row["domain"],
                "captured_at": row["captured_at"],
                "formula_version": row["formula_version"],
                "scorecard": json.loads(row["scorecard_json"]),
            }
            for row in rows
        ]


aeo_analytics_history_store = AeoAnalyticsHistoryStore()
