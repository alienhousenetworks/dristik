"""Unified Evidence & Canonical Temporal Brand Fact Repository.

Provides tenant-isolated persistence for:
- `EvidenceRecord`: traceable, content-hashed evidence records with explicit
  provenance (`RAW`, `MEASURED`, `DERIVED`, `EXTERNAL`, `MODEL_ASSESSED`).
- `BrandFact`: canonical brand knowledge with temporal validity windows
  (`valid_from`, `valid_until`) so historical facts are never silently overwritten.

Uses PostgreSQL when `DATABASE_URL` is configured with a `postgres://` or
`postgresql://` DSN; falls back cleanly to SQLite for local dev and tests.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
from app.db.compat import connect as db_connect
import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.config import data_path

logger = logging.getLogger("dristik.aeo_evidence_store")

DB_PATH = data_path("aeo_evidence_facts.db")


class EvidenceProvenance(str, Enum):
    RAW = "RAW"
    MEASURED = "MEASURED"
    DERIVED = "DERIVED"
    EXTERNAL = "EXTERNAL"
    MODEL_ASSESSED = "MODEL_ASSESSED"


class EvidenceRecord(BaseModel):
    evidence_id: str = Field(default_factory=lambda: f"ev_{uuid.uuid4().hex[:12]}")
    analysis_id: str
    tenant_id: str = "default"
    evidence_type: str  # PAGE_CONTENT, HTML_ELEMENT, JSON_LD, META_TAG, BRAND_FACT, PRODUCT_FACT, EXTERNAL_SOURCE, SEARCH_QUERY, AI_RESPONSE, AI_CITATION, COMPETITOR_OBSERVATION
    source_type: str
    source_url: Optional[str] = None
    source_document_id: Optional[str] = None
    content_hash: Optional[str] = None
    extracted_value: Dict[str, Any] = Field(default_factory=dict)
    observed_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    collected_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    confidence: Optional[float] = None
    provenance: EvidenceProvenance = EvidenceProvenance.RAW
    status: str = "VERIFIED"


class BrandFact(BaseModel):
    fact_id: str = Field(default_factory=lambda: f"fact_{uuid.uuid4().hex[:12]}")
    tenant_id: str = "default"
    entity_id: str
    predicate: str  # product_price, return_policy, shipping_threshold, warranty, contact_email, etc.
    value: str
    unit: Optional[str] = None
    source_url: Optional[str] = None
    evidence_id: Optional[str] = None
    valid_from: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    valid_until: Optional[str] = None
    verification_status: str = "VERIFIED"  # VERIFIED | UNVERIFIED | SUPERSEDED
    confidence: float = 1.0


class AeoEvidenceStore:
    """Tenant-isolated store for EvidenceRecord and temporal BrandFact rows."""

    def __init__(self, db_path: str = DB_PATH, database_url: Optional[str] = None):
        self.db_path = db_path
        env_url = database_url if database_url is not None else (os.getenv("DATABASE_URL") or "").strip()
        self._pg_url: Optional[str] = (
            env_url
            if env_url.startswith(("postgres://", "postgresql://")) and db_path == DB_PATH
            else None
        )
        self._pg_driver: Optional[str] = self._detect_pg_driver() if self._pg_url else None
        if self._pg_url and not self._pg_driver:
            self._pg_url = None
        if not self._pg_url:
            os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_db()

    @staticmethod
    def _detect_pg_driver() -> Optional[str]:
        for mod in ("psycopg", "psycopg2"):
            try:
                __import__(mod)
                return mod
            except ImportError:
                continue
        return None

    def _connect_pg(self) -> Any:
        mod = __import__(self._pg_driver)  # type: ignore[arg-type]
        return mod.connect(self._pg_url)

    def _connect_sqlite(self) -> sqlite3.Connection:
        conn = db_connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        ddl = [
            """
            CREATE TABLE IF NOT EXISTS aeo_evidence_records (
                evidence_id TEXT PRIMARY KEY,
                analysis_id TEXT NOT NULL,
                tenant_id TEXT NOT NULL,
                evidence_type TEXT NOT NULL,
                source_type TEXT NOT NULL,
                source_url TEXT,
                source_document_id TEXT,
                content_hash TEXT,
                extracted_value_json TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                collected_at TEXT NOT NULL,
                confidence REAL,
                provenance TEXT NOT NULL,
                status TEXT NOT NULL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_aeo_ev_tenant_analysis
            ON aeo_evidence_records(tenant_id, analysis_id)
            """,
            """
            CREATE TABLE IF NOT EXISTS aeo_brand_facts (
                fact_id TEXT PRIMARY KEY,
                tenant_id TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                predicate TEXT NOT NULL,
                value TEXT NOT NULL,
                unit TEXT,
                source_url TEXT,
                evidence_id TEXT,
                valid_from TEXT NOT NULL,
                valid_until TEXT,
                verification_status TEXT NOT NULL,
                confidence REAL NOT NULL
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS idx_aeo_facts_tenant_entity_pred
            ON aeo_brand_facts(tenant_id, entity_id, predicate)
            """,
        ]
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    for stmt in ddl:
                        cur.execute(stmt)
                conn.commit()
            return
        with self._connect_sqlite() as conn:
            for stmt in ddl:
                conn.execute(stmt)
            conn.commit()

    def save_evidence(self, record: EvidenceRecord) -> EvidenceRecord:
        if not record.content_hash:
            raw = json.dumps(record.extracted_value, sort_keys=True, separators=(",", ":"))
            record.content_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()

        params = (
            record.evidence_id,
            record.analysis_id,
            record.tenant_id,
            record.evidence_type,
            record.source_type,
            record.source_url,
            record.source_document_id,
            record.content_hash,
            json.dumps(record.extracted_value, sort_keys=True),
            record.observed_at,
            record.collected_at,
            record.confidence,
            record.provenance.value,
            record.status,
        )
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO aeo_evidence_records
                            (evidence_id, analysis_id, tenant_id, evidence_type, source_type,
                             source_url, source_document_id, content_hash, extracted_value_json,
                             observed_at, collected_at, confidence, provenance, status)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (evidence_id) DO NOTHING
                        """,
                        params,
                    )
                conn.commit()
            return record

        with self._connect_sqlite() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO aeo_evidence_records
                    (evidence_id, analysis_id, tenant_id, evidence_type, source_type,
                     source_url, source_document_id, content_hash, extracted_value_json,
                     observed_at, collected_at, confidence, provenance, status)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                params,
            )
            conn.commit()
        return record

    def list_evidence(self, tenant_id: str, analysis_id: str) -> List[EvidenceRecord]:
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        SELECT evidence_id, analysis_id, tenant_id, evidence_type, source_type,
                               source_url, source_document_id, content_hash, extracted_value_json,
                               observed_at, collected_at, confidence, provenance, status
                        FROM aeo_evidence_records
                        WHERE tenant_id = %s AND analysis_id = %s
                        ORDER BY collected_at ASC
                        """,
                        (tenant_id, analysis_id),
                    )
                    rows = cur.fetchall()
            return [
                EvidenceRecord(
                    evidence_id=r[0], analysis_id=r[1], tenant_id=r[2], evidence_type=r[3],
                    source_type=r[4], source_url=r[5], source_document_id=r[6], content_hash=r[7],
                    extracted_value=json.loads(r[8]), observed_at=r[9], collected_at=r[10],
                    confidence=r[11], provenance=EvidenceProvenance(r[12]), status=r[13],
                )
                for r in rows
            ]

        with self._connect_sqlite() as conn:
            rows = conn.execute(
                """
                SELECT * FROM aeo_evidence_records
                WHERE tenant_id = ? AND analysis_id = ?
                ORDER BY collected_at ASC
                """,
                (tenant_id, analysis_id),
            ).fetchall()
        return [
            EvidenceRecord(
                evidence_id=r["evidence_id"], analysis_id=r["analysis_id"], tenant_id=r["tenant_id"],
                evidence_type=r["evidence_type"], source_type=r["source_type"], source_url=r["source_url"],
                source_document_id=r["source_document_id"], content_hash=r["content_hash"],
                extracted_value=json.loads(r["extracted_value_json"]), observed_at=r["observed_at"],
                collected_at=r["collected_at"], confidence=r["confidence"],
                provenance=EvidenceProvenance(r["provenance"]), status=r["status"],
            )
            for r in rows
        ]

    def record_brand_fact(self, fact: BrandFact, supersede_active: bool = True) -> BrandFact:
        """Record a temporal brand fact. Closes any prior active fact for (tenant, entity, predicate)."""
        if supersede_active:
            if self._pg_url:
                with self._connect_pg() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            UPDATE aeo_brand_facts
                            SET valid_until = %s, verification_status = 'SUPERSEDED'
                            WHERE tenant_id = %s AND entity_id = %s AND predicate = %s AND valid_until IS NULL
                            """,
                            (fact.valid_from, fact.tenant_id, fact.entity_id, fact.predicate),
                        )
                    conn.commit()
            else:
                with self._connect_sqlite() as conn:
                    conn.execute(
                        """
                        UPDATE aeo_brand_facts
                        SET valid_until = ?, verification_status = 'SUPERSEDED'
                        WHERE tenant_id = ? AND entity_id = ? AND predicate = ? AND valid_until IS NULL
                        """,
                        (fact.valid_from, fact.tenant_id, fact.entity_id, fact.predicate),
                    )
                    conn.commit()

        params = (
            fact.fact_id, fact.tenant_id, fact.entity_id, fact.predicate,
            fact.value, fact.unit, fact.source_url, fact.evidence_id,
            fact.valid_from, fact.valid_until, fact.verification_status, fact.confidence,
        )
        if self._pg_url:
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO aeo_brand_facts
                            (fact_id, tenant_id, entity_id, predicate, value, unit, source_url,
                             evidence_id, valid_from, valid_until, verification_status, confidence)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (fact_id) DO NOTHING
                        """,
                        params,
                    )
                conn.commit()
            return fact

        with self._connect_sqlite() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO aeo_brand_facts
                    (fact_id, tenant_id, entity_id, predicate, value, unit, source_url,
                     evidence_id, valid_from, valid_until, verification_status, confidence)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                params,
            )
            conn.commit()
        return fact

    def get_brand_facts(
        self,
        tenant_id: str,
        entity_id: Optional[str] = None,
        active_only: bool = True,
    ) -> List[BrandFact]:
        """Return tenant-scoped brand facts (active-only or full temporal history)."""
        clauses = ["tenant_id = ?"]
        vals: List[Any] = [tenant_id]
        if entity_id:
            clauses.append("entity_id = ?")
            vals.append(entity_id)
        if active_only:
            clauses.append("valid_until IS NULL")
        where = " AND ".join(clauses)

        if self._pg_url:
            pg_where = where.replace("?", "%s")
            with self._connect_pg() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT fact_id, tenant_id, entity_id, predicate, value, unit, source_url, evidence_id, valid_from, valid_until, verification_status, confidence FROM aeo_brand_facts WHERE {pg_where} ORDER BY valid_from ASC",
                        tuple(vals),
                    )
                    rows = cur.fetchall()
            return [
                BrandFact(
                    fact_id=r[0], tenant_id=r[1], entity_id=r[2], predicate=r[3],
                    value=r[4], unit=r[5], source_url=r[6], evidence_id=r[7],
                    valid_from=r[8], valid_until=r[9], verification_status=r[10], confidence=r[11],
                )
                for r in rows
            ]

        with self._connect_sqlite() as conn:
            rows = conn.execute(
                f"SELECT * FROM aeo_brand_facts WHERE {where} ORDER BY valid_from ASC",
                tuple(vals),
            ).fetchall()
        return [
            BrandFact(
                fact_id=r["fact_id"], tenant_id=r["tenant_id"], entity_id=r["entity_id"],
                predicate=r["predicate"], value=r["value"], unit=r["unit"],
                source_url=r["source_url"], evidence_id=r["evidence_id"],
                valid_from=r["valid_from"], valid_until=r["valid_until"],
                verification_status=r["verification_status"], confidence=r["confidence"],
            )
            for r in rows
        ]


aeo_evidence_store = AeoEvidenceStore()
